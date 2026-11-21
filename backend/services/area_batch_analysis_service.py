"""Explicit, budgeted study-area runs over existing per-image jobs.

Only saved, road-associated panoramas are candidates. This is not discovery of
every point on Google's coverage tiles. No imagery is requested by planning.
Run membership is saved in analysis_runs.processing_metadata; no new schema.
"""
import hashlib
import json
import os
import threading
from collections import Counter
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor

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
    NOVA_LITE_BUILDING_CONFIG_VERSION,
    NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION,
    NOVA_LITE_COMBINED_VISUAL_MAX_OUTPUT_TOKENS,
    NOVA_LITE_BUILDING_MODEL_NAME,
    NOVA_LITE_MODEL_NAME,
    NOVA_LITE_PROVIDER,
    NovaLiteSettings,
)
from services.urban_visual_analysis_service import (
    URBAN_VISUAL_ANALYSIS_VERSION,
    URBAN_VISUAL_MODEL_NAME,
    COMBINED_VISUAL_MODEL_NAME,
)


class AreaBatchError(ValueError):
    pass


CONFIG_VERSION = 'gsv-static-views-v1'
HEADINGS = (0, 90, 180, 270)
ALTERNATE_HEADINGS = (45, 135, 225, 315)
MAX_COMBINED_AREA_IMAGES = 1000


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


def plan_area_batch(authorization, model, *, intelligence_type="urban",
                    connection_factory=get_database_connection,
                    scope_validator=validate_imagery_authorization_scope,
                    persist_quota_increase=False):
    if intelligence_type not in {"urban", "building"}:
        raise ValueError("Unsupported area batch intelligence type")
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
            view_configuration_version = (
                "gsv-building-cardinal-v1"
                if intelligence_type == "building"
                else CONFIG_VERSION
            )
            view_id = build_view_identifier(panorama_id=candidate['panorama_id'], heading=heading,
                pitch=0, field_of_view=90, width=640, height=640,
                configuration_version=view_configuration_version)
            payloads.append(UrbanAssetJobCreate(
                analysis_run_id=1, model_id=1, checkpoint_sample_id=candidate['sample_id'],
                source_provider=GOOGLE_STATIC_PROVIDER, source_image_identifier=candidate['panorama_id'],
                view_identifier=view_id, camera_location=location, heading=heading, pitch=0, field_of_view=90,
                model_version=model.version, model_sha256=model.artifact_sha256,
                inference_config_version=(
                    f"gsv-building-cardinal-v1:{NOVA_LITE_BUILDING_CONFIG_VERSION}"
                    if intelligence_type == "building"
                    else CONFIG_VERSION
                ), confidence_threshold=.25,
                road_id=candidate['road_id'], street_id=street_id,
                source_authorization_reference=authorization.reference,
                source_metadata={'requested_size': {'width': 640, 'height': 640},
                'view_configuration_version': view_configuration_version,
                    'streetview_location_cache_id': candidate['cache_id'],
                    'street_association': 'stable' if street_id else 'unresolved_or_ambiguous'},
            ))
    keys = [build_job_idempotency_key(payload) for payload in payloads]
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT idempotency_key,job_id,status FROM urban_asset_analysis_jobs WHERE idempotency_key=ANY(%s)', (keys,))
            existing = {row[0]: {'job_id': row[1], 'status': row[2]} for row in cursor.fetchall()}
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
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            remaining = _remaining_quota(
                cursor,
                authorization,
                max(0, new - blocked),
                persist_increase=persist_quota_increase,
            )
    identity = {'keys': keys, 'authorization': authorization.reference,
                'intelligence_type': intelligence_type,
                'locations': [payload.camera_location.model_dump() for payload in payloads]}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return {'plan_id': digest, 'intelligence_type': intelligence_type,
            'known_eligible_panoramas': len(payloads)//4,
            'excluded_by_geographic_authorization': excluded, 'unresolved_street_panoramas': unresolved,
            'total_viewpoints': len(payloads), 'new_image_requests': new,
            'reused_viewpoints': len(existing), 'blocked_retrievals': blocked,
            'remaining_quota': remaining, 'can_schedule': bool(payloads) and not blocked and new <= remaining,
            'coverage_basis': 'saved_verified_panoramas_not_all_google_coverage',
            '_payloads': payloads, '_existing': existing}


def public_plan(plan):
    return {key: value for key, value in plan.items() if not key.startswith('_')}


