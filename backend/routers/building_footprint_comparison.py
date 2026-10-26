from fastapi import APIRouter, HTTPException, Request, Response

from services.analysis_session_service import require_analysis_session
from services.building_footprint_comparison_service import (
    BuildingFootprintComparisonError,
    compute_comparison,
    compute_overlay,
    compute_use_overlay,
)

router = APIRouter(
    prefix="/intelligence/satellite/building-footprints",
    tags=["satellite-intelligence"],
)


@router.get("/comparison")
def building_footprint_comparison(request: Request, response: Response):
    require_analysis_session(request)
    try:
        result = compute_comparison()
    except BuildingFootprintComparisonError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/overlay")
def building_footprint_overlay(request: Request, response: Response):
    require_analysis_session(request)
    try:
        result = compute_overlay()
    except BuildingFootprintComparisonError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return result



@router.get("/use-overlay")
def building_use_overlay(request: Request, response: Response):
    require_analysis_session(request)
    try:
        result = compute_use_overlay()
    except BuildingFootprintComparisonError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return result
