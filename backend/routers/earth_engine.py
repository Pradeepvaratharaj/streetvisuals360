from fastapi import APIRouter, Query, Request, Response

from services.analysis_session_service import require_analysis_session
from services.earth_engine_service import get_earth_engine_status


router = APIRouter(
    prefix="/intelligence/satellite/earth-engine",
    tags=["satellite-intelligence"],
)


@router.get("/status")
def earth_engine_status(
    request: Request,
    response: Response,
    probe: bool = Query(default=False),
):
    require_analysis_session(request)
    response.headers["Cache-Control"] = "no-store"
    return get_earth_engine_status(probe=probe)
