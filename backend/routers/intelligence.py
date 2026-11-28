import psycopg
from typing import Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field

from schemas.urban_asset_inference import (
    AuthorizedUrbanAssetInferenceResponse,
    UrbanAssetInferenceResponse,
)
from schemas.urban_asset_analysis import AuthorizedImageRequest
from schemas.street_batch_analysis import (
    BuildingStreetBatchProgress,
    BuildingStreetBatchScheduleResponse,
    StreetBatchProgress,
    StreetBatchRetryRequest,
    StreetBatchRetryResponse,
    StreetBatchScheduleRequest,
    StreetBatchScheduleResponse,
)
from schemas.streetview_static_preparation import StaticViewConfiguration
from schemas.ai_observations import (
    ReviewStatusUpdate,
    ReviewStatus,
    SupportedUrbanAssetType,
    UrbanAssetInventoryCountsResponse,
    UrbanAssetInventoryDetail,
    UrbanAssetInventoryListResponse,
)
from services.ai_observation_service import (
    count_urban_asset_observations,
    get_urban_asset_observation,
    list_building_observations,
    list_urban_asset_observations,
    update_observation_review_status,
)
from services.observation_service import (
    get_mock_observations,
    mock_analytics,
    update_mock_review,
)
from services.query_routing_service import parse_query, route_query
from services.field_area_query_service import query_field_area_observations
from services.urban_asset_inference_service import (
    InferenceAccessError,
    InferenceBusyError,
    InferenceConfigurationError,
    InferenceDependencyError,
    InferenceDisabledError,
    InferenceInputError,
    ModelArtifactError,
    UrbanAssetInferenceError,
    authorize_inference_request,
    get_urban_asset_inference_service,
    infer_single_authorized_image,
    inference_is_enabled,
)
from services.nova_lite_inference_service import get_nova_lite_inference_service
from services.urban_visual_analysis_service import (
    list_urban_visual_analysis,
    update_urban_visual_maintenance,
)
from services.urban_asset_query_service import (
    UrbanAssetQueryStreetNotFound,
    query_urban_asset_inventory,
    query_street_intelligence,
)
from services.authorized_imagery_service import (
    AuthorizedImageryError,
    GoogleStreetViewStaticApiAdapter,
    GoogleStreetViewAdapterSettings,
    ImageryAuthorizationError,
    ImageryTemporaryError,
    ImageryUnavailableError,
)
from services.street_batch_analysis_service import (
    StreetBatchConfigurationError,
    StreetBatchConflictError,
    StreetBatchModel,
    StreetBatchNotFoundError,
    StreetBatchQuotaError,
    get_street_batch_progress,
    get_building_street_batch_progress,
    load_configured_google_authorization,
    retry_failed_street_batch_jobs,
    schedule_street_batch,
)
from services.analysis_session_service import (
    MUTATION_LIMITER,
    AnalysisSessionSettings,
    audit_analysis_event,
    claim_analysis_run_access,
    require_analysis_run_access,
    require_analysis_session,
    require_csrf,
)
from services.asset_identity_review_service import review_queue, confirm_asset_identity
from services.street_range_analysis_service import (
    StreetRangeNoRouteError,
    StreetRangeOutsideCoverageError,
    count_saved_street_range_assets,
)

router = APIRouter(prefix="/intelligence", tags=["pre-ai-intelligence"])


