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
    ImageryDuplicateRetrievalError,
    ImageryAuthorizationError,
    ImageryTemporaryError,
    ImageryUnavailableError,
    validate_imagery_authorization,
)
from services.urban_asset_inference_service import (
    EXPECTED_CLASSES,
    InferenceConfigurationError,
    UrbanAssetInferenceError,
    get_urban_asset_inference_service,
)
from services.nova_lite_inference_service import (
    NOVA_LITE_BUILDING_MODEL_NAME,
    NOVA_LITE_COMBINED_CONFIG_VERSION,
    NOVA_LITE_COMBINED_PREVIOUS_VERSION,
    NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION,
    NOVA_LITE_COMBINED_VISUAL_LEGACY_VERSION,
    NOVA_LITE_COMBINED_VISUAL_OLDER_VERSION,
    NOVA_LITE_COMBINED_VISUAL_PREVIOUS_VERSION,
    NOVA_LITE_MODEL_NAME,
    NOVA_LITE_PROVIDER,
    NOVA_LITE_URBAN_CLASSES,
    NovaLiteInferenceService,
    get_nova_lite_inference_service,
)
from services.urban_visual_analysis_service import (
    URBAN_VISUAL_ANALYSIS_VERSION,
    URBAN_VISUAL_MODEL_NAME,
    COMBINED_VISUAL_MODEL_NAME,
    UrbanVisualPayload,
    analyze_urban_visual_image,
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


def _combined_visual_version(config_version: str) -> str | None:
    for version in (NOVA_LITE_COMBINED_VISUAL_CONFIG_VERSION,
                    NOVA_LITE_COMBINED_VISUAL_PREVIOUS_VERSION,
                    NOVA_LITE_COMBINED_VISUAL_LEGACY_VERSION,
                    NOVA_LITE_COMBINED_VISUAL_OLDER_VERSION):
        if config_version.endswith(":" + version):
            return version
    return None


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
                       CASE
                           WHEN model.metadata ? 'inference_identity_sha256'
                               THEN model.metadata ->> 'inference_identity_sha256'
                           ELSE model.metadata ->> 'artifact_sha256'
                       END AS model_identity_sha256,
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
            if provenance[0] not in {"urban", "building"}:
                raise AnalysisJobValidationError(
                    "Analysis run must be urban or building intelligence"
                )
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
    allow_paused_run_id: int | None = None,
) -> UrbanAssetJobClaim | None:
    if not worker_id.strip():
        raise ValueError("worker_id is required")
    if not 30 <= lease_seconds <= 3600:
        raise ValueError("lease_seconds must be between 30 and 3600")
    if allow_paused_run_id is not None and allow_paused_run_id < 1:
        raise ValueError("allow_paused_run_id must be a positive integer")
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
                      AND (
                          analysis_run_id = %s::bigint
                          OR NOT EXISTS (
                              SELECT 1 FROM analysis_runs paused_run
                              WHERE paused_run.run_id=urban_asset_analysis_jobs.analysis_run_id
                                AND paused_run.processing_metadata @> '{"paused": true}'::jsonb
                          )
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
                    job.lease_generation, job.lease_expires_at,
                    (SELECT intelligence_type FROM analysis_runs
                     WHERE run_id=job.analysis_run_id) AS intelligence_type
                """,
                (
                    job_ids, job_ids, allow_paused_run_id,
                    worker_id.strip(), lease_token, lease_seconds,
                ),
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
    diagnostic: dict[str, str] | None = None,
    connection_factory: ConnectionFactory,
) -> None:
    reason_column = "skip_reason" if status == "skipped" else "failure_reason"
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                UPDATE urban_asset_analysis_jobs
                SET status = %s, {reason_column} = %s,
                    result_metadata = COALESCE(result_metadata, '{{}}'::jsonb)
                        || %s::jsonb,
                    lease_owner = NULL, lease_token = NULL,
                    lease_expires_at = NULL, updated_at = NOW()
                WHERE job_id = %s AND status = 'running'
                  AND lease_owner = %s AND lease_token = %s::uuid
                  AND lease_generation = %s AND lease_expires_at > NOW()
                RETURNING job_id
                """,
                (
                    status, reason,
                    _json({"failure_diagnostic": diagnostic}) if diagnostic else "{}",
                    claim.job_id, claim.lease_owner,
                    claim.lease_token, claim.lease_generation,
                ),
            )
            if cursor.fetchone() is None:
                raise AnalysisJobLeaseLost("The job lease is no longer owned by this worker")


