import hashlib
import json
import math
from collections import Counter
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable
from uuid import uuid4

from database import get_database_connection
from schemas.urban_asset_analysis import (
    AuthorizedImage,
    AuthorizedImageRequest,
    BatchWorkerResult,
    CameraLocation,
    UrbanAssetJobClaim,
    UrbanAssetJobCreate,
)
from services.authorized_imagery_service import (
    AuthorizedImageryAdapter,
    ImageryAuthorizationError,
    ImageryTemporaryError,
    ImageryUnavailableError,
    validate_imagery_authorization,
)
from services.urban_asset_inference_service import (
    EXPECTED_CLASSES,
    UrbanAssetInferenceError,
    get_urban_asset_inference_service,
)
from services.nova_lite_inference_service import (
    NOVA_LITE_CONFIG_VERSION,
    NOVA_LITE_MODEL_NAME,
    NOVA_LITE_PROVIDER,
    NovaLiteSettings,
    get_nova_lite_inference_service,
)


ConnectionFactory = Callable[[], Any]
SUPPORTED_CLASSES = frozenset(EXPECTED_CLASSES.values())


class AnalysisJobError(RuntimeError):
    pass


class AnalysisJobLeaseLost(AnalysisJobError):
    pass


class AnalysisJobValidationError(AnalysisJobError):
    pass


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _row_dict(cursor, row: tuple | None) -> dict | None:
    if row is None:
        return None
    return {
        description.name: value
        for description, value in zip(cursor.description, row, strict=True)
    }