class StreetRangePoint(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class StreetRangeCountRequest(BaseModel):
    domain: Literal["urban", "building"]
    start: StreetRangePoint
    end: StreetRangePoint


class StreetRangeCountResponse(BaseModel):
    domain: Literal["urban", "building"]
    asset_counts: dict[str, int]
    total_assets: int
    road_ids: list[int]
    street_names: list[str]
    asset_corridor_m: int
    route_coordinates: list[StreetRangePoint]
    snapped_start: StreetRangePoint
    snapped_end: StreetRangePoint
    route_length_m: float
    route_source: Literal["street_view_coverage", "road_network_fallback"]
    building_observation_ids: list[int]


@router.post(
    "/street-range-counts",
    response_model=StreetRangeCountResponse,
    tags=["street-range-analysis"],
)
def analyze_street_range(payload: StreetRangeCountRequest):
    try:
        return count_saved_street_range_assets(
            domain=payload.domain,
            start_latitude=payload.start.latitude,
            start_longitude=payload.start.longitude,
            end_latitude=payload.end.latitude,
            end_longitude=payload.end.longitude,
        )
    except (StreetRangeOutsideCoverageError, StreetRangeNoRouteError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503,
            detail="Street range analysis is temporarily unavailable",
        ) from error


@router.post(
    "/buildings/street-batches",
    response_model=BuildingStreetBatchScheduleResponse,
    tags=["building-intelligence"],
)
def create_building_street_batch(payload: StreetBatchScheduleRequest, request: Request):
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    imagery_settings = GoogleStreetViewAdapterSettings.from_environment()
    if not imagery_settings.enabled or not imagery_settings.allow_image_retrieval:
        raise HTTPException(
            status_code=503,
            detail="Live Street View imagery retrieval is disabled",
        )
    try:
        get_nova_lite_inference_service().validate_configuration()
        with MUTATION_LIMITER.acquire(session, settings):
            authorization = load_configured_google_authorization()
            model = StreetBatchModel.building_from_environment()
            configuration = StaticViewConfiguration(
                configuration_version="gsv-building-cardinal-v1",
                heading_mode="cardinal",
                max_views_per_panorama=payload.max_views_per_panorama
            )
            result = schedule_street_batch(
                payload.street_id,
                authorization,
                model,
                confidence_threshold=payload.confidence_threshold,
                configuration=configuration,
                requested_query=payload.requested_query,
                intelligence_type="building",
            )
            claim_analysis_run_access(result["run_id"], session)
        audit_analysis_event(
            "building_batch_started",
            session,
            run_id=result["run_id"],
            street_id=payload.street_id,
        )
        return result
    except StreetBatchNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StreetBatchQuotaError as error:
        audit_analysis_event(
            "building_batch_rejected",
            session,
            reason="quota",
            street_id=payload.street_id,
        )
        raise HTTPException(status_code=409, detail=str(error)) from error
    except StreetBatchConflictError as error:
        audit_analysis_event(
            "building_batch_rejected",
            session,
            reason="conflict",
            street_id=payload.street_id,
        )
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (StreetBatchConfigurationError, InferenceConfigurationError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503, detail="Building batch scheduling is unavailable"
        ) from error


@router.get(
    "/buildings/street-batches/{run_id}",
    response_model=BuildingStreetBatchProgress,
    tags=["building-intelligence"],
)
def building_street_batch_progress(request: Request, run_id: int = Path(ge=1)):
    session = require_analysis_session(request)
    require_analysis_run_access(run_id, session)
    try:
        return get_building_street_batch_progress(run_id)
    except StreetBatchNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503, detail="Building batch progress is unavailable"
        ) from error


@router.post(
    "/buildings/street-batches/{run_id}/retry",
    response_model=StreetBatchRetryResponse,
    tags=["building-intelligence"],
)
def retry_building_street_batch(
    payload: StreetBatchRetryRequest,
    request: Request,
    run_id: int = Path(ge=1),
):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_analysis_run_access(run_id, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            result = retry_failed_street_batch_jobs(
                run_id,
                approved_by=session.user_id,
                reason=payload.reason,
                intelligence_type="building",
            )
        audit_analysis_event(
            "building_batch_retried",
            session,
            run_id=run_id,
            retried_jobs=result["retried_jobs"],
        )
        return result
    except StreetBatchNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503, detail="Building batch retry is unavailable"
        ) from error


