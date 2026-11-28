import json
from pathlib import Path
from threading import Lock

from database import get_database_connection
from schemas.ai_observations import (
    AIModelCreate,
    AIObservationCreate,
    AnalysisRunCreate,
    AnalysisRunModelCreate,
    AnalysisRunUpdate,
    BuildingObservationCreate,
    CanonicalObjectCreate,
    OCRObservationCreate,
    ObservationEvidenceCreate,
    ReviewStatusUpdate,
    SatelliteObservationCreate,
    UrbanObservationCreate,
)

SUPPORTED_URBAN_ASSET_TYPES = (
    "road_sign",
    "electric_pole",
    "street_light",
    "transformer",
    "dustbin",
    "street_board",
    "tree",
    "government_building",
)

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "002_unified_ai_observation_schema.sql"
)
_schema_ready = False
_schema_lock = Lock()


def ensure_ai_observation_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        migration = MIGRATION_PATH.read_text(encoding="utf-8")
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(migration)
        _schema_ready = True


def _row_dict(cursor, row: tuple | None) -> dict | None:
    if row is None:
        return None
    return {
        description.name: value
        for description, value in zip(cursor.description, row, strict=True)
    }


def _json(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False)


def register_ai_model(payload: AIModelCreate) -> dict:
    ensure_ai_observation_schema()
    values = payload.model_dump()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ai_models (
                    model_name, model_version, provider, model_type, metadata
                ) VALUES (%s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (model_name, model_version, provider)
                DO UPDATE SET
                    model_type = EXCLUDED.model_type,
                    metadata = EXCLUDED.metadata
                RETURNING *
                """,
                (
                    values["model_name"], values["model_version"],
                    values["provider"], values["model_type"],
                    _json(values["metadata"]),
                ),
            )
            return _row_dict(cursor, cursor.fetchone())


def create_analysis_run(payload: AnalysisRunCreate) -> dict:
    ensure_ai_observation_schema()
    values = payload.model_dump()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO analysis_runs (
                    intelligence_type, target_type, target_street_id,
                    target_road_id, target_reference, status, requested_query,
                    requested_language, started_at, completed_at,
                    processing_metadata
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb
                )
                RETURNING *
                """,
                (
                    values["intelligence_type"], values["target_type"],
                    values["target_street_id"], values["target_road_id"],
                    values["target_reference"], values["status"],
                    values["requested_query"], values["requested_language"],
                    values["started_at"], values["completed_at"],
                    _json(values["processing_metadata"]),
                ),
            )
            return _row_dict(cursor, cursor.fetchone())


def update_analysis_run(run_id: int, payload: AnalysisRunUpdate) -> dict | None:
    ensure_ai_observation_schema()
    values = payload.model_dump()
    metadata = (
        _json(values["processing_metadata"])
        if values["processing_metadata"] is not None else None
    )
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE analysis_runs
                SET status = %s,
                    started_at = COALESCE(%s, started_at),
                    completed_at = COALESCE(%s, completed_at),
                    processing_metadata = CASE
                        WHEN %s::jsonb IS NULL THEN processing_metadata
                        ELSE processing_metadata || %s::jsonb
                    END,
                    updated_at = NOW()
                WHERE run_id = %s
                RETURNING *
                """,
                (
                    values["status"], values["started_at"], values["completed_at"],
                    metadata, metadata, run_id,
                ),
            )
            return _row_dict(cursor, cursor.fetchone())


def attach_model_to_run(run_id: int, payload: AnalysisRunModelCreate) -> dict:
    ensure_ai_observation_schema()
    values = payload.model_dump()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO analysis_run_models (
                    run_id, model_id, model_role, inference_metadata
                ) VALUES (%s, %s, %s, %s::jsonb)
                ON CONFLICT (run_id, model_id, model_role)
                DO UPDATE SET inference_metadata = EXCLUDED.inference_metadata
                RETURNING *
                """,
                (
                    run_id, values["model_id"], values["model_role"],
                    _json(values["inference_metadata"]),
                ),
            )
            return _row_dict(cursor, cursor.fetchone())