def normalize_identity_number(value: float) -> str:
    decimal = Decimal(str(value)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    normalized = format(decimal, "f").rstrip("0").rstrip(".")
    return normalized if normalized not in {"", "-0"} else "0"


def canonical_job_identity(payload: UrbanAssetJobCreate) -> dict[str, str]:
    return {
        "confidence_threshold": normalize_identity_number(payload.confidence_threshold),
        "field_of_view": normalize_identity_number(payload.field_of_view),
        "heading": normalize_identity_number(payload.heading),
        "inference_config_version": payload.inference_config_version.strip(),
        "model_sha256": payload.model_sha256.lower(),
        "model_version": payload.model_version.strip(),
        "pitch": normalize_identity_number(payload.pitch),
        "source_image_identifier": payload.source_image_identifier.strip(),
        "source_provider": payload.source_provider.strip().lower(),
        "view_identifier": payload.view_identifier.strip(),
    }


def build_job_idempotency_key(payload: UrbanAssetJobCreate) -> str:
    canonical = _json(canonical_job_identity(payload))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def create_or_get_analysis_job(
    payload: UrbanAssetJobCreate,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> tuple[dict, bool]:
    """Create a pending job or return the existing job with the same stable key."""
    key = build_job_idempotency_key(payload)
    values = payload.model_dump()
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT run.intelligence_type,
                       model.model_version,
                       model.metadata ->> 'artifact_sha256' AS artifact_sha256,
                       EXISTS (
                           SELECT 1 FROM study_areas AS area
                           WHERE area.data_source = 'FARMWISEAI_PROVIDED'
                             AND ST_Covers(
                                 area.geometry,
                                 ST_SetSRID(ST_MakePoint(%s, %s), 4326)
                             )
                       ) AS within_official_study_area,
                       ST_Distance(
                           ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                           road.geometry::geography
                       ) AS camera_road_distance_m,
                       CASE
                           WHEN %s::text IS NULL THEN TRUE
                           ELSE EXISTS (
                               SELECT 1 FROM resolved_street_roads AS link
                               WHERE link.street_id = %s AND link.road_id = road.id
                           )
                       END AS valid_street_road_link
                FROM analysis_runs AS run
                JOIN ai_models AS model ON model.model_id = %s
                JOIN roads AS road ON road.id = %s
                WHERE run.run_id = %s
                """,
                (
                    values["camera_location"]["longitude"],
                    values["camera_location"]["latitude"],
                    values["camera_location"]["longitude"],
                    values["camera_location"]["latitude"],
                    values["street_id"], values["street_id"],
                    values["model_id"], values["road_id"],
                    values["analysis_run_id"],
                ),
            )
            provenance = cursor.fetchone()
            if provenance is None:
                raise AnalysisJobValidationError(
                    "Analysis run, model or road does not exist"
                )
            if provenance[0] != "urban":
                raise AnalysisJobValidationError("Analysis run must be urban")
            if provenance[1] != values["model_version"]:
                raise AnalysisJobValidationError("Registered model version mismatch")
            if provenance[2] != values["model_sha256"]:
                raise AnalysisJobValidationError("Registered model checksum mismatch")
            if not provenance[3]:
                raise AnalysisJobValidationError(
                    "Camera location is outside the official study area"
                )
            if provenance[4] is None or float(provenance[4]) > 30:
                raise AnalysisJobValidationError(
                    "Camera location is not associated with the requested road"
                )
            if not provenance[5]:
                raise AnalysisJobValidationError("Street and road association mismatch")
            cursor.execute(
                """
                INSERT INTO urban_asset_analysis_jobs (
                    idempotency_key, analysis_run_id, model_id,
                    checkpoint_sample_id, source_provider,
                    source_image_identifier, view_identifier, camera_geometry,
                    heading, pitch, field_of_view, model_version, model_sha256,
                    inference_config_version, confidence_threshold, road_id,
                    street_id, source_authorization_reference, source_metadata
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb
                )
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING job_id, idempotency_key, status, attempt_count,
                    created_at, updated_at
                """,
                (
                    key, values["analysis_run_id"], values["model_id"],
                    values["checkpoint_sample_id"],
                    values["source_provider"].strip(),
                    values["source_image_identifier"].strip(),
                    values["view_identifier"].strip(),
                    values["camera_location"]["longitude"],
                    values["camera_location"]["latitude"],
                    values["heading"], values["pitch"], values["field_of_view"],
                    values["model_version"].strip(), values["model_sha256"],
                    values["inference_config_version"].strip(),
                    values["confidence_threshold"], values["road_id"],
                    values["street_id"], values["source_authorization_reference"],
                    _json(values["source_metadata"]),
                ),
            )
            row = cursor.fetchone()
            created = row is not None
            if row is None:
                cursor.execute(
                    """
                    SELECT job_id, idempotency_key, status, attempt_count,
                           created_at, updated_at
                    FROM urban_asset_analysis_jobs
                    WHERE idempotency_key = %s
                    """,
                    (key,),
                )
                row = cursor.fetchone()
            if row is None:
                raise AnalysisJobError("The analysis job could not be created or retrieved")
            return _row_dict(cursor, row), created


def claim_next_analysis_job(
    worker_id: str,
    *,
    lease_seconds: int = 300,
    connection_factory: ConnectionFactory = get_database_connection,
    job_ids: list[int] | None = None,
) -> UrbanAssetJobClaim | None:
    if not worker_id.strip():
        raise ValueError("worker_id is required")
    if not 30 <= lease_seconds <= 3600:
        raise ValueError("lease_seconds must be between 30 and 3600")
    lease_token = str(uuid4())
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH candidate AS (
                    SELECT job_id
                    FROM urban_asset_analysis_jobs
                    WHERE (status = 'pending'
                       OR (status = 'running' AND lease_expires_at <= NOW()))
                      AND (%s::bigint[] IS NULL OR job_id=ANY(%s::bigint[]))
                      AND NOT EXISTS (
                          SELECT 1 FROM analysis_runs area_run
                          WHERE area_run.run_id=urban_asset_analysis_jobs.analysis_run_id
                            AND area_run.target_type='study_area'
                            AND area_run.processing_metadata @> '{"paused": true}'::jsonb
                      )
                    ORDER BY CASE WHEN status = 'running' THEN 0 ELSE 1 END, job_id
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE urban_asset_analysis_jobs AS job
                SET status = 'running',
                    attempt_count = job.attempt_count + 1,
                    lease_owner = %s,
                    lease_token = %s::uuid,
                    lease_generation = job.lease_generation + 1,
                    lease_expires_at = NOW() + (%s * INTERVAL '1 second'),
                    started_at = COALESCE(job.started_at, NOW()),
                    failure_reason = NULL,
                    updated_at = NOW()
                FROM candidate
                WHERE job.job_id = candidate.job_id
                RETURNING job.job_id, job.idempotency_key,
                    job.analysis_run_id, job.model_id, job.checkpoint_sample_id,
                    job.source_provider, job.source_image_identifier,
                    job.view_identifier,
                    ST_Y(job.camera_geometry) AS camera_latitude,
                    ST_X(job.camera_geometry) AS camera_longitude,
                    job.heading, job.pitch, job.field_of_view,
                    job.model_version, job.model_sha256,
                    job.inference_config_version, job.confidence_threshold,
                    job.road_id, job.street_id,
                    job.source_authorization_reference, job.source_metadata,
                    job.attempt_count, job.lease_owner,
                    job.lease_token::text AS lease_token,
                    job.lease_generation, job.lease_expires_at
                """,
                (job_ids, job_ids, worker_id.strip(), lease_token, lease_seconds),
            )
            row = _row_dict(cursor, cursor.fetchone())
    if row is None:
        return None
    row["camera_location"] = {
        "latitude": row.pop("camera_latitude"),
        "longitude": row.pop("camera_longitude"),
    }
    return UrbanAssetJobClaim(**row)


def renew_analysis_job_lease(
    claim: UrbanAssetJobClaim,
    *,
    lease_seconds: int = 300,
    connection_factory: ConnectionFactory = get_database_connection,
) -> datetime:
    if not 30 <= lease_seconds <= 3600:
        raise ValueError("lease_seconds must be between 30 and 3600")
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE urban_asset_analysis_jobs
                SET lease_expires_at = NOW() + (%s * INTERVAL '1 second'),
                    updated_at = NOW()
                WHERE job_id = %s AND status = 'running'
                  AND lease_owner = %s AND lease_token = %s::uuid
                  AND lease_generation = %s AND lease_expires_at > NOW()
                RETURNING lease_expires_at
                """,
                (
                    lease_seconds, claim.job_id, claim.lease_owner,
                    claim.lease_token, claim.lease_generation,
                ),
            )
            row = cursor.fetchone()
            if row is None:
                raise AnalysisJobLeaseLost("The job lease is no longer owned by this worker")
            return row[0]


def _finish_claimed_job(
    claim: UrbanAssetJobClaim,
    *,
    status: str,
    reason: str,
    connection_factory: ConnectionFactory,
) -> None:
    reason_column = "skip_reason" if status == "skipped" else "failure_reason"
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                UPDATE urban_asset_analysis_jobs
                SET status = %s, {reason_column} = %s,
                    lease_owner = NULL, lease_token = NULL,
                    lease_expires_at = NULL, updated_at = NOW()
                WHERE job_id = %s AND status = 'running'
                  AND lease_owner = %s AND lease_token = %s::uuid
                  AND lease_generation = %s AND lease_expires_at > NOW()
                RETURNING job_id
                """,
                (
                    status, reason, claim.job_id, claim.lease_owner,
                    claim.lease_token, claim.lease_generation,
                ),
            )
            if cursor.fetchone() is None:
                raise AnalysisJobLeaseLost("The job lease is no longer owned by this worker")


