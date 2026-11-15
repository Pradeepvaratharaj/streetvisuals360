"""Human-confirmed physical identities; never infer identity from camera proximity.

No images are loaded here. Original observations/evidence remain intact.
"""
import json
import math

from database import get_database_connection
from services.ai_observation_service import _PRIMARY_PANORAMA_SQL


def possible_duplicate_pairs(observations):
    """Geometry-only review hints, never physical identities or verified matches.

    Limited to the current review page. Missing evidence produces no suggestion.
    Human visual comparison is required; camera proximity alone is insufficient.
    """
    rays = []
    for item in observations:
        try:
            evidence = item['panorama']
            region = evidence['bounding_region']
            box = region['pixels']
            width = float(region['image_width'])
            fov = float(evidence['field_of_view'])
            heading = float(evidence['heading'])
            pitch = float(evidence['pitch'])
            lon, lat = evidence['camera_location']['coordinates']
            x1, x2 = float(box['x1']), float(box['x2'])
            values = (width, fov, heading, pitch, lon, lat, x1, x2)
            if not all(math.isfinite(v) for v in values):
                continue
            if not (0 <= x1 < x2 <= width and 0 < fov <= 120 and abs(pitch) <= 45):
                continue
            bearing = math.radians(heading) + math.atan(((x1 + x2) / width - 1) * math.tan(math.radians(fov / 2)))
            rays.append((item, evidence, lon, lat, math.sin(bearing), math.cos(bearing)))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
    pairs = []
    for index, (left, a, lon1, lat1, dx1, dy1) in enumerate(rays):
        for right, b, lon2, lat2, dx2, dy2 in rays[index + 1:]:
            if left['asset_type'] != right['asset_type']:
                continue
            if a['panorama_id'] == b['panorama_id']:
                # Two boxes in the SAME source view are left to YOLO NMS.
                if a['heading'] == b['heading'] and a['pitch'] == b['pitch']:
                    continue
                possible = dx1 * dx2 + dy1 * dy2 >= math.cos(math.radians(8))
            else:
                east = math.radians(lon2 - lon1) * 6371000 * math.cos(math.radians((lat1 + lat2) / 2))
                north = math.radians(lat2 - lat1) * 6371000
                cross = dx1 * dy2 - dy1 * dx2
                if not 1 <= math.hypot(east, north) <= 30 or abs(cross) < .26:
                    continue
                first = (east * dy2 - north * dx2) / cross
                second = (east * dy1 - north * dx1) / cross
                possible = 0 < first <= 40 and 0 < second <= 40
            if possible:
                pairs.append([left['observation_id'], right['observation_id']])
    return pairs


def _review_scope(cursor, run_id):
    cursor.execute('SELECT target_street_id,target_type,processing_metadata FROM analysis_runs WHERE run_id=%s', (run_id,))
    run = cursor.fetchone()
    if run and run[1] == 'study_area' and 'area_job_ids' in run[2]:
        return ("metadata->>'analysis_job_id'=ANY(%s)", [[str(value) for value in run[2]['area_job_ids']]],
                "EXISTS (SELECT 1 FROM study_areas area WHERE area.data_source='FARMWISEAI_PROVIDED' AND ST_Covers(area.geometry,observation.geom))", [])
    if not run or not run[0]:
        raise ValueError('Street or area analysis run not found')
    if 'street_job_ids' in run[2]:
        return ("(run_id=%s OR metadata->>'analysis_job_id'=ANY(%s)) AND street_id=%s",
                [run_id, [str(value) for value in run[2]['street_job_ids']], run[0]],
                'street_id=%s', [run[0]])
    return 'run_id=%s AND street_id=%s', [run_id,run[0]], 'street_id=%s', [run[0]]


def review_queue(run_id, *, offset=0, connection_factory=get_database_connection):
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            scope, parameters, group_scope, group_parameters = _review_scope(cursor, run_id)
            # Existing identities from previous runs can be reused, not counted again.
            cursor.execute(f"""
                SELECT DISTINCT canonical_object_id, object_type
                FROM ai_observations AS observation WHERE {group_scope}
                  AND observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                  AND observation.object_type NOT IN ('ac_condenser', 'urban_visual_analysis')
                  AND canonical_object_id IS NOT NULL AND review_status='human_verified'
                ORDER BY canonical_object_id
            """, group_parameters)
            groups = [{"asset_id": row[0], "asset_type": row[1]} for row in cursor.fetchall()]
            cursor.execute("""
                SELECT observation.observation_id, object_type, confidence, review_status,
                       canonical_object_id,
                       jsonb_build_object('panorama_id', panorama.panorama_id,
                           'heading', panorama.heading, 'pitch', panorama.pitch,
                           'field_of_view', panorama.field_of_view,
                           'camera_location', panorama.camera_location,
                           'bounding_region', panorama.bounding_region)
                FROM ai_observations AS observation
            """ + _PRIMARY_PANORAMA_SQL + f"""
                WHERE {scope} AND intelligence_type='urban'
                  AND observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                  AND observation.object_type NOT IN ('ac_condenser', 'urban_visual_analysis')
                  AND (object_type <> 'dustbin' OR confidence > 0.90)
                ORDER BY observation.observation_id LIMIT 201 OFFSET %s
            """, [*parameters, offset])
            rows = cursor.fetchall()
    observations = [dict(zip(
        ("observation_id", "asset_type", "confidence", "review_status", "asset_id", "panorama"), row
    )) for row in rows[:200]]
    return {"observations": observations, "possible_duplicate_pairs": possible_duplicate_pairs(observations),
            "has_more": len(rows) > 200, "offset": offset, "assets": groups}


