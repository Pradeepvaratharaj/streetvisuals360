import psycopg
from fastapi import APIRouter, HTTPException

from services.study_area_service import (
    get_secondary_study_area_collection,
    get_study_area_collection,
)

router = APIRouter()


@router.get("/study-area")
def get_study_area():
    try:
        return get_study_area_collection()
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Study-area data is unavailable",
        ) from error


@router.get("/study-area/secondary")
def get_secondary_study_area():
    try:
        return get_secondary_study_area_collection()
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Secondary study-area data is unavailable",
        ) from error