def plan_urban_visual_refetch(
    source_run_id, authorization, *, connection_factory=get_database_connection,
    scope_validator=validate_imagery_authorization_scope, persist_quota_increase=False,
):
    validate_imagery_authorization(
        authorization, expected_provider=GOOGLE_STATIC_PROVIDER,
        expected_reference=authorization.reference,
    )
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT processing_metadata
                FROM analysis_runs
                WHERE run_id=%s AND intelligence_type='urban' AND target_type='study_area'
            """, (source_run_id,))
            run = cursor.fetchone()
            if not run or not run[0].get('paired_building_run_id'):
                raise AreaBatchError('Source must be a completed combined pilot')
            ids = run[0].get('area_job_ids')
            if not isinstance(ids, list) or not 1 <= len(ids) <= 50 or len(set(ids)) != len(ids):
                raise AreaBatchError('Source pilot job membership is invalid')
            cursor.execute("""
                SELECT job.job_id,job.checkpoint_sample_id,job.source_provider,
                       job.source_image_identifier,job.view_identifier,
                       ST_Y(job.camera_geometry) AS latitude,
                       ST_X(job.camera_geometry) AS longitude,
                       job.heading,job.pitch,job.field_of_view,job.road_id,job.street_id,
                       job.source_authorization_reference,job.source_metadata,job.status,
                       DEGREES(ST_Azimuth(
                           ST_LineInterpolatePoint(segment.geom, GREATEST(
                               ST_LineLocatePoint(segment.geom,job.camera_geometry)-0.0005,0)),
                           ST_LineInterpolatePoint(segment.geom, LEAST(
                               ST_LineLocatePoint(segment.geom,job.camera_geometry)+0.0005,1))
                       )) AS road_heading
                FROM urban_asset_analysis_jobs job
                JOIN roads road ON road.id=job.road_id
                LEFT JOIN LATERAL (
                    SELECT part.geom::geometry(LineString,4326) AS geom
                    FROM ST_Dump(road.geometry) AS part
                    WHERE GeometryType(part.geom)='LINESTRING'
                    ORDER BY ST_Distance(part.geom::geography,job.camera_geometry::geography)
                    LIMIT 1
                ) segment ON TRUE
                WHERE job.analysis_run_id=%s AND job.job_id=ANY(%s)
                ORDER BY job.job_id
            """, (source_run_id, ids))
            candidates = _rows(cursor)
            if len(candidates) != len(ids) or any(
                item['status'] not in {'completed', 'failed', 'skipped'}
                or item['source_provider'] != GOOGLE_STATIC_PROVIDER
                or item['source_authorization_reference'] != authorization.reference
                or not isinstance(item['source_metadata'].get('requested_size'), dict)
                for item in candidates
            ):
                raise AreaBatchError('Source pilot views are incomplete or not authorized')
            for item in candidates:
                scope_validator(CameraLocation(
                    latitude=item['latitude'], longitude=item['longitude'],
                ), authorization)
            for panorama in {item['source_image_identifier'] for item in candidates}:
                views = [
                    item for item in candidates
                    if item['source_image_identifier'] == panorama and item['road_heading'] is not None
                ]
                if views:
                    def angle(item):
                        difference = abs((item['heading'] - item['road_heading']) % 180)
                        return min(difference, 180 - difference)
                    nearest = min(views, key=lambda item: (angle(item), item['job_id']))
                    if angle(nearest) <= 45:
                        nearest['road_forward'] = True
            for item in candidates:
                item.setdefault('road_forward', False)
            remaining = _remaining_quota(
                cursor, authorization, len(candidates),
                persist_increase=persist_quota_increase,
            )
    identity = {
        'kind': URBAN_VISUAL_ANALYSIS_VERSION,
        'source_run_id': source_run_id,
        'authorization': authorization.reference,
        'views': [[item['job_id'], item['view_identifier'], item['road_forward']]
                  for item in candidates],
    }
    return {
        'plan_id': hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest(),
        'source_run_id': source_run_id,
        'new_image_requests': len(candidates),
        'forward_road_views': sum(item['road_forward'] for item in candidates),
        'remaining_quota': remaining,
        'can_schedule': len(candidates) <= remaining,
        '_candidates': candidates,
    }


def schedule_urban_visual_refetch(
    source_run_id, authorization, owner, expected_plan_id, approved_image_budget, *,
    connection_factory=get_database_connection,
    scope_validator=validate_imagery_authorization_scope,
):
    if not owner or isinstance(approved_image_budget, bool) or not 1 <= approved_image_budget <= 50:
        raise AreaBatchError('An owner and an image budget between 1 and 50 are required')
    with connection_factory() as connection:
        @contextmanager
        def shared_connection():
            yield connection

        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                ('sv360-urban-visual-refetch',),
            )
            cursor.execute("""
                SELECT processing_metadata->>'requested_by_user_id'
                FROM analysis_runs
                WHERE run_id=%s AND intelligence_type='urban' AND target_type='study_area'
            """, (source_run_id,))
            source_owner = cursor.fetchone()
            if not source_owner or source_owner[0] != owner:
                raise AreaBatchError('The source pilot belongs to another user')
            plan = plan_urban_visual_refetch(
                source_run_id, authorization, connection_factory=shared_connection,
                scope_validator=scope_validator, persist_quota_increase=True,
            )
            if plan['plan_id'] != expected_plan_id:
                raise AreaBatchError('Pilot views changed; preview the refetch again')
            reference = 'urban-visual-refetch:' + plan['plan_id']
            cursor.execute(
                """SELECT run_id,processing_metadata->>'requested_by_user_id'
                   FROM analysis_runs WHERE target_reference=%s ORDER BY run_id LIMIT 1""",
                (reference,),
            )
            previous = cursor.fetchone()
            if previous:
                if previous[1] != owner:
                    raise AreaBatchError('This visual analysis belongs to another user')
                return {'run_id': previous[0], 'created': False}
            if not plan['can_schedule'] or approved_image_budget != plan['new_image_requests']:
                raise AreaBatchError('The exact refetch budget and available quota are required')
            settings = NovaLiteSettings.from_environment()
            model_identity = hashlib.sha256(json.dumps({
                'model_id': settings.model_id, 'config_version': URBAN_VISUAL_ANALYSIS_VERSION,
            }, sort_keys=True).encode()).hexdigest()
            metadata = {
                **public_plan(plan), 'requested_by_user_id': owner,
                'approved_image_budget': approved_image_budget,
                'visual_refetch_authorized': True, 'paused': True,
                'coverage_basis': 'explicit_combined_pilot_view_refetch',
                'unresolved_street_panoramas': sum(
                    item['street_id'] is None for item in plan['_candidates']
                ),
            }
            cursor.execute("""
                INSERT INTO analysis_runs(
                    intelligence_type,target_type,target_reference,status,
                    requested_query,processing_metadata
                ) VALUES ('urban','study_area',%s,'pending',%s,%s::jsonb)
                RETURNING run_id
            """, (reference, 'Urban visual analysis of explicitly approved pilot views', json.dumps(metadata)))
            run_id = cursor.fetchone()[0]
            model_id = register_analysis_model(
                cursor, run_id=run_id, name=URBAN_VISUAL_MODEL_NAME,
                version=settings.model_id, provider=NOVA_LITE_PROVIDER,
                model_type='vision_language',
                metadata={'inference_identity_sha256': model_identity,
                          'inference_config_version': URBAN_VISUAL_ANALYSIS_VERSION},
                role='primary',
            )
            job_ids = []
            for item in plan['_candidates']:
                view_identifier = hashlib.sha256(
                    f"urban-visual-refetch-v1:{item['job_id']}:{item['view_identifier']}".encode()
                ).hexdigest()
                source_metadata = {
                    key: value for key, value in item['source_metadata'].items()
                    if key != 'paired_building_run_id'
                }
                source_metadata.update({
                    'visual_refetch_of_job_id': item['job_id'],
                    'original_view_identifier': item['view_identifier'],
                    'refetch_reason': 'explicitly_approved_additional_urban_analysis',
                    'road_forward': item['road_forward'],
                })
                job, created = create_or_get_analysis_job(
                    UrbanAssetJobCreate(
                        analysis_run_id=run_id, model_id=model_id,
                        checkpoint_sample_id=item['checkpoint_sample_id'],
                        source_provider=item['source_provider'],
                        source_image_identifier=item['source_image_identifier'],
                        view_identifier=view_identifier,
                        camera_location=CameraLocation(latitude=item['latitude'], longitude=item['longitude']),
                        heading=item['heading'], pitch=item['pitch'], field_of_view=item['field_of_view'],
                        model_version=settings.model_id, model_sha256=model_identity,
                        inference_config_version=f"{CONFIG_VERSION}:{URBAN_VISUAL_ANALYSIS_VERSION}",
                        confidence_threshold=.25, road_id=item['road_id'], street_id=item['street_id'],
                        source_authorization_reference=authorization.reference,
                        source_metadata=source_metadata,
                    ), connection_factory=shared_connection,
                )
                if not created:
                    raise AreaBatchError('A selected pilot view already has a refetch job')
                job_ids.append(job['job_id'])
            cursor.execute(
                """UPDATE analysis_runs SET processing_metadata=processing_metadata || %s::jsonb
                   WHERE run_id=%s""",
                (json.dumps({'area_job_ids': job_ids}), run_id),
            )
    return {'run_id': run_id, 'created': True}


def plan_combined_area_batch(
    authorization, model, image_count, *,
    view_mode="cardinal",
    refreshed_skipped_views: dict[str, tuple[float, int]] | None = None,
    connection_factory=get_database_connection,
    scope_validator=validate_imagery_authorization_scope,
    persist_quota_increase=False,
):
    if (
        isinstance(image_count, bool) or not isinstance(image_count, int)
        or not 1 <= image_count <= MAX_COMBINED_AREA_IMAGES
    ):
        raise ValueError(
            f"Combined image count must be between 1 and {MAX_COMBINED_AREA_IMAGES}"
        )
    if view_mode not in ("cardinal", "alternate"):
        raise ValueError("Unsupported combined view mode")
    if refreshed_skipped_views is not None and (
        view_mode != "cardinal"
        or len(refreshed_skipped_views) != image_count
        or any(
            not isinstance(panorama, str) or not panorama.strip()
            or not isinstance(view, tuple) or len(view) != 2
            or isinstance(view[0], bool) or view[0] not in HEADINGS
            or isinstance(view[1], bool) or not isinstance(view[1], int) or view[1] <= 0
            for panorama, view in refreshed_skipped_views.items()
        )
        or len({view[1] for view in refreshed_skipped_views.values()}) != image_count
    ):
        raise ValueError("Refreshed skipped views must have one distinct source per panorama")
    base = plan_area_batch(
        authorization, model, connection_factory=connection_factory,
        scope_validator=scope_validator,
    )
    payloads = base['_payloads']
    if refreshed_skipped_views is not None:
        payloads = [
            payload for payload in payloads
            if payload.source_image_identifier in refreshed_skipped_views
            and payload.heading == refreshed_skipped_views[payload.source_image_identifier][0]
        ]
    if view_mode == "alternate":
        groups = [payloads[index:index + len(HEADINGS)]
                  for index in range(0, len(payloads), len(HEADINGS))]
        alternate_payloads = []
        for offset in range(len(HEADINGS)):
            for group_index, group in enumerate(groups):
                source = group[(group_index + offset) % len(HEADINGS)]
                heading = (source.heading + 45) % 360
                metadata = {**source.source_metadata, 'view_mode': view_mode}
                view_id = build_view_identifier(
                    panorama_id=source.source_image_identifier, heading=heading,
                    pitch=source.pitch, field_of_view=source.field_of_view,
                    width=640, height=640,
                    configuration_version=metadata['view_configuration_version'],
                )
                alternate_payloads.append(source.model_copy(update={
                    'heading': heading, 'view_identifier': view_id,
                    'source_metadata': metadata,
                }))
        payloads = alternate_payloads
    panoramas = list({payload.source_image_identifier for payload in payloads})
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT source_image_identifier, heading, pitch, field_of_view,
                       source_metadata->'requested_size'->>'width',
                       source_metadata->'requested_size'->>'height'
                FROM urban_asset_analysis_jobs
                WHERE source_provider=%s AND source_image_identifier=ANY(%s)
            """, (GOOGLE_STATIC_PROVIDER, panoramas))
            existing_views = cursor.fetchall()
            cursor.execute("""
                SELECT DISTINCT ledger.source_image_identifier
                FROM imagery_retrieval_ledger ledger
                JOIN imagery_authorization_quotas quota USING (quota_id)
                LEFT JOIN urban_asset_analysis_jobs job ON job.job_id=ledger.analysis_job_id
                WHERE quota.source_provider=%s AND ledger.source_image_identifier=ANY(%s)
                  AND ledger.retrieval_status <> 'released' AND job.job_id IS NULL
            """, (GOOGLE_STATIC_PROVIDER, panoramas))
            unknown_panoramas = {row[0] for row in cursor.fetchall()}
            recorded_panoramas = set()
            if refreshed_skipped_views is not None:
                cursor.execute("""
                    SELECT DISTINCT ledger.source_image_identifier
                    FROM imagery_retrieval_ledger ledger
                    JOIN imagery_authorization_quotas quota USING (quota_id)
                    WHERE quota.source_provider=%s
                      AND ledger.source_image_identifier=ANY(%s)
                """, (GOOGLE_STATIC_PROVIDER, panoramas))
                recorded_panoramas = {row[0] for row in cursor.fetchall()}
                for payload in payloads:
                    source_job_id = refreshed_skipped_views[payload.source_image_identifier][1]
                    cursor.execute("""
                        SELECT source_image_identifier,heading,road_id,
                               ST_DWithin(camera_geometry::geography,
                                   ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,10)
                        FROM urban_asset_analysis_jobs
                        WHERE job_id=%s AND status='skipped'
                          AND skip_reason='imagery_unavailable'
                          AND source_authorization_reference=%s
                          AND source_provider=%s
                          AND NOT EXISTS (
                              SELECT 1 FROM urban_asset_analysis_jobs retry
                              WHERE retry.source_metadata->>'retry_of_job_id'=%s
                          )
                    """, (
                        payload.camera_location.longitude, payload.camera_location.latitude,
                        source_job_id, authorization.reference, GOOGLE_STATIC_PROVIDER,
                        str(source_job_id),
                    ))
                    source = cursor.fetchone()
                    if (
                        not source or source[0] == payload.source_image_identifier
                        or source[1] != payload.heading or source[2] != payload.road_id
                        or not source[3]
                    ):
                        raise AreaBatchError("Refreshed view no longer matches its skipped source")
            remaining = _remaining_quota(
                cursor, authorization, image_count,
                persist_increase=persist_quota_increase,
            )
    blocked = {
        (pano, float(heading), float(pitch), float(fov))
        for pano, heading, pitch, fov, width, height in existing_views
        if width is None or height is None or (width == '640' and height == '640')
    }
    known_panoramas = {row[0] for row in existing_views} | recorded_panoramas
    fresh = [
        payload for payload in payloads
        if payload.source_image_identifier not in unknown_panoramas
        and (refreshed_skipped_views is None
             or payload.source_image_identifier not in known_panoramas)
        and (payload.source_image_identifier, payload.heading, payload.pitch, payload.field_of_view)
            not in blocked
    ]
    selected = [
        payload.model_copy(update={
            'inference_config_version': f'{CONFIG_VERSION}:{NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION}',
            **({'source_metadata': {
                **payload.source_metadata,
                'require_fresh_panorama': True,
                'refreshed_from_skipped_job_id': refreshed_skipped_views[payload.source_image_identifier][1],
            }} if refreshed_skipped_views is not None else {}),
        })
        for payload in fresh[:image_count]
    ]
    # Select at most one available heading per panorama, relative to the local
    # road tangent; never invent a forward view when no road direction is known.
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            forward_indices = set()
            for panorama in dict.fromkeys(p.source_image_identifier for p in selected):
                indices = [i for i, p in enumerate(selected) if p.source_image_identifier == panorama]
                first = selected[indices[0]]
                cursor.execute("""
                    SELECT DEGREES(ST_Azimuth(
                        ST_LineInterpolatePoint(segment.geom, GREATEST(
                            ST_LineLocatePoint(segment.geom, point.geom)-0.0005,0)),
                        ST_LineInterpolatePoint(segment.geom, LEAST(
                            ST_LineLocatePoint(segment.geom, point.geom)+0.0005,1))
                    ))
                    FROM roads road
                    CROSS JOIN (SELECT ST_SetSRID(ST_MakePoint(%s,%s),4326) AS geom) point
                    LEFT JOIN LATERAL (
                        SELECT part.geom::geometry(LineString,4326) AS geom
                        FROM ST_Dump(road.geometry) AS part
                        WHERE GeometryType(part.geom)='LINESTRING'
                        ORDER BY ST_Distance(part.geom::geography, point.geom::geography)
                        LIMIT 1
                    ) segment ON TRUE
                    WHERE road.id=%s
                """, (first.camera_location.longitude, first.camera_location.latitude, first.road_id))
                row = cursor.fetchone()
                direction = row[0] if row else None
                if direction is not None:
                    def angle(index):
                        difference = abs((selected[index].heading - direction) % 180)
                        return min(difference, 180 - difference)
                    nearest = min(indices, key=lambda i: (angle(i), selected[i].heading))
                    if angle(nearest) <= 45:
                        forward_indices.add(nearest)
            selected = [
                payload.model_copy(update={
                    'source_metadata': {**payload.source_metadata, 'road_forward': i in forward_indices},
                })
                for i, payload in enumerate(selected)
            ]
    identity = {
        'authorization': authorization.reference,
        'jobs': [build_job_idempotency_key(payload) for payload in selected],
        'locations': [payload.camera_location.model_dump() for payload in selected],
        'road_views': [(payload.road_id, payload.source_metadata['road_forward']) for payload in selected],
        'inference_config_version': NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION,
        'requested_count': image_count,
        'view_mode': view_mode,
    }
    if refreshed_skipped_views is not None:
        identity['refreshed_skipped_views'] = sorted(
            (panorama, heading, job_id)
            for panorama, (heading, job_id) in refreshed_skipped_views.items()
        )
    return {
        'plan_id': hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest(),
        'requested_image_count': image_count,
        'view_mode': view_mode,
        'fresh_viewpoints_available': len(fresh),
        'new_image_requests': len(selected),
        'forward_road_views': len(forward_indices),
        'remaining_quota': remaining,
        'can_schedule': len(selected) == image_count and remaining >= image_count,
        'unresolved_street_panoramas': base['unresolved_street_panoramas'],
        'coverage_basis': base['coverage_basis'],
        '_payloads': selected,
    }