def create_canonical_object(payload: CanonicalObjectCreate) -> dict:
    ensure_ai_observation_schema()
    values = payload.model_dump()
    geometry = _json(values["geometry"]) if values["geometry"] else None
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO canonical_objects (object_type, geom, metadata)
                VALUES (%s, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), %s::jsonb)
                RETURNING canonical_object_id, object_type,
                    CASE WHEN geom IS NULL THEN NULL ELSE ST_AsGeoJSON(geom)::jsonb END
                        AS geometry,
                    metadata, created_at, updated_at
                """,
                (values["object_type"], geometry, _json(values["metadata"])),
            )
            return _row_dict(cursor, cursor.fetchone())


def _insert_ai_observation(cursor, payload: AIObservationCreate) -> dict:
    values = payload.model_dump()
    cursor.execute(
        """
        INSERT INTO ai_observations (
            run_id, intelligence_type, object_type, object_subtype,
            street_id, road_id, geom, confidence, model_id,
            canonical_object_id, deduplication_key, review_status,
            observed_at, metadata
        )
        SELECT
            run.run_id, %s, %s, %s, %s, %s,
            ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326),
            %s, %s, %s, %s, %s, %s, %s::jsonb
        FROM analysis_runs AS run
        WHERE run.run_id = %s
          AND run.intelligence_type = %s
        RETURNING observation_id, run_id, intelligence_type, object_type,
            object_subtype, street_id, road_id, ST_AsGeoJSON(geom)::jsonb AS geometry,
            confidence, model_id, canonical_object_id, deduplication_key,
            review_status, observed_at, metadata, created_at, updated_at
        """,
        (
            values["intelligence_type"], values["object_type"],
            values["object_subtype"], values["street_id"], values["road_id"],
            _json(values["geometry"]), values["confidence"], values["model_id"],
            values["canonical_object_id"], values["deduplication_key"],
            values["review_status"], values["observed_at"],
            _json(values["metadata"]), values["run_id"],
            values["intelligence_type"],
        ),
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError("Analysis run does not exist or has a different intelligence type")
    return _row_dict(cursor, row)


def create_ai_observation(payload: AIObservationCreate) -> dict:
    ensure_ai_observation_schema()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            return _insert_ai_observation(cursor, payload)


def get_ai_observation(observation_id: int) -> dict | None:
    ensure_ai_observation_schema()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT observation.observation_id, observation.run_id,
                    observation.intelligence_type, observation.object_type,
                    observation.object_subtype, observation.street_id,
                    observation.road_id,
                    ST_AsGeoJSON(observation.geom)::jsonb AS geometry,
                    observation.confidence, observation.model_id,
                    observation.canonical_object_id,
                    observation.deduplication_key, observation.review_status,
                    observation.observed_at, observation.metadata,
                    observation.created_at, observation.updated_at,
                    jsonb_build_object(
                        'model_name', model.model_name,
                        'model_version', model.model_version,
                        'provider', model.provider,
                        'model_type', model.model_type
                    ) AS model,
                    to_jsonb(urban) - 'observation_id' AS urban,
                    to_jsonb(building) - 'observation_id' AS building,
                    to_jsonb(satellite) - 'observation_id' AS satellite,
                    COALESCE((
                        SELECT jsonb_agg(to_jsonb(ocr) ORDER BY ocr.ocr_id)
                        FROM ocr_observations AS ocr
                        WHERE ocr.observation_id = observation.observation_id
                    ), '[]'::jsonb) AS ocr,
                    COALESCE((
                        SELECT jsonb_agg(to_jsonb(evidence) ORDER BY evidence.evidence_id)
                        FROM observation_evidence AS evidence
                        WHERE evidence.observation_id = observation.observation_id
                    ), '[]'::jsonb) AS evidence
                FROM ai_observations AS observation
                JOIN ai_models AS model ON model.model_id = observation.model_id
                LEFT JOIN urban_observations AS urban
                  ON urban.observation_id = observation.observation_id
                LEFT JOIN building_observations AS building
                  ON building.observation_id = observation.observation_id
                LEFT JOIN satellite_observations AS satellite
                  ON satellite.observation_id = observation.observation_id
                WHERE observation.observation_id = %s
                """,
                (observation_id,),
            )
            return _row_dict(cursor, cursor.fetchone())


