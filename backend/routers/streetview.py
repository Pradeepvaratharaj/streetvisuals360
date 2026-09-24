import psycopg
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from services.streetview_service import (
    StreetViewConfigurationError,
    StreetViewRoadError,
    check_clicked_location_streetview,
    check_road_streetview,
    get_road_streetview,
    get_streetview_coverage_collection,
    get_streetview_summary,
    preview_coverage_samples,
    preview_road_samples,
)

router = APIRouter(prefix="/streetview", tags=["streetview"])


class ClickedLocationCheck(BaseModel):
    road_id: int
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    refresh: bool = False


def _service_unavailable(error: Exception) -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="Street View metadata service is unavailable",
    )


@router.get("/summary")
def streetview_summary():
    try:
        return get_streetview_summary()
    except (psycopg.Error, OSError, ValueError) as error:
        raise _service_unavailable(error) from error


@router.get("/coverage-preview")
def coverage_preview(
    spacing_m: float = Query(default=50, ge=5, le=500),
):
    """Estimate whole-area metadata usage without making Google requests."""
    try:
        return preview_coverage_samples(spacing_m)
    except (psycopg.Error, OSError, ValueError) as error:
        raise _service_unavailable(error) from error


@router.get("/coverage")
def streetview_coverage():
    try:
        return get_streetview_coverage_collection()
    except (psycopg.Error, OSError, ValueError) as error:
        raise _service_unavailable(error) from error


@router.post("/locations/check")
def check_clicked_location(location: ClickedLocationCheck):
    try:
        return check_clicked_location_streetview(
            location.road_id,
            location.latitude,
            location.longitude,
            refresh=location.refresh,
        )
    except StreetViewConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except StreetViewRoadError as error:
        status_code = 404 if str(error) == "Road not found" else 400
        raise HTTPException(status_code=status_code, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise _service_unavailable(error) from error


@router.get("/roads/{road_id}/preview")
def preview_streetview_samples(
    road_id: int,
    spacing_m: float = Query(default=50, ge=20, le=500),
):
    try:
        return preview_road_samples(road_id, spacing_m)
    except StreetViewRoadError as error:
        status_code = 404 if str(error) == "Road not found" else 400
        raise HTTPException(status_code=status_code, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise _service_unavailable(error) from error


@router.post("/roads/{road_id}/check")
def check_streetview_for_road(
    road_id: int,
    spacing_m: float = Query(default=50, ge=5, le=500),
    radius_m: int = Query(default=50, ge=10, le=100),
    refresh: bool = Query(default=False),
):
    try:
        return check_road_streetview(road_id, spacing_m, radius_m, refresh)
    except StreetViewConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except StreetViewRoadError as error:
        status_code = 404 if str(error) == "Road not found" else 400
        raise HTTPException(status_code=status_code, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise _service_unavailable(error) from error


@router.get("/roads/{road_id}")
def road_streetview_status(road_id: int):
    try:
        result = get_road_streetview(road_id)
    except (psycopg.Error, OSError, ValueError) as error:
        raise _service_unavailable(error) from error
    if result is None:
        raise HTTPException(status_code=404, detail="Road not found")
    return result
