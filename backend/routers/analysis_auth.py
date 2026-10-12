from fastapi import APIRouter, HTTPException, Request, Response

from services.analysis_session_service import (
    COOKIE_NAME,
    AnalysisSessionSettings,
    audit_analysis_event,
    issue_analysis_session,
    require_analysis_session,
)


router = APIRouter(prefix="/auth/analysis", tags=["analysis-authentication"])


@router.post("/session")
def create_local_analysis_session(request: Request, response: Response):
    settings = AnalysisSessionSettings.from_environment()
    if not settings.local_bootstrap_enabled:
        raise HTTPException(status_code=403, detail="Local analysis sessions are disabled")
    origin = request.headers.get("origin", "")
    if origin not in settings.allowed_origins:
        raise HTTPException(status_code=403, detail="Analysis session origin is not allowed")
    client_host = request.client.host if request.client else ""
    if client_host not in {"127.0.0.1", "::1", "testclient"}:
        raise HTTPException(status_code=403, detail="Local analysis sessions require a loopback client")
    token, session = issue_analysis_session("local-development-user", settings)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.lifetime_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )
    audit_analysis_event("session_issued", session, origin=origin)
    return {
        "authenticated": True,
        "csrf_token": session.csrf_token,
        "expires_at": session.expires_at,
        "user_id": session.user_id,
    }


@router.get("/session")
def inspect_analysis_session(request: Request):
    session = require_analysis_session(request)
    return {
        "authenticated": True,
        "csrf_token": session.csrf_token,
        "expires_at": session.expires_at,
        "user_id": session.user_id,
    }
