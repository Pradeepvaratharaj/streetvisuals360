import inspect
import hashlib
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pydantic import ValidationError

from schemas.urban_asset_analysis import (
    AuthorizedImage,
    BatchWorkerResult,
    CameraLocation,
    ImageryAuthorization,
    UrbanAssetJobClaim,
    UrbanAssetJobCreate,
)
from services.authorized_imagery_service import (
    AuthorizedImageryAdapter,
    ImageryAuthorizationError,
    validate_imagery_authorization,
)
from services.urban_asset_analysis_service import (
    AnalysisJobLeaseLost,
    SUPPORTED_CLASSES,
    UrbanAssetBatchWorker,
    build_job_idempotency_key,
    canonical_job_identity,
    claim_next_analysis_job,
    create_or_get_analysis_job,
    ingest_completed_analysis_job,
    validate_authorized_image_for_job,
)
from services.urban_asset_inference_service import UrbanAssetInferenceError


MODEL_SHA = "35344c03e2598c5b6c10e4378931929c9db702bc7aa415e3f63f663f2bbc0b90"


def job_payload(**overrides):
    values = {
        "analysis_run_id": 10,
        "model_id": 11,
        "checkpoint_sample_id": 12,
        "source_provider": "Authorized Provider",
        "source_image_identifier": "image-1",
        "view_identifier": "heading-90",
        "camera_location": {"latitude": 11.03, "longitude": 76.98},
        "heading": 90.0,
        "pitch": 0.0,
        "field_of_view": 90.0,
        "model_version": "yolo11m_v1",
        "model_sha256": MODEL_SHA,
        "inference_config_version": "urban-assets-v1",
        "confidence_threshold": 0.25,
        "road_id": 17,
        "street_id": None,
        "source_authorization_reference": "AUTH-2026-001",
        "source_metadata": {"scope": "pilot"},
    }
    values.update(overrides)
    return UrbanAssetJobCreate(**values)


def job_claim(**overrides):
    payload = job_payload()
    values = {
        **payload.model_dump(),
        "job_id": 20,
        "idempotency_key": build_job_idempotency_key(payload),
        "attempt_count": 1,
        "lease_owner": "test-worker",
        "lease_token": "25b2f75c-2b21-4e9c-9cbc-4ac0c02162fe",
        "lease_generation": 1,
        "lease_expires_at": datetime.now(timezone.utc) + timedelta(minutes=5),
    }
    values.update(overrides)
    return UrbanAssetJobClaim(**values)


def authorization(**overrides):
    values = {
        "reference": "AUTH-2026-001",
        "source_provider": "Authorized Provider",
        "access_mechanism": "provider documented batch API",
        "permits_pixel_access": True,
        "permits_custom_model_processing": True,
        "permits_study_area_processing": True,
        "permits_derived_observation_retention": True,
        "permits_output_metadata_storage": True,
        "permits_batch_processing": True,
        "restrictions": {"retain_pixels": False},
    }
    values.update(overrides)
    return ImageryAuthorization(**values)


def authorized_image(**overrides):
    values = {
        "pixels": b"independent-authorized-image",
        "content_type": "image/jpeg",
        "source_provider": "Authorized Provider",
        "source_image_identifier": "image-1",
        "view_identifier": "heading-90",
        "evidence_source_type": "other",
        "camera_location": {"latitude": 11.03, "longitude": 76.98},
        "heading": 90.0,
        "pitch": 0.0,
        "field_of_view": 90.0,
        "width": 100,
        "height": 50,
        "authorization": authorization(),
        "source_metadata": {"fixture": True},
    }
    values.update(overrides)
    return AuthorizedImage(**values)


def inference_result(detections=None):
    return {
        "status": "success",
        "persisted": False,
        "model": {
            "name": "yolo11m-urban-assets",
            "version": "yolo11m_v1",
            "artifact_sha256": MODEL_SHA,
            "device": "cpu",
        },
        "image": {
            "sha256": hashlib.sha256(b"independent-authorized-image").hexdigest(),
            "width": 100,
            "height": 50,
            "format": "JPEG",
        },
        "detections": detections or [],
        "timings_ms": {"inference": 25.0, "total": 30.0},
    }