@router.get("/buildings/observations", tags=["building-intelligence"])
def building_observations(
    street_id: str = Query(min_length=1, max_length=120),
    run_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=500, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    try:
        return list_building_observations(
            street_id, run_id=run_id, limit=limit, offset=offset
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503, detail="Building observations are unavailable"
        ) from error


@router.get(
    "/buildings/observations/study-area",
    tags=["building-intelligence"],
)
def study_area_building_observations(
    request: Request,
    limit: int = Query(default=500, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    require_analysis_session(request)
    try:
        return list_building_observations(
            study_area=True,
            limit=limit,
            offset=offset,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503,
            detail="Study-area building observations are unavailable",
        ) from error


@router.get(
    "/buildings/area-runs/{run_id}/observations",
    tags=["building-intelligence"],
)
def building_area_observations(
    request: Request,
    run_id: int = Path(ge=1),
    limit: int = Query(default=500, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    session = require_analysis_session(request)
    require_analysis_run_access(run_id, session)
    try:
        return list_building_observations(
            area_run_id=run_id, limit=limit, offset=offset
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503, detail="Building area observations are unavailable"
        ) from error


class AssetIdentityReview(BaseModel):
    observation_ids: list[int] = Field(min_length=1, max_length=200)
    existing_asset_id: int | None = Field(default=None, ge=1)
    notes: str = Field(min_length=1, max_length=1000)
    return_to_review: bool = False


@router.get("/urban-assets/street-batches/{run_id}/identity-review")
def asset_identity_review_queue(request: Request, run_id: int = Path(ge=1), offset: int = Query(default=0, ge=0)):
    session = require_analysis_session(request)
    require_analysis_run_access(run_id, session)
    try:
        return review_queue(run_id, offset=offset)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail="Asset review is unavailable") from error


@router.post("/urban-assets/street-batches/{run_id}/identity-review")
def asset_identity_review(payload: AssetIdentityReview, request: Request, run_id: int = Path(ge=1)):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_analysis_run_access(run_id, session)
    try:
        with MUTATION_LIMITER.acquire(session, AnalysisSessionSettings.from_environment()):
            result = confirm_asset_identity(run_id, payload.observation_ids, session.user_id,
                                            payload.notes, payload.existing_asset_id,
                                            return_to_review=payload.return_to_review)
        audit_analysis_event("asset_identity_reviewed", session, run_id=run_id, asset_id=result["asset_id"])
        return result
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail="Asset review could not be saved") from error


class QueryRequest(BaseModel):
    query: str = Field(min_length=3, max_length=500)
    allow_google: bool = True
    context_street_id: str | None = Field(default=None, max_length=80)


class UrbanAssetQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    street_id: str = Field(min_length=1, max_length=120)
    model_provider: Literal["ultralytics", "amazon-bedrock"] | None = None


class FieldAreaQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)


class ReviewUpdate(BaseModel):
    review_status: str
    reviewer_notes: str | None = Field(default=None, max_length=1000)


@router.post(
    "/urban-assets/infer",
    response_model=UrbanAssetInferenceResponse,
    tags=["urban-asset-inference"],
)
async def infer_urban_assets(request: Request):
    if not inference_is_enabled():
        raise HTTPException(status_code=503, detail="Urban asset inference is disabled")
    try:
        authorize_inference_request(
            request.headers.get("X-Urban-Asset-Inference-Key")
        )
        service = get_urban_asset_inference_service()
        try:
            form = await request.form(
                max_files=1,
                max_fields=4,
                max_part_size=service.settings.max_upload_bytes,
            )
        except (StarletteHTTPException, ValueError, OSError) as error:
            raise HTTPException(status_code=413, detail="Invalid or oversized upload") from error
        image = form.get("image")
        if not isinstance(image, UploadFile):
            raise HTTPException(status_code=422, detail="An image upload is required")
        source_type = str(form.get("source_type", ""))
        if source_type != "independent_test":
            raise HTTPException(
                status_code=422,
                detail="Only independently licensed test images are accepted",
            )
        license_reference = str(form.get("license_reference", "")).strip()
        if not license_reference or len(license_reference) > 500:
            raise HTTPException(
                status_code=422,
                detail="A license reference of at most 500 characters is required",
            )
        threshold_value = form.get("confidence_threshold")
        try:
            confidence_threshold = (
                None if threshold_value in (None, "") else float(str(threshold_value))
            )
        except ValueError as error:
            raise HTTPException(
                status_code=422, detail="Confidence threshold must be a number"
            ) from error
        if image.size is not None and image.size > service.settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail="Image exceeds the upload limit")
        image_content_type = image.content_type or "application/octet-stream"
        image_bytes = await image.read(service.settings.max_upload_bytes + 1)
        await image.close()
        if len(image_bytes) > service.settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail="Image exceeds the upload limit")
        result = await run_in_threadpool(
            service.infer,
            image_bytes,
            image_content_type,
            confidence_threshold,
        )
        result["license_reference"] = license_reference
        return result
    except InferenceAccessError as error:
        raise HTTPException(status_code=401, detail="Inference access denied") from error
    except InferenceDisabledError as error:
        raise HTTPException(status_code=503, detail="Urban asset inference is disabled") from error
    except InferenceInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except InferenceBusyError as error:
        raise HTTPException(status_code=429, detail="Inference worker is busy") from error
    except (InferenceConfigurationError, InferenceDependencyError) as error:
        raise HTTPException(status_code=503, detail="Inference is not configured") from error
    except ModelArtifactError as error:
        raise HTTPException(status_code=503, detail="Approved model is unavailable") from error
    except UrbanAssetInferenceError as error:
        raise HTTPException(status_code=500, detail="Inference failed") from error


