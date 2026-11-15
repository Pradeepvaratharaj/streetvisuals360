"""Street-scoped orchestration over the existing per-view urban asset pipeline."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from database import get_database_connection
from schemas.streetview_static_preparation import StaticViewConfiguration
from schemas.urban_asset_analysis import CameraLocation, ImageryAuthorization
from services.authorized_imagery_service import (
    GOOGLE_STATIC_PROVIDER,
    GoogleStreetViewAdapterSettings,
    ImageryAuthorizationError,
    load_imagery_authorization_record,
)
from services.imagery_authorization_scope_service import (
    validate_imagery_authorization_scope,
)
from services.streetview_static_preparation_service import (
    authorized_view_to_scheduler_payload,
    prepare_static_view_dry_run,
)
from services.urban_asset_analysis_service import (
    build_job_idempotency_key,
    register_analysis_model,
)
from services.urban_asset_inference_service import UrbanAssetInferenceSettings
from services.nova_lite_inference_service import (
    NOVA_LITE_BUILDING_CONFIG_VERSION,
    NOVA_LITE_BUILDING_MODEL_NAME,
    NOVA_LITE_CONFIG_VERSION,
    NOVA_LITE_MODEL_NAME,
    NOVA_LITE_PROVIDER,
    NovaLiteSettings,
)


ConnectionFactory = Callable[[], Any]
ScopeValidator = Callable[[CameraLocation, ImageryAuthorization], Any]


class StreetBatchError(RuntimeError):
    pass


class StreetBatchNotFoundError(StreetBatchError):
    pass


class StreetBatchConfigurationError(StreetBatchError):
    pass


class StreetBatchQuotaError(StreetBatchError):
    pass


class StreetBatchConflictError(StreetBatchError):
    pass


@dataclass(frozen=True)
class StreetBatchModel:
    name: str
    version: str
    artifact_sha256: str
    provider: str = "ultralytics"
    model_type: str = "object_detection"

    @classmethod
    def from_environment(cls) -> "StreetBatchModel":
        settings = UrbanAssetInferenceSettings.from_environment()
        return cls(
            name="yolo11m-urban-assets",
            version=settings.model_version,
            artifact_sha256=settings.expected_sha256,
        )

    @classmethod
    def building_from_environment(cls) -> "StreetBatchModel":
        settings = NovaLiteSettings.from_environment()
        identity = hashlib.sha256(
            _json({
                "model_id": settings.model_id,
            }).encode("utf-8")
        ).hexdigest()
        return cls(
            name=NOVA_LITE_BUILDING_MODEL_NAME,
            version=settings.model_id,
            artifact_sha256=identity,
            provider=NOVA_LITE_PROVIDER,
            model_type="vision_language",
        )


def load_configured_google_authorization() -> ImageryAuthorization:
    settings = GoogleStreetViewAdapterSettings.from_environment()
    path = settings.authorization_record_path
    if path is None:
        raise StreetBatchConfigurationError(
            "Google imagery authorization record is not configured"
        )
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        reference = str(payload.get("reference", "")).strip()
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise StreetBatchConfigurationError(
            "Google imagery authorization record is unavailable"
        ) from error
    if not reference:
        raise StreetBatchConfigurationError(
            "Google imagery authorization reference is missing"
        )
    try:
        return load_imagery_authorization_record(
            Path(path),
            expected_provider=GOOGLE_STATIC_PROVIDER,
            expected_reference=reference,
        )
    except ImageryAuthorizationError as error:
        raise StreetBatchConfigurationError(str(error)) from error


def _row_dict(cursor, row: tuple | None) -> dict | None:
    if row is None:
        return None
    return {
        description.name: value
        for description, value in zip(cursor.description, row, strict=True)
    }


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def list_street_panorama_candidates(
    street_id: str,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> tuple[dict, list[dict]]:
    """Return verified candidates for one stable street, deduplicated by panorama."""
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT street_id, display_name FROM resolved_streets WHERE street_id=%s",
                (street_id,),
            )
            street = _row_dict(cursor, cursor.fetchone())
            if street is None:
                raise StreetBatchNotFoundError("Resolved street was not found")
            cursor.execute(
                """
                WITH eligible AS (
                    SELECT sample.id AS checkpoint_sample_id,
                           sample.panorama_id, sample.panorama_geometry,
                           sample.road_id,
                           COUNT(*) OVER (
                               PARTITION BY sample.panorama_id
                           ) AS checkpoint_reference_count,
                           DEGREES(ST_Azimuth(
                               ST_LineInterpolatePoint(
                                   component.geometry,
                                   GREATEST(COALESCE(sample.measure_fraction, 0.5)
                                       - 0.0005, 0)
                               ),
                               ST_LineInterpolatePoint(
                                   component.geometry,
                                   LEAST(COALESCE(sample.measure_fraction, 0.5)
                                       + 0.0005, 1)
                               )
                           )) AS candidate_heading,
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
                    FROM resolved_street_roads AS link
                    JOIN roads AS road ON road.id = link.road_id
                    JOIN streetview_samples AS sample ON sample.road_id = road.id
                    JOIN LATERAL (
                        SELECT dump.geom::geometry(LineString, 4326) AS geometry
                        FROM ST_Dump(road.geometry) AS dump
                        WHERE COALESCE(dump.path[1], 1) =
                              COALESCE(sample.component_index, 1)
                        LIMIT 1
                    ) AS component ON TRUE
                    WHERE link.street_id = %s
                      AND sample.availability = 'available'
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
                SELECT panorama_id, checkpoint_sample_id, road_id,
                       ST_Y(panorama_geometry) AS camera_latitude,
                       ST_X(panorama_geometry) AS camera_longitude,
                       candidate_heading, road_distance_m,
                       checkpoint_reference_count,
                       TRUE AS inside_study_area, TRUE AS road_verified,
                       ARRAY[%s::text] AS street_ids
                FROM eligible
                WHERE panorama_rank = 1
                ORDER BY panorama_id
                """,
                (street_id, street_id),
            )
            return street, [_row_dict(cursor, row) for row in cursor.fetchall()]


def _batch_identity(
    street_id: str,
    model: StreetBatchModel,
    nova_settings: NovaLiteSettings,
    configuration: StaticViewConfiguration,
    confidence_threshold: float,
    intelligence_type: str = "urban",
) -> tuple[str, str]:
    if intelligence_type not in {"urban", "building"}:
        raise ValueError("Unsupported street batch intelligence type")
    identity = {
        "confidence_threshold": confidence_threshold,
        "configuration": configuration.model_dump(),
        "model_sha256": model.artifact_sha256,
        "model_version": model.version,
        "nova_lite_model_id": nova_settings.model_id,
        "nova_lite_region": nova_settings.region,
        "street_id": street_id,
    }
    if intelligence_type != "urban":
        identity["intelligence_type"] = intelligence_type
    if intelligence_type == "building":
        identity["building_config_version"] = NOVA_LITE_BUILDING_CONFIG_VERSION
    digest = hashlib.sha256(_json(identity).encode("utf-8")).hexdigest()
    prefix = "building-street-batch" if intelligence_type == "building" else "urban-asset-street-batch"
    return digest, f"{prefix}:{digest}"


def _remaining_quota(
    cursor,
    authorization: ImageryAuthorization,
    required_requests: int = 0,
    *,
    persist_increase: bool = True,
) -> int:
    maximum = authorization.restrictions.get("maximum_images")
    if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum <= 0:
        raise StreetBatchConfigurationError(
            "Authorization maximum_images must be a positive integer"
        )
    if required_requests < 0:
        raise ValueError("required_requests cannot be negative")
    cursor.execute(
        """
        SELECT quota_id, maximum_image_count, reserved_requests,
               consumed_requests, authorization_expires_at
        FROM imagery_authorization_quotas
        WHERE source_provider=%s AND authorization_reference=%s
        FOR UPDATE
        """,
        (GOOGLE_STATIC_PROVIDER, authorization.reference),
    )
    row = cursor.fetchone()
    if row is None:
        return maximum

    quota_id, persisted_maximum, reserved, consumed, persisted_expiry = row
    if persisted_expiry != authorization.expires_at:
        raise StreetBatchConfigurationError(
            "Persisted imagery quota expiry does not match the authorization"
        )
    accounted = int(reserved) + int(consumed)
    required_maximum = accounted + required_requests
    if (
        persist_increase
        and required_maximum > int(persisted_maximum)
        and required_maximum <= maximum
    ):
        cursor.execute(
            """
            UPDATE imagery_authorization_quotas
            SET maximum_image_count=%s, updated_at=NOW()
            WHERE quota_id=%s
            """,
            (required_maximum, quota_id),
        )
        persisted_maximum = required_maximum
    effective_maximum = (
        min(int(persisted_maximum), maximum)
        if persist_increase
        else maximum
    )
    return max(0, effective_maximum - accounted)


def schedule_street_batch(
    street_id: str,
    authorization: ImageryAuthorization,
    model: StreetBatchModel,
    *,
    confidence_threshold: float = 0.25,
    configuration: StaticViewConfiguration | None = None,
    requested_query: str | None = None,
    intelligence_type: str = "urban",
    connection_factory: ConnectionFactory = get_database_connection,
    scope_validator: ScopeValidator = validate_imagery_authorization_scope,
) -> dict:
    if not 0 < confidence_threshold <= 1:
        raise ValueError("confidence_threshold must be greater than 0 and at most 1")
    if intelligence_type not in {"urban", "building"}:
        raise ValueError("Unsupported street batch intelligence type")
    config = configuration or StaticViewConfiguration(max_views_per_panorama=4)
    inference_config_version = (
        f"{config.configuration_version}:{NOVA_LITE_BUILDING_CONFIG_VERSION}"
        if intelligence_type == "building"
        else config.configuration_version
    )
    _, candidates = list_street_panorama_candidates(
        street_id, connection_factory=connection_factory
    )
    authorized_candidates = []
    excluded_scope = 0
    for candidate in candidates:
        location = CameraLocation(
            latitude=candidate["camera_latitude"],
            longitude=candidate["camera_longitude"],
        )
        try:
            scope_validator(location, authorization)
        except ImageryAuthorizationError:
            excluded_scope += 1
            continue
        authorized_candidates.append(candidate)
    report = prepare_static_view_dry_run(
        configuration=config,
        candidates=authorized_candidates,
        authorization=authorization,
    )
    views = [
        view
        for view in report.views
        if view.street_id == street_id and view.street_association == "stable"
    ]
    if not views:
        raise StreetBatchConfigurationError(
            "No authorized verified Street View viewpoints are available for this street"
        )
    nova_settings = NovaLiteSettings.from_environment()
    batch_key, target_reference = _batch_identity(
        street_id, model, nova_settings, config, confidence_threshold,
        intelligence_type,
    )
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (batch_key,))
            cursor.execute(
                """
                SELECT run_id FROM analysis_runs
                WHERE intelligence_type=%s AND target_type='street'
                  AND target_street_id=%s AND target_reference=%s
                ORDER BY run_id LIMIT 1
                """,
                (intelligence_type, street_id, target_reference),
            )
            existing = cursor.fetchone()
            if existing is not None:
                run_id = existing[0]
                created = False
            else:
                planned_views = []
                for view in views:
                    planned, _ = authorized_view_to_scheduler_payload(
                        view, authorization, analysis_run_id=1, model_id=1,
                        model_version=model.version, model_sha256=model.artifact_sha256,
                        inference_config_version=inference_config_version,
                        confidence_threshold=confidence_threshold,
                    )
                    planned_views.append(
                        (view, planned, build_job_idempotency_key(planned))
                    )
                view_keys = [item[2] for item in planned_views]
                cursor.execute(
                    "SELECT idempotency_key FROM urban_asset_analysis_jobs WHERE idempotency_key=ANY(%s)",
                    (view_keys,),
                )
                known_keys = {item[0] for item in cursor.fetchall()}
                cursor.execute(
                    """
                    SELECT ledger.source_image_identifier, ledger.view_identifier
                    FROM imagery_retrieval_ledger AS ledger
                    JOIN imagery_authorization_quotas AS quota
                      ON quota.quota_id=ledger.quota_id
                    WHERE quota.source_provider=%s
                      AND quota.authorization_reference=%s
                    """,
                    (GOOGLE_STATIC_PROVIDER, authorization.reference),
                )
                recorded_retrievals = set(cursor.fetchall())
                eligible_plans = [
                    item
                    for item in planned_views
                    if item[2] in known_keys
                    or (
                        item[1].source_image_identifier,
                        item[1].view_identifier,
                    ) not in recorded_retrievals
                ]
                excluded_previously_retrieved = len(planned_views) - len(eligible_plans)
                if not eligible_plans:
                    raise StreetBatchConfigurationError(
                        "All prepared viewpoints already have imagery retrieval records"
                    )
                views = [item[0] for item in eligible_plans]
                view_keys = [item[2] for item in eligible_plans]
                new_requests = len(set(view_keys) - known_keys)
                remaining = _remaining_quota(cursor, authorization, new_requests)
                if new_requests > remaining:
                    raise StreetBatchQuotaError(
                        f"Batch requires {new_requests} new image requests but only "
                        f"{remaining} authorized quota slots remain"
                    )
                model_metadata = (
                    {"inference_identity_sha256": model.artifact_sha256}
                    if intelligence_type == "building"
                    else {"artifact_sha256": model.artifact_sha256}
                )
                cursor.execute(
                    """
                    INSERT INTO ai_models (
                        model_name, model_version, provider, model_type, metadata
                    ) VALUES (%s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (model_name, model_version, provider)
                    DO UPDATE SET model_type=EXCLUDED.model_type,
                                  metadata=EXCLUDED.metadata
                    RETURNING model_id
                    """,
                    (
                        model.name, model.version, model.provider, model.model_type,
                        _json(model_metadata),
                    ),
                )
                model_id = cursor.fetchone()[0]
                metadata = {
                    "batch_key": batch_key,
                    "configuration": config.model_dump(),
                    "inference_config_version": inference_config_version,
                    "unique_panoramas": report.unique_panorama_candidates,
                    "scheduled_viewpoints": len(views),
                    "excluded_outside_authorized_scope": excluded_scope,
                    "excluded_previously_retrieved": excluded_previously_retrieved,
                    "duplicate_handling": "conservative_no_cross_view_assumption",
                }
                cursor.execute(
                    """
                    INSERT INTO analysis_runs (
                        intelligence_type, target_type, target_street_id,
                        target_reference, status, requested_query,
                        processing_metadata
                    ) VALUES (%s, 'street', %s, %s, 'pending', %s, %s::jsonb)
                    RETURNING run_id
                    """,
                    (
                        intelligence_type, street_id, target_reference,
                        requested_query, _json(metadata),
                    ),
                )
                run_id = cursor.fetchone()[0]
                if intelligence_type == "urban":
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
                cursor.execute(
                    """
                    INSERT INTO analysis_run_models (
                        run_id, model_id, model_role, inference_metadata
                    ) VALUES (%s, %s, 'primary', %s::jsonb)
                    """,
                    (
                        run_id,
                        model_id,
                        _json({
                            "confidence_threshold": confidence_threshold,
                            "inference_config_version": inference_config_version,
                        }),
                    ),
                )
                job_ids = []
                for view in views:
                    payload, _ = authorized_view_to_scheduler_payload(
                        view,
                        authorization,
                        analysis_run_id=run_id,
                        model_id=model_id,
                        model_version=model.version,
                        model_sha256=model.artifact_sha256,
                        inference_config_version=inference_config_version,
                        confidence_threshold=confidence_threshold,
                    )
                    values = payload.model_dump()
                    job_key = build_job_idempotency_key(payload)
                    cursor.execute(
                        """
                        INSERT INTO urban_asset_analysis_jobs (
                            idempotency_key, analysis_run_id, model_id,
                            checkpoint_sample_id, source_provider,
                            source_image_identifier, view_identifier,
                            camera_geometry, heading, pitch, field_of_view,
                            model_version, model_sha256,
                            inference_config_version, confidence_threshold,
                            road_id, street_id, source_authorization_reference,
                            source_metadata
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s, %s,
                            ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s::jsonb
                        )
                        ON CONFLICT (idempotency_key) DO NOTHING
                        RETURNING job_id
                        """,
                        (
                            job_key, run_id, model_id,
                            values["checkpoint_sample_id"], values["source_provider"],
                            values["source_image_identifier"], values["view_identifier"],
                            values["camera_location"]["longitude"],
                            values["camera_location"]["latitude"],
                            values["heading"], values["pitch"],
                            values["field_of_view"], values["model_version"],
                            values["model_sha256"],
                            values["inference_config_version"],
                            values["confidence_threshold"], values["road_id"],
                            values["street_id"],
                            values["source_authorization_reference"],
                            _json(values["source_metadata"]),
                        ),
                    )
                    inserted = cursor.fetchone()
                    if inserted is None:
                        # A view is globally idempotent, not owned exclusively by
                        # this batch. Keep its original run and evidence intact.
                        cursor.execute(
                            "SELECT job_id FROM urban_asset_analysis_jobs WHERE idempotency_key=%s",
                            (job_key,),
                        )
                        inserted = cursor.fetchone()
                    job_ids.append(inserted[0])
                cursor.execute(
                    "UPDATE analysis_runs SET processing_metadata=processing_metadata || %s::jsonb WHERE run_id=%s",
                    (_json({"street_job_ids": job_ids, "new_image_requests": new_requests}), run_id),
                )
                created = True
    progress = (
        get_building_street_batch_progress(
            run_id, connection_factory=connection_factory
        )
        if intelligence_type == "building"
        else get_street_batch_progress(
            run_id, connection_factory=connection_factory
        )
    )
    progress.update(
        {
            "created": created,
            "unique_panoramas": report.unique_panorama_candidates,
            "scheduled_viewpoints": len(views),
            "excluded_outside_authorized_scope": excluded_scope,
        }
    )
    return progress


def get_street_batch_progress(
    run_id: int,
    *,
    intelligence_type: str = "urban",
    connection_factory: ConnectionFactory = get_database_connection,
) -> dict:
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT run.run_id, run.target_street_id AS street_id,
                       street.display_name AS street_name,
                       run.processing_metadata, run.created_at,
                       run.started_at, run.completed_at,
                       COUNT(job.job_id)::int AS total_viewpoints,
                       COUNT(*) FILTER (WHERE job.status='pending')::int AS pending,
                       COUNT(*) FILTER (WHERE job.status='running')::int AS running,
                       COUNT(*) FILTER (WHERE job.status='completed')::int AS completed,
                       COUNT(*) FILTER (WHERE job.status='failed')::int AS failed,
                       COUNT(*) FILTER (WHERE job.status='skipped')::int AS skipped
                FROM analysis_runs AS run
                JOIN resolved_streets AS street
                  ON street.street_id=run.target_street_id
                LEFT JOIN urban_asset_analysis_jobs AS job
                  ON job.analysis_run_id=run.run_id
                     OR run.processing_metadata->'street_job_ids' @> jsonb_build_array(job.job_id)
                WHERE run.run_id=%s AND run.intelligence_type=%s
                  AND run.target_type='street'
                GROUP BY run.run_id, street.display_name
                """,
                (run_id, intelligence_type),
            )
            row = _row_dict(cursor, cursor.fetchone())
            if row is None:
                raise StreetBatchNotFoundError("Street analysis batch was not found")
            total = row["total_viewpoints"]
            completed = row["completed"]
            failed = row["failed"]
            skipped = row["skipped"]
            processed = completed + failed + skipped
            if row["running"]:
                status = "running"
            elif row["pending"]:
                status = "running" if processed else "pending"
            elif completed == total and total:
                status = "completed"
            elif completed:
                status = "partial"
            else:
                status = "failed"
            class_column = (
                "COALESCE(NULLIF(object_subtype, ''), object_type)"
                if intelligence_type == "building"
                else "object_type"
            )
            model_class_column = (
                "COALESCE(NULLIF(observation.object_subtype, ''), "
                "observation.object_type)"
                if intelligence_type == "building"
                else "observation.object_type"
            )
            cursor.execute(
                f"""
                SELECT {class_column}, COUNT(*)::int,
                       COUNT(DISTINCT canonical_object_id) FILTER (
                           WHERE canonical_object_id IS NOT NULL
                             AND review_status='human_verified'
                       )::int
                FROM ai_observations
                WHERE (run_id=%s OR metadata->>'analysis_job_id' IN (
                    SELECT jsonb_array_elements_text(processing_metadata->'street_job_ids')
                    FROM analysis_runs WHERE run_id=%s
                ))
                  AND metadata->>'observation_set' IS DISTINCT FROM 'old'
                  AND (intelligence_type <> 'urban' OR object_type <> 'ac_condenser')
                GROUP BY {class_column}
                ORDER BY {class_column}
                """,
                (run_id, run_id),
            )
            counts = cursor.fetchall()
            raw_by_class = {item[0]: item[1] for item in counts}
            unique_by_class = {item[0]: item[2] for item in counts}
            cursor.execute(
                f"""
                SELECT model.model_name,
                       {model_class_column},
                       COUNT(*)::int
                FROM ai_observations AS observation
                JOIN ai_models AS model ON model.model_id=observation.model_id
                WHERE (observation.run_id=%s OR observation.metadata->>'analysis_job_id' IN (
                    SELECT jsonb_array_elements_text(processing_metadata->'street_job_ids')
                    FROM analysis_runs WHERE run_id=%s
                ))
                  AND observation.metadata->>'observation_set' IS DISTINCT FROM 'old'
                  AND (observation.intelligence_type <> 'urban'
                       OR observation.object_type <> 'ac_condenser')
                GROUP BY model.model_name, {model_class_column}
                ORDER BY model.model_name, {model_class_column}
                """,
                (run_id, run_id),
            )
            raw_by_model = {}
            for model_name, asset_type, count in cursor.fetchall():
                raw_by_model.setdefault(model_name, {})[asset_type] = count
            cursor.execute(
                """
                SELECT job_id, source_image_identifier AS panorama_id,
                       view_identifier, status,
                       COALESCE(failure_reason, skip_reason, 'unspecified') AS reason_code
                FROM urban_asset_analysis_jobs
                WHERE (analysis_run_id=%s OR job_id IN (
                    SELECT jsonb_array_elements_text(processing_metadata->'street_job_ids')::bigint
                    FROM analysis_runs WHERE run_id=%s
                )) AND status IN ('failed','skipped')
                ORDER BY job_id LIMIT 100
                """,
                (run_id, run_id),
            )
            failures = [_row_dict(cursor, item) for item in cursor.fetchall()]
            progress_metadata = {
                "total_viewpoints": total,
                "processed_viewpoints": processed,
                "completed_viewpoints": completed,
                "failed_viewpoints": failed,
                "skipped_viewpoints": skipped,
                "raw_detection_count": sum(raw_by_class.values()),
                "verified_unique_asset_count": sum(unique_by_class.values()),
            }
            terminal = status in {"completed", "partial", "failed"}
            cursor.execute(
                """
                UPDATE analysis_runs
                SET status=%s,
                    started_at=CASE WHEN %s='pending' THEN started_at
                                    ELSE COALESCE(started_at, NOW()) END,
                    completed_at=CASE WHEN %s THEN COALESCE(completed_at, NOW())
                                      ELSE NULL END,
                    processing_metadata=processing_metadata || %s::jsonb,
                    updated_at=NOW()
                WHERE run_id=%s
                RETURNING started_at, completed_at, processing_metadata
                """,
                (status, status, terminal, _json(progress_metadata), run_id),
            )
            updated = cursor.fetchone()
    return {
        "run_id": row["run_id"],
        "street_id": row["street_id"],
        "street_name": row["street_name"],
        "status": status,
        "total_viewpoints": total,
        "pending_viewpoints": row["pending"],
        "running_viewpoints": row["running"],
        "completed_viewpoints": completed,
        "failed_viewpoints": failed,
        "skipped_viewpoints": skipped,
        "processed_viewpoints": processed,
        "raw_detection_count": sum(raw_by_class.values()),
        "raw_detection_counts_by_class": raw_by_class,
        "raw_detection_counts_by_model": raw_by_model,
        "verified_unique_asset_count": sum(unique_by_class.values()),
        "verified_unique_asset_counts_by_class": unique_by_class,
        "unique_asset_count_basis": "human_verified_canonical_objects",
        "duplicate_handling": "conservative_no_cross_view_assumption",
        "failures": failures,
        "processing_metadata": updated[2],
        "created_at": row["created_at"].isoformat(),
        "started_at": updated[0].isoformat() if updated[0] else None,
        "completed_at": updated[1].isoformat() if updated[1] else None,
    }


def get_building_street_batch_progress(
    run_id: int,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> dict:
    progress = get_street_batch_progress(
        run_id,
        intelligence_type="building",
        connection_factory=connection_factory,
    )
    return {
        "run_id": progress["run_id"],
        "street_id": progress["street_id"],
        "street_name": progress["street_name"],
        "status": progress["status"],
        "total_viewpoints": progress["total_viewpoints"],
        "pending_viewpoints": progress["pending_viewpoints"],
        "running_viewpoints": progress["running_viewpoints"],
        "completed_viewpoints": progress["completed_viewpoints"],
        "failed_viewpoints": progress["failed_viewpoints"],
        "skipped_viewpoints": progress["skipped_viewpoints"],
        "processed_viewpoints": progress["processed_viewpoints"],
        "building_observation_count": progress["raw_detection_count"],
        "observation_counts_by_use": progress["raw_detection_counts_by_class"],
        "observation_counts_by_model": progress["raw_detection_counts_by_model"],
        "failures": progress["failures"],
        "processing_metadata": progress["processing_metadata"],
        "created_at": progress["created_at"],
        "started_at": progress["started_at"],
        "completed_at": progress["completed_at"],
    }


def retry_failed_street_batch_jobs(
    run_id: int,
    *,
    approved_by: str,
    reason: str,
    intelligence_type: str = "urban",
    connection_factory: ConnectionFactory = get_database_connection,
) -> dict:
    if not approved_by.strip() or not reason.strip():
        raise ValueError("approved_by and reason are required")
    if intelligence_type not in {"urban", "building"}:
        raise ValueError("Unsupported street batch intelligence type")
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE urban_asset_analysis_jobs
                SET status='pending', failure_reason=NULL,
                    retry_approved_by=%s, retry_reason=%s,
                    last_retried_at=NOW(), updated_at=NOW()
                WHERE analysis_run_id=%s AND status='failed'
                RETURNING job_id
                """,
                (approved_by.strip(), reason.strip(), run_id),
            )
            retried = len(cursor.fetchall())
            cursor.execute(
                """
                UPDATE analysis_runs
                SET status=CASE WHEN %s > 0 THEN 'pending' ELSE status END,
                    completed_at=CASE WHEN %s > 0 THEN NULL ELSE completed_at END,
                    processing_metadata=processing_metadata || %s::jsonb,
                    updated_at=NOW()
                WHERE run_id=%s AND intelligence_type=%s
                  AND target_type='street'
                RETURNING run_id
                """,
                (
                    retried,
                    retried,
                    _json({
                        "last_retry_approved_by": approved_by.strip(),
                        "last_retry_reason": reason.strip(),
                        "retried_jobs": retried,
                        "quota_accounting": "preserved",
                    }),
                    run_id,
                    intelligence_type,
                ),
            )
            if cursor.fetchone() is None:
                raise StreetBatchNotFoundError("Street analysis batch was not found")
    progress = (
        get_building_street_batch_progress(
            run_id, connection_factory=connection_factory
        )
        if intelligence_type == "building"
        else get_street_batch_progress(run_id, connection_factory=connection_factory)
    )
    return {
        "run_id": run_id,
        "retried_jobs": retried,
        "status": progress["status"],
        "quota_accounting": "preserved",
    }