def schedule_combined_area_batch(
    authorization, model, owner, expected_plan_id, image_count, *,
    view_mode="cardinal",
    refreshed_skipped_views: dict[str, tuple[float, int]] | None = None,
    connection_factory=get_database_connection,
    scope_validator=validate_imagery_authorization_scope,
):
    if not isinstance(owner, str) or not owner.strip():
        raise ValueError("A signed-in batch owner is required")
    with connection_factory() as connection:
        @contextmanager
        def shared_connection():
            yield connection
        with connection.cursor() as cursor:
            for kind in ('building', 'urban'):
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    (f'sv360-{kind}-area-schedule',),
                )
            plan = plan_combined_area_batch(
                authorization, model, image_count,
                view_mode=view_mode,
                refreshed_skipped_views=refreshed_skipped_views,
                connection_factory=shared_connection, scope_validator=scope_validator,
                persist_quota_increase=True,
            )
            if plan['plan_id'] != expected_plan_id:
                raise AreaBatchError("Fresh coverage changed. Preview the combined batch again.")
            if not plan['can_schedule']:
                raise AreaBatchError("Insufficient fresh views or approved image quota.")
            cursor.execute("""
                SELECT 1 FROM analysis_runs run
                JOIN urban_asset_analysis_jobs job ON job.analysis_run_id=run.run_id
                WHERE run.target_type='study_area'
                  AND run.intelligence_type IN ('urban','building')
                  AND job.status IN ('pending','running') LIMIT 1
            """)
            if cursor.fetchone():
                raise AreaBatchError("An area batch has unfinished views. Review it first.")
            cursor.execute("""
                INSERT INTO ai_models(model_name,model_version,provider,model_type,metadata)
                VALUES (%s,%s,%s,%s,%s::jsonb)
                ON CONFLICT(model_name,model_version,provider) DO UPDATE SET metadata=EXCLUDED.metadata
                RETURNING model_id
            """, (model.name, model.version, model.provider, model.model_type,
                  json.dumps({'artifact_sha256': model.artifact_sha256})))
            model_id = cursor.fetchone()[0]
            metadata = {
                **public_plan(plan), 'requested_by_user_id': owner,
                'authorization_reference': authorization.reference,
                'paused': True, 'headings': list(
                    ALTERNATE_HEADINGS if view_mode == 'alternate' else HEADINGS
                ),
                'approved_image_budget': image_count,
                'combined_executing': False, 'combined_stop_requested': False,
                'combined_visual_version': NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION,
            }
            run_ids = {}
            for kind in ('urban', 'building'):
                cursor.execute("""
                    INSERT INTO analysis_runs(intelligence_type,target_type,target_reference,status,processing_metadata)
                    VALUES (%s,'study_area',%s,'pending',%s::jsonb) RETURNING run_id
                """, (kind, f'combined-{kind}-area:{plan["plan_id"]}', json.dumps(metadata)))
                run_ids[kind] = cursor.fetchone()[0]
            cursor.execute("""
                INSERT INTO analysis_run_models(run_id,model_id,model_role,inference_metadata)
                VALUES (%s,%s,'primary','{}')
            """, (run_ids['urban'], model_id))
            nova = NovaLiteSettings.from_environment()
            building_identity = hashlib.sha256(json.dumps(
                {'model_id': nova.model_id}, ensure_ascii=False,
                sort_keys=True, separators=(',', ':'),
            ).encode('utf-8')).hexdigest()
            for kind, name in (
                ('urban', NOVA_LITE_MODEL_NAME), ('building', NOVA_LITE_BUILDING_MODEL_NAME),
            ):
                register_analysis_model(
                    cursor, run_id=run_ids[kind], name=name, version=nova.model_id,
                    provider=NOVA_LITE_PROVIDER,
                    model_type='object_detection' if kind == 'urban' else 'vision_language',
                    metadata={
                        'inference_profile_id': nova.model_id, 'region': nova.region,
                        'max_tokens': NOVA_LITE_COMBINED_VISUAL_MAX_OUTPUT_TOKENS,
                        'inference_config_version': NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION,
                        **({'inference_identity_sha256': building_identity} if kind == 'building' else {}),
                    }, role='comparison' if kind == 'urban' else 'primary',
                )
            register_analysis_model(
                cursor, run_id=run_ids['urban'], name=COMBINED_VISUAL_MODEL_NAME,
                version=nova.model_id, provider=NOVA_LITE_PROVIDER,
                model_type='vision_language',
                metadata={'inference_config_version': NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION},
                role='comparison',
            )
            job_ids = []
            road_forward_job_ids = []
            for payload in plan['_payloads']:
                updated = payload.model_copy(update={
                    'analysis_run_id': run_ids['urban'], 'model_id': model_id,
                    'source_metadata': {
                        **payload.source_metadata,
                        'paired_building_run_id': run_ids['building'],
                    },
                })
                job, created = create_or_get_analysis_job(
                    updated, connection_factory=shared_connection,
                )
                if not created:
                    raise AreaBatchError("A selected view already has a job. Preview again.")
                job_ids.append(job['job_id'])
                if payload.source_metadata['road_forward']:
                    road_forward_job_ids.append(job['job_id'])
            for kind, paired_key, other in (
                ('urban', 'paired_building_run_id', 'building'),
                ('building', 'paired_urban_run_id', 'urban'),
            ):
                cursor.execute("""
                    UPDATE analysis_runs
                    SET processing_metadata=processing_metadata || %s::jsonb
                    WHERE run_id=%s
                """, (json.dumps({'area_job_ids': job_ids, paired_key: run_ids[other],
                                   'road_forward_job_ids': road_forward_job_ids}),
                      run_ids[kind]))
    return {'urban_run_id': run_ids['urban'], 'building_run_id': run_ids['building']}


