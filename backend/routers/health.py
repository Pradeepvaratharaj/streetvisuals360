from fastapi import APIRouter, HTTPException

from database import check_database_health

router = APIRouter()


@router.get("/health")
def health():
    return {
        "application": "healthy",
        **check_database_health(),
    }


@router.get("/health/live")
def liveness():
    return {"application": "healthy"}


@router.get("/health/ready")
def readiness():
    database = check_database_health()
    if database != {"database": "connected", "postgis": "enabled"}:
        raise HTTPException(
            status_code=503,
            detail={
                "application": "not_ready",
                **database,
            },
        )
    return {"application": "ready", **database}
