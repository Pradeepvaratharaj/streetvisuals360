from fastapi import APIRouter, HTTPException, Request, Response

from services.analysis_session_service import (
    MUTATION_LIMITER,
    AnalysisSessionSettings,
    audit_analysis_event,
    require_analysis_session,
    require_csrf,
)
from services.solar_potential_service import (
    SolarScanConfigurationError,
    SolarScanConflictError,
    SolarScanNotFoundError,
    get_solar_potential_scan,
    serialize_solar_potential_scan,
    start_solar_potential_scan,
)
from services.solar_potential_storage import SolarPotentialStorageError


router = APIRouter(
    prefix="/intelligence/satellite/solar-potential",
    tags=["satellite-intelligence"],
)


@router.post("/scans", status_code=202)
async def start_solar_scan(request: Request, response: Response):
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            scan = start_solar_potential_scan(session.session_id)
        audit_analysis_event("solar_potential_scan_started", session, scan_id=scan.scan_id)
        response.headers["Cache-Control"] = "no-store"
        return serialize_solar_potential_scan(scan)
    except SolarScanConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except SolarScanConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except SolarPotentialStorageError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.get("/scans/{scan_id}")
def get_solar_scan(scan_id: str, request: Request, response: Response):
    session = require_analysis_session(request)
    try:
        scan = get_solar_potential_scan(scan_id, session.session_id)
    except SolarScanNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return serialize_solar_potential_scan(scan)