def prepare_combined_area_resume(
    urban_run_id, authorization, approved_image_budget, *,
    connection_factory=get_database_connection,
):
    if (
        isinstance(approved_image_budget, bool)
        or not isinstance(approved_image_budget, int)
        or not 1 <= approved_image_budget <= MAX_COMBINED_AREA_IMAGES
    ):
        raise ValueError(
            f"Approved remaining image budget must be between 1 and {MAX_COMBINED_AREA_IMAGES}"
        )
    validate_imagery_authorization(
        authorization, expected_provider=GOOGLE_STATIC_PROVIDER,
        expected_reference=authorization.reference,
    )
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT processing_metadata FROM analysis_runs
                WHERE run_id=%s AND intelligence_type='urban' AND target_type='study_area'
                FOR UPDATE
            """, (urban_run_id,))
            row = cursor.fetchone()
            if row is None:
                raise AreaBatchError("Combined area batch not found")
            metadata = row[0]
            building_run_id = metadata.get('paired_building_run_id')
            job_ids = metadata.get('area_job_ids')
            if (
                not isinstance(building_run_id, int)
                or not isinstance(job_ids, list)
                or not 1 <= len(job_ids) <= MAX_COMBINED_AREA_IMAGES
                or not metadata.get('paused')
                or metadata.get('combined_executing')
                or metadata.get('authorization_reference') != authorization.reference
            ):
                raise AreaBatchError("Combined area batch is not eligible for resume")
            cursor.execute("""
                SELECT processing_metadata FROM analysis_runs
                WHERE run_id=%s AND intelligence_type='building' AND target_type='study_area'
                FOR UPDATE
            """, (building_run_id,))
            paired = cursor.fetchone()
            if (
                paired is None
                or paired[0].get('paired_urban_run_id') != urban_run_id
                or paired[0].get('authorization_reference') != authorization.reference
            ):
                raise AreaBatchError("Combined area batch linkage is invalid")
            cursor.execute("""
                SELECT job_id,status FROM urban_asset_analysis_jobs
                WHERE analysis_run_id=%s AND job_id=ANY(%s) ORDER BY job_id
            """, (urban_run_id, job_ids))
            jobs = cursor.fetchall()
            if len(jobs) != len(job_ids) or any(status == 'running' for _, status in jobs):
                raise AreaBatchError("Combined area jobs are changing or still running")
            pending_ids = [job_id for job_id, status in jobs if status == 'pending']
            if len(pending_ids) != approved_image_budget:
                raise AreaBatchError("Remaining image count changed. Review the budget again.")
            if _remaining_quota(cursor, authorization, approved_image_budget) < approved_image_budget:
                raise AreaBatchError("Insufficient authorized image quota for the remaining views")
            cursor.execute("""
                UPDATE analysis_runs
                SET processing_metadata=processing_metadata || %s::jsonb, updated_at=NOW()
                WHERE run_id=ANY(%s)
            """, (json.dumps({
                'combined_stop_requested': False,
                'approved_remaining_image_budget': approved_image_budget,
                'continue_after_inference_failures': True,
            }), [urban_run_id, building_run_id]))
    return pending_ids


def execute_combined_area_batch(
    urban_run_id, *, pending_job_ids=None, continue_on_inference_failure=False,
    connection_factory=get_database_connection,
    adapter_factory=GoogleStreetViewStaticApiAdapter,
    worker_factory=UrbanAssetBatchWorker,
):
    with connection_factory() as connection:
        lock_name = 'sv360-urban-area-worker'
        locked = connection.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,0))", (lock_name,),
        ).fetchone()[0]
        connection.commit()
        if not locked:
            raise AreaBatchError("An urban area worker is already running")
        active_run_ids = None
        try:
            row = connection.execute("""
                SELECT processing_metadata
                FROM analysis_runs
                WHERE run_id=%s AND intelligence_type='urban' AND target_type='study_area'
            """, (urban_run_id,)).fetchone()
            connection.commit()
            if not row:
                raise AreaBatchError("Combined area batch not found")
            metadata = row[0]
            building_run_id = metadata.get('paired_building_run_id')
            job_ids = metadata.get('area_job_ids')
            if (
                not isinstance(building_run_id, int)
                or not isinstance(job_ids, list)
                or not 1 <= len(job_ids) <= MAX_COMBINED_AREA_IMAGES
                or not metadata.get('paused')
            ):
                raise AreaBatchError("Combined area batch configuration is invalid")
            owned = connection.execute("""
                SELECT job_id FROM urban_asset_analysis_jobs
                WHERE analysis_run_id=%s AND job_id=ANY(%s) ORDER BY job_id
            """, (urban_run_id, job_ids)).fetchall()
            connection.commit()
            if len(owned) != len(job_ids):
                raise AreaBatchError("Combined area batch contains unrelated jobs")
            if pending_job_ids is not None:
                if (
                    not isinstance(pending_job_ids, list)
                    or not pending_job_ids
                    or len(set(pending_job_ids)) != len(pending_job_ids)
                    or not set(pending_job_ids).issubset(set(job_ids))
                ):
                    raise AreaBatchError("Approved pending jobs are invalid")
                pending = connection.execute("""
                    SELECT job_id FROM urban_asset_analysis_jobs
                    WHERE analysis_run_id=%s AND job_id=ANY(%s) AND status='pending'
                """, (urban_run_id, pending_job_ids)).fetchall()
                connection.commit()
                if len(pending) != len(pending_job_ids):
                    raise AreaBatchError("Approved pending jobs have changed")
            work_ids = job_ids if pending_job_ids is None else pending_job_ids
            active_run_ids = [urban_run_id, building_run_id]
            connection.execute("""
                UPDATE analysis_runs
                SET processing_metadata=processing_metadata || '{"combined_executing":true}'::jsonb,
                    status='running', started_at=COALESCE(started_at,NOW()), updated_at=NOW()
                WHERE run_id=ANY(%s)
            """, (active_run_ids,))
            connection.commit()
            worker = worker_factory(
                f'combined-area-{urban_run_id}', adapter_factory(),
                connection_factory=connection_factory,
                allow_paused_run_id=urban_run_id,
            )
            last_result = None
            for _ in work_ids:
                stopping = connection.execute("""
                    SELECT COALESCE((processing_metadata->>'combined_stop_requested')::boolean,false)
                    FROM analysis_runs WHERE run_id=%s
                """, (urban_run_id,)).fetchone()[0]
                connection.commit()
                if stopping:
                    break
                last_result = worker.run_one(job_ids=work_ids)
                if last_result.status != 'completed' and not (
                    continue_on_inference_failure
                    and (
                        (last_result.status == 'failed'
                         and last_result.reason_code == 'inference_failure')
                        or (last_result.status == 'skipped'
                            and last_result.reason_code in {
                                'imagery_unavailable', 'imagery_duplicate_retrieval',
                            })
                    )
                ):
                    break
            counts = dict(connection.execute("""
                SELECT status,COUNT(*) FROM urban_asset_analysis_jobs
                WHERE analysis_run_id=%s AND job_id=ANY(%s) GROUP BY status
            """, (urban_run_id, job_ids)).fetchall())
            complete = counts.get('completed', 0) == len(job_ids)
            finished = not counts.get('pending', 0) and not counts.get('running', 0)
            status = ('completed' if complete else
                      'partial' if finished and counts.get('completed', 0) else
                      'failed' if finished else 'running')
            update = {'paused': not finished, 'combined_executing': False, 'combined_last_status': (
                last_result.status if last_result else 'idle'
            )}
            connection.execute("""
                UPDATE analysis_runs
                SET status=%s, processing_metadata=processing_metadata || %s::jsonb,
                    started_at=COALESCE(started_at,NOW()),
                    completed_at=CASE WHEN %s THEN NOW() ELSE NULL END, updated_at=NOW()
                WHERE run_id=ANY(%s)
            """, (status, json.dumps(update), finished, [urban_run_id, building_run_id]))
            connection.commit()
            return {'urban_run_id': urban_run_id, 'building_run_id': building_run_id,
                    'statuses': counts, 'paused': not finished}
        finally:
            try:
                connection.rollback()
                if active_run_ids is not None:
                    connection.execute("""
                        UPDATE analysis_runs
                        SET processing_metadata=processing_metadata || '{"combined_executing":false}'::jsonb,
                            updated_at=NOW()
                        WHERE run_id=ANY(%s)
                    """, (active_run_ids,))
                    connection.commit()
            finally:
                connection.rollback()
                connection.execute(
                    "SELECT pg_advisory_unlock(hashtextextended(%s,0))", (lock_name,),
                )
                connection.commit()


def plan_building_failed_refetch(
    count,
    authorization,
    *,
    retry_failed_attempts=False,
    source_area_run_id=None,
    snapshot_run_id=None,
    connection_factory=get_database_connection,
    scope_validator=validate_imagery_authorization_scope,
    persist_quota_increase=False,
):
    if not 1 <= count <= 50:
        raise ValueError('Building image refetch count must be between 1 and 50')
    if (source_area_run_id is None) != (snapshot_run_id is None):
        raise ValueError('Source area and snapshot run must be specified together')
    snapshot = snapshot_run_id is not None
    if snapshot and (
        isinstance(source_area_run_id, bool) or not isinstance(source_area_run_id, int)
        or source_area_run_id <= 0 or isinstance(snapshot_run_id, bool)
        or not isinstance(snapshot_run_id, int) or snapshot_run_id < source_area_run_id
        or retry_failed_attempts
    ):
        raise ValueError('Invalid failed-image snapshot selection')
    validate_imagery_authorization(
        authorization,
        expected_provider=GOOGLE_STATIC_PROVIDER,
        expected_reference=authorization.reference,
    )
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            lineage_cte = """
                , lineage(root_job_id, job_id) AS (
                    SELECT root.job_id, root.job_id
                    FROM latest_area
                    JOIN LATERAL jsonb_array_elements_text(latest_area.job_ids)
                        AS member(job_id) ON TRUE
                    JOIN urban_asset_analysis_jobs root ON root.job_id=member.job_id::bigint
                    WHERE root.status='failed' AND root.failure_reason='inference_failure'
                    UNION
                    SELECT lineage.root_job_id, retry.job_id
                    FROM lineage JOIN urban_asset_analysis_jobs retry
                        ON retry.source_metadata->>'retry_of_job_id'=lineage.job_id::text
                    WHERE retry.analysis_run_id <= %s
                )
            """ if snapshot else ""
            source_join = """
                    JOIN lineage ON TRUE
                    JOIN urban_asset_analysis_jobs job ON job.job_id=lineage.job_id
            """ if snapshot else """
                    JOIN LATERAL jsonb_array_elements_text(latest_area.job_ids)
                        AS member(job_id) ON TRUE
                    JOIN urban_asset_analysis_jobs job
                        ON (
                            (NOT %s AND job.job_id=member.job_id::bigint)
                            OR (%s AND job.source_metadata->>'retry_of_job_id'=member.job_id)
                        )
            """
            snapshot_guard = """
                      AND NOT EXISTS (
                          SELECT 1 FROM lineage sibling
                          JOIN urban_asset_analysis_jobs completed
                              ON completed.job_id=sibling.job_id
                          WHERE sibling.root_job_id=lineage.root_job_id
                            AND completed.status='completed'
                      )
            """ if snapshot else ""
            parameters = [source_area_run_id, source_area_run_id]
            if snapshot:
                parameters.append(snapshot_run_id)
            parameters.append(snapshot or retry_failed_attempts)
            if not snapshot:
                parameters.extend([retry_failed_attempts, retry_failed_attempts])
            parameters.extend([
                snapshot, retry_failed_attempts, snapshot or retry_failed_attempts,
                snapshot, authorization.reference, snapshot or retry_failed_attempts,
            ])
            cursor.execute(f"""
                WITH RECURSIVE latest_area AS (
                    SELECT processing_metadata->'area_job_ids' AS job_ids
                    FROM analysis_runs
                    WHERE intelligence_type='building'
                      AND target_type='study_area'
                      AND target_reference LIKE 'building-area:%%'
                      AND (%s::bigint IS NULL OR run_id=%s)
                    ORDER BY run_id DESC
                    LIMIT 1
                ){lineage_cte}, ranked AS (
                    SELECT job.job_id AS source_job_id,
                           job.model_id, job.checkpoint_sample_id,
                           job.source_provider, job.source_image_identifier,
                           job.view_identifier AS original_view_identifier,
                           ST_Y(job.camera_geometry) AS latitude,
                           ST_X(job.camera_geometry) AS longitude,
                           job.heading, job.pitch, job.field_of_view,
                           job.model_version, job.model_sha256,
                           job.inference_config_version,
                           job.confidence_threshold, job.road_id, job.street_id,
                           job.source_authorization_reference,
                           job.source_metadata,
                           job.result_metadata->'failure_diagnostic'->>'category'
                               AS failure_category,
                           ROW_NUMBER() OVER (
                               PARTITION BY job.source_image_identifier
                               ORDER BY
                                   CASE
                                       WHEN %s THEN 0
                                       WHEN job.result_metadata->'failure_diagnostic'->>'category'
                                           = 'bedrock_request_failed' THEN 0
                                       ELSE 1
                                   END,
                                   job.job_id
                           ) AS panorama_rank
                    FROM latest_area
                    {source_join}
                    WHERE job.status='failed'
                      AND job.failure_reason='inference_failure'
                      {snapshot_guard}
                      AND (
                          (NOT %s AND NOT %s AND job.result_metadata->'failure_diagnostic'->>'category'
                              IN ('bedrock_request_failed', 'inference_error')
                              AND NOT (job.source_metadata ? 'retry_of_job_id'))
                          OR (%s AND (%s OR job.result_metadata->'failure_diagnostic'->>'category'
                              IN ('bedrock_request_failed', 'inference_error',
                                  'invalid_bounding_box', 'empty_bounding_box'))
                              AND job.source_authorization_reference=%s
                              AND EXISTS (
                                  SELECT 1 FROM imagery_retrieval_ledger ledger
                                  WHERE ledger.analysis_job_id=job.job_id
                                    AND ledger.retrieval_status='consumed'
                              )
                              AND NOT EXISTS (
                                  SELECT 1 FROM imagery_retrieval_ledger ledger
                                  LEFT JOIN urban_asset_analysis_jobs prior
                                      ON prior.job_id=ledger.analysis_job_id
                                  WHERE ledger.source_image_identifier=job.source_image_identifier
                                    AND ledger.retrieval_status IN ('reserved', 'uncertain')
                                    AND (prior.job_id IS NULL OR (
                                        prior.heading=job.heading AND prior.pitch=job.pitch
                                        AND prior.field_of_view=job.field_of_view
                                    ))
                              ))
                      )
                      AND NOT EXISTS (
                          SELECT 1
                          FROM urban_asset_analysis_jobs retry
                          WHERE retry.source_metadata->>'retry_of_job_id'=job.job_id::text
                      )
                )
                SELECT * FROM ranked
                WHERE panorama_rank=1
                ORDER BY CASE
                    WHEN %s THEN 0
                    WHEN failure_category='bedrock_request_failed' THEN 0
                    ELSE 1 END,
                    source_job_id
            """, parameters)
            candidates = _rows(cursor)
            selected = []
            for candidate in candidates:
                location = CameraLocation(
                    latitude=candidate['latitude'],
                    longitude=candidate['longitude'],
                )
                try:
                    scope_validator(location, authorization)
                except ImageryAuthorizationError:
                    continue
                selected.append(candidate)
                if len(selected) == count:
                    break
            if len(selected) < count:
                raise AreaBatchError(
                    f'Only {len(selected)} eligible failed images are available for refetch'
                )
            remaining = _remaining_quota(
                cursor,
                authorization,
                count,
                persist_increase=persist_quota_increase,
            )
    source_job_ids = [candidate['source_job_id'] for candidate in selected]
    plan_id = hashlib.sha256(json.dumps({
        'authorization': authorization.reference,
        'kind': 'building-failed-image-refetch-v1',
        'source_job_ids': source_job_ids,
    }, sort_keys=True).encode()).hexdigest()
    return {
        'plan_id': plan_id,
        'new_image_requests': count,
        'selected_failed_images': count,
        'distinct_panoramas': count,
        **({'source_area_run_id': source_area_run_id, 'snapshot_run_id': snapshot_run_id}
           if snapshot else {}),
        'selection_policy': (
            'one_failed_snapshot_view_per_panorama' if snapshot
            else 'one_failed_retry_per_panorama' if retry_failed_attempts
            else 'one_transient_failure_per_panorama'
        ),
        'remaining_quota': remaining,
        'can_schedule': count <= remaining,
        '_candidates': selected,
    }


def schedule_building_failed_refetch(
    authorization,
    model,
    owner,
    expected_plan_id,
    approved_image_budget,
    *,
    retry_failed_attempts=False,
    source_area_run_id=None,
    snapshot_run_id=None,
    connection_factory=get_database_connection,
    scope_validator=validate_imagery_authorization_scope,
):
    if approved_image_budget <= 0 or approved_image_budget > 50:
        raise ValueError('Approved building refetch budget must be between 1 and 50')
    with connection_factory() as connection:
        @contextmanager
        def shared_connection():
            yield connection

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                ('sv360-building-failed-refetch',),
            )
            plan = plan_building_failed_refetch(
                approved_image_budget,
                authorization,
                retry_failed_attempts=retry_failed_attempts,
                source_area_run_id=source_area_run_id,
                snapshot_run_id=snapshot_run_id,
                connection_factory=shared_connection,
                scope_validator=scope_validator,
                persist_quota_increase=True,
            )
            if plan['plan_id'] != expected_plan_id:
                raise AreaBatchError(
                    'Failed-image eligibility changed. Preview the retry request again.'
                )
            if not plan['can_schedule']:
                raise AreaBatchError('Insufficient approved image quota for this retry')
            reference = 'building-refetch:' + plan['plan_id']
            cursor.execute(
                """SELECT run_id,processing_metadata->>'requested_by_user_id'
                   FROM analysis_runs
                   WHERE intelligence_type='building' AND target_type='study_area'
                     AND target_reference=%s
                   ORDER BY run_id LIMIT 1""",
                (reference,),
            )
            previous = cursor.fetchone()
            if previous:
                if previous[1] != owner:
                    raise AreaBatchError('This retry batch belongs to another user')
                return {'run_id': previous[0], 'created': False}
            metadata = {
                **public_plan(plan),
                'requested_by_user_id': owner,
                'approved_image_budget': approved_image_budget,
                'paused': False,
                'coverage_basis': 'explicit_failed_image_refetch',
                'unresolved_street_panoramas': sum(
                    candidate['street_id'] is None
                    for candidate in plan['_candidates']
                ),
                'total_viewpoints': approved_image_budget,
                'retry_kind': 'same_panorama_same_view',
            }
            cursor.execute("""
                INSERT INTO analysis_runs(
                    intelligence_type,target_type,target_reference,status,
                    requested_query,processing_metadata
                ) VALUES ('building','study_area',%s,'pending',%s,%s::jsonb)
                RETURNING run_id
            """, (
                reference,
                ('Explicit retry of failed Building Intelligence views'
                 if retry_failed_attempts or snapshot_run_id is not None else
                 'Explicit retry of transient Building Intelligence failures'),
                json.dumps(metadata),
            ))
            run_id = cursor.fetchone()[0]
            model_id = register_analysis_model(
                cursor,
                run_id=run_id,
                name=model.name,
                version=model.version,
                provider=model.provider,
                model_type=model.model_type,
                metadata={'inference_identity_sha256': model.artifact_sha256},
                role='primary',
            )
            job_ids = []
            for candidate in plan['_candidates']:
                retry_view_identifier = hashlib.sha256(
                    (
                        'building-failed-image-refetch-v1:'
                        f"{candidate['source_job_id']}:"
                        f"{candidate['original_view_identifier']}"
                    ).encode()
                ).hexdigest()
                source_metadata = {
                    **candidate['source_metadata'],
                    'retry_of_job_id': candidate['source_job_id'],
                    'retry_reason': (
                        'explicit_failed_retry_refetch' if retry_failed_attempts or snapshot_run_id is not None
                        else 'explicit_transient_inference_failure_refetch'
                    ),
                    'original_view_identifier': candidate['original_view_identifier'],
                }
                job, created = create_or_get_analysis_job(
                    UrbanAssetJobCreate(
                        analysis_run_id=run_id,
                        model_id=model_id,
                        checkpoint_sample_id=candidate['checkpoint_sample_id'],
                        source_provider=candidate['source_provider'],
                        source_image_identifier=candidate['source_image_identifier'],
                        view_identifier=retry_view_identifier,
                        camera_location=CameraLocation(
                            latitude=candidate['latitude'],
                            longitude=candidate['longitude'],
                        ),
                        heading=candidate['heading'],
                        pitch=candidate['pitch'],
                        field_of_view=candidate['field_of_view'],
                        model_version=model.version,
                        model_sha256=model.artifact_sha256,
                        inference_config_version=candidate['inference_config_version'],
                        confidence_threshold=candidate['confidence_threshold'],
                        road_id=candidate['road_id'],
                        street_id=candidate['street_id'],
                        source_authorization_reference=authorization.reference,
                        source_metadata=source_metadata,
                    ),
                    connection_factory=shared_connection,
                )
                if not created:
                    raise AreaBatchError('A selected failed-image retry already exists')
                job_ids.append(job['job_id'])
            cursor.execute(
                """UPDATE analysis_runs
                   SET processing_metadata=processing_metadata || %s::jsonb
                   WHERE run_id=%s""",
                (json.dumps({'area_job_ids': job_ids}), run_id),
            )
    return {'run_id': run_id, 'created': True}


def schedule_area_batch(authorization, model, owner, expected_plan_id, approved_image_budget,
                        *, intelligence_type="urban",
                        connection_factory=get_database_connection, scope_validator=validate_imagery_authorization_scope):
    with connection_factory() as connection:
        @contextmanager
        def shared_connection():
            yield connection
        with connection.cursor() as cursor:
            schedule_lock = f"sv360-{intelligence_type}-area-schedule"
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (schedule_lock,))
            plan = plan_area_batch(authorization, model, intelligence_type=intelligence_type,
                connection_factory=shared_connection, scope_validator=scope_validator,
                persist_quota_increase=True)
            if plan['plan_id'] != expected_plan_id:
                raise AreaBatchError('Coverage changed. Preview the full-area request count again.')
            reference = f'{intelligence_type}-area:' + plan['plan_id']
            cursor.execute("SELECT run_id,processing_metadata->>'requested_by_user_id' FROM analysis_runs WHERE intelligence_type=%s AND target_type='study_area' AND target_reference=%s ORDER BY run_id LIMIT 1", (intelligence_type, reference))
            previous = cursor.fetchone()
            if previous:
                if previous[1] != owner:
                    raise AreaBatchError('This area batch belongs to another user')
                return {'run_id': previous[0], 'created': False}
            cursor.execute("""
                SELECT 1 FROM analysis_runs run JOIN urban_asset_analysis_jobs job
                  ON job.analysis_run_id=run.run_id
                WHERE run.target_type='study_area' AND run.intelligence_type=%s
                  AND job.status IN ('pending','running') LIMIT 1
            """, (intelligence_type,))
            if cursor.fetchone():
                raise AreaBatchError('An area batch still has unfinished views. Resume or review that batch first.')
            if not plan['can_schedule'] or plan['new_image_requests'] > approved_image_budget:
                raise AreaBatchError('Insufficient approved image budget, quota, or unresolved retrieval ledger entries')
            cursor.execute("""
                INSERT INTO ai_models(model_name,model_version,provider,model_type,metadata)
                VALUES (%s,%s,%s,%s,%s::jsonb)
                ON CONFLICT(model_name,model_version,provider) DO UPDATE SET metadata=EXCLUDED.metadata
                RETURNING model_id
            """, (model.name,model.version,model.provider,model.model_type,json.dumps(
                {'inference_identity_sha256':model.artifact_sha256}
                if intelligence_type == "building"
                else {'artifact_sha256':model.artifact_sha256}
            )))
            model_id = cursor.fetchone()[0]
            metadata = {**public_plan(plan), 'requested_by_user_id':owner, 'paused':False,
                        'headings':list(HEADINGS), 'approved_image_budget':approved_image_budget}
            cursor.execute("""
                INSERT INTO analysis_runs(intelligence_type,target_type,target_reference,status,processing_metadata)
                VALUES (%s,'study_area',%s,'pending',%s::jsonb) RETURNING run_id
            """, (intelligence_type,reference,json.dumps(metadata)))
            run_id = cursor.fetchone()[0]
            cursor.execute("INSERT INTO analysis_run_models(run_id,model_id,model_role,inference_metadata) VALUES (%s,%s,'primary','{}')", (run_id,model_id))
            if intelligence_type == "urban":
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


def area_batch_progress(run_id, *, intelligence_type="urban",
                        connection_factory=get_database_connection):
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT processing_metadata FROM analysis_runs WHERE run_id=%s AND target_type='study_area' AND intelligence_type=%s", (run_id,intelligence_type))
            row = cursor.fetchone()
            if not row or 'area_job_ids' not in row[0]:
                raise AreaBatchError('Area batch not found')
            metadata = row[0]
            ids = metadata['area_job_ids']
            cursor.execute("""
                SELECT job.job_id,job.status,job.street_id,job.road_id,
                       COALESCE(street.display_name,to_jsonb(road)->>'street_name',to_jsonb(road)->>'name','Unnamed road') AS street_name,
                       job.failure_reason,job.skip_reason,job.result_metadata
                FROM urban_asset_analysis_jobs job JOIN roads road ON road.id=job.road_id
                LEFT JOIN resolved_streets street ON street.street_id=job.street_id
                WHERE job.job_id=ANY(%s) ORDER BY job.job_id
            """, (ids,))
            jobs = _rows(cursor)
            cursor.execute("""
                SELECT observation.observation_id, observation.object_type,
                       observation.object_subtype,
                       observation.street_id, observation.road_id,
                       observation.canonical_object_id, observation.review_status,
                       model.model_name
                FROM ai_observations observation
                JOIN ai_models model ON model.model_id=observation.model_id
                WHERE observation.metadata->>'analysis_job_id'=ANY(%s)
                  AND observation.intelligence_type=%s
                  AND observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
            """, ([str(value) for value in ids], intelligence_type))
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
    rejected_detection_reasons = Counter()
    for job in jobs:
        result_metadata = job.get('result_metadata') or {}
        for model_name, model_result in result_metadata.get('models', {}).items():
            if (
                intelligence_type == 'building'
                and model_name != NOVA_LITE_BUILDING_MODEL_NAME
            ) or (
                intelligence_type != 'building'
                and model_name == NOVA_LITE_BUILDING_MODEL_NAME
            ):
                continue
            for reason, count in model_result.get(
                'rejected_detection_reasons', {}
            ).items():
                rejected_detection_reasons[f'{model_name}:{reason}'] += count
        if intelligence_type != 'building':
            for reason, count in result_metadata.get(
                'rejected_finding_reasons', {}
            ).items():
                rejected_detection_reasons[f'visual:{reason}'] += count
            if result_metadata.get('road_assessment_rejected'):
                reason = (
                    result_metadata.get('road_assessment_rejection_reason')
                    or 'invalid_road_assessment'
                )
                rejected_detection_reasons[
                    f'visual:road_assessment:{reason}'
                ] += 1
    for observation in observations:
        if intelligence_type == "urban" and observation['object_type'] in {
            "ac_condenser", "urban_visual_analysis",
        }:
            continue
        key = observation['street_id'] or f"road:{observation['road_id']}"
        kind = (
            observation['object_subtype'] or "unknown"
            if intelligence_type == "building"
            else observation['object_type']
        )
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
    status = ('running' if metadata.get('combined_executing') else
              'paused' if metadata.get('paused') else 'running' if statuses['running'] else
              'pending' if statuses['pending'] else 'completed' if statuses['completed']==len(jobs) and jobs else
              'partial' if statuses['completed'] else 'failed')
    return {'run_id':run_id,'status':status,'total_viewpoints':len(jobs),
            'completed_viewpoints':statuses['completed'],'failed_viewpoints':statuses['failed']+statuses['skipped'],
            'pending_viewpoints':statuses['pending'],'running_viewpoints':statuses['running'],
            'raw_counts':dict(overall_raw),'verified_unique_counts':dict(Counter(overall_assets.values())),
            'model_raw_counts':{
                model:dict(counts) for model,counts in sorted(overall_model_raw.items())
            },
            'rejected_detections_count':sum(rejected_detection_reasons.values()),
            'rejected_detection_reasons':dict(sorted(rejected_detection_reasons.items())),
            'streets':list(streets.values()),'unresolved_street_panoramas':metadata['unresolved_street_panoramas'],
            'failures':[{'job_id':job['job_id'],'reason':job['failure_reason'] or job['skip_reason']} for job in jobs if job['status'] in ('failed','skipped')][:100],
            'coverage_basis':metadata['coverage_basis'], 'new_image_requests':metadata['new_image_requests']}


def pause_area_batch(run_id, paused, *, intelligence_type="urban",
                     connection_factory=get_database_connection):
    with connection_factory() as connection:
        row = connection.execute("""
            SELECT processing_metadata FROM analysis_runs
            WHERE run_id=%s AND target_type='study_area' AND intelligence_type=%s FOR UPDATE
        """, (run_id, intelligence_type)).fetchone()
        if row is None:
            raise AreaBatchError('Area batch not found')
        metadata = row[0]
        if metadata.get('visual_refetch_authorized'):
            if not paused:
                raise AreaBatchError('Visual-analysis batches require a separate reviewed resume.')
            key = 'visual_stop_requested'
            target_ids = [run_id]
        elif metadata.get('paired_building_run_id') or metadata.get('paired_urban_run_id'):
            if not paused:
                raise AreaBatchError('Combined batches require a separate reviewed resume.')
            key = 'combined_stop_requested'
            target_ids = [run_id, metadata.get('paired_building_run_id') or metadata.get('paired_urban_run_id')]
        else:
            key = 'paused'
            target_ids = [run_id]
        connection.execute("""
            UPDATE analysis_runs SET processing_metadata=jsonb_set(processing_metadata,%s,%s::jsonb),
                updated_at=NOW() WHERE run_id=ANY(%s)
        """, ([key], json.dumps(True if key in {'combined_stop_requested', 'visual_stop_requested'} else paused), target_ids))


def execute_area_batch(run_id, *, intelligence_type="urban", concurrency=None,
                       continue_on_inference_failure=False,
                       connection_factory=get_database_connection,
                       adapter_factory=GoogleStreetViewStaticApiAdapter,
                       worker_factory=UrbanAssetBatchWorker):
    if intelligence_type != "building":
        if continue_on_inference_failure:
            raise ValueError(
                "Continuing after inference failures is supported only for building area runs"
            )
        concurrency = 1
    elif concurrency is None:
        try:
            concurrency = int(os.getenv("SV360_BUILDING_AREA_WORKER_CONCURRENCY", "2"))
        except ValueError as error:
            raise ValueError(
                "SV360_BUILDING_AREA_WORKER_CONCURRENCY must be an integer"
            ) from error
    if not 1 <= concurrency <= 4:
        raise ValueError("Area worker concurrency must be between 1 and 4")

    # A session-level lock allows only one area worker across server processes.
    # Pending jobs survive restart. Resume is explicit; no automatic re-fetch.
    with connection_factory() as connection:
        worker_lock = f"sv360-{intelligence_type}-area-worker"
        locked = connection.execute("SELECT pg_try_advisory_lock(hashtextextended(%s,0))", (worker_lock,)).fetchone()[0]
        connection.commit()
        if not locked:
            return
        try:
            row = connection.execute("""
                SELECT processing_metadata FROM analysis_runs
                WHERE run_id=%s AND target_type='study_area' AND intelligence_type=%s
            """, (run_id, intelligence_type)).fetchone()
            connection.commit()
            if row and (row[0].get('paired_building_run_id') or row[0].get('paired_urban_run_id')):
                raise AreaBatchError("Combined batches cannot use the standard area worker")
            if row and row[0].get('visual_refetch_authorized'):
                raise AreaBatchError("Visual-analysis refetches require their dedicated worker")
            connection.execute("UPDATE analysis_runs SET status='running',started_at=COALESCE(started_at,NOW()),updated_at=NOW() WHERE run_id=%s AND target_type='study_area' AND intelligence_type=%s",(run_id,intelligence_type))
            connection.commit()
            row = connection.execute(
                "SELECT processing_metadata FROM analysis_runs WHERE run_id=%s AND target_type='study_area' AND intelligence_type=%s",
                (run_id, intelligence_type),
            ).fetchone()
            connection.commit()
            if row and not row[0].get('paused'):
                owned = connection.execute(
                    "SELECT job_id FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s AND job_id=ANY(%s)",
                    (run_id, row[0]['area_job_ids']),
                ).fetchall()
                connection.commit()
                job_ids = [item[0] for item in owned]
                stop_workers = threading.Event()

                def run_worker(worker_index):
                    worker = worker_factory(
                        f'area-{run_id}-{worker_index}',
                        adapter_factory(),
                        connection_factory=connection_factory,
                    )
                    while not stop_workers.is_set():
                        result = worker.run_one(job_ids=job_ids)
                        if result.status == 'idle':
                            return
                        stop_reasons = {
                            'imagery_authorization_rejected',
                            'imagery_temporary_failure',
                            'inference_configuration_failure',
                            'inference_service_failure',
                            'worker_unexpected_failure',
                        }
                        if not continue_on_inference_failure:
                            stop_reasons.add('inference_failure')
                        if result.reason_code in stop_reasons:
                            stop_workers.set()
                            pause_area_batch(
                                run_id,
                                True,
                                intelligence_type=intelligence_type,
                                connection_factory=connection_factory,
                            )
                            return

                with ThreadPoolExecutor(
                    max_workers=min(concurrency, max(1, len(job_ids)))
                ) as executor:
                    futures = [
                        executor.submit(run_worker, worker_index)
                        for worker_index in range(min(concurrency, len(job_ids)))
                    ]
                    for future in futures:
                        future.result()
        finally:
            try:
                connection.rollback()
                progress = area_batch_progress(
                    run_id, intelligence_type=intelligence_type,
                    connection_factory=connection_factory,
                )
                status = progress['status'] if progress['status'] != 'paused' else 'running'
                connection.execute("UPDATE analysis_runs SET status=%s,completed_at=CASE WHEN %s THEN NOW() ELSE NULL END,updated_at=NOW() WHERE run_id=%s AND target_type='study_area' AND intelligence_type=%s", (status,status in ('completed','partial','failed'),run_id,intelligence_type))
                connection.commit()
            finally:
                connection.rollback()
                connection.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))", (worker_lock,))
                connection.commit()


def execute_urban_visual_refetch(
    run_id, *, connection_factory=get_database_connection,
    adapter_factory=GoogleStreetViewStaticApiAdapter,
    worker_factory=UrbanAssetBatchWorker,
    max_new_attempts=50,
):
    """Attempt each approved, still-pending view at most once."""
    if isinstance(max_new_attempts, bool) or not isinstance(max_new_attempts, int) or not 1 <= max_new_attempts <= 50:
        raise ValueError('Visual-analysis attempt limit must be between 1 and 50')
    with connection_factory() as connection:
        lock_name = f'sv360-urban-visual-refetch-worker:{run_id}'
        acquired = connection.execute(
            'SELECT pg_try_advisory_lock(hashtextextended(%s,0))', (lock_name,),
        ).fetchone()[0]
        connection.commit()
        if not acquired:
            return
        active = False
        try:
            row = connection.execute("""
                SELECT processing_metadata FROM analysis_runs
                WHERE run_id=%s AND intelligence_type='urban' AND target_type='study_area'
            """, (run_id,)).fetchone()
            connection.commit()
            metadata = row[0] if row else {}
            ids = metadata.get('area_job_ids')
            budget = metadata.get('approved_image_budget')
            if (
                metadata.get('visual_refetch_authorized') is not True
                or not isinstance(ids, list) or not ids or len(ids) != budget
                or len(ids) > 50 or len(set(ids)) != len(ids)
            ):
                raise AreaBatchError('Visual-analysis batch authorization is invalid')
            rows = connection.execute("""
                SELECT job_id,status FROM urban_asset_analysis_jobs
                WHERE analysis_run_id=%s AND job_id=ANY(%s) ORDER BY job_id
            """, (run_id, ids)).fetchall()
            connection.commit()
            if len(rows) != len(ids):
                raise AreaBatchError('Visual-analysis job membership changed')
            active = True
            pending_ids = [job_id for job_id, status in rows if status == 'pending'][:max_new_attempts]
            connection.execute("""
                UPDATE analysis_runs SET status='running',started_at=COALESCE(started_at,NOW()),
                    processing_metadata=processing_metadata || '{"visual_executing":true}'::jsonb,
                    updated_at=NOW() WHERE run_id=%s
            """, (run_id,))
            connection.commit()
            worker = worker_factory(
                f'urban-visual-{run_id}', adapter_factory(),
                connection_factory=connection_factory, allow_paused_run_id=run_id,
            )
            consecutive_inference_failures = 0
            for job_id in pending_ids:
                stopping = connection.execute("""
                    SELECT COALESCE((processing_metadata->>'visual_stop_requested')::boolean,false)
                    FROM analysis_runs WHERE run_id=%s
                """, (run_id,)).fetchone()[0]
                connection.commit()
                if stopping:
                    break
                result = worker.run_one(job_ids=[job_id])
                if result.status == 'completed':
                    consecutive_inference_failures = 0
                    continue
                if result.status == 'failed' and result.reason_code == 'inference_failure':
                    consecutive_inference_failures += 1
                    if consecutive_inference_failures >= 3:
                        break
                    continue
                if result.status == 'skipped' and result.reason_code in {
                    'imagery_unavailable', 'imagery_duplicate_retrieval',
                }:
                    continue
                break
        finally:
            try:
                connection.rollback()
                if active:
                    counts = dict(connection.execute("""
                        SELECT status,COUNT(*) FROM urban_asset_analysis_jobs
                        WHERE analysis_run_id=%s GROUP BY status
                    """, (run_id,)).fetchall())
                    finished = bool(counts) and not counts.get('pending', 0) and not counts.get('running', 0)
                    status = (
                        'completed' if finished and counts.get('completed', 0) == sum(counts.values())
                        else 'partial' if finished and counts.get('completed', 0)
                        else 'failed' if finished else 'running'
                    )
                    connection.execute("""
                        UPDATE analysis_runs SET status=%s,
                            processing_metadata=processing_metadata || %s::jsonb,
                            completed_at=CASE WHEN %s THEN NOW() ELSE NULL END,updated_at=NOW()
                        WHERE run_id=%s
                    """, (status, json.dumps({'paused': not finished, 'visual_executing': False}),
                          finished, run_id))
                    connection.commit()
            finally:
                connection.rollback()
                connection.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))', (lock_name,))
                connection.commit()