def get_single_image_authorized_adapter():
    """Production adapter remains governed by its disabled-by-default gates."""
    return GoogleStreetViewStaticApiAdapter()


@router.post(
    "/urban-assets/infer-authorized",
    response_model=AuthorizedUrbanAssetInferenceResponse,
    tags=["urban-asset-inference"],
)
async def infer_authorized_urban_asset_image(
    payload: AuthorizedImageRequest,
    request: Request,
    confidence_threshold: float | None = Query(default=None, gt=0, le=1),
):
    if not inference_is_enabled():
        raise HTTPException(status_code=503, detail="Urban asset inference is disabled")
    try:
        authorize_inference_request(
            request.headers.get("X-Urban-Asset-Inference-Key")
        )
        service = get_urban_asset_inference_service()
        adapter = get_single_image_authorized_adapter()
        return await run_in_threadpool(
            infer_single_authorized_image,
            payload,
            adapter,
            service,
            confidence_threshold=confidence_threshold,
        )
    except InferenceAccessError as error:
        raise HTTPException(status_code=401, detail="Inference access denied") from error
    except ImageryAuthorizationError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ImageryUnavailableError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except ImageryTemporaryError as error:
        raise HTTPException(status_code=503, detail="Authorized imagery is temporarily unavailable") from error
    except InferenceDisabledError as error:
        raise HTTPException(status_code=503, detail="Urban asset inference is disabled") from error
    except InferenceInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except InferenceBusyError as error:
        raise HTTPException(status_code=429, detail="Inference worker is busy") from error
    except (InferenceConfigurationError, InferenceDependencyError) as error:
        raise HTTPException(status_code=503, detail="Inference is not configured") from error
    except ModelArtifactError as error:
        raise HTTPException(status_code=503, detail="Approved model is unavailable") from error
    except UrbanAssetInferenceError as error:
        raise HTTPException(status_code=500, detail="Inference failed") from error
    except AuthorizedImageryError as error:
        raise HTTPException(status_code=503, detail="Authorized imagery failed") from error


@router.post(
    "/urban-assets/street-batches",
    response_model=StreetBatchScheduleResponse,
    tags=["urban-asset-analysis"],
)
def create_urban_asset_street_batch(payload: StreetBatchScheduleRequest, request: Request):
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    imagery_settings = GoogleStreetViewAdapterSettings.from_environment()
    if not imagery_settings.enabled or not imagery_settings.allow_image_retrieval:
        raise HTTPException(
            status_code=503,
            detail="Live Street View imagery retrieval is disabled",
        )
    try:
        get_nova_lite_inference_service().validate_configuration()
        with MUTATION_LIMITER.acquire(session, settings):
            authorization = load_configured_google_authorization()
            model = StreetBatchModel.from_environment()
            configuration = StaticViewConfiguration(
                max_views_per_panorama=payload.max_views_per_panorama
            )
            result = schedule_street_batch(
                payload.street_id,
                authorization,
                model,
                confidence_threshold=payload.confidence_threshold,
                configuration=configuration,
                requested_query=payload.requested_query,
            )
            claim_analysis_run_access(result["run_id"], session)
        audit_analysis_event("batch_started", session, run_id=result["run_id"], street_id=payload.street_id)
        return result
    except StreetBatchNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StreetBatchQuotaError as error:
        audit_analysis_event("batch_rejected", session, reason="quota", street_id=payload.street_id)
        raise HTTPException(status_code=409, detail=str(error)) from error
    except StreetBatchConflictError as error:
        audit_analysis_event("batch_rejected", session, reason="conflict", street_id=payload.street_id)
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (StreetBatchConfigurationError, InferenceConfigurationError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503, detail="Street batch scheduling is unavailable"
        ) from error


@router.get(
    "/urban-assets/street-batches/{run_id}",
    response_model=StreetBatchProgress,
    tags=["urban-asset-analysis"],
)
def urban_asset_street_batch_progress(request: Request, run_id: int = Path(ge=1)):
    session = require_analysis_session(request)
    require_analysis_run_access(run_id, session)
    try:
        return get_street_batch_progress(run_id)
    except StreetBatchNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503, detail="Street batch progress is unavailable"
        ) from error


