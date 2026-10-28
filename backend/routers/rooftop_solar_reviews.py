from datetime import date
import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field, model_validator

from services.analysis_session_service import (
    MUTATION_LIMITER,
    AnalysisSessionSettings,
    audit_analysis_event,
    require_analysis_session,
    require_csrf,
)
from services.rooftop_solar_review_service import (
    ReviewBuildingNotFoundError,
    RooftopSolarReviewError,
    get_building,
    list_buildings,
    list_coarse_screening_results,
    save_rooftop_review,
    save_solar_review,
    statistics,
)
from services.authorized_imagery_service import (
    ImageryAuthorizationError,
    load_imagery_authorization_record,
)
from services.nova_lite_inference_service import get_nova_lite_inference_service
from services.open_space_service import OpenSpaceError, list_open_space_areas
from services.rooftop_inference_batch_service import (
    RooftopInferenceBatchError,
    preview_rooftop_inference_batch,
)
from services.urban_asset_inference_service import (
    InferenceConfigurationError,
    InferenceInputError,
    UrbanAssetInferenceError,
)


router = APIRouter(prefix="/intelligence/satellite", tags=["satellite-intelligence"])


class ProvenanceFields(BaseModel):
    imagery_provider: Literal["google_maps_human_view", "authorized_imagery"] = "google_maps_human_view"
    imagery_reference: str | None = Field(default=None, max_length=500)
    imagery_acquisition_date: date | None = None
    authorization_basis: Literal[
        "human_visual_review_only", "explicit_authorized_imagery"
    ] = "human_visual_review_only"
    provenance_metadata: dict = Field(default_factory=dict)


class RooftopReviewRequest(ProvenanceFields):
    roof_shape: Literal["flat", "sloped", "complex", "unknown"]
    roof_material: Literal["concrete", "metal", "tile", "other", "unknown"]
    review_status: Literal["reviewed", "needs_review", "draft"]
    confidence: float | None = Field(default=None, ge=0, le=1)
    notes: str | None = Field(default=None, max_length=2000)
    observation_date: date = Field(default_factory=date.today)


class SolarReviewRequest(ProvenanceFields):
    solar_status: Literal["visible", "not_visible", "uncertain", "not_analyzed"]
    approximate_panel_count: int | None = Field(default=None, ge=0)
    approximate_coverage_percent: float | None = Field(default=None, ge=0, le=100)
    review_status: Literal["reviewed", "needs_review", "draft"]
    confidence: float | None = Field(default=None, ge=0, le=1)
    notes: str | None = Field(default=None, max_length=2000)
    observation_date: date = Field(default_factory=date.today)

    @model_validator(mode="after")
    def visible_estimates_only(self):
        if self.solar_status not in {"visible", "uncertain"} and (
            self.approximate_panel_count is not None
            or self.approximate_coverage_percent is not None
        ):
            raise ValueError(
                "Panel count and coverage may only be recorded for visible or uncertain observations"
            )
        return self


class SatelliteQueryRequest(BaseModel):
    query: str = Field(min_length=3, max_length=500)