def confirm_asset_identity(run_id, observation_ids, reviewer, notes, existing_asset_id=None,
                           *, return_to_review=False, connection_factory=get_database_connection):
    ids = sorted(set(observation_ids))
    if not ids or len(ids) > 200 or any(type(value) is not int or value < 1 for value in ids):
        raise ValueError("Select between 1 and 200 valid observations")
    if not notes.strip():
        raise ValueError("Describe the evidence used to confirm this physical asset")
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            # Serialize identities across street and area reviews as well.
            scope, parameters, group_scope, group_parameters = _review_scope(cursor, run_id)
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended('asset-review:identities',0))")
            cursor.execute(f"""
                SELECT observation_id, object_type, canonical_object_id, review_status, confidence
                FROM ai_observations AS observation
                WHERE {scope} AND intelligence_type='urban'
                  AND observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                  AND observation.object_type NOT IN ('ac_condenser', 'urban_visual_analysis')
                  AND observation_id = ANY(%s) ORDER BY observation_id FOR UPDATE
            """, [*parameters, ids])
            rows = cursor.fetchall()
            if len(rows) != len(ids) or len({row[1] for row in rows}) != 1:
                raise ValueError("Select observations of one class from this street run only")
            if return_to_review:
                cursor.execute("""
                    UPDATE ai_observations SET canonical_object_id=NULL, review_status='needs_review',
                        updated_at=NOW(), metadata=jsonb_set(metadata, '{identity_review_history}',
                            COALESCE(metadata->'identity_review_history','[]'::jsonb) ||
                            jsonb_build_array(jsonb_build_object('reviewer',%s::text,'notes',%s::text,
                                'previous_asset_id',canonical_object_id,'action','return_to_review','reviewed_at',NOW())))
                    WHERE observation_id=ANY(%s)
                """, (reviewer, notes.strip(), ids))
                return {"asset_id": None, "observation_ids": ids, "identity_basis": "needs_review"}
            if any(row[3] == 'human_rejected' or (row[1] == 'dustbin' and row[4] <= .90) for row in rows):
                raise ValueError("Rejected or low-confidence dustbin observations cannot be confirmed")
            linked = {row[2] for row in rows if row[2] is not None}
            if len(linked) > 1 or (existing_asset_id and linked and linked != {existing_asset_id}):
                raise ValueError("Already reviewed assets cannot be silently merged or reassigned")
            asset_id = existing_asset_id or next(iter(linked), None)
            if asset_id:
                cursor.execute(f"""
                    SELECT 1 FROM ai_observations AS observation WHERE {group_scope} AND object_type=%s
                      AND observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                      AND observation.object_type NOT IN ('ac_condenser', 'urban_visual_analysis')
                      AND canonical_object_id=%s AND review_status='human_verified' LIMIT 1
                """, [*group_parameters, rows[0][1], asset_id])
                if cursor.fetchone() is None:
                    raise ValueError("Existing asset must be verified on the same street and class")
            else:
                cursor.execute("""
                    INSERT INTO canonical_objects (object_type, metadata)
                    VALUES (%s, %s::jsonb) RETURNING canonical_object_id
                """, (rows[0][1], json.dumps({"identity_basis": "human_review", "location_verified": False})))
                asset_id = cursor.fetchone()[0]
            # Preserve an append-only review history within existing metadata.
            cursor.execute("""
                UPDATE ai_observations
                SET canonical_object_id=%s, review_status='human_verified', updated_at=NOW(),
                    metadata=jsonb_set(metadata, '{identity_review_history}',
                        COALESCE(metadata->'identity_review_history','[]'::jsonb) ||
                        jsonb_build_array(jsonb_build_object('reviewer',%s::text,'notes',%s::text,
                            'asset_id',%s::bigint,'reviewed_at',NOW())))
                WHERE observation_id=ANY(%s)
            """, (asset_id, reviewer, notes.strip(), asset_id, ids))
    return {"asset_id": asset_id, "observation_ids": ids, "identity_basis": "human_review"}
