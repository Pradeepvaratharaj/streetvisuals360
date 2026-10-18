"""Explicit, budgeted study-area runs over existing per-image jobs.

Only saved, road-associated panoramas are candidates. This is not discovery of
every point on Google's coverage tiles. No imagery is requested by planning.
Run membership is saved in analysis_runs.processing_metadata; no new schema.
"""
import hashlib
import json
from collections import Counter
from contextlib import contextmanager

from database import get_database_connection
from schemas.urban_asset_analysis import CameraLocation, UrbanAssetJobCreate
from services.authorized_imagery_service import GOOGLE_STATIC_PROVIDER, ImageryAuthorizationError, GoogleStreetViewStaticApiAdapter, validate_imagery_authorization
from services.imagery_authorization_scope_service import validate_imagery_authorization_scope
from services.street_batch_analysis_service import _remaining_quota
from services.streetview_static_preparation_service import build_view_identifier
from services.urban_asset_analysis_service import (
    create_or_get_analysis_job,
    build_job_idempotency_key,
    register_analysis_model,
    UrbanAssetBatchWorker,
)
from services.nova_lite_inference_service import (
    NOVA_LITE_CONFIG_VERSION,
    NOVA_LITE_MODEL_NAME,
    NOVA_LITE_PROVIDER,
    NovaLiteSettings,
)


class AreaBatchError(ValueError):
    pass


CONFIG_VERSION = 'gsv-static-views-v1'
HEADINGS = (0, 90, 180, 270)


def _rows(cursor):
    return [dict(zip([column.name for column in cursor.description], row)) for row in cursor.fetchall()]