@router.get("/nova/batches/preview")
def preview_authorized_rooftop_batch(
    request: Request,
    response: Response,
    limit: int = Query(default=25, ge=2, le=100),
):
    require_analysis_session(request)
    try:
        result = preview_rooftop_inference_batch(limit)
    except (RooftopInferenceBatchError, ValueError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/nova/analyze-authorized")
async def analyze_authorized_rooftop(request: Request):
    session = require_analysis_session(request)
    require_csrf(request, session)
    if os.getenv("ROOFTOP_NOVA_INFERENCE_ENABLED", "false").strip().lower() not in {"1", "true", "yes", "on"}:
        raise HTTPException(status_code=503, detail="Rooftop Nova inference is disabled")
    record_path = os.getenv("ROOFTOP_NOVA_AUTHORIZATION_RECORD", "").strip()
    if not record_path:
        raise HTTPException(status_code=503, detail="Rooftop imagery authorization is not configured")
    try:
        form = await request.form(max_files=1, max_fields=8, max_part_size=15_000_000)
    except (StarletteHTTPException, ValueError, OSError) as error:
        raise HTTPException(status_code=413, detail="Invalid or oversized upload") from error
    image = form.get("image")
    if not isinstance(image, UploadFile):
        raise HTTPException(status_code=422, detail="An authorized image upload is required")
    provider = str(form.get("source_provider", "")).strip()
    reference = str(form.get("authorization_reference", "")).strip()
    if not provider or not reference:
        raise HTTPException(status_code=422, detail="Source provider and authorization reference are required")
    if "google" in provider.casefold() or provider in {"google_maps", "google_satellite"}:
        raise HTTPException(status_code=403, detail="Google Maps and satellite imagery cannot be sent to Nova")
    if str(form.get("confirm_billable_inference", "")).strip().lower() != "true":
        raise HTTPException(status_code=422, detail="Explicit billable-inference confirmation is required")
    try:
        authorization = load_imagery_authorization_record(
            Path(record_path), expected_provider=provider, expected_reference=reference
        )
        image_bytes = await image.read(15_000_001)
        await image.close()
        if len(image_bytes) > 15_000_000:
            raise HTTPException(status_code=413, detail="Image exceeds the upload limit")
        settings = AnalysisSessionSettings.from_environment()
        with MUTATION_LIMITER.acquire(session, settings):
            result = await run_in_threadpool(
                get_nova_lite_inference_service().analyze_rooftop_image,
                image_bytes,
                image.content_type or "application/octet-stream",
            )
        result["authorization"] = {
            "reference": authorization.reference,
            "source_provider": authorization.source_provider,
            "access_mechanism": authorization.access_mechanism,
        }
        audit_analysis_event("authorized_rooftop_nova_completed", session, source_provider=provider)
        return result
    except ImageryAuthorizationError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except InferenceInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except InferenceConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except UrbanAssetInferenceError as error:
        raise HTTPException(status_code=500, detail="Rooftop inference failed") from error


@router.post("/query")
def query_saved_reviews(body: SatelliteQueryRequest, request: Request, response: Response):
    require_analysis_session(request)
    query = " ".join(body.query.casefold().split())
    filters: dict = {}
    label = "reviewed rooftop and solar observations"
    if "not yet reviewed" in query or "not reviewed" in query or "unreviewed" in query:
        filters["reviewed"] = False
        label = "buildings not yet reviewed"
    elif "flat" in query and "roof" in query:
        filters["roof_shape"] = "flat"
        label = "buildings with flat rooftop observations"
    elif "sloped" in query and "roof" in query:
        filters["roof_shape"] = "sloped"
        label = "buildings with sloped rooftop observations"
    elif "complex" in query and "roof" in query:
        filters["roof_shape"] = "complex"
        label = "buildings with complex rooftop observations"
    elif "no panels visible" in query or "panels not visible" in query or "solar panels not visible" in query:
        filters["solar_status"] = "not_visible"
        label = "buildings where panels were not visible"
    elif any(term in query for term in ("visible solar", "solar panels", "rooftop solar")):
        filters["solar_status"] = "visible"
        label = "buildings with visible solar-panel observations"
    elif "uncertain" in query and ("solar" in query or "panel" in query):
        filters["solar_status"] = "uncertain"
        label = "buildings with uncertain solar observations"
    elif not any(term in query for term in ("roof", "solar", "panel", "building")):
        raise HTTPException(status_code=422, detail="Query is not a supported rooftop or solar question")
    try:
        result = list_buildings(**filters, limit=10000, offset=0)
    except RooftopSolarReviewError as error:
        raise _handle(error) from error
    count_only = "how many" in query or query.startswith("count ")
    response.headers["Cache-Control"] = "no-store"
    return {
        "status": "success" if result["total"] else "no_observations",
        "result_count": result["total"],
        "items": [] if count_only else result["items"],
        "matched_building_ids": [item["building_id"] for item in result["items"]],
        "message": f"{result['total']} {label} found.",
        "observation_label": "Human-reviewed visual observations",
        "inference_triggered": False,
    }


def _handle(error: Exception) -> HTTPException:
    if isinstance(error, ReviewBuildingNotFoundError):
        return HTTPException(status_code=404, detail=str(error))
    return HTTPException(status_code=503, detail=str(error))


@router.get("/rooftops")
def rooftop_list(
    request: Request,
    response: Response,
    source_dataset: Literal["open_buildings", "osm"] | None = None,
    roof_shape: Literal["flat", "sloped", "complex", "unknown"] | None = None,
    solar_status: Literal["visible", "not_visible", "uncertain", "not_analyzed"] | None = None,
    reviewed: bool | None = None,
    street_id: str | None = None,
    limit: int = Query(default=10000, ge=1, le=10000),
    offset: int = Query(default=0, ge=0),
):
    require_analysis_session(request)
    try:
        result = list_buildings(
            source_dataset=source_dataset, roof_shape=roof_shape,
            solar_status=solar_status, reviewed=reviewed, street_id=street_id,
            limit=limit, offset=offset,
        )
    except RooftopSolarReviewError as error:
        raise _handle(error) from error
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/rooftops/{building_id:path}/review")
def review_rooftop(building_id: str, body: RooftopReviewRequest, request: Request, response: Response):
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            result = save_rooftop_review(
                building_id, session.user_id, body.model_dump(mode="python")
            )
    except RooftopSolarReviewError as error:
        raise _handle(error) from error
    audit_analysis_event("rooftop_review_saved", session, building_id=building_id)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/rooftops/{building_id:path}")
def rooftop_detail(building_id: str, request: Request, response: Response):
    require_analysis_session(request)
    try:
        result = get_building(building_id)
    except RooftopSolarReviewError as error:
        raise _handle(error) from error
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/solar")
def solar_list(
    request: Request,
    response: Response,
    solar_status: Literal["visible", "not_visible", "uncertain", "not_analyzed"] | None = None,
    street_id: str | None = None,
    limit: int = Query(default=10000, ge=1, le=10000),
    offset: int = Query(default=0, ge=0),
):
    require_analysis_session(request)
    try:
        result = list_buildings(
            solar_status=solar_status, street_id=street_id, limit=limit, offset=offset
        )
    except RooftopSolarReviewError as error:
        raise _handle(error) from error
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/solar/{building_id:path}/review")
def review_solar(building_id: str, body: SolarReviewRequest, request: Request, response: Response):
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            result = save_solar_review(
                building_id, session.user_id, body.model_dump(mode="python")
            )
    except RooftopSolarReviewError as error:
        raise _handle(error) from error
    audit_analysis_event("solar_review_saved", session, building_id=building_id)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/coarse-screening")
def coarse_screening(request: Request, response: Response):
    require_analysis_session(request)
    try:
        result = list_coarse_screening_results()
    except RooftopSolarReviewError as error:
        raise _handle(error) from error
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/open-space")
def open_space(request: Request, response: Response):
    require_analysis_session(request)
    try:
        result = list_open_space_areas()
    except OpenSpaceError as error:
        raise _handle(error) from error
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/rooftop-statistics")
def rooftop_statistics(request: Request, response: Response):
    require_analysis_session(request)
    try:
        result = statistics()
    except RooftopSolarReviewError as error:
        raise _handle(error) from error
    response.headers["Cache-Control"] = "no-store"
    return result
