from fastapi import APIRouter

from database import check_database_health

router = APIRouter()


@router.get("/health")
def health():
    return {
        "application": "healthy",
        **check_database_health(),
    }
