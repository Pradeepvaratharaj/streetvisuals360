from typing import Literal

import psycopg
from fastapi import APIRouter, BackgroundTasks, HTTPException, Path, Request
from pydantic import BaseModel, Field

from services.analysis_session_service import (AnalysisSessionSettings, MUTATION_LIMITER,
    require_analysis_session, require_csrf, require_analysis_run_access,
    claim_analysis_run_access, audit_analysis_event)
from services.authorized_imagery_service import GoogleStreetViewAdapterSettings
from services.street_batch_analysis_service import load_configured_google_authorization, StreetBatchModel, StreetBatchConfigurationError
from services.urban_asset_inference_service import UrbanAssetInferenceError, inference_is_enabled, get_urban_asset_inference_service
from services.nova_lite_inference_service import get_nova_lite_inference_service, NovaLiteInferenceService
from services.area_batch_analysis_service import (AreaBatchError, MAX_COMBINED_AREA_IMAGES,
    plan_area_batch, public_plan,
    schedule_area_batch, area_batch_progress, pause_area_batch, execute_area_batch,
    plan_building_failed_refetch, schedule_building_failed_refetch,
    plan_combined_area_batch, schedule_combined_area_batch, execute_combined_area_batch,
    prepare_combined_area_resume)

router = APIRouter(prefix='/intelligence/urban-assets/area-batches', tags=['urban-asset-area-analysis'])
building_router = APIRouter(
    prefix='/intelligence/buildings/area-batches',
    tags=['building-intelligence'],
)


class AreaStart(BaseModel):
    plan_id: str = Field(pattern=r'^[0-9a-f]{64}$')
    approved_image_budget: int = Field(ge=0, le=100000)
    confirm_billable_requests: Literal[True]


class AreaControl(BaseModel):
    paused: bool


class BuildingFailedRefetchStart(BaseModel):
    plan_id: str = Field(pattern=r'^[0-9a-f]{64}$')
    image_count: int = Field(ge=1, le=50)
    confirm_duplicate_image_requests: Literal[True]


class CombinedAreaStart(BaseModel):
    plan_id: str = Field(pattern=r'^[0-9a-f]{64}$')
    image_count: int = Field(ge=1, le=MAX_COMBINED_AREA_IMAGES)
    confirm_billable_requests: Literal[True]
    view_mode: Literal['cardinal', 'alternate'] = 'cardinal'
    continue_after_inference_failures: bool = False


class CombinedAreaResume(BaseModel):
    approved_remaining_images: int = Field(ge=1, le=MAX_COMBINED_AREA_IMAGES)
    confirm_billable_requests: Literal[True]
    continue_after_inference_failures: Literal[True]


def require_live_configuration():
    settings = GoogleStreetViewAdapterSettings.from_environment()
    if not settings.enabled or not settings.allow_image_retrieval or not settings.api_key:
        raise HTTPException(status_code=503, detail='Live imagery retrieval is disabled or not configured')
    if not inference_is_enabled():
        raise HTTPException(status_code=503, detail='Urban asset inference is disabled')
    # Verify/load the trusted cached model BEFORE a billable image can be fetched.
    try:
        get_urban_asset_inference_service().get_model()
        get_nova_lite_inference_service().validate_configuration()
    except UrbanAssetInferenceError as error:
        raise HTTPException(status_code=503, detail='Approved inference model is unavailable') from error


@router.get('/preview')
def preview_area(request: Request):
    require_analysis_session(request)
    try:
        plan = public_plan(plan_area_batch(load_configured_google_authorization(), StreetBatchModel.from_environment()))
        settings = GoogleStreetViewAdapterSettings.from_environment()
        plan['live_retrieval_enabled'] = bool(settings.enabled and settings.allow_image_retrieval and settings.api_key)
        return plan
    except (AreaBatchError, StreetBatchConfigurationError, UrbanAssetInferenceError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail='Area preview is unavailable') from error


@router.get('/combined/preview')
def preview_combined_area(
    request: Request, image_count: int = 50,
    view_mode: Literal['cardinal', 'alternate'] = 'cardinal',
):
    require_analysis_session(request)
    try:
        return public_plan(plan_combined_area_batch(
            load_configured_google_authorization(), StreetBatchModel.from_environment(),
            image_count, view_mode=view_mode,
        ))
    except (AreaBatchError, StreetBatchConfigurationError, UrbanAssetInferenceError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail='Combined area preview is unavailable') from error