@router.post(
    "/urban-assets/street-batches/{run_id}/retry",
    response_model=StreetBatchRetryResponse,
    tags=["urban-asset-analysis"],
)
def retry_urban_asset_street_batch(
    payload: StreetBatchRetryRequest,
    request: Request,
    run_id: int = Path(ge=1),
):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_analysis_run_access(run_id, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            result = retry_failed_street_batch_jobs(
                run_id,
                approved_by=session.user_id,
                reason=payload.reason,
            )
        audit_analysis_event("batch_retried", session, run_id=run_id, retried_jobs=result["retried_jobs"])
        return result
    except StreetBatchNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503, detail="Street batch retry is unavailable"
        ) from error


@router.get("/urban-analysis/observations", tags=["urban-analysis"])
def urban_visual_observations():
    try:
        return list_urban_visual_analysis()
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Urban analysis observations are unavailable") from error


class UrbanVisualMaintenanceUpdate(BaseModel):
    status: Literal["open", "in_progress", "rectified"]
    notes: str = Field(default="", max_length=1000)


@router.patch(
    "/urban-analysis/runs/{run_id}/observations/{observation_id}/maintenance",
    tags=["urban-analysis"],
)
def update_urban_visual_maintenance_status(
    payload: UrbanVisualMaintenanceUpdate,
    request: Request,
    run_id: int = Path(ge=1),
    observation_id: int = Path(ge=1),
):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_analysis_run_access(run_id, session)
    try:
        with MUTATION_LIMITER.acquire(session, AnalysisSessionSettings.from_environment()):
            result = update_urban_visual_maintenance(
                run_id,
                observation_id,
                payload.status,
                payload.notes,
                session.user_id,
            )
        audit_analysis_event(
            "urban_visual_maintenance_updated",
            session,
            run_id=run_id,
            observation_id=observation_id,
            status=payload.status,
        )
        return result
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail="Maintenance update could not be saved") from error


@router.get(
    "/urban-assets/observations",
    response_model=UrbanAssetInventoryListResponse,
    tags=["urban-asset-inventory"],
)
def urban_asset_observations(
    verified_unique: bool = Query(default=False),
    asset_type: SupportedUrbanAssetType | None = Query(default=None),
    run_id: int | None = Query(default=None, ge=1),
    model_provider: Literal["ultralytics", "amazon-bedrock"] | None = Query(default=None),
    include_archived_yolo: bool = Query(default=False),
    street_id: str | None = Query(default=None, max_length=120),
    road_id: int | None = Query(default=None, ge=1),
    road_ids: list[int] | None = Query(default=None),
    west: float | None = Query(default=None, ge=-180, le=180),
    south: float | None = Query(default=None, ge=-90, le=90),
    east: float | None = Query(default=None, ge=-180, le=180),
    north: float | None = Query(default=None, ge=-90, le=90),
    review_status: ReviewStatus | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    include_total: bool = Query(default=True),
):
    try:
        return list_urban_asset_observations(
            include_total=include_total,
            verified_unique=verified_unique,
            asset_type=asset_type,
            run_id=run_id,
            model_provider=model_provider,
            include_archived_yolo=include_archived_yolo,
            street_id=street_id,
            road_id=road_id,
            road_ids=road_ids,
            west=west,
            south=south,
            east=east,
            north=north,
            review_status=review_status,
            limit=limit,
            offset=offset,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503, detail="Urban asset inventory is unavailable"
        ) from error


@router.get(
    "/urban-assets/counts",
    response_model=UrbanAssetInventoryCountsResponse,
    tags=["urban-asset-inventory"],
)
def urban_asset_counts(
    verified_unique: bool = Query(default=False),
    run_id: int | None = Query(default=None, ge=1),
    model_provider: Literal["ultralytics", "amazon-bedrock"] | None = Query(default=None),
    include_archived_yolo: bool = Query(default=False),
    street_id: str | None = Query(default=None, max_length=120),
    road_id: int | None = Query(default=None, ge=1),
    road_ids: list[int] | None = Query(default=None),
    west: float | None = Query(default=None, ge=-180, le=180),
    south: float | None = Query(default=None, ge=-90, le=90),
    east: float | None = Query(default=None, ge=-180, le=180),
    north: float | None = Query(default=None, ge=-90, le=90),
    review_status: ReviewStatus | None = Query(default=None),
):
    try:
        return count_urban_asset_observations(
            verified_unique=verified_unique,
            run_id=run_id,
            model_provider=model_provider,
            include_archived_yolo=include_archived_yolo,
            street_id=street_id,
            road_id=road_id,
            road_ids=road_ids,
            west=west,
            south=south,
            east=east,
            north=north,
            review_status=review_status,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503, detail="Urban asset inventory is unavailable"
        ) from error


