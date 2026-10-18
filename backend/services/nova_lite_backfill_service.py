"""Bounded Nova Lite-only reanalysis of previously retrieved study-area views."""

import hashlib
import json
from collections import Counter, defaultdict
from contextlib import contextmanager

from database import get_database_connection
from schemas.urban_asset_analysis import CameraLocation, UrbanAssetJobCreate
from services.authorized_imagery_service import (
    GOOGLE_STATIC_PROVIDER,
    GoogleStreetViewAdapterSettings,
)
from services.imagery_authorization_scope_service import (
    validate_imagery_authorization_scope,
)
from services.imagery_quota_service import (
    get_quota_status,
    increase_authorization_quota,
)
from services.nova_lite_inference_service import (
    NOVA_LITE_CONFIG_VERSION,
    NOVA_LITE_MODEL_NAME,
    NOVA_LITE_PROVIDER,
    NovaLiteInferenceService,
    NovaLiteSettings,
)
from services.street_batch_analysis_service import (
    StreetBatchConfigurationError,
    load_configured_google_authorization,
)
from services.streetview_static_preparation_service import build_view_identifier
from services.urban_asset_analysis_service import (
    UrbanAssetBatchWorker,
    create_or_get_analysis_job,
    register_analysis_model,
)
from services.authorized_imagery_service import GoogleStreetViewStaticApiAdapter


BACKFILL_CONFIG_VERSION = "nova-lite-only-backfill-v1"
MAX_PANORAMAS = 1269
DEFAULT_PANORAMAS = 10
VIEWS_PER_PANORAMA = 4
HEADINGS = (0.0, 90.0, 180.0, 270.0)


class NovaLiteBackfillError(ValueError):
    pass


def _as_dict(cursor, row):
    return {
        column.name: value
        for column, value in zip(cursor.description, row, strict=True)
    }