@router.post('/combined')
def start_combined_area(payload: CombinedAreaStart, request: Request, background: BackgroundTasks):
    session = require_analysis_session(request)
    require_csrf(request, session)
    imagery = GoogleStreetViewAdapterSettings.from_environment()
    if not imagery.enabled or not imagery.allow_image_retrieval or not imagery.api_key:
        raise HTTPException(status_code=503, detail='Live imagery retrieval is disabled or not configured')
    try:
        NovaLiteInferenceService().validate_configuration()
        with MUTATION_LIMITER.acquire(session, AnalysisSessionSettings.from_environment()):
            result = schedule_combined_area_batch(
                load_configured_google_authorization(), StreetBatchModel.from_environment(),
                session.user_id, payload.plan_id, payload.image_count,
                view_mode=payload.view_mode,
            )
        if payload.continue_after_inference_failures:
            background.add_task(
                execute_combined_area_batch, result['urban_run_id'],
                continue_on_inference_failure=True,
            )
        else:
            background.add_task(execute_combined_area_batch, result['urban_run_id'])
        audit_analysis_event('combined_area_started', session, run_id=result['urban_run_id'])
        return result
    except (AreaBatchError, StreetBatchConfigurationError, UrbanAssetInferenceError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail='Combined area scheduling is unavailable') from error


@router.post('/combined/{run_id}/resume')
def resume_combined_area(
    payload: CombinedAreaResume, request: Request, background: BackgroundTasks,
    run_id: int = Path(ge=1),
):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_analysis_run_access(run_id, session)
    imagery = GoogleStreetViewAdapterSettings.from_environment()
    if not imagery.enabled or not imagery.allow_image_retrieval or not imagery.api_key:
        raise HTTPException(status_code=503, detail='Live imagery retrieval is disabled or not configured')
    try:
        NovaLiteInferenceService().validate_configuration()
        with MUTATION_LIMITER.acquire(session, AnalysisSessionSettings.from_environment()):
            pending_ids = prepare_combined_area_resume(
                run_id, load_configured_google_authorization(),
                payload.approved_remaining_images,
            )
        background.add_task(
            execute_combined_area_batch, run_id, pending_job_ids=pending_ids,
            continue_on_inference_failure=True,
        )
        audit_analysis_event('combined_area_resumed', session, run_id=run_id)
        return {'urban_run_id': run_id, 'approved_remaining_images': len(pending_ids)}
    except (AreaBatchError, StreetBatchConfigurationError, UrbanAssetInferenceError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail='Combined area resume is unavailable') from error


@router.post('')
def start_area(payload: AreaStart, request: Request, background: BackgroundTasks):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_live_configuration()
    try:
        with MUTATION_LIMITER.acquire(session, AnalysisSessionSettings.from_environment()):
            result = schedule_area_batch(load_configured_google_authorization(), StreetBatchModel.from_environment(),
                session.user_id, payload.plan_id, payload.approved_image_budget)
        background.add_task(execute_area_batch, result['run_id'])
        audit_analysis_event('area_started', session, run_id=result['run_id'])
        return result
    except (AreaBatchError, StreetBatchConfigurationError, UrbanAssetInferenceError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail='Area scheduling is unavailable') from error


@router.get('/{run_id}')
def area_progress(request: Request, run_id: int = Path(ge=1)):
    session = require_analysis_session(request)
    require_analysis_run_access(run_id, session)
    try:
        return area_batch_progress(run_id)
    except AreaBatchError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail='Area progress is unavailable') from error