@router.get(
    "/urban-assets/observations/{observation_id}",
    response_model=UrbanAssetInventoryDetail,
    tags=["urban-asset-inventory"],
)
def urban_asset_observation_details(
    include_archived_yolo: bool = Query(default=False),
    observation_id: int = Path(ge=1),
):
    try:
        observation = get_urban_asset_observation(
            observation_id,
            include_archived_yolo=include_archived_yolo,
        )
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503, detail="Urban asset inventory is unavailable"
        ) from error
    if observation is None:
        raise HTTPException(status_code=404, detail="Urban asset observation not found")
    return observation


@router.patch(
    "/urban-assets/observations/{observation_id}/review",
    tags=["urban-asset-inventory"],
)
def review_urban_asset_observation(
    payload: ReviewStatusUpdate,
    request: Request,
    observation_id: int = Path(ge=1),
):
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            result = update_observation_review_status(observation_id, payload)
        if result is None:
            raise HTTPException(status_code=404, detail="Urban asset observation not found")
        audit_analysis_event(
            "urban_asset_observation_reviewed",
            session,
            observation_id=observation_id,
            review_status=payload.review_status,
        )
        return result
    except HTTPException:
        raise
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail="Observation review could not be saved") from error


@router.post("/queries/parse")
def parse_pre_ai_query(payload: QueryRequest):
    return parse_query(payload.query)


@router.post("/queries/route")
def route_pre_ai_query(payload: QueryRequest):
    try:
        return route_query(
            payload.query,
            payload.allow_google,
            payload.context_street_id,
        )
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Query routing is unavailable") from error


@router.post("/queries/urban-assets")
def query_saved_urban_assets(payload: UrbanAssetQueryRequest, request: Request):
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            result = query_street_intelligence(
                payload.query,
                payload.street_id,
                payload.model_provider,
            )
        audit_analysis_event(
            "urban_asset_query_completed",
            session,
            street_id=payload.street_id,
            result_count=result["result_count"],
            status=result["status"],
        )
        return result
    except UrbanAssetQueryStreetNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except InferenceInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except InferenceConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except UrbanAssetInferenceError as error:
        raise HTTPException(
            status_code=503,
            detail="Nova Lite query interpretation is unavailable",
        ) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503,
            detail="Saved urban asset observations are unavailable",
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/queries/field-area")
def query_saved_field_area(payload: FieldAreaQueryRequest, request: Request):
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            result = query_field_area_observations(payload.query)
        audit_analysis_event(
            "field_area_query_completed",
            session,
            result_count=result["result_count"],
            status=result["status"],
        )
        return result
    except InferenceInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except InferenceConfigurationError as error:
        raise HTTPException(
            status_code=503,
            detail="Dynamic field-area query interpretation is not configured.",
        ) from error
    except UrbanAssetInferenceError as error:
        raise HTTPException(
            status_code=503,
            detail="Dynamic field-area query interpretation is unavailable.",
        ) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503,
            detail="Saved field-area observations are unavailable.",
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/observations/mock/{street_id}")
def mock_observations(street_id: str):
    try:
        observations = get_mock_observations(street_id)
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Mock observations are unavailable") from error
    if observations is None:
        raise HTTPException(status_code=404, detail="Resolved street not found")
    return {"data_source": "MOCK_PRE_AI", "is_mock": True, "observations": observations}


@router.patch("/observations/mock/{observation_id}/review")
def review_mock_observation(observation_id: str, payload: ReviewUpdate):
    try:
        observation = update_mock_review(
            observation_id, payload.review_status, payload.reviewer_notes
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if observation is None:
        raise HTTPException(status_code=404, detail="Mock observation not found")
    return observation


@router.get("/analytics/mock")
def pre_ai_analytics(street_id: str | None = Query(default=None)):
    try:
        return mock_analytics(street_id)
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Mock analytics are unavailable") from error