def mark_analysis_job_failed(
    claim: UrbanAssetJobClaim,
    reason_code: str,
    *,
    diagnostic: dict[str, str] | None = None,
    connection_factory: ConnectionFactory = get_database_connection,
) -> None:
    _finish_claimed_job(
        claim, status="failed", reason=reason_code, diagnostic=diagnostic,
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


def sanitized_failure_diagnostic(error: Exception) -> dict[str, str]:
    """Return a stable, non-secret category without retaining provider payloads."""
    message = str(error)
    categories = {
        "Nova Lite building analysis failed": "bedrock_request_failed",
        "Nova Lite returned no valid structured building observations":
            "missing_structured_tool_result",
        "Nova Lite returned an invalid building observation payload":
            "invalid_observation_payload",
        "Nova Lite building observations must be a list": "invalid_buildings_list",
        "Nova Lite building observation is missing required fields":
            "missing_required_fields",
        "Nova Lite building box is invalid": "invalid_bounding_box",
        "Nova Lite building box is empty": "empty_bounding_box",
        "Nova Lite building use is invalid": "invalid_building_use",
        "Nova Lite commercial activity is invalid": "invalid_commercial_activity",
        "Nova Lite building condition is invalid": "invalid_building_condition",
        "Nova Lite frontage type is invalid": "invalid_frontage_type",
        "Nova Lite visible floor count is invalid": "invalid_floor_count",
        "Nova Lite building confidence is invalid": "invalid_confidence",
        "Nova Lite signage text is invalid": "invalid_signage",
        "Nova Lite visible indicators are invalid": "invalid_visible_indicators",
        "Nova Lite air conditioner detections are invalid":
            "invalid_air_conditioner_detections",
        "Nova Lite air conditioner detections are not a list":
            "invalid_air_conditioner_list_type",
        "Nova Lite air conditioner detections exceed the limit":
            "too_many_air_conditioner_detections",
        "Nova Lite air conditioner detection fields are invalid":
            "invalid_air_conditioner_fields",
        "Nova Lite air conditioner box is invalid":
            "invalid_air_conditioner_box",
        "Nova Lite air conditioner box is empty":
            "empty_air_conditioner_box",
        "Nova Lite air conditioner confidence is invalid":
            "invalid_air_conditioner_confidence",
        "Nova Lite combined analysis failed": "bedrock_request_failed",
        "Nova Lite returned no valid combined observations":
            "missing_combined_tool_result",
        "Nova Lite returned an invalid combined payload": "invalid_combined_payload",
        "Nova Lite request failed": "bedrock_request_failed",
        "Nova Lite returned no valid structured detections":
            "missing_structured_tool_result",
        "Nova Lite returned an invalid detection payload":
            "invalid_detection_payload",
        "Nova Lite detections must be a list": "invalid_detections_list",
        "Nova Lite urban visual analysis failed": "bedrock_request_failed",
        "Nova Lite returned no valid urban visual analysis":
            "missing_urban_visual_tool_result",
        "Nova Lite returned invalid urban visual evidence":
            "invalid_urban_visual_evidence",
    }
    diagnostic = {
        "category": categories.get(message, "inference_error"),
        "error_type": type(error).__name__,
    }
    if message == "Nova Lite returned invalid urban visual evidence":
        from pydantic import ValidationError

        cause = error.__cause__
        known_fields = {
            "road", "findings", "status", "material", "evidence", "category",
            "feature", "description", "recommendation", "confidence", "bbox_1000",
        }
        if isinstance(cause, ValidationError):
            errors = cause.errors(include_input=False)
            fields = [
                ".".join(str(part) for part in item["loc"] if part in known_fields)
                for item in errors
            ]
            diagnostic["validation_fields"] = ",".join(sorted(set(fields)))[:200] or "payload"
            known_reasons = {
                "Feature does not match the analysis category": "feature_category",
                "Status does not match the analysis category": "status_category",
                "Government buildings require visible name-board evidence": "government_sign",
                "A suggestion requires a recommendation": "missing_recommendation",
                "Recommendations must be marked as suggestions": "unexpected_recommendation",
                "A not-visible gap cannot claim an object box": "gap_box",
                "A visible finding requires a valid image box": "invalid_box",
                "Road status requires visible evidence": "missing_road_evidence",
                "Duplicate findings in one image": "duplicate_finding",
            }
            reasons = {
                known_reasons.get(str(item.get("ctx", {}).get("error")))
                for item in errors
            }
            reasons.discard(None)
            if reasons:
                diagnostic["validation_reasons"] = ",".join(sorted(reasons))
        elif isinstance(cause, ValueError):
            diagnostic["validation_fields"] = "road_direction_or_consistency"
    cause_response = getattr(error.__cause__, "response", None)
    cause_error = (
        cause_response.get("Error")
        if isinstance(cause_response, dict)
        else None
    )
    provider_code = (
        cause_error.get("Code")
        if isinstance(cause_error, dict)
        else None
    )
    if (
        isinstance(provider_code, str)
        and provider_code
        and len(provider_code) <= 80
        and all(character.isalnum() or character in "._-" for character in provider_code)
    ):
        diagnostic["provider_error_code"] = provider_code
    return diagnostic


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
        if claim.intelligence_type == "building":
            if (
                model.get("name") != NOVA_LITE_BUILDING_MODEL_NAME
                or model.get("provider") != NOVA_LITE_PROVIDER
                or model.get("version") != claim.model_version
                or model.get("artifact_sha256") is not None
            ):
                raise AnalysisJobValidationError(
                    "Building inference model provenance does not match the job"
                )
        elif (
            model.get("version") != claim.model_version
            or model.get("artifact_sha256") != claim.model_sha256
        ):
            raise AnalysisJobValidationError("Inference model provenance does not match the job")
    elif (
        model.get("name") not in {
            NOVA_LITE_MODEL_NAME,
            NOVA_LITE_BUILDING_MODEL_NAME,
        }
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
    if model.get("name") == NOVA_LITE_BUILDING_MODEL_NAME:
        buildings = result.get("buildings")
        if not isinstance(buildings, list) or len(buildings) > 40:
            raise AnalysisJobValidationError("Building inference result is invalid")
        for building in buildings:
            if not isinstance(building, dict):
                raise AnalysisJobValidationError("Building inference record is invalid")
            allowed_uses = {
                "residential", "commercial", "mixed_use", "industrial",
                "educational", "government", "institutional", "religious", "unknown",
            }
            allowed_activities = {
                "none", "shopfront", "office", "restaurant", "other", "unknown",
            }
            allowed_conditions = {"normal", "needs_repair", "damaged", "unknown"}
            allowed_frontages = {
                "ground_floor_shop", "residential_entry", "office_entry",
                "mixed", "not_visible", "unknown",
            }
            box = building.get("bbox_normalized")
            if not isinstance(box, dict) or set(box) != {"x1", "y1", "x2", "y2"}:
                raise AnalysisJobValidationError("Building bounding box is invalid")
            values = [box[name] for name in ("x1", "y1", "x2", "y2")]
            if any(
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value)
                for value in values
            ):
                raise AnalysisJobValidationError("Building bounding box is invalid")
            x1, y1, x2, y2 = values
            if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                raise AnalysisJobValidationError("Building bounding box is invalid")
            pixel_box = building.get("bbox_pixels")
            if not isinstance(pixel_box, dict) or set(pixel_box) != {
                "x1", "y1", "x2", "y2"
            }:
                raise AnalysisJobValidationError("Building pixel box is invalid")
            pixel_values = [pixel_box[name] for name in ("x1", "y1", "x2", "y2")]
            if any(
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value)
                for value in pixel_values
            ):
                raise AnalysisJobValidationError("Building pixel box is invalid")
            px1, py1, px2, py2 = pixel_values
            if not (0 <= px1 < px2 <= image.width and 0 <= py1 < py2 <= image.height):
                raise AnalysisJobValidationError("Building pixel box is invalid")
            for field_name in (
                "confidence", "use_confidence", "floor_confidence"
            ):
                value = building.get(field_name)
                if (
                    isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or not 0 <= value <= 1
                ):
                    raise AnalysisJobValidationError(
                        "Building confidence is invalid"
                    )
            if (
                isinstance(building.get("visible_floors"), bool)
                or not isinstance(building.get("visible_floors"), int)
                or not 0 <= building["visible_floors"] <= 100
            ):
                raise AnalysisJobValidationError("Building floor count is invalid")
            building_use = building.get("building_use")
            if not isinstance(building_use, str) or building_use not in allowed_uses:
                raise AnalysisJobValidationError("Building use is invalid")
            commercial_activity = building.get("commercial_activity")
            if (
                not isinstance(commercial_activity, str)
                or commercial_activity not in allowed_activities
            ):
                raise AnalysisJobValidationError("Building activity is invalid")
            condition = building.get("building_condition")
            if not isinstance(condition, str) or condition not in allowed_conditions:
                raise AnalysisJobValidationError("Building condition is invalid")
            frontage = building.get("frontage_type")
            if not isinstance(frontage, str) or frontage not in allowed_frontages:
                raise AnalysisJobValidationError("Building frontage is invalid")
            signage = building.get("signage_text")
            if not isinstance(signage, str) or len(signage) > 120:
                raise AnalysisJobValidationError("Building signage is invalid")
            indicators = building.get("visible_indicators")
            if (
                not isinstance(indicators, list) or len(indicators) > 8
                or any(
                    not isinstance(value, str) or not value.strip() or len(value) > 80
                    for value in indicators
                )
            ):
                raise AnalysisJobValidationError("Building visible indicators are invalid")
            air_conditioners = building.get("air_conditioners", [])
            if not isinstance(air_conditioners, list) or len(air_conditioners) > 20:
                raise AnalysisJobValidationError(
                    "Building air conditioner detections are invalid"
                )
            for air_conditioner in air_conditioners:
                if not isinstance(air_conditioner, dict):
                    raise AnalysisJobValidationError(
                        "Building air conditioner detection is invalid"
                    )
                if set(air_conditioner) != {
                    "confidence", "evidence_text", "bbox_pixels", "bbox_normalized"
                }:
                    raise AnalysisJobValidationError(
                        "Building air conditioner detection fields are invalid"
                    )
                air_confidence = air_conditioner["confidence"]
                air_evidence = air_conditioner["evidence_text"]
                if (
                    not isinstance(air_evidence, str)
                    or not air_evidence.strip()
                    or len(air_evidence) > 160
                ):
                    raise AnalysisJobValidationError(
                        "Building air conditioner evidence is invalid"
                    )
                if (
                    isinstance(air_confidence, bool)
                    or not isinstance(air_confidence, (int, float))
                    or not math.isfinite(air_confidence)
                    or not 0 <= air_confidence <= 1
                ):
                    raise AnalysisJobValidationError(
                        "Building air conditioner confidence is invalid"
                    )
                for label, air_box, maximum_x, maximum_y in (
                    ("pixel", air_conditioner["bbox_pixels"], image.width, image.height),
                    ("normalized", air_conditioner["bbox_normalized"], 1.0, 1.0),
                ):
                    if (
                        not isinstance(air_box, dict)
                        or set(air_box) != {"x1", "y1", "x2", "y2"}
                    ):
                        raise AnalysisJobValidationError(
                            f"Building air conditioner {label} box is invalid"
                        )
                    air_coordinates = [
                        air_box[name] for name in ("x1", "y1", "x2", "y2")
                    ]
                    if any(
                        isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or not math.isfinite(value)
                        for value in air_coordinates
                    ):
                        raise AnalysisJobValidationError(
                            f"Building air conditioner {label} box is invalid"
                        )
                    ax1, ay1, ax2, ay2 = air_coordinates
                    if not (
                        0 <= ax1 < ax2 <= maximum_x
                        and 0 <= ay1 < ay2 <= maximum_y
                    ):
                        raise AnalysisJobValidationError(
                            f"Building air conditioner {label} box is invalid"
                        )
        return

    model = result.get("model") or {}
    expected_classes = (
        NOVA_LITE_URBAN_CLASSES
        if model.get("name") == NOVA_LITE_MODEL_NAME
        else EXPECTED_CLASSES
    )
    supported_classes = frozenset(expected_classes.values())
    for detection in result.get("detections", []):
        if detection.get("model_class") not in supported_classes:
            raise AnalysisJobValidationError("Inference returned an unsupported asset class")
        if detection.get("class_id") not in expected_classes:
            raise AnalysisJobValidationError("Inference returned an unsupported class ID")
        if expected_classes[detection["class_id"]] != detection["model_class"]:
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