def _inventory_filter_sql(
    *,
    asset_type: str | None = None,
    run_id: int | None = None,
    model_provider: str | None = None,
    include_archived_yolo: bool = False,
    street_id: str | None = None,
    road_id: int | None = None,
    road_ids: list[int] | None = None,
    search_terms: list[str] | None = None,
    west: float | None = None,
    south: float | None = None,
    east: float | None = None,
    north: float | None = None,
    review_status: str | None = None,
) -> tuple[str, list]:
    bounds = (west, south, east, north)
    supplied_bounds = sum(value is not None for value in bounds)
    if supplied_bounds not in (0, 4):
        raise ValueError("west, south, east and north must be provided together")
    if supplied_bounds == 4:
        if not (-180 <= west < east <= 180):
            raise ValueError("west and east must define a valid longitude range")
        if not (-90 <= south < north <= 90):
            raise ValueError("south and north must define a valid latitude range")
    if asset_type is not None and asset_type not in SUPPORTED_URBAN_ASSET_TYPES:
        raise ValueError("Unsupported urban asset type")
    if run_id is not None and (
        not isinstance(run_id, int) or isinstance(run_id, bool) or run_id < 1
    ):
        raise ValueError("Run ID must be a positive integer")
    if model_provider is not None and model_provider not in {
        "ultralytics",
        "amazon-bedrock",
    }:
        raise ValueError("Unsupported urban asset model provider")
    if road_ids is not None and any(
        not isinstance(value, int) or isinstance(value, bool) or value < 1
        for value in road_ids
    ):
        raise ValueError("Road IDs must be positive integers")
    if search_terms is not None and (
        not isinstance(search_terms, list)
        or len(search_terms) > 5
        or any(
            not isinstance(term, str) or not term.strip() or len(term) > 60
            for term in search_terms
        )
    ):
        raise ValueError("Search terms must contain at most five non-empty terms")

    clauses = [
        "observation.intelligence_type = 'urban'",
        "urban.asset_type = ANY(%s)",
        "(urban.asset_type <> 'dustbin' OR observation.confidence > 0.90)",
    ]
    # An explicit run is a provenance-scoped request and may intentionally open
    # a historical saved set. The general inventory keeps its archival guard.
    if run_id is None:
        if include_archived_yolo:
            clauses.append(
                """(
                    observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                    OR (
                        model.provider = 'ultralytics'
                        AND observation.metadata->>'observation_set' = 'old'
                    )
                )"""
            )
        else:
            clauses.append("observation.metadata->>'observation_set' IS DISTINCT FROM 'old'")
    parameters: list = [list(SUPPORTED_URBAN_ASSET_TYPES)]
    if asset_type is not None:
        clauses.append("urban.asset_type = %s")
        parameters.append(asset_type)
    if run_id is not None:
        clauses.append("observation.run_id = %s")
        parameters.append(run_id)
    if model_provider is not None:
        clauses.append("model.provider = %s")
        parameters.append(model_provider)
    if street_id is not None and road_ids:
        clauses.append(
            "(observation.street_id = %s OR observation.road_id = ANY(%s))"
        )
        parameters.extend([street_id, road_ids])
    elif street_id is not None:
        clauses.append("observation.street_id = %s")
        parameters.append(street_id)
    elif road_ids:
        clauses.append("observation.road_id = ANY(%s)")
        parameters.append(road_ids)
    if road_id is not None:
        clauses.append("observation.road_id = %s")
        parameters.append(road_id)
    for term in search_terms or []:
        clauses.append(
            """
            (
                POSITION(LOWER(%s) IN LOWER(CONCAT_WS(
                    ' ', urban.asset_subtype, urban.condition,
                    urban.attributes::text, observation.metadata::text
                ))) > 0
                OR EXISTS (
                    SELECT 1
                    FROM ocr_observations AS ocr
                    WHERE ocr.observation_id = observation.observation_id
                      AND POSITION(LOWER(%s) IN LOWER(CONCAT_WS(
                          ' ', ocr.text, ocr.normalized_text
                      ))) > 0
                )
            )
            """
        )
        parameters.extend([term.strip(), term.strip()])
    if supplied_bounds == 4:
        clauses.append(
            "ST_Intersects(observation.geom, ST_MakeEnvelope(%s, %s, %s, %s, 4326))"
        )
        parameters.extend([west, south, east, north])
    if review_status is not None:
        clauses.append("observation.review_status = %s")
        parameters.append(review_status)
    return " AND ".join(clauses), parameters


_INVENTORY_FROM_SQL = """
    FROM ai_observations AS observation
    JOIN urban_observations AS urban
      ON urban.observation_id = observation.observation_id
    JOIN ai_models AS model ON model.model_id = observation.model_id
    JOIN analysis_runs AS run ON run.run_id = observation.run_id
    LEFT JOIN canonical_objects AS canonical
      ON canonical.canonical_object_id = observation.canonical_object_id
    LEFT JOIN resolved_streets AS resolved_street
      ON resolved_street.street_id = observation.street_id
     AND resolved_street.entity_type IN ('street', 'road')
     AND LOWER(BTRIM(resolved_street.display_name)) <> 'coimbatore'
    LEFT JOIN roads AS observation_road
      ON observation_road.id = observation.road_id
    LEFT JOIN LATERAL (
        SELECT CASE
          WHEN COUNT(DISTINCT NULLIF(BTRIM(peer.street_name), '')) = 1
            THEN MAX(NULLIF(BTRIM(peer.street_name), ''))
          ELSE NULL
        END AS street_name
        FROM roads AS peer
        WHERE observation_road.logical_street_number IS NOT NULL
          AND peer.logical_street_number = observation_road.logical_street_number
          AND NULLIF(BTRIM(peer.street_name), '') IS NOT NULL
    ) AS corridor_street ON TRUE
    LEFT JOIN LATERAL (
        SELECT street.display_name
        FROM resolved_street_roads AS membership
        JOIN resolved_streets AS street
          ON street.street_id = membership.street_id
        WHERE membership.road_id = observation.road_id
          AND street.entity_type IN ('street', 'road')
          AND LOWER(BTRIM(street.display_name)) <> 'coimbatore'
        ORDER BY
          ST_DistanceSphere(street.resolved_point, observation.geom) NULLS LAST,
          membership.match_score DESC,
          street.resolution_confidence DESC,
          street.updated_at DESC,
          street.street_id
        LIMIT 1
    ) AS mapped_street ON TRUE
"""


