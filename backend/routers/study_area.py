import psycopg
from fastapi import APIRouter, HTTPException

from services.study_area_service import get_study_area_collection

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
