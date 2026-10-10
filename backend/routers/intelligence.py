import psycopg
from fastapi import APIRouter, HTTPException, Path, Query, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field

from schemas.urban_asset_inference import UrbanAssetInferenceResponse
from schemas.ai_observations import (
    ReviewStatus,
    SupportedUrbanAssetType,
    UrbanAssetInventoryCountsResponse,
    UrbanAssetInventoryDetail,
    UrbanAssetInventoryListResponse,
)
from services.ai_observation_service import (
    count_urban_asset_observations,
    get_urban_asset_observation,
    list_urban_asset_observations,
)
from services.observation_service import (
    get_mock_observations,
    mock_analytics,
    update_mock_review,
)
from services.query_routing_service import parse_query, route_query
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
    inference_is_enabled,
)

router = APIRouter(prefix="/intelligence", tags=["pre-ai-intelligence"])


class QueryRequest(BaseModel):
    query: str = Field(min_length=3, max_length=500)
    allow_google: bool = True
    context_street_id: str | None = Field(default=None, max_length=80)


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


@router.get(
    "/urban-assets/observations",
    response_model=UrbanAssetInventoryListResponse,
    tags=["urban-asset-inventory"],
)
def urban_asset_observations(
    asset_type: SupportedUrbanAssetType | None = Query(default=None),
    street_id: str | None = Query(default=None, max_length=120),
    road_id: int | None = Query(default=None, ge=1),
    west: float | None = Query(default=None, ge=-180, le=180),
    south: float | None = Query(default=None, ge=-90, le=90),
    east: float | None = Query(default=None, ge=-180, le=180),
    north: float | None = Query(default=None, ge=-90, le=90),
    review_status: ReviewStatus | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    try:
        return list_urban_asset_observations(
            asset_type=asset_type,
            street_id=street_id,
            road_id=road_id,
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
    street_id: str | None = Query(default=None, max_length=120),
    road_id: int | None = Query(default=None, ge=1),
    west: float | None = Query(default=None, ge=-180, le=180),
    south: float | None = Query(default=None, ge=-90, le=90),
    east: float | None = Query(default=None, ge=-180, le=180),
    north: float | None = Query(default=None, ge=-90, le=90),
    review_status: ReviewStatus | None = Query(default=None),
):
    try:
        return count_urban_asset_observations(
            street_id=street_id,
            road_id=road_id,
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
    observation_id: int = Path(ge=1),
):
    try:
        observation = get_urban_asset_observation(observation_id)
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503, detail="Urban asset inventory is unavailable"
        ) from error
    if observation is None:
        raise HTTPException(status_code=404, detail="Urban asset observation not found")
    return observation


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
