import psycopg
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from services.location_resolution_service import (
    LocationResolutionError,
    get_resolved_street,
    list_resolved_streets,
    resolve_location,
)
from services.street_preparation_service import prepare_resolved_street

router = APIRouter(prefix="/locations", tags=["locations"])


class LocationResolutionRequest(BaseModel):
    location_text: str = Field(min_length=2, max_length=160)
    allow_google: bool = True
    road_id: int | None = Field(default=None, ge=1)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


@router.post("/resolve")
def resolve_real_location(payload: LocationResolutionRequest):
    try:
        return resolve_location(
            payload.location_text,
            payload.allow_google,
            payload.road_id,
            payload.latitude,
            payload.longitude,
        )
    except LocationResolutionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Location resolution is unavailable") from error


@router.post("/preview")
def preview_real_location(payload: LocationResolutionRequest):
    try:
        return resolve_location(payload.location_text, allow_google=False)
    except LocationResolutionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Location preview is unavailable") from error


@router.get("")
def resolved_locations():
    try:
        return {"streets": list_resolved_streets()}
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Resolved streets are unavailable") from error


@router.get("/{street_id}")
def resolved_location(street_id: str):
    try:
        street = get_resolved_street(street_id)
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Resolved street is unavailable") from error
    if not street:
        raise HTTPException(status_code=404, detail="Resolved street not found")
    return street


@router.get("/{street_id}/streetview-preparation")
def streetview_preparation(
    street_id: str,
    spacing_m: float = Query(default=20, ge=5, le=500),
):
    try:
        result = prepare_resolved_street(street_id, spacing_m)
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Street View preparation is unavailable") from error
    if result is None:
        raise HTTPException(status_code=404, detail="Resolved street not found")
    return result