def _slim_inventory_from_sql(
    *,
    model_provider: str | None,
    include_archived_yolo: bool,
    verified_unique: bool,
) -> str:
    # Counting only needs the joins that the filters actually reference.
    sql = """
    FROM ai_observations AS observation
    JOIN urban_observations AS urban
      ON urban.observation_id = observation.observation_id
"""
    if model_provider is not None or include_archived_yolo:
        sql += "    JOIN ai_models AS model ON model.model_id = observation.model_id\n"
    return sql


_PRIMARY_PANORAMA_SQL = """
    LEFT JOIN LATERAL (
        SELECT evidence.evidence_id,
               COALESCE(
                   evidence.panorama_id,
                   checkpoint.panorama_id,
                   location_cache.panorama_id
               ) AS panorama_id,
               evidence.checkpoint_sample_id,
               evidence.streetview_location_cache_id,
               CASE
                   WHEN COALESCE(
                       checkpoint.panorama_geometry,
                       location_cache.panorama_geometry
                   ) IS NULL THEN NULL
                   ELSE ST_AsGeoJSON(COALESCE(
                       checkpoint.panorama_geometry,
                       location_cache.panorama_geometry
                   ))::jsonb
               END AS camera_location,
               evidence.heading, evidence.pitch, evidence.field_of_view,
               evidence.bounding_region
        FROM observation_evidence AS evidence
        LEFT JOIN streetview_samples AS checkpoint
          ON checkpoint.id = evidence.checkpoint_sample_id
        LEFT JOIN streetview_location_cache AS location_cache
          ON location_cache.id = evidence.streetview_location_cache_id
        WHERE evidence.observation_id = observation.observation_id
          AND evidence.source_type = 'streetview'
          AND COALESCE(
              evidence.panorama_id,
              checkpoint.panorama_id,
              location_cache.panorama_id
          ) IS NOT NULL
        ORDER BY evidence.evidence_id
        LIMIT 1
    ) AS panorama ON TRUE
"""


def list_urban_asset_observations(
    *,
    asset_type: str | None = None,
    run_id: int | None = None,
    model_provider: str | None = None,
    include_archived_yolo: bool = False,
    street_id: str | None = None,
    road_id: int | None = None,
    road_ids: list[int] | None = None,
    search_terms: list[str] | None = None,
    west: float | None = None,
    south: float | None = None,
    east: float | None = None,
    north: float | None = None,
    review_status: str | None = None,
    limit: int = 200,
    offset: int = 0,
    verified_unique: bool = False,
    include_total: bool = True,
) -> dict:
    where_sql, parameters = _inventory_filter_sql(
        asset_type=asset_type,
        run_id=run_id,
        model_provider=model_provider,
        include_archived_yolo=include_archived_yolo,
        street_id=street_id,
        road_id=road_id,
        road_ids=road_ids,
        search_terms=search_terms,
        west=west,
        south=south,
        east=east,
        north=north,
        review_status=review_status,
    )
    if verified_unique:
        where_sql += " AND observation.review_status = 'human_verified' AND observation.canonical_object_id IS NOT NULL"
        where_sql += " AND EXISTS (SELECT 1 FROM study_areas area WHERE area.data_source='FARMWISEAI_PROVIDED' AND ST_Covers(area.geometry, observation.geom))"
    count_sql = "COUNT(DISTINCT observation.canonical_object_id)" if verified_unique else "COUNT(*)"
    distinct_sql = "DISTINCT ON (observation.canonical_object_id)" if verified_unique else ""
    order_sql = "observation.canonical_object_id, observation.confidence DESC," if verified_unique else ""
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            if include_total:
                cursor.execute(
                    f"SELECT {count_sql} "
                    f"{_slim_inventory_from_sql(model_provider=model_provider, include_archived_yolo=include_archived_yolo, verified_unique=verified_unique)} "
                    f"WHERE {where_sql}",
                    parameters,
                )
                total = int(cursor.fetchone()[0])
            else:
                total = 0
            cursor.execute(
                f"""
                SELECT {distinct_sql} observation.observation_id,
                       urban.asset_type,
                       observation.confidence,
                       observation.street_id,
                       COALESCE(
                           NULLIF(BTRIM(resolved_street.display_name), ''),
                           NULLIF(BTRIM(observation_road.street_name), ''),
                           NULLIF(BTRIM(corridor_street.street_name), ''),
                           NULLIF(BTRIM(mapped_street.display_name), '')
                       ) AS street_name,
                       observation.road_id,
                       COALESCE(
                           panorama.camera_location,
                           ST_AsGeoJSON(observation.geom)::jsonb
                       ) AS observation_location,
                       CASE WHEN canonical.geom IS NULL
                                  OR NOT (canonical.metadata @> '{{"location_verified": true}}'::jsonb)
                            THEN NULL
                            ELSE ST_AsGeoJSON(canonical.geom)::jsonb END
                           AS asset_location,
                       CASE WHEN panorama.camera_location IS NULL
                            THEN 'observation' ELSE 'camera_observation' END
                           AS location_role,
                       jsonb_build_object(
                           'model_id', model.model_id,
                           'model_name', model.model_name,
                           'model_version', model.model_version,
                           'provider', model.provider,
                           'model_type', model.model_type
                       ) AS model,
                       observation.review_status,
                       COALESCE(observation.observed_at, observation.created_at)
                           AS analysis_timestamp,
                       CASE WHEN panorama.evidence_id IS NULL THEN NULL
                            ELSE jsonb_build_object(
                                'evidence_id', panorama.evidence_id,
                                'panorama_id', panorama.panorama_id,
                                'checkpoint_sample_id', panorama.checkpoint_sample_id,
                                'streetview_location_cache_id',
                                    panorama.streetview_location_cache_id,
                                'camera_location', panorama.camera_location,
                                'heading', panorama.heading,
                                'pitch', panorama.pitch,
                                'field_of_view', panorama.field_of_view,
                                'bounding_region', panorama.bounding_region
                            ) END AS panorama
                {_INVENTORY_FROM_SQL}
                {_PRIMARY_PANORAMA_SQL}
                WHERE {where_sql}
                ORDER BY {order_sql} observation.observation_id
                LIMIT %s OFFSET %s
                """,
                [*parameters, limit, offset],
            )
            observations = [
                _row_dict(cursor, row) for row in cursor.fetchall()
            ]
    return {
        "data_source": "SAVED_AI_OBSERVATIONS",
        "is_mock": False,
        "inference_triggered": False,
        "total": total,
        "limit": limit,
        "offset": offset,
        "observations": observations,
    }