def area_candidates(connection_factory=get_database_connection):
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                WITH stored AS (
                    SELECT id AS sample_id, NULL::integer AS cache_id, road_id, panorama_id,
                           panorama_geometry, checked_at
                    FROM streetview_samples WHERE availability='available' AND status_detail='OK_ASSOCIATED_V3'
                    UNION ALL
                    SELECT NULL::integer, id, road_id, panorama_id, panorama_geometry, checked_at
                    FROM streetview_location_cache WHERE availability='available'
                ), ranked AS (
                    SELECT stored.*,
                        ROW_NUMBER() OVER (PARTITION BY panorama_id ORDER BY
                            ST_Distance(panorama_geometry::geography, road.geometry::geography),
                            checked_at DESC, sample_id NULLS LAST, cache_id) AS rank
                    FROM stored JOIN roads road ON road.id=stored.road_id
                    WHERE NULLIF(panorama_id,'') IS NOT NULL AND panorama_geometry IS NOT NULL
                      AND ST_DWithin(panorama_geometry::geography, road.geometry::geography, 30)
                      AND EXISTS (SELECT 1 FROM study_areas area
                          WHERE area.data_source='FARMWISEAI_PROVIDED'
                            AND ST_Covers(area.geometry,panorama_geometry))
                )
                SELECT panorama_id, sample_id, cache_id, road_id,
                       ST_Y(panorama_geometry) AS latitude, ST_X(panorama_geometry) AS longitude,
                       ARRAY(SELECT street_id FROM resolved_street_roads link
                             WHERE link.road_id=ranked.road_id ORDER BY street_id) AS street_ids
                FROM ranked WHERE rank=1 ORDER BY panorama_id
            """)
            return _rows(cursor)


def plan_area_batch(authorization, model, *, connection_factory=get_database_connection,
                    scope_validator=validate_imagery_authorization_scope):
    validate_imagery_authorization(authorization, expected_provider=GOOGLE_STATIC_PROVIDER, expected_reference=authorization.reference)
    candidates = area_candidates(connection_factory)
    payloads = []
    excluded = 0
    unresolved = 0
    for candidate in candidates:
        location = CameraLocation(latitude=candidate['latitude'], longitude=candidate['longitude'])
        try:
            scope_validator(location, authorization)
        except ImageryAuthorizationError:
            excluded += 1
            continue
        street_id = candidate['street_ids'][0] if len(candidate['street_ids']) == 1 else None
        unresolved += street_id is None
        for heading in HEADINGS:
            view_id = build_view_identifier(panorama_id=candidate['panorama_id'], heading=heading,
                pitch=0, field_of_view=90, width=640, height=640, configuration_version=CONFIG_VERSION)
            payloads.append(UrbanAssetJobCreate(
                analysis_run_id=1, model_id=1, checkpoint_sample_id=candidate['sample_id'],
                source_provider=GOOGLE_STATIC_PROVIDER, source_image_identifier=candidate['panorama_id'],
                view_identifier=view_id, camera_location=location, heading=heading, pitch=0, field_of_view=90,
                model_version=model.version, model_sha256=model.artifact_sha256,
                inference_config_version=CONFIG_VERSION, confidence_threshold=.25,
                road_id=candidate['road_id'], street_id=street_id,
                source_authorization_reference=authorization.reference,
                source_metadata={'requested_size': {'width': 640, 'height': 640},
                    'view_configuration_version': CONFIG_VERSION,
                    'streetview_location_cache_id': candidate['cache_id'],
                    'street_association': 'stable' if street_id else 'unresolved_or_ambiguous'},
            ))
    keys = [build_job_idempotency_key(payload) for payload in payloads]
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT idempotency_key,job_id,status FROM urban_asset_analysis_jobs WHERE idempotency_key=ANY(%s)', (keys,))
            existing = {row[0]: {'job_id': row[1], 'status': row[2]} for row in cursor.fetchall()}
            remaining = _remaining_quota(cursor, authorization)
            cursor.execute("""
                SELECT ledger.source_image_identifier, ledger.view_identifier, ledger.retrieval_status
                FROM imagery_retrieval_ledger ledger JOIN imagery_authorization_quotas quota USING(quota_id)
                WHERE quota.source_provider=%s AND quota.authorization_reference=%s
                  AND ledger.retrieval_status <> 'released'
            """, (GOOGLE_STATIC_PROVIDER, authorization.reference))
            held = {(row[0], row[1]) for row in cursor.fetchall()}
    blocked = sum(key not in existing and (payload.source_image_identifier,payload.view_identifier) in held
                  for key, payload in zip(keys, payloads))
    new = len(keys) - len(existing)
    identity = {'keys': keys, 'authorization': authorization.reference,
                'locations': [payload.camera_location.model_dump() for payload in payloads]}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return {'plan_id': digest, 'known_eligible_panoramas': len(payloads)//4,
            'excluded_by_geographic_authorization': excluded, 'unresolved_street_panoramas': unresolved,
            'total_viewpoints': len(payloads), 'new_image_requests': new,
            'reused_viewpoints': len(existing), 'blocked_retrievals': blocked,
            'remaining_quota': remaining, 'can_schedule': bool(payloads) and not blocked and new <= remaining,
            'coverage_basis': 'saved_verified_panoramas_not_all_google_coverage',
            '_payloads': payloads, '_existing': existing}


def public_plan(plan):
    return {key: value for key, value in plan.items() if not key.startswith('_')}


def schedule_area_batch(authorization, model, owner, expected_plan_id, approved_image_budget,
                        *, connection_factory=get_database_connection, scope_validator=validate_imagery_authorization_scope):
    with connection_factory() as connection:
        @contextmanager
        def shared_connection():
            yield connection
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended('sv360-area-schedule',0))")
            plan = plan_area_batch(authorization, model, connection_factory=shared_connection, scope_validator=scope_validator)
            if plan['plan_id'] != expected_plan_id:
                raise AreaBatchError('Coverage changed. Preview the full-area request count again.')
            reference = 'urban-asset-area:' + plan['plan_id']
            cursor.execute("SELECT run_id,processing_metadata->>'requested_by_user_id' FROM analysis_runs WHERE target_type='study_area' AND target_reference=%s ORDER BY run_id LIMIT 1", (reference,))
            previous = cursor.fetchone()
            if previous:
                if previous[1] != owner:
                    raise AreaBatchError('This area batch belongs to another user')
                return {'run_id': previous[0], 'created': False}
            cursor.execute("""
                SELECT 1 FROM analysis_runs run JOIN urban_asset_analysis_jobs job
                  ON job.analysis_run_id=run.run_id
                WHERE run.target_type='study_area' AND job.status IN ('pending','running') LIMIT 1
            """)
            if cursor.fetchone():
                raise AreaBatchError('An area batch still has unfinished views. Resume or review that batch first.')
            if not plan['can_schedule'] or plan['new_image_requests'] > approved_image_budget:
                raise AreaBatchError('Insufficient approved image budget, quota, or unresolved retrieval ledger entries')
            cursor.execute("""
                INSERT INTO ai_models(model_name,model_version,provider,model_type,metadata)
                VALUES (%s,%s,%s,%s,%s::jsonb)
                ON CONFLICT(model_name,model_version,provider) DO UPDATE SET metadata=EXCLUDED.metadata
                RETURNING model_id
            """, (model.name,model.version,model.provider,model.model_type,json.dumps({'artifact_sha256':model.artifact_sha256})))
            model_id = cursor.fetchone()[0]
            metadata = {**public_plan(plan), 'requested_by_user_id':owner, 'paused':False,
                        'headings':list(HEADINGS), 'approved_image_budget':approved_image_budget}
            cursor.execute("""
                INSERT INTO analysis_runs(intelligence_type,target_type,target_reference,status,processing_metadata)
                VALUES ('urban','study_area',%s,'pending',%s::jsonb) RETURNING run_id
            """, (reference,json.dumps(metadata)))
            run_id = cursor.fetchone()[0]
            cursor.execute("INSERT INTO analysis_run_models(run_id,model_id,model_role,inference_metadata) VALUES (%s,%s,'primary','{}')", (run_id,model_id))
            nova_settings = NovaLiteSettings.from_environment()
            register_analysis_model(
                cursor,
                run_id=run_id,
                name=NOVA_LITE_MODEL_NAME,
                version=nova_settings.model_id,
                provider=NOVA_LITE_PROVIDER,
                model_type="object_detection",
                metadata={
                    "inference_profile_id": nova_settings.model_id,
                    "region": nova_settings.region,
                    "max_tokens": nova_settings.max_tokens,
                    "inference_config_version": NOVA_LITE_CONFIG_VERSION,
                },
                role="comparison",
            )
            job_ids = []
            for payload in plan['_payloads']:
                job, _ = create_or_get_analysis_job(payload.model_copy(update={'analysis_run_id':run_id,'model_id':model_id}), connection_factory=shared_connection)
                job_ids.append(job['job_id'])
            cursor.execute("UPDATE analysis_runs SET processing_metadata=processing_metadata || %s::jsonb WHERE run_id=%s", (json.dumps({'area_job_ids':job_ids}),run_id))
    return {'run_id':run_id,'created':True}


def area_batch_progress(run_id, *, connection_factory=get_database_connection):
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT processing_metadata FROM analysis_runs WHERE run_id=%s AND target_type='study_area' AND intelligence_type='urban'", (run_id,))
            row = cursor.fetchone()
            if not row or 'area_job_ids' not in row[0]:
                raise AreaBatchError('Area batch not found')
            metadata = row[0]
            ids = metadata['area_job_ids']
            cursor.execute("""
                SELECT job.job_id,job.status,job.street_id,job.road_id,
                       COALESCE(street.display_name,to_jsonb(road)->>'street_name',to_jsonb(road)->>'name','Unnamed road') AS street_name,
                       job.failure_reason,job.skip_reason
                FROM urban_asset_analysis_jobs job JOIN roads road ON road.id=job.road_id
                LEFT JOIN resolved_streets street ON street.street_id=job.street_id
                WHERE job.job_id=ANY(%s) ORDER BY job.job_id
            """, (ids,))
            jobs = _rows(cursor)
            cursor.execute("""
                SELECT observation.observation_id, observation.object_type,
                       observation.street_id, observation.road_id,
                       observation.canonical_object_id, observation.review_status,
                       model.model_name
                FROM ai_observations observation
                JOIN ai_models model ON model.model_id=observation.model_id
                WHERE observation.metadata->>'analysis_job_id'=ANY(%s)
            """, ([str(value) for value in ids],))
            observations = _rows(cursor)
    streets = {}
    for job in jobs:
        key = job['street_id'] or f"road:{job['road_id']}"
        street = streets.setdefault(key, {'key':key,'street_id':job['street_id'], 'street_name':job['street_name'],
            'association':'resolved' if job['street_id'] else 'road_only_unresolved',
            'total_viewpoints':0,'completed_viewpoints':0,'failed_viewpoints':0,
            'raw_counts':Counter(),'_model_raw_counts':{},'_assets':{}})
        street['total_viewpoints'] += 1
        street['completed_viewpoints'] += job['status']=='completed'
        street['failed_viewpoints'] += job['status'] in ('failed','skipped')
    overall_raw = Counter()
    overall_model_raw = {}
    overall_assets = {}
    for observation in observations:
        key = observation['street_id'] or f"road:{observation['road_id']}"
        kind = observation['object_type']
        model_name = observation['model_name']
        overall_raw[kind] += 1
        overall_model_raw.setdefault(model_name, Counter())[kind] += 1
        if key in streets:
            streets[key]['raw_counts'][kind] += 1
            streets[key]['_model_raw_counts'].setdefault(
                model_name, Counter()
            )[kind] += 1
        asset = observation['canonical_object_id']
        if asset is not None and observation['review_status']=='human_verified':
            overall_assets[asset] = kind
            if key in streets:
                streets[key]['_assets'][asset] = kind
    for street in streets.values():
        street['verified_unique_counts'] = dict(Counter(street.pop('_assets').values()))
        street['model_raw_counts'] = {
            model: dict(counts)
            for model, counts in sorted(street.pop('_model_raw_counts').items())
        }
    statuses = Counter(job['status'] for job in jobs)
    status = ('paused' if metadata.get('paused') else 'running' if statuses['running'] else
              'pending' if statuses['pending'] else 'completed' if statuses['completed']==len(jobs) and jobs else
              'partial' if statuses['completed'] else 'failed')
    return {'run_id':run_id,'status':status,'total_viewpoints':len(jobs),
            'completed_viewpoints':statuses['completed'],'failed_viewpoints':statuses['failed']+statuses['skipped'],
            'pending_viewpoints':statuses['pending'],'running_viewpoints':statuses['running'],
            'raw_counts':dict(overall_raw),'verified_unique_counts':dict(Counter(overall_assets.values())),
            'model_raw_counts':{
                model:dict(counts) for model,counts in sorted(overall_model_raw.items())
            },
            'streets':list(streets.values()),'unresolved_street_panoramas':metadata['unresolved_street_panoramas'],
            'failures':[{'job_id':job['job_id'],'reason':job['failure_reason'] or job['skip_reason']} for job in jobs if job['status'] in ('failed','skipped')][:100],
            'coverage_basis':metadata['coverage_basis'], 'new_image_requests':metadata['new_image_requests']}


def pause_area_batch(run_id, paused, *, connection_factory=get_database_connection):
    with connection_factory() as connection:
        connection.execute("UPDATE analysis_runs SET processing_metadata=jsonb_set(processing_metadata,'{paused}',%s::jsonb),updated_at=NOW() WHERE run_id=%s AND target_type='study_area'", (json.dumps(paused),run_id))


def execute_area_batch(run_id, *, connection_factory=get_database_connection, adapter_factory=GoogleStreetViewStaticApiAdapter, worker_factory=UrbanAssetBatchWorker):
    # A session-level lock allows only one area worker across server processes.
    # Pending jobs survive restart. Resume is explicit; no automatic re-fetch.
    with connection_factory() as connection:
        locked = connection.execute("SELECT pg_try_advisory_lock(hashtextextended('sv360-area-worker',0))").fetchone()[0]
        connection.commit()
        if not locked:
            return
        try:
            connection.execute("UPDATE analysis_runs SET status='running',started_at=COALESCE(started_at,NOW()),updated_at=NOW() WHERE run_id=%s AND target_type='study_area'",(run_id,))
            connection.commit()
            worker = worker_factory(f'area-{run_id}',adapter_factory(),connection_factory=connection_factory)
            while True:
                row = connection.execute("SELECT processing_metadata FROM analysis_runs WHERE run_id=%s AND target_type='study_area'", (run_id,)).fetchone()
                connection.commit()
                if not row or row[0].get('paused'):
                    break
                owned = connection.execute("SELECT job_id FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s AND job_id=ANY(%s)", (run_id,row[0]['area_job_ids'])).fetchall()
                connection.commit()
                result = worker.run_one(job_ids=[item[0] for item in owned])
                if result.status == 'idle':
                    break
                if result.reason_code in ('imagery_authorization_rejected', 'inference_failure', 'worker_unexpected_failure'):
                    pause_area_batch(run_id, True, connection_factory=connection_factory)
                    break
        finally:
            try:
                connection.rollback()
                progress = area_batch_progress(run_id, connection_factory=connection_factory)
                status = progress['status'] if progress['status'] != 'paused' else 'running'
                connection.execute("UPDATE analysis_runs SET status=%s,completed_at=CASE WHEN %s THEN NOW() ELSE NULL END,updated_at=NOW() WHERE run_id=%s AND target_type='study_area'", (status,status in ('completed','partial','failed'),run_id))
                connection.commit()
            finally:
                connection.rollback()
                connection.execute("SELECT pg_advisory_unlock(hashtextextended('sv360-area-worker',0))")
                connection.commit()