def mark_analysis_job_failed(
    claim: UrbanAssetJobClaim,
    reason_code: str,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> None:
    _finish_claimed_job(
        claim, status="failed", reason=reason_code,
        connection_factory=connection_factory,
    )


def mark_analysis_job_skipped(
    claim: UrbanAssetJobClaim,
    reason_code: str,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> None:
    _finish_claimed_job(
        claim, status="skipped", reason=reason_code,
        connection_factory=connection_factory,
    )


def retry_failed_analysis_job(
    job_id: int,
    *,
    approved_by: str,
    reason: str,
    connection_factory: ConnectionFactory = get_database_connection,
) -> dict:
    if not approved_by.strip() or not reason.strip():
        raise ValueError("approved_by and reason are required")
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE urban_asset_analysis_jobs
                SET status = 'pending', failure_reason = NULL,
                    retry_approved_by = %s, retry_reason = %s,
                    last_retried_at = NOW(), updated_at = NOW()
                WHERE job_id = %s AND status = 'failed'
                RETURNING job_id, status, attempt_count, retry_approved_by,
                          retry_reason, last_retried_at
                """,
                (approved_by.strip(), reason.strip(), job_id),
            )
            row = _row_dict(cursor, cursor.fetchone())
            if row is None:
                raise AnalysisJobValidationError("Only a failed job can be retried")
            return row


def _distance_m(first: CameraLocation, second: CameraLocation) -> float:
    radius = 6371008.8
    lat_a = math.radians(first.latitude)
    lat_b = math.radians(second.latitude)
    delta_lat = math.radians(second.latitude - first.latitude)
    delta_lng = math.radians(second.longitude - first.longitude)
    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lng / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def validate_authorized_image_for_job(
    claim: UrbanAssetJobClaim,
    image: AuthorizedImage,
    *,
    max_camera_offset_m: float = 5.0,
) -> None:
    validate_imagery_authorization(
        image.authorization,
        expected_reference=claim.source_authorization_reference,
        expected_provider=claim.source_provider,
    )
    identity_pairs = (
        ("provider", claim.source_provider, image.source_provider),
        ("source image", claim.source_image_identifier, image.source_image_identifier),
        ("view", claim.view_identifier, image.view_identifier),
    )
    for label, expected, actual in identity_pairs:
        if expected != actual:
            raise AnalysisJobValidationError(f"Authorized imagery {label} mismatch")
    if _distance_m(claim.camera_location, image.camera_location) > max_camera_offset_m:
        raise AnalysisJobValidationError("Authorized imagery camera location mismatch")
    if any(
        abs(expected - actual) > 0.000001
        for expected, actual in (
            (claim.heading, image.heading),
            (claim.pitch, image.pitch),
            (claim.field_of_view, image.field_of_view),
        )
    ):
        raise AnalysisJobValidationError("Authorized imagery orientation mismatch")


def _validate_inference_result(
    claim: UrbanAssetJobClaim,
    image: AuthorizedImage,
    result: dict,
    *,
    primary_model: bool = True,
) -> None:
    if result.get("status") != "success" or result.get("persisted") is not False:
        raise AnalysisJobValidationError("Inference result status is invalid")
    model = result.get("model") or {}
    if primary_model:
        if model.get("version") != claim.model_version:
            raise AnalysisJobValidationError("Inference model version does not match the job")
        if model.get("artifact_sha256") != claim.model_sha256:
            raise AnalysisJobValidationError("Inference model checksum does not match the job")
    elif (
        model.get("name") != NOVA_LITE_MODEL_NAME
        or model.get("provider") != NOVA_LITE_PROVIDER
        or not isinstance(model.get("version"), str)
        or not model["version"].strip()
        or model.get("artifact_sha256") is not None
    ):
        raise AnalysisJobValidationError("Nova Lite model provenance is invalid")
    result_image = result.get("image") or {}
    if result_image.get("width") != image.width or result_image.get("height") != image.height:
        raise AnalysisJobValidationError("Inference image dimensions do not match the source")
    image_sha256 = result_image.get("sha256")
    if not isinstance(image_sha256, str) or len(image_sha256) != 64:
        raise AnalysisJobValidationError("Inference image hash is missing or invalid")
    if image_sha256.lower() != hashlib.sha256(image.pixels).hexdigest():
        raise AnalysisJobValidationError("Inference image hash does not match the source")
    for detection in result.get("detections", []):
        if detection.get("model_class") not in SUPPORTED_CLASSES:
            raise AnalysisJobValidationError("Inference returned an unsupported asset class")
        if detection.get("class_id") not in EXPECTED_CLASSES:
            raise AnalysisJobValidationError("Inference returned an unsupported class ID")
        if EXPECTED_CLASSES[detection["class_id"]] != detection["model_class"]:
            raise AnalysisJobValidationError("Inference class ID and name do not match")
        confidence = detection.get("confidence")
        if (
            not isinstance(confidence, (float, int))
            or not math.isfinite(confidence)
            or not 0 <= confidence <= 1
        ):
            raise AnalysisJobValidationError("Inference confidence is invalid")
        pixel_box = detection.get("bbox_pixels")
        normalized_box = detection.get("bbox_normalized")
        for label, box, maximum_x, maximum_y in (
            ("pixel", pixel_box, image.width, image.height),
            ("normalized", normalized_box, 1.0, 1.0),
        ):
            if not isinstance(box, dict) or set(box) != {"x1", "y1", "x2", "y2"}:
                raise AnalysisJobValidationError(f"Inference {label} bounding box is invalid")
            coordinates = [box[name] for name in ("x1", "y1", "x2", "y2")]
            if any(
                not isinstance(value, (float, int)) or not math.isfinite(value)
                for value in coordinates
            ):
                raise AnalysisJobValidationError(f"Inference {label} bounding box is invalid")
            x1, y1, x2, y2 = coordinates
            if not (0 <= x1 < x2 <= maximum_x and 0 <= y1 < y2 <= maximum_y):
                raise AnalysisJobValidationError(f"Inference {label} bounding box is invalid")


def _detection_key(job_key: str, index: int, detection: dict) -> str:
    identity = {
        "bbox_normalized": detection["bbox_normalized"],
        "class_id": detection["class_id"],
        "detection_index": index,
        "job_key": job_key,
    }
    return hashlib.sha256(_json(identity).encode("utf-8")).hexdigest()


def register_analysis_model(
    cursor,
    *,
    run_id: int,
    name: str,
    version: str,
    provider: str,
    model_type: str,
    metadata: dict,
    role: str,
) -> int:
    cursor.execute(
        """
        INSERT INTO ai_models (
            model_name, model_version, provider, model_type, metadata
        ) VALUES (%s, %s, %s, %s, %s::jsonb)
        ON CONFLICT (model_name, model_version, provider)
        DO UPDATE SET model_type = EXCLUDED.model_type,
                      metadata = EXCLUDED.metadata
        RETURNING model_id
        """,
        (name, version, provider, model_type, _json(metadata)),
    )
    model_id = cursor.fetchone()[0]
    cursor.execute(
        """
        INSERT INTO analysis_run_models (
            run_id, model_id, model_role, inference_metadata
        ) VALUES (%s, %s, %s, %s::jsonb)
        ON CONFLICT (run_id, model_id, model_role)
        DO UPDATE SET inference_metadata = EXCLUDED.inference_metadata
        """,
        (run_id, model_id, role, _json(metadata)),
    )
    return model_id


def ingest_completed_analysis_job(
    claim: UrbanAssetJobClaim,
    image: AuthorizedImage,
    inference_result: dict | None,
    *,
    additional_inference_results: list[dict] | None = None,
    connection_factory: ConnectionFactory = get_database_connection,
) -> list[int]:
    """Atomically persist all detections and fence completion to the active lease."""
    validate_authorized_image_for_job(claim, image)
    results = (
        ([inference_result] if inference_result is not None else [])
        + (additional_inference_results or [])
    )
    if not results:
        raise AnalysisJobValidationError("At least one inference result is required")
    model_identities: set[tuple[str, str, str]] = set()
    for index, result in enumerate(results):
        is_primary_result = inference_result is not None and index == 0
        _validate_inference_result(
            claim, image, result, primary_model=is_primary_result
        )
        model = result["model"]
        identity = (
            model.get("name", ""),
            model.get("version", ""),
            model.get("provider", "ultralytics" if index == 0 else ""),
        )
        if identity in model_identities:
            raise AnalysisJobValidationError("Duplicate inference model result")
        model_identities.add(identity)
    image_info = results[0]["image"]
    if any(result["image"].get("sha256") != image_info["sha256"] for result in results):
        raise AnalysisJobValidationError("Inference models did not analyze the same image")
    evidence_source_metadata = {
        "source_provider": image.source_provider,
        "source_image_identifier": image.source_image_identifier,
        "view_identifier": image.view_identifier,
        "authorization_reference": image.authorization.reference,
        "access_mechanism": image.authorization.access_mechanism,
        "authorization_restrictions": image.authorization.restrictions,
        "captured_at": image.captured_at.isoformat() if image.captured_at else None,
        "image_sha256": image_info["sha256"],
    }
    observation_ids: list[int] = []
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT job.job_id, run.intelligence_type, model.model_version
                FROM urban_asset_analysis_jobs AS job
                JOIN analysis_runs AS run ON run.run_id = job.analysis_run_id
                JOIN ai_models AS model ON model.model_id = job.model_id
                WHERE job.job_id = %s AND job.status = 'running'
                  AND job.lease_owner = %s AND job.lease_token = %s::uuid
                  AND job.lease_generation = %s AND job.lease_expires_at > NOW()
                FOR UPDATE
                """,
                (
                    claim.job_id, claim.lease_owner,
                    claim.lease_token, claim.lease_generation,
                ),
            )
            locked_job = cursor.fetchone()
            if locked_job is None:
                raise AnalysisJobLeaseLost("The job lease is no longer owned by this worker")
            if locked_job[1] != "urban" or locked_job[2] != claim.model_version:
                raise AnalysisJobValidationError(
                    "The analysis run or registered model does not match the job"
                )

            result_metadata = {"image_sha256": image_info["sha256"], "models": {}}
            for model_index, result in enumerate(results):
                model = result["model"]
                provider = model.get(
                    "provider", "ultralytics" if model_index == 0 else ""
                )
                if inference_result is not None and model_index == 0:
                    model_id = claim.model_id
                else:
                    cursor.execute(
                        """
                        SELECT model.model_id
                        FROM ai_models AS model
                        JOIN analysis_run_models AS linked
                          ON linked.model_id = model.model_id
                        WHERE linked.run_id = %s
                          AND model.model_name = %s
                          AND model.model_version = %s
                          AND model.provider = %s
                        """,
                        (
                            claim.analysis_run_id, model["name"],
                            model["version"], provider,
                        ),
                    )
                    registered = cursor.fetchone()
                    if registered is None:
                        raise AnalysisJobValidationError(
                            "Inference model is not registered on the analysis run"
                        )
                    model_id = registered[0]
                detections = result["detections"]
                for index, detection in enumerate(detections):
                    asset_type = detection["model_class"]
                    observation_metadata = {
                        "analysis_job_id": claim.job_id,
                        "source_provider": image.source_provider,
                        "source_image_identifier": image.source_image_identifier,
                        "view_identifier": image.view_identifier,
                        "original_model_class": asset_type,
                        "original_class_id": detection["class_id"],
                        "location_role": "camera_observation",
                    }
                    cursor.execute(
                        """
                        INSERT INTO ai_observations (
                            run_id, intelligence_type, object_type, street_id,
                            road_id, geom, confidence, model_id, deduplication_key,
                            review_status, observed_at, metadata
                        ) VALUES (
                            %s, 'urban', %s, %s, %s,
                            ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                            %s, %s, %s, 'needs_review', %s, %s::jsonb
                        )
                        RETURNING observation_id
                        """,
                        (
                            claim.analysis_run_id, asset_type, claim.street_id,
                            claim.road_id, image.camera_location.longitude,
                            image.camera_location.latitude, detection["confidence"],
                            model_id,
                            _detection_key(
                                f"{claim.idempotency_key}:{model_id}",
                                index,
                                detection,
                            ),
                            image.captured_at, _json(observation_metadata),
                        ),
                    )
                    observation_id = cursor.fetchone()[0]
                    observation_ids.append(observation_id)
                    cursor.execute(
                        """
                        INSERT INTO urban_observations (
                            observation_id, asset_type, attributes
                        ) VALUES (%s, %s, %s::jsonb)
                        """,
                        (
                            observation_id, asset_type,
                            _json({
                                "source": model["name"],
                                "model_version": model["version"],
                                "analysis_job_id": claim.job_id,
                            }),
                        ),
                    )
                    bounding_region = {
                        "coordinate_space": "image",
                        "pixels": detection["bbox_pixels"],
                        "normalized": detection["bbox_normalized"],
                        "image_width": image.width,
                        "image_height": image.height,
                    }
                    cursor.execute(
                        """
                        INSERT INTO observation_evidence (
                            observation_id, source_type, checkpoint_sample_id,
                            panorama_id, heading, pitch, field_of_view,
                            bounding_region, source_metadata
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                        """,
                        (
                            observation_id, image.evidence_source_type,
                            claim.checkpoint_sample_id, image.panorama_id,
                            image.heading, image.pitch, image.field_of_view,
                            _json(bounding_region), _json(evidence_source_metadata),
                        ),
                    )
                counts = Counter(item["model_class"] for item in detections)
                result_metadata["models"][model["name"]] = {
                    "model_id": model_id,
                    "provider": provider,
                    "version": model["version"],
                    "detection_count": len(detections),
                    "class_counts": dict(sorted(counts.items())),
                    "timings_ms": result.get("timings_ms", {}),
                    "usage": result.get("usage", {}),
                }
            result_metadata = {
                **result_metadata,
                "detection_count": sum(
                    item["detection_count"] for item in result_metadata["models"].values()
                ),
                "persisted_observation_ids": observation_ids,
            }
            cursor.execute(
                """
                UPDATE urban_asset_analysis_jobs
                SET status = 'completed', result_metadata = %s::jsonb,
                    completed_at = NOW(), lease_owner = NULL,
                    lease_token = NULL, lease_expires_at = NULL, updated_at = NOW()
                WHERE job_id = %s AND status = 'running'
                  AND lease_owner = %s AND lease_token = %s::uuid
                  AND lease_generation = %s
                RETURNING job_id
                """,
                (
                    _json(result_metadata), claim.job_id, claim.lease_owner,
                    claim.lease_token, claim.lease_generation,
                ),
            )
            if cursor.fetchone() is None:
                raise AnalysisJobLeaseLost("The job lease was lost before completion")
    return observation_ids


class UrbanAssetBatchWorker:
    def __init__(
        self,
        worker_id: str,
        imagery_adapter: AuthorizedImageryAdapter,
        *,
        connection_factory: ConnectionFactory = get_database_connection,
        inference_service_factory=get_urban_asset_inference_service,
        nova_lite_service_factory=get_nova_lite_inference_service,
        nova_only: bool = False,
        lease_seconds: int = 300,
        imagery_timeout_seconds: float = 30.0,
    ):
        if not worker_id.strip():
            raise ValueError("worker_id is required")
        self.worker_id = worker_id.strip()
        self.imagery_adapter = imagery_adapter
        self.connection_factory = connection_factory
        self.inference_service_factory = inference_service_factory
        self.nova_lite_service_factory = nova_lite_service_factory
        self.nova_only = nova_only
        self.lease_seconds = lease_seconds
        self.imagery_timeout_seconds = imagery_timeout_seconds

    def run_one(self, *, job_ids: list[int] | None = None) -> BatchWorkerResult:
        claim = claim_next_analysis_job(
            self.worker_id,
            lease_seconds=self.lease_seconds,
            connection_factory=self.connection_factory,
            job_ids=job_ids,
        )
        if claim is None:
            return BatchWorkerResult(status="idle")
        requested_size = claim.source_metadata.get("requested_size") or {}
        width = requested_size.get("width")
        height = requested_size.get("height")
        configuration_version = claim.source_metadata.get(
            "view_configuration_version"
        )
        request = AuthorizedImageRequest(
            job_id=claim.job_id,
            source_provider=claim.source_provider,
            source_image_identifier=claim.source_image_identifier,
            view_identifier=claim.view_identifier,
            camera_location=claim.camera_location,
            heading=claim.heading,
            pitch=claim.pitch,
            field_of_view=claim.field_of_view,
            width=width if isinstance(width, int) else None,
            height=height if isinstance(height, int) else None,
            configuration_version=(
                configuration_version
                if isinstance(configuration_version, str)
                and configuration_version.strip()
                else None
            ),
            authorization_reference=claim.source_authorization_reference,
        )
        try:
            image = self.imagery_adapter.fetch(
                request,
                timeout_seconds=self.imagery_timeout_seconds,
            )
            validate_authorized_image_for_job(claim, image)
            inference = None
            if not self.nova_only:
                inference_service = self.inference_service_factory()
                inference = inference_service.infer(
                    image.pixels,
                    image.content_type,
                    claim.confidence_threshold,
                )
            nova_inference = self.nova_lite_service_factory().infer(
                image.pixels,
                image.content_type,
                claim.confidence_threshold,
            )
            observation_ids = ingest_completed_analysis_job(
                claim,
                image,
                inference,
                additional_inference_results=[nova_inference],
                connection_factory=self.connection_factory,
            )
            return BatchWorkerResult(
                status="completed",
                job_id=claim.job_id,
                observation_ids=observation_ids,
                detection_count=(
                    (len(inference.get("detections", [])) if inference else 0)
                    + len(nova_inference.get("detections", []))
                ),
            )
        except (ImageryAuthorizationError, ImageryUnavailableError) as error:
            reason = (
                "imagery_authorization_rejected"
                if isinstance(error, ImageryAuthorizationError)
                else "imagery_unavailable"
            )
            try:
                mark_analysis_job_skipped(
                    claim, reason, connection_factory=self.connection_factory
                )
            except AnalysisJobLeaseLost:
                return BatchWorkerResult(
                    status="lease_lost", job_id=claim.job_id, reason_code=reason
                )
            return BatchWorkerResult(status="skipped", job_id=claim.job_id, reason_code=reason)
        except AnalysisJobLeaseLost:
            return BatchWorkerResult(status="lease_lost", job_id=claim.job_id)
        except (
            ImageryTemporaryError,
            AnalysisJobValidationError,
            UrbanAssetInferenceError,
            OSError,
        ) as error:
            if isinstance(error, ImageryTemporaryError):
                reason = "imagery_temporary_failure"
            elif isinstance(error, AnalysisJobValidationError):
                reason = "analysis_validation_failure"
            elif isinstance(error, UrbanAssetInferenceError):
                reason = "inference_failure"
            else:
                reason = "worker_io_failure"
            try:
                mark_analysis_job_failed(
                    claim, reason, connection_factory=self.connection_factory
                )
            except AnalysisJobLeaseLost:
                return BatchWorkerResult(
                    status="lease_lost", job_id=claim.job_id, reason_code=reason
                )
            return BatchWorkerResult(status="failed", job_id=claim.job_id, reason_code=reason)
        except Exception:
            reason = "worker_unexpected_failure"
            try:
                mark_analysis_job_failed(
                    claim, reason, connection_factory=self.connection_factory
                )
            except AnalysisJobLeaseLost:
                return BatchWorkerResult(
                    status="lease_lost", job_id=claim.job_id, reason_code=reason
                )
            return BatchWorkerResult(status="failed", job_id=claim.job_id, reason_code=reason)


def list_verified_panorama_candidates(
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> list[dict]:
    """Return one in-boundary candidate per verified panorama without API requests."""
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH verified AS (
                    SELECT sample.id AS checkpoint_sample_id,
                           sample.panorama_id, sample.panorama_geometry,
                           sample.road_id, sample.sample_index,
                           COUNT(*) OVER (
                               PARTITION BY sample.panorama_id
                           ) AS checkpoint_reference_count,
                           CASE
                               WHEN component.geometry IS NULL THEN NULL
                               ELSE DEGREES(ST_Azimuth(
                                   ST_LineInterpolatePoint(
                                       component.geometry,
                                       GREATEST(
                                           COALESCE(sample.measure_fraction, 0.5)
                                               - 0.0005,
                                           0
                                       )
                                   ),
                                   ST_LineInterpolatePoint(
                                       component.geometry,
                                       LEAST(
                                           COALESCE(sample.measure_fraction, 0.5)
                                               + 0.0005,
                                           1
                                       )
                                   )
                               ))
                           END AS candidate_heading,
                           ST_Distance(
                               sample.panorama_geometry::geography,
                               road.geometry::geography
                           ) AS road_distance_m,
                           ROW_NUMBER() OVER (
                               PARTITION BY sample.panorama_id
                               ORDER BY ST_Distance(
                                   sample.panorama_geometry::geography,
                                   road.geometry::geography
                               ), sample.id
                           ) AS panorama_rank
                    FROM streetview_samples AS sample
                    JOIN roads AS road ON road.id = sample.road_id
                    LEFT JOIN LATERAL (
                        SELECT dump.geom::geometry(LineString, 4326) AS geometry
                        FROM ST_Dump(road.geometry) AS dump
                        WHERE dump.path[1] = sample.component_index
                    ) AS component ON TRUE
                    WHERE sample.availability = 'available'
                      AND sample.status_detail = 'OK_ASSOCIATED_V3'
                      AND sample.panorama_id IS NOT NULL
                      AND sample.panorama_geometry IS NOT NULL
                      AND ST_Distance(
                          sample.panorama_geometry::geography,
                          road.geometry::geography
                      ) <= 30
                      AND EXISTS (
                          SELECT 1 FROM study_areas AS area
                          WHERE area.data_source = 'FARMWISEAI_PROVIDED'
                            AND ST_Covers(area.geometry, sample.panorama_geometry)
                      )
                )
                SELECT verified.panorama_id, verified.checkpoint_sample_id,
                       verified.road_id,
                       ST_Y(verified.panorama_geometry) AS camera_latitude,
                       ST_X(verified.panorama_geometry) AS camera_longitude,
                       verified.candidate_heading,
                       verified.road_distance_m,
                       verified.checkpoint_reference_count,
                       TRUE AS inside_study_area,
                       TRUE AS road_verified,
                       COALESCE(
                           ARRAY_AGG(DISTINCT link.street_id)
                               FILTER (WHERE link.street_id IS NOT NULL),
                           ARRAY[]::text[]
                       ) AS street_ids
                FROM verified
                LEFT JOIN resolved_street_roads AS link
                  ON link.road_id = verified.road_id
                WHERE verified.panorama_rank = 1
                GROUP BY verified.panorama_id, verified.checkpoint_sample_id,
                         verified.road_id, verified.panorama_geometry,
                         verified.candidate_heading, verified.road_distance_m,
                         verified.checkpoint_reference_count
                ORDER BY verified.panorama_id
                """
            )
            return [_row_dict(cursor, row) for row in cursor.fetchall()]