def count_urban_asset_observations(
    *,
    run_id: int | None = None,
    model_provider: str | None = None,
    include_archived_yolo: bool = False,
    street_id: str | None = None,
    road_id: int | None = None,
    road_ids: list[int] | None = None,
    west: float | None = None,
    south: float | None = None,
    east: float | None = None,
    north: float | None = None,
    review_status: str | None = None,
    verified_unique: bool = False,
) -> dict:
    where_sql, parameters = _inventory_filter_sql(
        run_id=run_id,
        model_provider=model_provider,
        include_archived_yolo=include_archived_yolo,
        street_id=street_id,
        road_id=road_id,
        road_ids=road_ids,
        west=west,
        south=south,
        east=east,
        north=north,
        review_status=review_status,
    )
    if verified_unique:
        where_sql += " AND observation.review_status = 'human_verified' AND observation.canonical_object_id IS NOT NULL"
        where_sql += " AND EXISTS (SELECT 1 FROM study_areas area WHERE area.data_source='FARMWISEAI_PROVIDED' AND ST_Covers(area.geometry, observation.geom))"
    count_sql = "COUNT(DISTINCT observation.canonical_object_id)" if verified_unique else "COUNT(*)"
    counts = {asset_type: 0 for asset_type in SUPPORTED_URBAN_ASSET_TYPES}
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT urban.asset_type, {count_sql}
                {_slim_inventory_from_sql(model_provider=model_provider, include_archived_yolo=include_archived_yolo, verified_unique=verified_unique)}
                {"LEFT JOIN canonical_objects AS canonical ON canonical.canonical_object_id = observation.canonical_object_id" if verified_unique else ""}
                WHERE {where_sql}
                GROUP BY urban.asset_type
                """,
                parameters,
            )
            for asset_type, count in cursor.fetchall():
                counts[asset_type] = int(count)
    return {
        "data_source": "SAVED_AI_OBSERVATIONS",
        "is_mock": False,
        "inference_triggered": False,
        "total": sum(counts.values()),
        "counts": counts,
    }


def get_urban_asset_observation(
    observation_id: int,
    *,
    include_archived_yolo: bool = False,
) -> dict | None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT observation.observation_id,
                       urban.asset_type,
                       observation.confidence,
                       observation.street_id,
                       COALESCE(
                           NULLIF(BTRIM(resolved_street.display_name), ''),
                           NULLIF(BTRIM(observation_road.street_name), ''),
                           NULLIF(BTRIM(corridor_street.street_name), ''),
                           NULLIF(BTRIM(mapped_street.display_name), '')
                       ) AS street_name,
                       observation.road_id,
                       COALESCE(
                           panorama.camera_location,
                           ST_AsGeoJSON(observation.geom)::jsonb
                       ) AS observation_location,
                       CASE WHEN canonical.geom IS NULL
                                  OR NOT (canonical.metadata @> '{{"location_verified": true}}'::jsonb)
                            THEN NULL
                            ELSE ST_AsGeoJSON(canonical.geom)::jsonb END
                           AS asset_location,
                       CASE WHEN panorama.camera_location IS NULL
                            THEN 'observation' ELSE 'camera_observation' END
                           AS location_role,
                       jsonb_build_object(
                           'model_id', model.model_id,
                           'model_name', model.model_name,
                           'model_version', model.model_version,
                           'provider', model.provider,
                           'model_type', model.model_type
                       ) AS model,
                       observation.review_status,
                       COALESCE(observation.observed_at, observation.created_at)
                           AS analysis_timestamp,
                       CASE WHEN panorama.evidence_id IS NULL THEN NULL
                            ELSE jsonb_build_object(
                                'evidence_id', panorama.evidence_id,
                                'panorama_id', panorama.panorama_id,
                                'checkpoint_sample_id', panorama.checkpoint_sample_id,
                                'streetview_location_cache_id',
                                    panorama.streetview_location_cache_id,
                                'camera_location', panorama.camera_location,
                                'heading', panorama.heading,
                                'pitch', panorama.pitch,
                                'field_of_view', panorama.field_of_view,
                                'bounding_region', panorama.bounding_region
                            ) END AS panorama,
                       urban.asset_subtype,
                       urban.condition,
                       urban.condition_confidence,
                       urban.attributes,
                       observation.metadata AS observation_metadata,
                       jsonb_build_object(
                           'run_id', run.run_id,
                           'status', run.status,
                           'target_type', run.target_type,
                           'target_street_id', run.target_street_id,
                           'target_road_id', run.target_road_id,
                           'target_reference', run.target_reference,
                           'started_at', run.started_at,
                           'completed_at', run.completed_at,
                           'created_at', run.created_at
                       ) AS run,
                       COALESCE((
                           SELECT jsonb_agg(
                               jsonb_build_object(
                                   'evidence_id', evidence.evidence_id,
                                   'source_type', evidence.source_type,
                                   'checkpoint_sample_id',
                                       evidence.checkpoint_sample_id,
                                   'streetview_location_cache_id',
                                       evidence.streetview_location_cache_id,
                                   'panorama_id', COALESCE(
                                       evidence.panorama_id,
                                       checkpoint.panorama_id,
                                       location_cache.panorama_id
                                   ),
                                   'camera_location', CASE
                                       WHEN COALESCE(
                                           checkpoint.panorama_geometry,
                                           location_cache.panorama_geometry
                                       ) IS NULL THEN NULL
                                       ELSE ST_AsGeoJSON(COALESCE(
                                           checkpoint.panorama_geometry,
                                           location_cache.panorama_geometry
                                       ))::jsonb
                                   END,
                                   'heading', evidence.heading,
                                   'pitch', evidence.pitch,
                                   'field_of_view', evidence.field_of_view,
                                   'bounding_region', evidence.bounding_region,
                                   'source_metadata', evidence.source_metadata,
                                   'created_at', evidence.created_at
                               ) ORDER BY evidence.evidence_id
                           )
                           FROM observation_evidence AS evidence
                           LEFT JOIN streetview_samples AS checkpoint
                             ON checkpoint.id = evidence.checkpoint_sample_id
                           LEFT JOIN streetview_location_cache AS location_cache
                             ON location_cache.id = evidence.streetview_location_cache_id
                           WHERE evidence.observation_id = observation.observation_id
                       ), '[]'::jsonb) AS evidence
                {_INVENTORY_FROM_SQL}
                {_PRIMARY_PANORAMA_SQL}
                WHERE observation.observation_id = %s
                  AND observation.intelligence_type = 'urban'
                  AND (
                      observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                      OR (
                          %s
                          AND model.provider = 'ultralytics'
                          AND observation.metadata->>'observation_set' = 'old'
                      )
                  )
                  AND urban.asset_type = ANY(%s)
                """,
                (
                    observation_id,
                    include_archived_yolo,
                    list(SUPPORTED_URBAN_ASSET_TYPES),
                ),
            )
            return _row_dict(cursor, cursor.fetchone())