def plan_nova_lite_backfill(
    source_run_id: int,
    maximum_panoramas: int = DEFAULT_PANORAMAS,
    *,
    exclude_run_id: int = 485,
    connection_factory=get_database_connection,
):
    if source_run_id <= 0:
        raise ValueError("source_run_id must be positive")
    if exclude_run_id <= 0 or exclude_run_id == source_run_id:
        raise ValueError("exclude_run_id must be positive and different from source_run_id")
    if not 1 <= maximum_panoramas <= MAX_PANORAMAS:
        raise ValueError(f"maximum_panoramas must be between 1 and {MAX_PANORAMAS}")

    with connection_factory() as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        run_row = connection.execute(
            """
            SELECT processing_metadata
            FROM analysis_runs
            WHERE run_id=%s AND intelligence_type='urban'
              AND target_type='study_area'
            """,
            (source_run_id,),
        ).fetchone()
        if not run_row or not run_row[0].get("area_job_ids"):
            raise NovaLiteBackfillError("A saved study-area run with jobs is required")
        job_ids = run_row[0]["area_job_ids"]
        excluded_run = connection.execute(
            """
            SELECT processing_metadata
            FROM analysis_runs
            WHERE run_id=%s AND intelligence_type='urban'
              AND target_type='study_area'
            """,
            (exclude_run_id,),
        ).fetchone()
        if not excluded_run or not excluded_run[0].get("area_job_ids"):
            raise NovaLiteBackfillError("The Nova test run to exclude was not found")
        excluded_job_ids = excluded_run[0]["area_job_ids"]
        excluded_rows = connection.execute(
            """
            SELECT DISTINCT source_image_identifier
            FROM urban_asset_analysis_jobs
            WHERE job_id=ANY(%s)
            """,
            (excluded_job_ids,),
        ).fetchall()
        excluded_panoramas = {row[0] for row in excluded_rows}
        cursor = connection.execute(
            """
            SELECT job.job_id, job.model_id, job.checkpoint_sample_id,
                   job.source_provider, job.source_image_identifier,
                   ST_Y(job.camera_geometry) AS camera_latitude,
                   ST_X(job.camera_geometry) AS camera_longitude,
                   job.heading, job.pitch,
                   job.field_of_view, job.model_version, job.model_sha256,
                   job.confidence_threshold, job.road_id, job.street_id,
                   job.source_authorization_reference, job.source_metadata,
                   job.status
            FROM urban_asset_analysis_jobs job
            WHERE job.job_id=ANY(%s)
            ORDER BY job.source_image_identifier, job.heading
            """,
            (job_ids,),
        )
        rows = [_as_dict(cursor, row) for row in cursor.fetchall()]

    grouped = defaultdict(list)
    for row in rows:
        grouped[row["source_image_identifier"]].append(row)
    eligible = []
    for panorama_id, views in sorted(grouped.items()):
        if panorama_id in excluded_panoramas or len(views) != VIEWS_PER_PANORAMA:
            continue
        if sorted(view["heading"] for view in views) != list(HEADINGS):
            continue
        if len({view["source_authorization_reference"] for view in views}) != 1:
            continue
        if len({view["source_provider"] for view in views}) != 1:
            continue
        eligible.append((panorama_id, views))

    if len(eligible) < maximum_panoramas:
        raise NovaLiteBackfillError(
            f"Only {len(eligible)} non-test panoramas have all four source views; "
            f"{maximum_panoramas} were requested"
        )

    selected = eligible[:maximum_panoramas]
    auth = load_configured_google_authorization()
    payloads = []
    for panorama_id, views in selected:
        for source in views:
            if source["source_provider"] != GOOGLE_STATIC_PROVIDER:
                raise NovaLiteBackfillError("Source jobs do not use the authorized Google provider")
            if source["source_authorization_reference"] != auth.reference:
                raise NovaLiteBackfillError("Source jobs do not match the configured authorization")
            location = CameraLocation(
                latitude=source["camera_latitude"],
                longitude=source["camera_longitude"],
            )
            validate_imagery_authorization_scope(location, auth)
            source_metadata = {
                **source["source_metadata"],
                "view_configuration_version": BACKFILL_CONFIG_VERSION,
                "nova_only_backfill": True,
                "backfill_source_run_id": source_run_id,
                "requested_size": source["source_metadata"].get(
                    "requested_size", {"width": 640, "height": 640}
                ),
            }
            view_id = build_view_identifier(
                panorama_id=panorama_id,
                heading=source["heading"],
                pitch=source["pitch"],
                field_of_view=source["field_of_view"],
                width=source_metadata["requested_size"]["width"],
                height=source_metadata["requested_size"]["height"],
                configuration_version=BACKFILL_CONFIG_VERSION,
            )
            payloads.append(
                UrbanAssetJobCreate(
                    analysis_run_id=1,
                    model_id=source["model_id"],
                    checkpoint_sample_id=source["checkpoint_sample_id"],
                    source_provider=source["source_provider"],
                    source_image_identifier=panorama_id,
                    view_identifier=view_id,
                    camera_location=location,
                    heading=source["heading"],
                    pitch=source["pitch"],
                    field_of_view=source["field_of_view"],
                    model_version=source["model_version"],
                    model_sha256=source["model_sha256"],
                    inference_config_version=BACKFILL_CONFIG_VERSION,
                    confidence_threshold=source["confidence_threshold"],
                    road_id=source["road_id"],
                    street_id=source["street_id"],
                    source_authorization_reference=auth.reference,
                    source_metadata=source_metadata,
                )
            )

    settings = GoogleStreetViewAdapterSettings.from_environment()
    if not settings.enabled or not settings.allow_image_retrieval or not settings.api_key:
        raise StreetBatchConfigurationError(
            "Google Street View image retrieval is disabled or not configured"
        )
    quota = get_quota_status(
        GOOGLE_STATIC_PROVIDER,
        auth.reference,
        connection_factory=connection_factory,
    )
    authorization_maximum = auth.restrictions.get("maximum_images")
    if (
        isinstance(authorization_maximum, bool)
        or not isinstance(authorization_maximum, int)
        or authorization_maximum < 1
    ):
        raise NovaLiteBackfillError("The imagery authorization has an invalid image limit")
    accounted_requests = quota.consumed_requests + quota.reserved_requests
    authorized_remaining = authorization_maximum - accounted_requests
    if authorized_remaining < len(payloads):
        raise NovaLiteBackfillError("The imagery authorization has insufficient remaining quota")

    identity = {
        "source_run_id": source_run_id,
        "excluded_test_run_id": exclude_run_id,
        "panoramas": [panorama for panorama, _ in selected],
        "configuration_version": BACKFILL_CONFIG_VERSION,
    }
    batch_id = hashlib.sha256(
        json.dumps(identity, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return {
        "source_run_id": source_run_id,
        "panorama_count": len(selected),
        "unresolved_street_panoramas": sum(
            any(not source["street_id"] for source in views)
            for _panorama_id, views in selected
        ),
        "image_request_limit": len(payloads),
        "nova_inference_limit": len(payloads),
        "authorization_quota_remaining": (
            quota.maximum_image_count - quota.consumed_requests - quota.reserved_requests
        ),
        "authorization_remaining_after_quota_increase": authorized_remaining,
        "batch_id": batch_id,
        "_payloads": payloads,
        "_selected": selected,
    }


def schedule_nova_lite_backfill(
    source_run_id: int,
    maximum_panoramas: int = DEFAULT_PANORAMAS,
    *,
    exclude_run_id: int = 485,
    connection_factory=get_database_connection,
):
    plan = plan_nova_lite_backfill(
        source_run_id,
        maximum_panoramas,
        exclude_run_id=exclude_run_id,
        connection_factory=connection_factory,
    )
    auth = load_configured_google_authorization()
    settings = NovaLiteSettings.from_environment()
    NovaLiteInferenceService(settings).validate_configuration()
    quota = get_quota_status(
        GOOGLE_STATIC_PROVIDER,
        auth.reference,
        connection_factory=connection_factory,
    )
    required_quota = (
        quota.consumed_requests
        + quota.reserved_requests
        + plan["image_request_limit"]
    )
    authorization_maximum = auth.restrictions["maximum_images"]
    if required_quota > authorization_maximum:
        raise NovaLiteBackfillError(
            "The authorized imagery quota cannot cover this backfill"
        )
    if required_quota > quota.maximum_image_count:
        increase_authorization_quota(
            GOOGLE_STATIC_PROVIDER,
            auth.reference,
            required_quota,
            auth.expires_at,
            connection_factory=connection_factory,
        )
    quota = get_quota_status(
        GOOGLE_STATIC_PROVIDER,
        auth.reference,
        connection_factory=connection_factory,
    )
    if quota.remaining_capacity < plan["image_request_limit"]:
        raise NovaLiteBackfillError(
            "The imagery authorization has insufficient remaining quota"
        )
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('sv360-nova-lite-backfill',0))"
            )
            target_reference = f"nova-lite-backfill:{source_run_id}:{plan['batch_id']}"
            cursor.execute(
                "SELECT run_id FROM analysis_runs WHERE target_type='study_area' AND target_reference=%s",
                (target_reference,),
            )
            if cursor.fetchone():
                raise NovaLiteBackfillError(
                    "This exact backfill has already been scheduled; refusing to duplicate it"
                )
            cursor.execute(
                """
                INSERT INTO analysis_runs(
                    intelligence_type, target_type, target_reference, status,
                    processing_metadata
                ) VALUES ('urban','study_area',%s,'pending',%s::jsonb)
                RETURNING run_id
                """,
                (
                    target_reference,
                    json.dumps(
                        {
                            "source_run_id": source_run_id,
                            "excluded_test_run_id": exclude_run_id,
                            "nova_only_backfill": True,
                            "panorama_count": plan["panorama_count"],
                            "image_request_limit": plan["image_request_limit"],
                            "nova_inference_limit": plan["nova_inference_limit"],
                            "new_image_requests": plan["image_request_limit"],
                            "unresolved_street_panoramas": plan["unresolved_street_panoramas"],
                            "paused": False,
                            "headings": list(HEADINGS),
                            "coverage_basis": "all_four_source_views_except_test_panorama_set",
                            "source_target_coverage": {
                                "panoramas": plan["panorama_count"],
                                "views_per_panorama": VIEWS_PER_PANORAMA,
                                "headings": list(HEADINGS),
                            },
                        }
                    ),
                ),
            )
            run_id = cursor.fetchone()[0]
            provenance_model_ids = {
                payload.model_id for payload in plan["_payloads"]
            }
            if len(provenance_model_ids) != 1:
                raise NovaLiteBackfillError("Source jobs use inconsistent model provenance")
            provenance_model_id = next(iter(provenance_model_ids))
            cursor.execute(
                """
                INSERT INTO analysis_run_models(
                    run_id, model_id, model_role, inference_metadata
                ) VALUES (%s,%s,'job_provenance',%s::jsonb)
                """,
                (
                    run_id,
                    provenance_model_id,
                    json.dumps({"inference_performed": False}),
                ),
            )
            register_analysis_model(
                cursor,
                run_id=run_id,
                name=NOVA_LITE_MODEL_NAME,
                version=settings.model_id,
                provider=NOVA_LITE_PROVIDER,
                model_type="object_detection",
                metadata={
                    "inference_profile_id": settings.model_id,
                    "region": settings.region,
                    "max_tokens": settings.max_tokens,
                    "inference_config_version": NOVA_LITE_CONFIG_VERSION,
                    "nova_only_backfill": True,
                },
                role="primary",
            )

            @contextmanager
            def shared_connection():
                yield connection

            job_ids = []
            for payload in plan["_payloads"]:
                job, _ = create_or_get_analysis_job(
                    payload.model_copy(update={"analysis_run_id": run_id}),
                    connection_factory=shared_connection,
                )
                job_ids.append(job["job_id"])
            cursor.execute(
                """
                UPDATE analysis_runs
                SET processing_metadata=processing_metadata || %s::jsonb
                WHERE run_id=%s
                """,
                (json.dumps({"area_job_ids": job_ids}), run_id),
            )
    return {"run_id": run_id, "plan": {key: value for key, value in plan.items() if not key.startswith("_")}}


