import psycopg
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from services.observation_service import (
    get_mock_observations,
    mock_analytics,
    update_mock_review,
)
from services.query_routing_service import parse_query, route_query

router = APIRouter(prefix="/intelligence", tags=["pre-ai-intelligence"])


class QueryRequest(BaseModel):
    query: str = Field(min_length=3, max_length=500)
    allow_google: bool = True
    context_street_id: str | None = Field(default=None, max_length=80)


class ReviewUpdate(BaseModel):
    review_status: str
    reviewer_notes: str | None = Field(default=None, max_length=1000)


@router.post("/queries/parse")
def parse_pre_ai_query(payload: QueryRequest):
    return parse_query(payload.query)


@router.post("/queries/route")
def route_pre_ai_query(payload: QueryRequest):
    try:
        return route_query(
            payload.query,
            payload.allow_google,
            payload.context_street_id,
        )
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Query routing is unavailable") from error


@router.get("/observations/mock/{street_id}")
def mock_observations(street_id: str):
    try:
        observations = get_mock_observations(street_id)
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Mock observations are unavailable") from error
    if observations is None:
        raise HTTPException(status_code=404, detail="Resolved street not found")
    return {"data_source": "MOCK_PRE_AI", "is_mock": True, "observations": observations}


@router.patch("/observations/mock/{observation_id}/review")
def review_mock_observation(observation_id: str, payload: ReviewUpdate):
    try:
        observation = update_mock_review(
            observation_id, payload.review_status, payload.reviewer_notes
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if observation is None:
        raise HTTPException(status_code=404, detail="Mock observation not found")
    return observation


@router.get("/analytics/mock")
def pre_ai_analytics(street_id: str | None = Query(default=None)):
    try:
        return mock_analytics(street_id)
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Mock analytics are unavailable") from error