def list_building_observations(
    street_id: str | None = None,
    *,
    run_id: int | None = None,
    area_run_id: int | None = None,
    study_area: bool = False,
    limit: int = 500,
    offset: int = 0,
) -> dict:
    if area_run_id is not None and (
        street_id is not None or run_id is not None or study_area
    ):
        raise ValueError(
            "area_run_id cannot be combined with street_id, run_id, or study_area"
        )
    if study_area and (street_id is not None or run_id is not None):
        raise ValueError("study_area cannot be combined with street_id or run_id")
    if street_id is None and area_run_id is None and not study_area:
        raise ValueError("street_id or area_run_id is required")
    if street_id is not None and not street_id.strip():
        raise ValueError("street_id cannot be empty")
    if not 1 <= limit <= 1000 or offset < 0:
        raise ValueError("limit or offset is invalid")
    clauses = [
        "observation.intelligence_type = 'building'",
        "observation.metadata->>'observation_set' IS DISTINCT FROM 'old'",
    ]
    parameters: list = []
    if area_run_id is not None:
        if area_run_id < 1:
            raise ValueError("area_run_id must be a positive integer")
        clauses.append(
            """EXISTS (
                   SELECT 1 FROM analysis_runs AS area_run
                   WHERE area_run.run_id = %s
                     AND area_run.target_type = 'study_area'
                     AND area_run.intelligence_type = 'building'
               )"""
        )
        parameters.append(area_run_id)
        clauses.append(
            """(
                   observation.run_id = %s
                   OR observation.metadata->>'analysis_job_id' = ANY (
                       SELECT jsonb_array_elements_text(
                           processing_metadata->'area_job_ids'
                       )
                       FROM analysis_runs
                       WHERE run_id = %s
                         AND target_type = 'study_area'
                         AND intelligence_type = 'building'
                   )
               )"""
        )
        parameters.extend((area_run_id, area_run_id))
    elif study_area:
        clauses.append(
            """EXISTS (
                   SELECT 1 FROM study_areas AS area
                   WHERE area.data_source = 'FARMWISEAI_PROVIDED'
                     AND ST_Covers(area.geometry, observation.geom)
               )"""
        )
    else:
        clauses.append("observation.street_id = %s")
        parameters.append(street_id)
    clauses.append(
        "NOT COALESCE(observation.metadata @> '{\"retired\": true}'::jsonb, FALSE)"
    )
    if run_id is not None:
        if run_id < 1:
            raise ValueError("run_id must be a positive integer")
        clauses.append("observation.run_id = %s")
        parameters.append(run_id)
    where_sql = " AND ".join(clauses)
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT COUNT(*)::int
                FROM ai_observations AS observation
                WHERE {where_sql}
                """,
                parameters,
            )
            total = int(cursor.fetchone()[0])
            cursor.execute(
                f"""
                SELECT observation.observation_id, observation.run_id,
                       observation.street_id, observation.road_id,
                       observation.object_subtype AS building_use,
                       observation.confidence, observation.review_status,
                       COALESCE(observation.observed_at, observation.created_at)
                           AS analysis_timestamp,
                       COALESCE(
                           panorama.camera_location,
                           ST_AsGeoJSON(observation.geom)::jsonb
                       ) AS observation_location,
                       building.visible_floors, building.commercial_activity,
                       building.building_condition, building.frontage_type,
                       building.use_confidence, building.floor_confidence,
                       building.condition_confidence, building.attributes,
                       observation.metadata AS observation_metadata,
                       jsonb_build_object(
                           'model_id', model.model_id,
                           'model_name', model.model_name,
                           'model_version', model.model_version,
                           'provider', model.provider,
                           'model_type', model.model_type
                       ) AS model,
                       CASE WHEN panorama.evidence_id IS NULL THEN NULL
                            ELSE jsonb_build_object(
                                'evidence_id', panorama.evidence_id,
                                'panorama_id', panorama.panorama_id,
                                'checkpoint_sample_id', panorama.checkpoint_sample_id,
                                'camera_location', panorama.camera_location,
                                'heading', panorama.heading,
                                'pitch', panorama.pitch,
                                'field_of_view', panorama.field_of_view,
                                'bounding_region', panorama.bounding_region
                            ) END AS panorama,
                       run.status AS run_status,
                       run.target_reference AS run_target_reference
                FROM ai_observations AS observation
                JOIN building_observations AS building
                  ON building.observation_id = observation.observation_id
                JOIN ai_models AS model ON model.model_id = observation.model_id
                JOIN analysis_runs AS run ON run.run_id = observation.run_id
                LEFT JOIN LATERAL (
                    SELECT evidence.evidence_id,
                           COALESCE(
                               evidence.panorama_id,
                               checkpoint.panorama_id,
                               location_cache.panorama_id
                           ) AS panorama_id,
                           evidence.checkpoint_sample_id,
                           CASE
                               WHEN COALESCE(
                                   checkpoint.panorama_geometry,
                                   location_cache.panorama_geometry
                               ) IS NULL THEN NULL
                               ELSE ST_AsGeoJSON(COALESCE(
                                   checkpoint.panorama_geometry,
                                   location_cache.panorama_geometry
                               ))::jsonb
                           END AS camera_location,
                           evidence.heading, evidence.pitch,
                           evidence.field_of_view, evidence.bounding_region
                    FROM observation_evidence AS evidence
                    LEFT JOIN streetview_samples AS checkpoint
                      ON checkpoint.id = evidence.checkpoint_sample_id
                    LEFT JOIN streetview_location_cache AS location_cache
                      ON location_cache.id = evidence.streetview_location_cache_id
                    WHERE evidence.observation_id = observation.observation_id
                      AND evidence.source_type = 'streetview'
                    ORDER BY evidence.evidence_id
                    LIMIT 1
                ) AS panorama ON TRUE
                WHERE {where_sql}
                ORDER BY observation.observation_id
                LIMIT %s OFFSET %s
                """,
                [*parameters, limit, offset],
            )
            observations = [
                _row_dict(cursor, row) for row in cursor.fetchall()
            ]
    return {
        "data_source": "SAVED_AI_OBSERVATIONS",
        "is_mock": False,
        "inference_triggered": False,
        "total": total,
        "limit": limit,
        "offset": offset,
        "observations": observations,
    }


def create_ai_observations_batch(payloads: list[AIObservationCreate]) -> list[dict]:
    ensure_ai_observation_schema()
    if not payloads:
        return []
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            return [_insert_ai_observation(cursor, payload) for payload in payloads]


def create_urban_observation(payload: UrbanObservationCreate) -> dict:
    ensure_ai_observation_schema()
    if payload.observation.intelligence_type != "urban":
        raise ValueError("Urban detail requires an urban observation")
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            observation = _insert_ai_observation(cursor, payload.observation)
            cursor.execute(
                """
                INSERT INTO urban_observations (
                    observation_id, asset_type, asset_subtype, condition,
                    condition_confidence, attributes
                ) VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                RETURNING *
                """,
                (
                    observation["observation_id"], payload.asset_type,
                    payload.asset_subtype, payload.condition,
                    payload.condition_confidence, _json(payload.attributes),
                ),
            )
            return {"observation": observation, "urban": _row_dict(cursor, cursor.fetchone())}


def create_building_observation(payload: BuildingObservationCreate) -> dict:
    ensure_ai_observation_schema()
    if payload.observation.intelligence_type != "building":
        raise ValueError("Building detail requires a building observation")
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            observation = _insert_ai_observation(cursor, payload.observation)
            cursor.execute(
                """
                INSERT INTO building_observations (
                    observation_id, building_use, visible_floors,
                    commercial_activity, building_condition, frontage_type,
                    use_confidence, floor_confidence, condition_confidence,
                    attributes
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING *
                """,
                (
                    observation["observation_id"], payload.building_use,
                    payload.visible_floors, payload.commercial_activity,
                    payload.building_condition, payload.frontage_type,
                    payload.use_confidence, payload.floor_confidence,
                    payload.condition_confidence, _json(payload.attributes),
                ),
            )
            return {
                "observation": observation,
                "building": _row_dict(cursor, cursor.fetchone()),
            }


def create_satellite_observation(payload: SatelliteObservationCreate) -> dict:
    ensure_ai_observation_schema()
    if payload.observation.intelligence_type != "satellite":
        raise ValueError("Satellite detail requires a satellite observation")
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            observation = _insert_ai_observation(cursor, payload.observation)
            cursor.execute(
                """
                INSERT INTO satellite_observations (
                    observation_id, analysis_type, class_name,
                    class_confidence, area_m2, source_date, attributes
                ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING *
                """,
                (
                    observation["observation_id"], payload.analysis_type,
                    payload.class_name, payload.class_confidence,
                    payload.area_m2, payload.source_date, _json(payload.attributes),
                ),
            )
            return {
                "observation": observation,
                "satellite": _row_dict(cursor, cursor.fetchone()),
            }


def create_ocr_observation(payload: OCRObservationCreate) -> dict:
    ensure_ai_observation_schema()
    values = payload.model_dump()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ocr_observations (
                    observation_id, text, normalized_text, language,
                    ocr_confidence, bounding_region, model_id, metadata
                ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb)
                RETURNING *
                """,
                (
                    values["observation_id"], values["text"],
                    values["normalized_text"], values["language"],
                    values["ocr_confidence"],
                    _json(values["bounding_region"]) if values["bounding_region"] else None,
                    values["model_id"], _json(values["metadata"]),
                ),
            )
            return _row_dict(cursor, cursor.fetchone())


def attach_observation_evidence(payload: ObservationEvidenceCreate) -> dict:
    ensure_ai_observation_schema()
    values = payload.model_dump()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO observation_evidence (
                    observation_id, source_type, checkpoint_sample_id,
                    streetview_location_cache_id, panorama_id, heading, pitch,
                    field_of_view, bounding_region, source_metadata
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                RETURNING *
                """,
                (
                    values["observation_id"], values["source_type"],
                    values["checkpoint_sample_id"],
                    values["streetview_location_cache_id"], values["panorama_id"],
                    values["heading"], values["pitch"], values["field_of_view"],
                    _json(values["bounding_region"]) if values["bounding_region"] else None,
                    _json(values["source_metadata"]),
                ),
            )
            return _row_dict(cursor, cursor.fetchone())


def update_observation_review_status(
    observation_id: int,
    payload: ReviewStatusUpdate,
) -> dict | None:
    ensure_ai_observation_schema()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE ai_observations
                SET review_status = %s,
                    metadata = CASE
                        WHEN %s::jsonb IS NULL THEN metadata
                        ELSE metadata || %s::jsonb
                    END,
                    updated_at = NOW()
                WHERE observation_id = %s
                RETURNING observation_id, review_status, metadata, updated_at
                """,
                (
                    payload.review_status,
                    _json(payload.metadata) if payload.metadata is not None else None,
                    _json(payload.metadata) if payload.metadata is not None else None,
                    observation_id,
                ),
            )
            return _row_dict(cursor, cursor.fetchone())
