"""Authenticated conversational assistant endpoints."""

from __future__ import annotations

import psycopg
from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from schemas.assistant import AssistantChatRequest, AssistantChatResponse, FloorReviewDecision
from services.analysis_session_service import (
    MUTATION_LIMITER,
    AnalysisSessionSettings,
    audit_analysis_event,
    require_analysis_session,
    require_csrf,
)
from services.assistant_query_service import (
    AssistantConfigurationError,
    AssistantModelError,
    run_assistant_query,
)
from services.context_service import ConversationNotFoundError
from services.spatial_analysis_service import decide_floor_review_task, list_floor_review_tasks


router = APIRouter(prefix="/assistant", tags=["conversational-assistant"])


@router.get("/floor-review-tasks")
def floor_review_tasks(request: Request, status: str | None = None, limit: int = 200):
    session = require_analysis_session(request)
    if status not in {None, "pending", "approved", "rejected", "corrected"}:
        raise HTTPException(status_code=422, detail="Unsupported review status")
    if not 1 <= limit <= 500:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 500")
    return {"tasks": list_floor_review_tasks(user_id=session.user_id, status=status, limit=limit)}


@router.post("/floor-review-tasks/{review_task_id}/decision")
def floor_review_decision(review_task_id: int, payload: FloorReviewDecision, request: Request):
    session = require_analysis_session(request)
    require_csrf(request, session)
    try:
        result = decide_floor_review_task(
            user_id=session.user_id, review_task_id=review_task_id,
            status=payload.status, corrected_visible_floors=payload.corrected_visible_floors,
            notes=payload.notes,
        )
    except ValueError as error:
        status_code = 404 if "not found" in str(error).casefold() else 422
        raise HTTPException(status_code=status_code, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail="Review decision could not be saved") from error
    audit_analysis_event("assistant_floor_review_decided", session,
                         review_task_id=review_task_id, decision=payload.status)
    return result


@router.post("/chat", response_model=AssistantChatResponse)
async def chat(payload: AssistantChatRequest, request: Request):
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            result = await run_in_threadpool(
                run_assistant_query,
                message=payload.message,
                conversation_id=payload.conversation_id,
                user_id=session.user_id,
                context=payload.context.model_dump(mode="json", exclude_none=True),
            )
        audit_analysis_event(
            "assistant_turn_completed",
            session,
            conversation_id=result["conversation_id"],
            tool_count=len(result["tools"]),
        )
        return result
    except ConversationNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except AssistantConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except AssistantModelError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503,
            detail="Conversation memory or project data is unavailable.",
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
