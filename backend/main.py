import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routers.health import router as health_router
from routers.analysis_auth import router as analysis_auth_router
from routers.building_footprint_comparison import router as building_footprint_comparison_router
from routers.earth_engine import router as earth_engine_router
from routers.rooftop_solar_reviews import router as rooftop_solar_reviews_router
from routers.area_analysis import router as area_analysis_router, building_router as building_area_analysis_router
from routers.intelligence import router as intelligence_router
from routers.locations import router as locations_router
from routers.public_services import router as public_services_router
from routers.parcels import router as parcels_router
from routers.roads import router as roads_router
from routers.solar_potential import router as solar_potential_router
from routers.streetview import router as streetview_router
from routers.study_area import router as study_area_router
from routers.voice import router as voice_router
from routers.assistant import router as assistant_router
from database import close_database_pool, open_database_pool
from services.ai_observation_service import ensure_ai_observation_schema
from services.location_resolution_service import ensure_location_resolution_schema
from services.solar_potential_storage import ensure_solar_potential_schema
from services.streetview_service import ensure_streetview_schema
from services.context_service import ensure_assistant_schema


@asynccontextmanager
async def lifespan(_: FastAPI):
    open_database_pool()
    ensure_location_resolution_schema()
    ensure_streetview_schema()
    ensure_ai_observation_schema()
    ensure_solar_potential_schema()
    ensure_assistant_schema()
    yield
    close_database_pool()


app = FastAPI(title="Street Visuals 360 API", lifespan=lifespan)


def _cors_origins() -> list[str]:
    configured = os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    origins = [
        origin.strip().rstrip("/")
        for origin in configured.split(",")
        if origin.strip()
    ]
    if not origins:
        raise ValueError("CORS_ALLOWED_ORIGINS must contain at least one origin")
    if "*" in origins:
        raise ValueError("Wildcard CORS origins are not allowed when credentials are enabled")
    return origins


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(analysis_auth_router)
app.include_router(area_analysis_router)
app.include_router(building_area_analysis_router)
app.include_router(intelligence_router)
app.include_router(locations_router)
app.include_router(public_services_router)
app.include_router(parcels_router)
app.include_router(study_area_router)
app.include_router(roads_router)
app.include_router(solar_potential_router)
app.include_router(building_footprint_comparison_router)
app.include_router(earth_engine_router)
app.include_router(rooftop_solar_reviews_router)
app.include_router(streetview_router)
app.include_router(voice_router)
app.include_router(assistant_router)


@app.get("/")
def root():
    return {
        "message": "Street Visuals 360 Backend is running"
    }