def _validate_combined_job_before_fetch(
    claim: UrbanAssetJobClaim, paired_building_run_id: int,
    *, connection_factory: ConnectionFactory,
) -> None:
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT run.processing_metadata, job.source_metadata,
                       paired.processing_metadata
                FROM urban_asset_analysis_jobs job
                JOIN analysis_runs run ON run.run_id = job.analysis_run_id
                JOIN analysis_runs paired ON paired.run_id = %s
                WHERE job.job_id = %s AND job.analysis_run_id = %s
                  AND run.intelligence_type = 'urban'
                  AND paired.intelligence_type = 'building'
                  AND job.status = 'running' AND job.lease_owner = %s
                  AND job.lease_token = %s::uuid
                  AND job.lease_generation = %s AND job.lease_expires_at > NOW()
                """,
                (
                    paired_building_run_id, claim.job_id, claim.analysis_run_id,
                    claim.lease_owner, claim.lease_token, claim.lease_generation,
                ),
            )
            row = cursor.fetchone()
    if row is None:
        raise AnalysisJobLeaseLost("Combined analysis job or lease is unavailable")
    urban_metadata, source_metadata, building_metadata = row
    visual_version = _combined_visual_version(claim.inference_config_version)
    combined_visual = visual_version is not None
    if (
        urban_metadata.get("paired_building_run_id") != paired_building_run_id
        or source_metadata.get("paired_building_run_id") != paired_building_run_id
        or building_metadata.get("paired_urban_run_id") != claim.analysis_run_id
        or urban_metadata.get("authorization_reference") != claim.source_authorization_reference
        or building_metadata.get("authorization_reference") != claim.source_authorization_reference
        or (urban_metadata.get("combined_visual_version") is not None) != combined_visual
        or (building_metadata.get("combined_visual_version") is not None) != combined_visual
        or (combined_visual and (
            urban_metadata.get("combined_visual_version") != visual_version
            or building_metadata.get("combined_visual_version") != visual_version
            or claim.job_id not in urban_metadata.get("area_job_ids", [])
            or claim.job_id not in building_metadata.get("area_job_ids", [])
            or not isinstance(claim.source_metadata.get("road_forward"), bool)
            or not isinstance(urban_metadata.get("road_forward_job_ids"), list)
            or urban_metadata.get("road_forward_job_ids") != building_metadata.get("road_forward_job_ids")
            or claim.source_metadata.get("road_forward") is not (
                claim.job_id in urban_metadata.get("road_forward_job_ids", [])
            )
            or source_metadata.get("road_forward") is not claim.source_metadata.get("road_forward")
        ))
    ):
        raise AnalysisJobValidationError("Combined analysis run linkage is invalid")


def ingest_completed_analysis_job(
    claim: UrbanAssetJobClaim,
    image: AuthorizedImage,
    inference_result: dict | None,
    *,
    additional_inference_results: list[dict] | None = None,
    paired_building_run_id: int | None = None,
    visual_result: dict | None = None,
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
    if paired_building_run_id is not None:
        if (
            isinstance(paired_building_run_id, bool)
            or not isinstance(paired_building_run_id, int)
            or paired_building_run_id <= 0
            or claim.intelligence_type != "urban"
            or sum("buildings" in result and result.get("model", {}).get("name") == NOVA_LITE_BUILDING_MODEL_NAME
                   for result in results) != 1
            or sum("buildings" in result for result in results) != 1
            or sum("detections" in result and result.get("model", {}).get("name") == NOVA_LITE_MODEL_NAME
                   for result in results) != 1
        ):
            raise AnalysisJobValidationError("Combined analysis results are invalid")
        nova_versions = {
            result.get("model", {}).get("version")
            for result in results
            if result.get("model", {}).get("name") in {
                NOVA_LITE_MODEL_NAME, NOVA_LITE_BUILDING_MODEL_NAME,
            }
        }
        if len(nova_versions) != 1:
            raise AnalysisJobValidationError("Combined analysis model versions do not match")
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
    visual_version = _combined_visual_version(claim.inference_config_version)
    combined_visual = visual_version is not None
    if combined_visual != (visual_result is not None) or (combined_visual and paired_building_run_id is None):
        raise AnalysisJobValidationError("Combined visual analysis is missing or unexpected")
    visual_payload = None
    if visual_result is not None:
        nova_version = next(
            result["model"]["version"] for result in results
            if result["model"]["name"] == NOVA_LITE_MODEL_NAME
        )
        visual_payload = _validate_visual_result(claim, image, visual_result, nova_version)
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
                SELECT job.job_id, run.intelligence_type, model.model_version,
                       run.processing_metadata, job.source_metadata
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
            if (
                locked_job[1] != claim.intelligence_type
                or locked_job[2] != claim.model_version
            ):
                raise AnalysisJobValidationError(
                    "The analysis run or registered model does not match the job"
                )
            if paired_building_run_id is not None:
                run_metadata, source_metadata = locked_job[3], locked_job[4]
                if (
                    run_metadata.get("paired_building_run_id") != paired_building_run_id
                    or source_metadata.get("paired_building_run_id") != paired_building_run_id
                    or (run_metadata.get("combined_visual_version") is not None) != combined_visual
                    or (combined_visual and (
                        run_metadata.get("combined_visual_version") != visual_version
                        or source_metadata.get("road_forward") is not visual_result["road_forward"]
                        or claim.job_id not in run_metadata.get("area_job_ids", [])
                        or not isinstance(run_metadata.get("road_forward_job_ids"), list)
                        or visual_result["road_forward"] is not (
                            claim.job_id in run_metadata.get("road_forward_job_ids", [])
                        )
                    ))
                ):
                    raise AnalysisJobValidationError("Combined analysis run linkage is invalid")
                cursor.execute(
                    """
                    SELECT processing_metadata
                    FROM analysis_runs
                    WHERE run_id = %s AND intelligence_type = 'building'
                    FOR UPDATE
                    """,
                    (paired_building_run_id,),
                )
                paired_run = cursor.fetchone()
                if (
                    paired_run is None
                    or paired_run[0].get("paired_urban_run_id") != claim.analysis_run_id
                    or paired_run[0].get("authorization_reference") != claim.source_authorization_reference
                    or run_metadata.get("authorization_reference") != claim.source_authorization_reference
                    or (paired_run[0].get("combined_visual_version") is not None) != combined_visual
                    or (combined_visual and (
                        paired_run[0].get("combined_visual_version") != visual_version
                        or paired_run[0].get("road_forward_job_ids") != run_metadata.get("road_forward_job_ids")
                        or claim.job_id not in paired_run[0].get("area_job_ids", [])
                    ))
                ):
                    raise AnalysisJobValidationError("Combined analysis run linkage is invalid")

            result_metadata = {"image_sha256": image_info["sha256"], "models": {}}
            for model_index, result in enumerate(results):
                model = result["model"]
                is_building_result = "buildings" in result
                expected_intelligence = "building" if is_building_result else "urban"
                target_run_id = (
                    paired_building_run_id
                    if is_building_result and paired_building_run_id is not None
                    else claim.analysis_run_id
                )
                if (
                    claim.intelligence_type != expected_intelligence
                    and not (expected_intelligence == "building" and paired_building_run_id is not None)
                ):
                    raise AnalysisJobValidationError(
                        "Inference result type does not match the analysis run"
                    )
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
                            target_run_id, model["name"],
                            model["version"], provider,
                        ),
                    )
                    registered = cursor.fetchone()
                    if registered is None:
                        raise AnalysisJobValidationError(
                            "Inference model is not registered on the analysis run"
                        )
                    model_id = registered[0]
                detections = (
                    result["buildings"] if is_building_result
                    else result.get("detections", [])
                )
                for index, detection in enumerate(detections):
                    if is_building_result:
                        bbox = detection["bbox_normalized"]
                        building_use = detection["building_use"]
                        object_type = "building"
                        confidence = detection["confidence"]
                        detection_identity = hashlib.sha256(_json({
                            "bbox_normalized": bbox,
                            "detection_index": index,
                            "job_key": claim.idempotency_key,
                            "model_id": model_id,
                        }).encode("utf-8")).hexdigest()
                    else:
                        asset_type = detection["model_class"]
                        object_type = asset_type
                        confidence = detection["confidence"]
                        bbox = detection["bbox_normalized"]
                        detection_identity = _detection_key(
                            f"{claim.idempotency_key}:{model_id}",
                            index,
                            detection,
                        )
                    observation_metadata = {
                        "analysis_job_id": claim.job_id,
                        "source_provider": image.source_provider,
                        "source_image_identifier": image.source_image_identifier,
                        "view_identifier": image.view_identifier,
                        "original_model_class": (
                            asset_type if not is_building_result else None
                        ),
                        "original_class_id": (
                            detection["class_id"] if not is_building_result else None
                        ),
                        "intelligence_type": expected_intelligence,
                        "location_role": "camera_observation",
                    }
                    if not is_building_result and detection.get("evidence_text"):
                        observation_metadata["visual_evidence"] = detection["evidence_text"]
                    cursor.execute(
                        """
                        INSERT INTO ai_observations (
                            run_id, intelligence_type, object_type, object_subtype, street_id,
                            road_id, geom, confidence, model_id, deduplication_key,
                            review_status, observed_at, metadata
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s,
                            ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                            %s, %s, %s, 'needs_review', %s, %s::jsonb
                        )
                        RETURNING observation_id
                        """,
                        (
                            target_run_id, expected_intelligence, object_type,
                            building_use if is_building_result else None,
                            claim.street_id, claim.road_id,
                            image.camera_location.longitude,
                            image.camera_location.latitude, confidence,
                            model_id, detection_identity,
                            image.captured_at, _json(observation_metadata),
                        ),
                    )
                    observation_id = cursor.fetchone()[0]
                    observation_ids.append(observation_id)
                    if is_building_result:
                        visible_floors = detection["visible_floors"]
                        cursor.execute(
                            """
                            INSERT INTO building_observations (
                                observation_id, building_use, visible_floors,
                                commercial_activity, building_condition,
                                frontage_type, use_confidence, floor_confidence,
                                condition_confidence, attributes
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                            """,
                            (
                                observation_id, building_use,
                                visible_floors if visible_floors else None,
                                detection["commercial_activity"],
                                detection["building_condition"],
                                detection["frontage_type"],
                                detection["use_confidence"],
                                detection["floor_confidence"],
                                None,
                                _json({
                                    "signage_text": detection["signage_text"],
                                    "visible_indicators": detection["visible_indicators"],
                                    "air_conditioners": detection.get("air_conditioners", []),
                                    "bbox_pixels": detection["bbox_pixels"],
                                    "bbox_normalized": bbox,
                                    "image_width": image.width,
                                    "image_height": image.height,
                                    "model_name": model["name"],
                                    "model_version": model["version"],
                                }),
                            ),
                        )
                    else:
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
                        "normalized": bbox,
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
                counts = Counter(
                    item.get("building_use", "unknown")
                    if is_building_result
                    else item["model_class"]
                    for item in detections
                )
                result_metadata["models"][model["name"]] = {
                    "model_id": model_id,
                    "provider": provider,
                    "version": model["version"],
                    "detection_count": len(detections),
                    "class_counts": dict(sorted(counts.items())),
                    "rejected_detections_count": result.get(
                        "rejected_detections_count", 0
                    ),
                    "rejected_detection_reasons": result.get(
                        "rejected_detection_reasons", {}
                    ),
                    "timings_ms": result.get("timings_ms", {}),
                    "usage": result.get("usage", {}),
                }
            if visual_result is not None:
                cursor.execute("""
                    SELECT model.model_id FROM ai_models model
                    JOIN analysis_run_models linked ON linked.model_id=model.model_id
                    WHERE linked.run_id=%s AND model.model_name=%s
                      AND model.model_version=%s AND model.provider=%s
                """, (claim.analysis_run_id, COMBINED_VISUAL_MODEL_NAME,
                      visual_result["model_id"], NOVA_LITE_PROVIDER))
                visual_model = cursor.fetchone()
                if visual_model is None:
                    raise AnalysisJobValidationError("Visual analysis model is not registered")
                visual_ids = _persist_visual_findings(
                    cursor, claim, image, visual_result, visual_payload, visual_model[0],
                )
                result_metadata.update({
                    **visual_result,
                    "visual_observation_ids": visual_ids,
                })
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
                  AND lease_generation = %s AND lease_expires_at > NOW()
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


def _validate_visual_refetch_before_fetch(
    claim: UrbanAssetJobClaim, *, connection_factory: ConnectionFactory,
) -> None:
    with connection_factory() as connection:
        row = connection.execute(
            """
            SELECT 1
            FROM urban_asset_analysis_jobs job
            JOIN analysis_runs run ON run.run_id=job.analysis_run_id
            JOIN urban_asset_analysis_jobs original
              ON original.job_id::text=job.source_metadata->>'visual_refetch_of_job_id'
            WHERE job.job_id=%s AND job.status='running'
              AND job.lease_owner=%s AND job.lease_token=%s::uuid
              AND job.lease_generation=%s AND job.lease_expires_at>NOW()
              AND run.intelligence_type='urban'
              AND run.processing_metadata->>'visual_refetch_authorized'='true'
              AND original.analysis_run_id::text=run.processing_metadata->>'source_run_id'
              AND original.status IN ('completed','failed','skipped')
              AND run.processing_metadata->'area_job_ids' @> to_jsonb(ARRAY[job.job_id])
              AND original.source_provider=job.source_provider
              AND original.source_authorization_reference=job.source_authorization_reference
              AND original.source_image_identifier=job.source_image_identifier
              AND original.view_identifier=job.source_metadata->>'original_view_identifier'
              AND original.heading=job.heading AND original.pitch=job.pitch
              AND original.field_of_view=job.field_of_view
              AND original.road_id=job.road_id
              AND original.street_id IS NOT DISTINCT FROM job.street_id
              AND ST_Equals(original.camera_geometry,job.camera_geometry)
              AND original.source_metadata->'requested_size'=job.source_metadata->'requested_size'
            """,
            (claim.job_id, claim.lease_owner, claim.lease_token, claim.lease_generation),
        ).fetchone()
    if row is None:
        raise AnalysisJobValidationError("Approved visual-analysis refetch provenance is invalid")


def _validate_visual_result(claim, image, result, model_version):
    validate_authorized_image_for_job(claim, image)
    if (
        result.get("config_version") != URBAN_VISUAL_ANALYSIS_VERSION
        or result.get("model_id") != model_version
        or result.get("image_sha256") != hashlib.sha256(image.pixels).hexdigest()
        or result.get("image_width") != image.width
        or result.get("image_height") != image.height
        or result.get("road_forward") is not claim.source_metadata.get("road_forward")
        or not isinstance(result.get("road_forward"), bool)
    ):
        raise AnalysisJobValidationError("Visual analysis provenance is invalid")
    try:
        payload = UrbanVisualPayload.model_validate(result.get("analysis"))
        payload.validate_direction(result["road_forward"])
    except ValueError as error:
        raise AnalysisJobValidationError("Visual analysis evidence is invalid") from error
    return payload


def _persist_visual_findings(cursor, claim, image, result, payload, model_id):
    observation_ids = []
    for index, finding in enumerate(payload.findings):
        values = finding.model_dump()
        identity = hashlib.sha256(_json({
            "job_key": claim.idempotency_key, "finding_index": index,
            "finding": values,
        }).encode("utf-8")).hexdigest()
        cursor.execute(
            """
            INSERT INTO ai_observations (
                run_id,intelligence_type,object_type,object_subtype,street_id,road_id,
                geom,confidence,model_id,deduplication_key,review_status,metadata
            ) VALUES (
                %s,'urban','urban_visual_analysis',%s,%s,%s,
                ST_SetSRID(ST_MakePoint(%s,%s),4326),%s,%s,%s,'needs_review',%s::jsonb
            ) RETURNING observation_id
            """,
            (claim.analysis_run_id, finding.feature, claim.street_id, claim.road_id,
             image.camera_location.longitude, image.camera_location.latitude,
             finding.confidence, model_id, identity,
             _json({"analysis_job_id": claim.job_id, "location_role": "camera_observation",
                    "observation_set": "active"})),
        )
        observation_id = cursor.fetchone()[0]
        observation_ids.append(observation_id)
        cursor.execute(
            """INSERT INTO urban_observations(observation_id,asset_type,attributes)
               VALUES (%s,'urban_visual_analysis',%s::jsonb)""",
            (observation_id, _json(values)),
        )
        bounding_region = (
            {"coordinate_space": "image_1000", "box": finding.bbox_1000,
             "image_width": image.width, "image_height": image.height}
            if finding.bbox_1000 else None
        )
        cursor.execute(
            """
            INSERT INTO observation_evidence (
                observation_id,source_type,checkpoint_sample_id,panorama_id,
                heading,pitch,field_of_view,bounding_region,source_metadata
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)
            """,
            (observation_id, image.evidence_source_type, claim.checkpoint_sample_id,
             image.panorama_id, image.heading, image.pitch, image.field_of_view,
             _json(bounding_region) if bounding_region else None,
             _json({"source_provider": image.source_provider,
                    "view_identifier": image.view_identifier,
                    "image_sha256": result["image_sha256"],
                    "authorization_reference": image.authorization.reference})),
        )
    return observation_ids


def ingest_urban_visual_analysis(
    claim: UrbanAssetJobClaim, image: AuthorizedImage, result: dict, *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> list[int]:
    payload = _validate_visual_result(claim, image, result, claim.model_version)
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1 FROM urban_asset_analysis_jobs job
                JOIN analysis_runs run ON run.run_id=job.analysis_run_id
                JOIN ai_models model ON model.model_id=job.model_id
                JOIN analysis_run_models linked
                  ON linked.run_id=run.run_id AND linked.model_id=model.model_id
                 AND linked.model_role='primary'
                WHERE job.job_id=%s AND job.status='running'
                  AND job.lease_owner=%s AND job.lease_token=%s::uuid
                  AND job.lease_generation=%s AND job.lease_expires_at>NOW()
                  AND run.intelligence_type='urban'
                  AND run.processing_metadata->>'visual_refetch_authorized'='true'
                  AND model.model_id=%s AND model.model_name=%s
                  AND model.provider=%s AND model.model_version=%s
                  AND model.metadata->>'inference_identity_sha256'=%s
                  AND job.source_metadata->'road_forward'=%s::jsonb
                FOR UPDATE OF job
                """,
                (claim.job_id, claim.lease_owner, claim.lease_token,
                 claim.lease_generation, claim.model_id, URBAN_VISUAL_MODEL_NAME,
                 NOVA_LITE_PROVIDER, claim.model_version, claim.model_sha256,
                 _json(result["road_forward"])),
            )
            if cursor.fetchone() is None:
                raise AnalysisJobLeaseLost("The visual analysis job lease is no longer owned")
            observation_ids = _persist_visual_findings(
                cursor, claim, image, result, payload, claim.model_id,
            )
            cursor.execute(
                """
                UPDATE urban_asset_analysis_jobs
                SET status='completed',result_metadata=%s::jsonb,completed_at=NOW(),
                    lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,updated_at=NOW()
                WHERE job_id=%s AND status='running' AND lease_owner=%s
                  AND lease_token=%s::uuid AND lease_generation=%s AND lease_expires_at>NOW()
                RETURNING job_id
                """,
                (_json({**result, "persisted_observation_ids": observation_ids}),
                 claim.job_id, claim.lease_owner, claim.lease_token, claim.lease_generation),
            )
            if cursor.fetchone() is None:
                raise AnalysisJobLeaseLost("The visual analysis job lease was lost before completion")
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
        allow_paused_run_id: int | None = None,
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
        self.visual_nova_service_factory = (
            lambda: NovaLiteInferenceService(total_max_attempts=1)
            if nova_lite_service_factory is get_nova_lite_inference_service
            else nova_lite_service_factory()
        )
        self.nova_only = nova_only
        self.allow_paused_run_id = allow_paused_run_id
        self.lease_seconds = lease_seconds
        self.imagery_timeout_seconds = imagery_timeout_seconds

    def run_one(self, *, job_ids: list[int] | None = None) -> BatchWorkerResult:
        claim = claim_next_analysis_job(
            self.worker_id,
            lease_seconds=self.lease_seconds,
            connection_factory=self.connection_factory,
            job_ids=job_ids,
            allow_paused_run_id=self.allow_paused_run_id,
        )
        if claim is None:
            return BatchWorkerResult(status="idle")
        requested_size = claim.source_metadata.get("requested_size") or {}
        width = requested_size.get("width")
        height = requested_size.get("height")
        configuration_version = claim.source_metadata.get(
            "view_configuration_version"
        )
        visual_version = _combined_visual_version(claim.inference_config_version)
        combined_visual = visual_version is not None
        combined = combined_visual or any(
            claim.inference_config_version.endswith(":" + version)
            for version in (
                NOVA_LITE_COMBINED_CONFIG_VERSION,
                NOVA_LITE_COMBINED_PREVIOUS_VERSION,
            )
        )
        visual_analysis = claim.inference_config_version.endswith(
            ":" + URBAN_VISUAL_ANALYSIS_VERSION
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
            require_fresh_physical_view=combined,
            require_fresh_panorama=claim.source_metadata.get("require_fresh_panorama") is True,
        )
        try:
            if visual_analysis:
                if claim.intelligence_type != "urban" or not isinstance(
                    claim.source_metadata.get("road_forward"), bool
                ):
                    raise AnalysisJobValidationError("Visual analysis job is invalid")
                _validate_visual_refetch_before_fetch(
                    claim, connection_factory=self.connection_factory,
                )
                visual_nova_service = self.visual_nova_service_factory()
                visual_nova_service.validate_configuration()
            paired_building_run_id = claim.source_metadata.get("paired_building_run_id")
            if combined and (
                claim.intelligence_type != "urban"
                or isinstance(paired_building_run_id, bool)
                or not isinstance(paired_building_run_id, int)
                or paired_building_run_id <= 0
            ):
                raise AnalysisJobValidationError("Combined analysis job linkage is invalid")
            if not combined and paired_building_run_id is not None:
                raise AnalysisJobValidationError("Unexpected combined analysis job linkage")
            if combined:
                _validate_combined_job_before_fetch(
                    claim, paired_building_run_id,
                    connection_factory=self.connection_factory,
                )
            if combined_visual:
                combined_nova_service = self.visual_nova_service_factory()
                combined_nova_service.validate_configuration()
            if claim.intelligence_type == "building":
                building_nova_service = self.nova_lite_service_factory()
                building_nova_service.validate_configuration()
            image = self.imagery_adapter.fetch(
                request,
                timeout_seconds=self.imagery_timeout_seconds,
            )
            validate_authorized_image_for_job(claim, image)
            if visual_analysis:
                visual_result = analyze_urban_visual_image(
                    visual_nova_service, image.pixels, image.content_type,
                    road_forward=claim.source_metadata["road_forward"],
                )
                observation_ids = ingest_urban_visual_analysis(
                    claim, image, visual_result, connection_factory=self.connection_factory,
                )
                return BatchWorkerResult(
                    status="completed", job_id=claim.job_id,
                    observation_ids=observation_ids, detection_count=len(observation_ids),
                )
            inference = None
            additional_inference_results = []
            combined_visual_result = None
            if claim.intelligence_type == "building":
                inference = building_nova_service.analyze_building_image(
                    image.pixels,
                    image.content_type,
                    claim.confidence_threshold,
                )
            elif not self.nova_only and not combined:
                inference_service = self.inference_service_factory()
                inference = inference_service.infer(
                    image.pixels,
                    image.content_type,
                    claim.confidence_threshold,
                )
            if claim.intelligence_type == "urban":
                nova_service = (
                    combined_nova_service if combined_visual else self.nova_lite_service_factory()
                )
                if combined:
                    kwargs = {"road_forward": claim.source_metadata["road_forward"]} if combined_visual else {}
                    if visual_version == NOVA_LITE_COMBINED_VISUAL_OLDER_VERSION:
                        kwargs["accessibility_priority"] = False
                    combined_results = nova_service.analyze_combined_image(
                        image.pixels, image.content_type, claim.confidence_threshold, **kwargs,
                    )
                    if combined_visual:
                        combined_visual_result = combined_results["visual"]
                    additional_inference_results.extend([
                        combined_results["urban"], combined_results["building"],
                    ])
                else:
                    additional_inference_results.append(nova_service.infer(
                        image.pixels, image.content_type, claim.confidence_threshold,
                    ))
            observation_ids = ingest_completed_analysis_job(
                claim,
                image,
                inference,
                additional_inference_results=additional_inference_results,
                paired_building_run_id=paired_building_run_id if combined else None,
                visual_result=combined_visual_result,
                connection_factory=self.connection_factory,
            )
            detection_count = (
                len(inference.get("buildings", []))
                if claim.intelligence_type == "building"
                else (
                    (len(inference.get("detections", [])) if inference else 0)
                    + sum(
                        len(result.get("detections", []))
                        + len(result.get("buildings", []))
                        for result in additional_inference_results
                    )
                )
            )
            return BatchWorkerResult(
                status="completed",
                job_id=claim.job_id,
                observation_ids=observation_ids,
                detection_count=detection_count,
            )
        except (ImageryAuthorizationError, ImageryUnavailableError) as error:
            if isinstance(error, ImageryDuplicateRetrievalError):
                reason = "imagery_retrieval_already_recorded"
                reason_code = "imagery_duplicate_retrieval"
            else:
                reason = (
                    "imagery_authorization_rejected"
                    if isinstance(error, ImageryAuthorizationError)
                    else "imagery_unavailable"
                )
                reason_code = reason
            try:
                mark_analysis_job_skipped(
                    claim, reason, connection_factory=self.connection_factory
                )
            except AnalysisJobLeaseLost:
                return BatchWorkerResult(
                    status="lease_lost", job_id=claim.job_id, reason_code=reason_code
                )
            return BatchWorkerResult(
                status="skipped", job_id=claim.job_id, reason_code=reason_code
            )
        except AnalysisJobLeaseLost:
            return BatchWorkerResult(status="lease_lost", job_id=claim.job_id)
        except (
            ImageryTemporaryError,
            AnalysisJobValidationError,
            UrbanAssetInferenceError,
            OSError,
        ) as error:
            diagnostic = sanitized_failure_diagnostic(error)
            if isinstance(error, ImageryTemporaryError):
                reason = "imagery_temporary_failure"
            elif isinstance(error, AnalysisJobValidationError):
                reason = "analysis_validation_failure"
            elif isinstance(error, InferenceConfigurationError):
                reason = "inference_configuration_failure"
            elif isinstance(error, UrbanAssetInferenceError):
                reason = (
                    "inference_service_failure"
                    if diagnostic.get("provider_error_code") in {
                        "AccessDeniedException", "ThrottlingException",
                        "ServiceUnavailableException", "ResourceNotFoundException",
                        "ValidationException",
                    }
                    else "inference_failure"
                )
            else:
                reason = "worker_io_failure"
            try:
                mark_analysis_job_failed(
                    claim,
                    reason,
                    diagnostic=diagnostic,
                    connection_factory=self.connection_factory,
                )
            except AnalysisJobLeaseLost:
                return BatchWorkerResult(
                    status="lease_lost", job_id=claim.job_id, reason_code=reason
                )
            return BatchWorkerResult(status="failed", job_id=claim.job_id, reason_code=reason)
        except Exception as error:
            reason = "worker_unexpected_failure"
            try:
                mark_analysis_job_failed(
                    claim,
                    reason,
                    diagnostic=sanitized_failure_diagnostic(error),
                    connection_factory=self.connection_factory,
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