def execute_nova_lite_backfill(
    run_id: int,
    *,
    connection_factory=get_database_connection,
    adapter_factory=GoogleStreetViewStaticApiAdapter,
    worker_factory=UrbanAssetBatchWorker,
):
    with connection_factory() as connection:
        locked = connection.execute(
            "SELECT pg_try_advisory_lock(hashtextextended('sv360-area-worker',0))"
        ).fetchone()[0]
        connection.commit()
        if not locked:
            raise NovaLiteBackfillError("Another study-area worker is active")
        try:
            row = connection.execute(
                """
                SELECT processing_metadata FROM analysis_runs
                WHERE run_id=%s AND target_type='study_area'
                  AND processing_metadata->>'nova_only_backfill'='true'
                """,
                (run_id,),
            ).fetchone()
            connection.commit()
            if not row:
                raise NovaLiteBackfillError("Nova-only backfill run was not found")
            metadata = row[0]
            job_ids = metadata.get("area_job_ids", [])
            panorama_count = metadata.get("panorama_count")
            if (
                not isinstance(panorama_count, int)
                or not 1 <= panorama_count <= MAX_PANORAMAS
            ):
                raise NovaLiteBackfillError("Backfill panorama limit is invalid")
            expected_views = panorama_count * VIEWS_PER_PANORAMA
            if (
                metadata.get("image_request_limit") != expected_views
                or metadata.get("nova_inference_limit") != expected_views
                or metadata.get("new_image_requests") != expected_views
                or len(job_ids) != expected_views
            ):
                raise NovaLiteBackfillError("Backfill job limit is invalid")
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT status,COUNT(*)
                    FROM urban_asset_analysis_jobs
                    WHERE job_id=ANY(%s)
                    GROUP BY status
                    """,
                    (job_ids,),
                )
                statuses_before = Counter(dict(cursor.fetchall()))
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM imagery_retrieval_ledger
                    WHERE analysis_job_id=ANY(%s)
                    """,
                    (job_ids,),
                )
                previous_retrievals = cursor.fetchone()[0]
            if statuses_before["running"]:
                raise NovaLiteBackfillError("Backfill has running jobs; refusing to overlap workers")
            pending_before = statuses_before["pending"]
            if pending_before > expected_views - previous_retrievals:
                raise NovaLiteBackfillError("Pending jobs exceed the original image request cap")
            if pending_before == 0:
                raise NovaLiteBackfillError("Backfill has no pending views to resume")
            worker = worker_factory(
                f"nova-only-{run_id}",
                adapter_factory(),
                connection_factory=connection_factory,
                nova_only=True,
            )
            connection.execute(
                "UPDATE analysis_runs SET status='running',started_at=COALESCE(started_at,NOW()),updated_at=NOW() WHERE run_id=%s",
                (run_id,),
            )
            connection.commit()
            processed = 0
            for _ in range(pending_before):
                result = worker.run_one(job_ids=job_ids)
                if result.status == "idle":
                    break
                processed += 1
                if result.status != "completed":
                    if (
                        result.status == "skipped"
                        and result.reason_code == "imagery_authorization_rejected"
                    ):
                        retrieval = connection.execute(
                            """
                            SELECT COUNT(*)
                            FROM imagery_retrieval_ledger
                            WHERE analysis_job_id=%s
                            """,
                            (result.job_id,),
                        ).fetchone()[0]
                        connection.commit()
                        if retrieval == 0:
                            continue
                    if result.reason_code not in {
                        "imagery_unavailable",
                        "imagery_temporary_failure",
                        "inference_failure",
                    }:
                        break
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT status,COUNT(*) FROM urban_asset_analysis_jobs WHERE job_id=ANY(%s) GROUP BY status",
                    (job_ids,),
                )
                statuses = Counter(dict(cursor.fetchall()))
                cursor.execute(
                    """
                    SELECT COUNT(*) FROM ai_observations observation
                    JOIN ai_models model ON model.model_id=observation.model_id
                    WHERE observation.run_id=%s AND model.provider=%s
                    """,
                    (run_id, NOVA_LITE_PROVIDER),
                )
                nova_observations = cursor.fetchone()[0]
                cursor.execute(
                    "SELECT COUNT(*) FROM urban_asset_analysis_jobs WHERE job_id=ANY(%s)",
                    (job_ids,),
                )
                total = cursor.fetchone()[0]
            completed = statuses["completed"]
            status = (
                "completed" if completed == total
                else "partial" if completed or statuses["skipped"]
                else "failed"
            )
            connection.execute(
                """
                UPDATE analysis_runs
                SET status=%s,completed_at=CASE WHEN %s IN ('completed','partial','failed') THEN NOW() ELSE NULL END,
                    updated_at=NOW()
                WHERE run_id=%s
                """,
                (status, status, run_id),
            )
            connection.commit()
            return {
                "run_id": run_id,
                "status": status,
                "processed_jobs": processed,
                "completed_views": completed,
                "skipped_views": statuses["skipped"],
                "failed_views": statuses["failed"],
                "pending_views": statuses["pending"],
                "nova_observations": nova_observations,
            }
        finally:
            connection.rollback()
            connection.execute(
                "SELECT pg_advisory_unlock(hashtextextended('sv360-area-worker',0))"
            )
            connection.commit()