def nova_lite_result(image):
    return {
        "status": "success",
        "persisted": False,
        "model": {
            "name": "nova-lite-urban-assets",
            "version": "apac.amazon.nova-lite-v1:0",
            "provider": "amazon-bedrock",
            "artifact_sha256": None,
        },
        "image": {
            "sha256": hashlib.sha256(image.pixels).hexdigest(),
            "width": image.width,
            "height": image.height,
            "format": "JPEG",
        },
        "detections": [],
        "timings_ms": {"inference": 0},
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


class StaticAdapter(AuthorizedImageryAdapter):
    def __init__(self, image):
        self.image = image

    def fetch(self, request, *, timeout_seconds):
        self.request = request
        self.timeout_seconds = timeout_seconds
        return self.image


class RecordingCursor:
    def __init__(self, fail_on=None, lease_available=True):
        self.fail_on = fail_on
        self.lease_available = lease_available
        self.executions = []
        self.results = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, sql, parameters=None):
        compact = " ".join(sql.split())
        self.executions.append((compact, parameters))
        if self.fail_on and self.fail_on in compact:
            raise RuntimeError("simulated database failure")
        if compact.startswith("SELECT job.job_id") and self.lease_available:
            self.results.append((20, "urban", "yolo11m_v1"))
        elif compact.startswith("SELECT model.model_id"):
            self.results.append((12,))
        elif compact.startswith("INSERT INTO ai_observations"):
            self.results.append((100 + len(self.results),))
        elif compact.startswith("UPDATE urban_asset_analysis_jobs"):
            self.results.append((20,))

    def fetchone(self):
        return self.results.pop(0) if self.results else None


class RecordingConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.exit_exception = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.exit_exception = exc_type
        return False

    def cursor(self):
        return self._cursor


