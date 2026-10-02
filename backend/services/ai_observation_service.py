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