@router.post('/{run_id}/control')
def control_area(payload: AreaControl, request: Request, background: BackgroundTasks, run_id: int = Path(ge=1)):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_analysis_run_access(run_id, session)
    if not payload.paused:
        require_live_configuration()
    try:
        with MUTATION_LIMITER.acquire(session, AnalysisSessionSettings.from_environment()):
            area_batch_progress(run_id)  # Validate type before mutation.
            if not payload.paused:
                load_configured_google_authorization()
            pause_area_batch(run_id, payload.paused)
        if not payload.paused:
            background.add_task(execute_area_batch, run_id)
        audit_analysis_event('area_paused' if payload.paused else 'area_resumed', session, run_id=run_id)
        return {'run_id':run_id,'paused':payload.paused}
    except (AreaBatchError, StreetBatchConfigurationError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(status_code=503, detail='Area control is unavailable') from error


def require_building_live_configuration():
    imagery_settings = GoogleStreetViewAdapterSettings.from_environment()
    if not imagery_settings.enabled or not imagery_settings.allow_image_retrieval or not imagery_settings.api_key:
        raise HTTPException(
            status_code=503,
            detail='Live imagery retrieval is disabled or not configured',
        )
    try:
        get_nova_lite_inference_service().validate_configuration()
    except UrbanAssetInferenceError as error:
        raise HTTPException(
            status_code=503,
            detail='Nova Lite inference is unavailable',
        ) from error


@building_router.get('/preview')
def preview_building_area(request: Request):
    require_analysis_session(request)
    try:
        authorization = load_configured_google_authorization()
        model = StreetBatchModel.building_from_environment()
        plan = public_plan(plan_area_batch(
            authorization,
            model,
            intelligence_type='building',
        ))
        imagery_settings = GoogleStreetViewAdapterSettings.from_environment()
        plan['live_retrieval_enabled'] = bool(
            imagery_settings.enabled
            and imagery_settings.allow_image_retrieval
            and imagery_settings.api_key
        )
        return plan
    except (AreaBatchError, StreetBatchConfigurationError, UrbanAssetInferenceError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail='Building area preview is unavailable',
        ) from error


@building_router.get('/failed-refetch/preview')
def preview_building_failed_refetch(
    request: Request,
    image_count: int = 50,
):
    require_analysis_session(request)
    try:
        plan = public_plan(plan_building_failed_refetch(
            image_count,
            load_configured_google_authorization(),
        ))
        settings = GoogleStreetViewAdapterSettings.from_environment()
        plan['live_retrieval_enabled'] = bool(
            settings.enabled and settings.allow_image_retrieval and settings.api_key
        )
        return plan
    except (AreaBatchError, StreetBatchConfigurationError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503,
            detail='Building failed-image retry preview is unavailable',
        ) from error


@building_router.post('/failed-refetch')
def start_building_failed_refetch(
    payload: BuildingFailedRefetchStart,
    request: Request,
    background: BackgroundTasks,
):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_building_live_configuration()
    try:
        with MUTATION_LIMITER.acquire(
            session,
            AnalysisSessionSettings.from_environment(),
        ):
            result = schedule_building_failed_refetch(
                load_configured_google_authorization(),
                StreetBatchModel.building_from_environment(),
                session.user_id,
                payload.plan_id,
                payload.image_count,
            )
            claim_analysis_run_access(result['run_id'], session)
        background.add_task(
            execute_area_batch,
            result['run_id'],
            intelligence_type='building',
            continue_on_inference_failure=True,
        )
        audit_analysis_event(
            'building_failed_images_refetched',
            session,
            run_id=result['run_id'],
            image_count=payload.image_count,
        )
        return result
    except (AreaBatchError, StreetBatchConfigurationError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503,
            detail='Building failed-image retry scheduling is unavailable',
        ) from error


@building_router.post('')
def start_building_area(
    payload: AreaStart,
    request: Request,
    background: BackgroundTasks,
):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_building_live_configuration()
    try:
        with MUTATION_LIMITER.acquire(
            session,
            AnalysisSessionSettings.from_environment(),
        ):
            authorization = load_configured_google_authorization()
            model = StreetBatchModel.building_from_environment()
            result = schedule_area_batch(
                authorization,
                model,
                session.user_id,
                payload.plan_id,
                payload.approved_image_budget,
                intelligence_type='building',
            )
            claim_analysis_run_access(result['run_id'], session)
        background.add_task(
            execute_area_batch,
            result['run_id'],
            intelligence_type='building',
        )
        audit_analysis_event(
            'building_area_started',
            session,
            run_id=result['run_id'],
        )
        return result
    except (AreaBatchError, StreetBatchConfigurationError, UrbanAssetInferenceError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail='Building area scheduling is unavailable',
        ) from error


@building_router.get('/{run_id}')
def building_area_progress(request: Request, run_id: int = Path(ge=1)):
    session = require_analysis_session(request)
    require_analysis_run_access(run_id, session)
    try:
        return area_batch_progress(run_id, intelligence_type='building')
    except AreaBatchError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (psycopg.Error, OSError) as error:
        raise HTTPException(
            status_code=503,
            detail='Building area progress is unavailable',
        ) from error


@building_router.post('/{run_id}/control')
def control_building_area(
    payload: AreaControl,
    request: Request,
    background: BackgroundTasks,
    run_id: int = Path(ge=1),
):
    session = require_analysis_session(request)
    require_csrf(request, session)
    require_analysis_run_access(run_id, session)
    if not payload.paused:
        require_building_live_configuration()
    try:
        with MUTATION_LIMITER.acquire(
            session,
            AnalysisSessionSettings.from_environment(),
        ):
            area_batch_progress(run_id, intelligence_type='building')
            if not payload.paused:
                load_configured_google_authorization()
            pause_area_batch(
                run_id,
                payload.paused,
                intelligence_type='building',
            )
        if not payload.paused:
            background.add_task(
                execute_area_batch,
                run_id,
                intelligence_type='building',
            )
        audit_analysis_event(
            'building_area_paused' if payload.paused else 'building_area_resumed',
            session,
            run_id=run_id,
        )
        return {'run_id': run_id, 'paused': payload.paused}
    except (AreaBatchError, StreetBatchConfigurationError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (psycopg.Error, OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail='Building area control is unavailable',
        ) from error