class UrbanAssetAnalysisContractTests(unittest.TestCase):
    def test_batch_class_contract_matches_trained_model(self):
        self.assertEqual(
            SUPPORTED_CLASSES,
            {"road_sign", "electric_pole", "street_light", "dustbin", "street_board"},
        )

    def test_idempotency_key_is_canonical_and_configuration_sensitive(self):
        first = job_payload(heading=360, confidence_threshold=0.2500001)
        second = job_payload(heading=0, confidence_threshold=0.25)
        self.assertEqual(canonical_job_identity(first), canonical_job_identity(second))
        self.assertEqual(build_job_idempotency_key(first), build_job_idempotency_key(second))
        changed = job_payload(model_version="yolo11m_v2")
        self.assertNotEqual(build_job_idempotency_key(first), build_job_idempotency_key(changed))

    def test_non_streetview_source_cannot_claim_google_panorama(self):
        with self.assertRaises(ValidationError):
            authorized_image(panorama_id="google-pano-id")

    def test_authorization_requires_every_processing_permission(self):
        valid = authorization()
        validate_imagery_authorization(valid, expected_reference=valid.reference)
        for field in (
            "permits_pixel_access",
            "permits_custom_model_processing",
            "permits_study_area_processing",
            "permits_derived_observation_retention",
            "permits_output_metadata_storage",
            "permits_batch_processing",
        ):
            with self.subTest(field=field):
                denied = authorization(**{field: False})
                with self.assertRaises(ImageryAuthorizationError):
                    validate_imagery_authorization(
                        denied, expected_reference=denied.reference
                    )

    def test_expired_or_wrong_authorization_is_rejected(self):
        with self.assertRaises(ImageryAuthorizationError):
            validate_imagery_authorization(
                authorization(reference="different"),
                expected_reference="AUTH-2026-001",
            )
        with self.assertRaises(ImageryAuthorizationError):
            validate_imagery_authorization(
                authorization(
                    expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)
                ),
                expected_reference="AUTH-2026-001",
            )

    def test_source_identity_and_camera_location_are_bound_to_job(self):
        claim = job_claim()
        validate_authorized_image_for_job(claim, authorized_image())
        with self.assertRaisesRegex(RuntimeError, "source image mismatch"):
            validate_authorized_image_for_job(
                claim,
                authorized_image(source_image_identifier="unexpected"),
            )
        with self.assertRaisesRegex(RuntimeError, "camera location mismatch"):
            validate_authorized_image_for_job(
                claim,
                authorized_image(
                    camera_location={"latitude": 11.04, "longitude": 76.98}
                ),
            )

    def test_scheduler_sql_uses_row_locking_and_fencing(self):
        source = inspect.getsource(claim_next_analysis_job)
        self.assertIn("FOR UPDATE SKIP LOCKED", source)
        self.assertIn("lease_expires_at <= NOW()", source)
        self.assertIn("lease_generation + 1", source)
        migration = (
            Path(__file__).resolve().parents[1]
            / "migrations"
            / "003_urban_asset_analysis_jobs.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("idempotency_key TEXT NOT NULL UNIQUE", migration)
        self.assertIn("lease_token UUID", migration)

    def test_duplicate_job_creation_reuses_unique_job(self):
        class DuplicateCursor:
            def __init__(self):
                self.description = []
                self.next_row = None
                self.statements = []

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

            def execute(self, sql, parameters=None):
                compact = " ".join(sql.split())
                self.statements.append(compact)
                if compact.startswith("SELECT run.intelligence_type"):
                    self.next_row = (
                        "urban", "yolo11m_v1", MODEL_SHA, True, 1.0, True
                    )
                    return
                names = (
                    "job_id", "idempotency_key", "status", "attempt_count",
                    "created_at", "updated_at",
                )
                self.description = [SimpleNamespace(name=name) for name in names]
                if compact.startswith("INSERT INTO urban_asset_analysis_jobs"):
                    self.next_row = None
                else:
                    now = datetime.now(timezone.utc)
                    self.next_row = (
                        20, build_job_idempotency_key(job_payload()),
                        "completed", 1, now, now,
                    )

            def fetchone(self):
                row, self.next_row = self.next_row, None
                return row

        cursor = DuplicateCursor()
        connection = RecordingConnection(cursor)
        job, created = create_or_get_analysis_job(
            job_payload(), connection_factory=lambda: connection
        )
        self.assertFalse(created)
        self.assertEqual(job["job_id"], 20)
        self.assertEqual(job["status"], "completed")
        self.assertEqual(len(cursor.statements), 3)


class UrbanAssetTransactionalIngestionTests(unittest.TestCase):
    def detection(self):
        return {
            "class_id": 2,
            "model_class": "street_light",
            "confidence": 0.91,
            "bbox_pixels": {"x1": 10, "y1": 5, "x2": 60, "y2": 25},
            "bbox_normalized": {"x1": 0.1, "y1": 0.1, "x2": 0.6, "y2": 0.5},
        }

    def test_detection_detail_evidence_and_completion_share_one_transaction(self):
        cursor = RecordingCursor()
        connection = RecordingConnection(cursor)
        ids = ingest_completed_analysis_job(
            job_claim(),
            authorized_image(),
            inference_result([self.detection()]),
            connection_factory=lambda: connection,
        )
        self.assertEqual(ids, [100])
        statements = [sql for sql, _ in cursor.executions]
        self.assertTrue(any("INSERT INTO ai_observations" in sql for sql in statements))
        self.assertTrue(any("INSERT INTO urban_observations" in sql for sql in statements))
        self.assertTrue(any("INSERT INTO observation_evidence" in sql for sql in statements))
        self.assertTrue(any("status = 'completed'" in sql for sql in statements))
        self.assertIsNone(connection.exit_exception)
        self.assertFalse(
            any(
                isinstance(value, bytes)
                for _, parameters in cursor.executions
                for value in (parameters or ())
            ),
            "Image bytes must never be sent to PostgreSQL",
        )

    def test_zero_detection_job_is_completed_without_observations(self):
        cursor = RecordingCursor()
        connection = RecordingConnection(cursor)
        ids = ingest_completed_analysis_job(
            job_claim(), authorized_image(), inference_result(),
            connection_factory=lambda: connection,
        )
        self.assertEqual(ids, [])
        self.assertFalse(any("INSERT INTO ai_observations" in sql for sql, _ in cursor.executions))
        self.assertTrue(any("status = 'completed'" in sql for sql, _ in cursor.executions))

    def test_nova_only_result_is_persisted_without_yolo_result(self):
        cursor = RecordingCursor()
        connection = RecordingConnection(cursor)
        image = authorized_image()
        ids = ingest_completed_analysis_job(
            job_claim(),
            image,
            None,
            additional_inference_results=[nova_lite_result(image)],
            connection_factory=lambda: connection,
        )
        self.assertEqual(ids, [])
        self.assertTrue(any("SELECT model.model_id" in sql for sql, _ in cursor.executions))
        self.assertTrue(any("status = 'completed'" in sql for sql, _ in cursor.executions))
        self.assertFalse(any("INSERT INTO ai_observations" in sql for sql, _ in cursor.executions))

    def test_failure_rolls_back_before_job_completion(self):
        cursor = RecordingCursor(fail_on="INSERT INTO observation_evidence")
        connection = RecordingConnection(cursor)
        with self.assertRaisesRegex(RuntimeError, "simulated database failure"):
            ingest_completed_analysis_job(
                job_claim(),
                authorized_image(),
                inference_result([self.detection()]),
                connection_factory=lambda: connection,
            )
        self.assertIs(connection.exit_exception, RuntimeError)
        self.assertFalse(any("status = 'completed'" in sql for sql, _ in cursor.executions))

    def test_unsupported_model_class_is_rejected_before_writes(self):
        detection = self.detection()
        detection["model_class"] = "traffic_signal"
        connection_factory = Mock()
        with self.assertRaisesRegex(RuntimeError, "unsupported asset class"):
            ingest_completed_analysis_job(
                job_claim(), authorized_image(), inference_result([detection]),
                connection_factory=connection_factory,
            )
        connection_factory.assert_not_called()

    def test_completed_or_stale_claim_cannot_write_duplicate_observations(self):
        cursor = RecordingCursor(lease_available=False)
        connection = RecordingConnection(cursor)
        with self.assertRaises(AnalysisJobLeaseLost):
            ingest_completed_analysis_job(
                job_claim(), authorized_image(), inference_result([self.detection()]),
                connection_factory=lambda: connection,
            )
        self.assertFalse(any("INSERT INTO ai_observations" in sql for sql, _ in cursor.executions))


class UrbanAssetBatchWorkerTests(unittest.TestCase):
    def test_worker_reuses_internal_inference_and_persists_once(self):
        claim = job_claim()
        adapter = StaticAdapter(authorized_image())
        inference = SimpleNamespace(
            infer=Mock(return_value=inference_result())
        )
        nova_inference = SimpleNamespace(
            infer=Mock(return_value=nova_lite_result(adapter.image))
        )
        with (
            patch(
                "services.urban_asset_analysis_service.claim_next_analysis_job",
                return_value=claim,
            ),
            patch(
                "services.urban_asset_analysis_service.ingest_completed_analysis_job",
                return_value=[],
            ) as ingest,
        ):
            result = UrbanAssetBatchWorker(
                "worker-1", adapter,
                connection_factory=Mock(),
                inference_service_factory=lambda: inference,
                nova_lite_service_factory=lambda: nova_inference,
            ).run_one()
        self.assertEqual(result, BatchWorkerResult(status="completed", job_id=20))
        inference.infer.assert_called_once()
        nova_inference.infer.assert_called_once()
        ingest.assert_called_once()
        self.assertEqual(
            ingest.call_args.kwargs["additional_inference_results"][0]["model"]["provider"],
            "amazon-bedrock",
        )

    def test_nova_only_worker_never_loads_or_runs_yolo(self):
        claim = job_claim()
        adapter = StaticAdapter(authorized_image())
        inference_factory = Mock()
        nova_inference = SimpleNamespace(
            infer=Mock(return_value=nova_lite_result(adapter.image))
        )
        with (
            patch(
                "services.urban_asset_analysis_service.claim_next_analysis_job",
                return_value=claim,
            ),
            patch(
                "services.urban_asset_analysis_service.ingest_completed_analysis_job",
                return_value=[],
            ) as ingest,
        ):
            result = UrbanAssetBatchWorker(
                "nova-only-worker",
                adapter,
                connection_factory=Mock(),
                inference_service_factory=inference_factory,
                nova_lite_service_factory=lambda: nova_inference,
                nova_only=True,
            ).run_one()
        self.assertEqual(result, BatchWorkerResult(status="completed", job_id=20))
        inference_factory.assert_not_called()
        nova_inference.infer.assert_called_once()
        self.assertIsNone(ingest.call_args.args[2])
        self.assertEqual(
            ingest.call_args.kwargs["additional_inference_results"][0]["model"]["provider"],
            "amazon-bedrock",
        )

    def test_permission_failure_skips_without_inference(self):
        claim = job_claim()
        denied = authorized_image(
            authorization=authorization(permits_custom_model_processing=False)
        )
        inference_factory = Mock()
        with (
            patch(
                "services.urban_asset_analysis_service.claim_next_analysis_job",
                return_value=claim,
            ),
            patch(
                "services.urban_asset_analysis_service.mark_analysis_job_skipped"
            ) as skipped,
        ):
            result = UrbanAssetBatchWorker(
                "worker-1", StaticAdapter(denied),
                connection_factory=Mock(),
                inference_service_factory=inference_factory,
            ).run_one()
        self.assertEqual(result.status, "skipped")
        self.assertEqual(result.reason_code, "imagery_authorization_rejected")
        inference_factory.assert_not_called()
        skipped.assert_called_once()

    def test_nova_failure_fails_job_instead_of_returning_yolo_only_success(self):
        claim = job_claim()
        adapter = StaticAdapter(authorized_image())
        inference = SimpleNamespace(infer=Mock(return_value=inference_result()))
        nova_inference = SimpleNamespace(
            infer=Mock(side_effect=UrbanAssetInferenceError("Nova request failed"))
        )
        with (
            patch(
                "services.urban_asset_analysis_service.claim_next_analysis_job",
                return_value=claim,
            ),
            patch(
                "services.urban_asset_analysis_service.mark_analysis_job_failed"
            ) as mark_failed,
        ):
            result = UrbanAssetBatchWorker(
                "worker-1",
                adapter,
                connection_factory=Mock(),
                inference_service_factory=lambda: inference,
                nova_lite_service_factory=lambda: nova_inference,
            ).run_one()
        self.assertEqual(
            result,
            BatchWorkerResult(
                status="failed", job_id=claim.job_id, reason_code="inference_failure"
            ),
        )
        mark_failed.assert_called_once()

if __name__ == "__main__":
    unittest.main()
