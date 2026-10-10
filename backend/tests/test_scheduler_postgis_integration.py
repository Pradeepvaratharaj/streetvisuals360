import os
import hashlib
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg
from pydantic import ValidationError

from schemas.urban_asset_analysis import (
    AuthorizedImage,
    ImageryAuthorization,
    UrbanAssetJobCreate,
)
from services.urban_asset_analysis_service import (
    AnalysisJobLeaseLost,
    AnalysisJobValidationError,
    build_job_idempotency_key,
    claim_next_analysis_job,
    create_or_get_analysis_job,
    ingest_completed_analysis_job,
    mark_analysis_job_failed,
    renew_analysis_job_lease,
    retry_failed_analysis_job,
)
from tests.scheduler_postgis_harness import (
    EXPECTED_TEST_DATABASE,
    TEST_DATABASE_ENV,
    apply_scheduler_test_schema,
    clear_scheduler_test_data,
    scheduler_test_connection,
)


MODEL_SHA = "35344c03e2598c5b6c10e4378931929c9db702bc7aa415e3f63f663f2bbc0b90"


@unittest.skipUnless(
    os.getenv(TEST_DATABASE_ENV) == EXPECTED_TEST_DATABASE,
    "Requires explicit isolated scheduler PostGIS test database",
)
class SchedulerPostgisIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        apply_scheduler_test_schema()

    def setUp(self):
        clear_scheduler_test_data()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO study_areas (
                        townname, ward_lgd_name, state, zone, geometry, data_source
                    ) VALUES (
                        'Test Town', 'Test Ward', 'Test State', 'Test Zone',
                        ST_Multi(ST_MakeEnvelope(76.9, 10.9, 77.1, 11.1, 4326)),
                        'FARMWISEAI_PROVIDED'
                    )
                    """
                )
                cursor.execute(
                    """
                    INSERT INTO roads (source_id, name, highway, geometry)
                    VALUES (
                        1001, 'Synthetic Test Road', 'residential',
                        ST_GeomFromText('LINESTRING(76.98 11.03, 76.99 11.03)', 4326)
                    ) RETURNING id
                    """
                )
                self.road_id = cursor.fetchone()[0]
                self.street_id = f"test-street-{uuid4().hex}"
                cursor.execute(
                    """
                    INSERT INTO resolved_streets (
                        street_id, display_name, normalized_name,
                        resolution_source, resolution_confidence
                    ) VALUES (%s, 'Synthetic Test Road', 'synthetic test road',
                              'osm', 1)
                    """,
                    (self.street_id,),
                )
                cursor.execute(
                    """
                    INSERT INTO resolved_street_roads (
                        street_id, road_id, match_method, match_score
                    ) VALUES (%s, %s, 'osm_name', 1)
                    """,
                    (self.street_id, self.road_id),
                )
                cursor.execute(
                    """
                    INSERT INTO streetview_samples (
                        road_id, sample_index, sample_geometry, panorama_id,
                        panorama_geometry, availability, status_detail
                    ) VALUES (
                        %s, 0, ST_SetSRID(ST_MakePoint(76.985, 11.03), 4326),
                        'synthetic-pano',
                        ST_SetSRID(ST_MakePoint(76.985, 11.03), 4326),
                        'available', 'OK_ASSOCIATED_V3'
                    ) RETURNING id
                    """,
                    (self.road_id,),
                )
                self.checkpoint_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO ai_models (
                        model_name, model_version, provider, model_type, metadata
                    ) VALUES (
                        'yolo11m-urban-assets', 'yolo11m_v1', 'test-provider',
                        'object_detection', %s::jsonb
                    ) RETURNING model_id
                    """,
                    (f'{{"artifact_sha256":"{MODEL_SHA}"}}',),
                )
                self.model_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO analysis_runs (
                        intelligence_type, target_type, target_reference, status,
                        processing_metadata
                    ) VALUES (
                        'urban', 'study_area', 'scheduler-test', 'running',
                        '{"isolated_test":true}'::jsonb
                    ) RETURNING run_id
                    """
                )
                self.run_id = cursor.fetchone()[0]

    def tearDown(self):
        clear_scheduler_test_data()

    def payload(self, **overrides):
        values = {
            "analysis_run_id": self.run_id,
            "model_id": self.model_id,
            "checkpoint_sample_id": self.checkpoint_id,
            "source_provider": "synthetic-authorized-provider",
            "source_image_identifier": f"synthetic-{uuid4().hex}",
            "view_identifier": "heading-90",
            "camera_location": {"latitude": 11.03, "longitude": 76.985},
            "heading": 90,
            "pitch": 0,
            "field_of_view": 90,
            "model_version": "yolo11m_v1",
            "model_sha256": MODEL_SHA,
            "inference_config_version": "scheduler-test-v1",
            "confidence_threshold": 0.25,
            "road_id": self.road_id,
            "street_id": self.street_id,
            "source_authorization_reference": "SYNTHETIC-TEST-AUTH",
            "source_metadata": {"isolated_test": True},
        }
        values.update(overrides)
        return UrbanAssetJobCreate(**values)

    def create_job(self, **overrides):
        return create_or_get_analysis_job(
            self.payload(**overrides),
            connection_factory=scheduler_test_connection,
        )

    def claim(self, worker):
        return claim_next_analysis_job(
            worker,
            lease_seconds=30,
            connection_factory=scheduler_test_connection,
        )

    def image(self, **overrides):
        values = {
            "pixels": b"synthetic-only-not-inferred",
            "content_type": "image/png",
            "source_provider": "synthetic-authorized-provider",
            "source_image_identifier": overrides.pop(
                "source_image_identifier", "synthetic-image"
            ),
            "view_identifier": "heading-90",
            "evidence_source_type": "other",
            "camera_location": {"latitude": 11.03, "longitude": 76.985},
            "heading": 90,
            "pitch": 0,
            "field_of_view": 90,
            "width": 100,
            "height": 50,
            "authorization": ImageryAuthorization(
                reference="SYNTHETIC-TEST-AUTH",
                source_provider="synthetic-authorized-provider",
                access_mechanism="isolated synthetic fixture",
                permits_pixel_access=True,
                permits_custom_model_processing=True,
                permits_study_area_processing=True,
                permits_derived_observation_retention=True,
                permits_output_metadata_storage=True,
                permits_batch_processing=True,
            ),
            "source_metadata": {"isolated_test": True},
        }
        values.update(overrides)
        return AuthorizedImage(**values)

    @staticmethod
    def result(detections):
        return {
            "status": "success",
            "persisted": False,
            "model": {
                "name": "yolo11m-urban-assets",
                "version": "yolo11m_v1",
                "artifact_sha256": MODEL_SHA,
                "device": "synthetic",
            },
            "image": {
                "sha256": hashlib.sha256(
                    b"synthetic-only-not-inferred"
                ).hexdigest(),
                "width": 100,
                "height": 50,
                "format": "PNG",
            },
            "detections": detections,
            "timings_ms": {"inference": 0, "total": 0},
        }

    @staticmethod
    def detection(class_id=2, model_class="street_light", x1=10, x2=60):
        return {
            "class_id": class_id,
            "model_class": model_class,
            "confidence": 0.9,
            "bbox_pixels": {"x1": x1, "y1": 5, "x2": x2, "y2": 25},
            "bbox_normalized": {
                "x1": x1 / 100, "y1": 0.1, "x2": x2 / 100, "y2": 0.5,
            },
        }

    def image_for_claim(self, claim):
        return self.image(source_image_identifier=claim.source_image_identifier)

    def table_count(self, table):
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT COUNT(*) FROM {table}")
                return cursor.fetchone()[0]

    def test_migration_schema_constraints_indexes_and_repeatability(self):
        apply_scheduler_test_schema()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database()")
                self.assertEqual(cursor.fetchone()[0], EXPECTED_TEST_DATABASE)
                cursor.execute(
                    """
                    SELECT indexname FROM pg_indexes
                    WHERE tablename = 'urban_asset_analysis_jobs'
                    """
                )
                indexes = {row[0] for row in cursor.fetchall()}
                self.assertIn("urban_asset_analysis_jobs_idempotency_key_key", indexes)
                self.assertIn("urban_asset_jobs_claim_idx", indexes)
                self.assertIn("urban_asset_jobs_camera_gix", indexes)
                cursor.execute(
                    """
                    SELECT COUNT(*) FROM information_schema.table_constraints
                    WHERE table_name = 'urban_asset_analysis_jobs'
                      AND constraint_type = 'FOREIGN KEY'
                    """
                )
                self.assertGreaterEqual(cursor.fetchone()[0], 5)

    def test_atomic_claim_only_one_worker_receives_single_job(self):
        self.create_job(source_image_identifier="one-job")
        with ThreadPoolExecutor(max_workers=6) as executor:
            claims = list(executor.map(self.claim, [f"worker-{i}" for i in range(6)]))
        claimed = [claim for claim in claims if claim is not None]
        self.assertEqual(len(claimed), 1)
        self.assertIsNone(self.claim("later-worker"))

    def test_skip_locked_allows_second_job_while_first_is_locked(self):
        first, _ = self.create_job(source_image_identifier="locked-first")
        second, _ = self.create_job(source_image_identifier="eligible-second")
        with scheduler_test_connection() as locked_connection:
            with locked_connection.cursor() as cursor:
                cursor.execute(
                    "SELECT job_id FROM urban_asset_analysis_jobs WHERE job_id=%s FOR UPDATE",
                    (first["job_id"],),
                )
                claim = self.claim("skip-locked-worker")
                self.assertEqual(claim.job_id, second["job_id"])

    def test_expired_lease_recovery_fencing_renewal_and_retry(self):
        self.create_job(source_image_identifier="lease-job")
        worker_a = self.claim("worker-a")
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE urban_asset_analysis_jobs SET lease_expires_at=NOW()-INTERVAL '1 second' WHERE job_id=%s",
                    (worker_a.job_id,),
                )
        worker_b = self.claim("worker-b")
        self.assertEqual(worker_b.job_id, worker_a.job_id)
        self.assertGreater(worker_b.lease_generation, worker_a.lease_generation)
        with self.assertRaises(AnalysisJobLeaseLost):
            renew_analysis_job_lease(
                worker_a, lease_seconds=30,
                connection_factory=scheduler_test_connection,
            )
        renewed = renew_analysis_job_lease(
            worker_b, lease_seconds=30,
            connection_factory=scheduler_test_connection,
        )
        self.assertGreater(renewed, datetime.now(timezone.utc))
        with self.assertRaises(AnalysisJobLeaseLost):
            ingest_completed_analysis_job(
                worker_a, self.image_for_claim(worker_a), self.result([]),
                connection_factory=scheduler_test_connection,
            )
        self.assertEqual(self.table_count("ai_observations"), 0)
        mark_analysis_job_failed(
            worker_b, "synthetic_failure",
            connection_factory=scheduler_test_connection,
        )
        self.assertIsNone(self.claim("automatic-retry-must-not-happen"))
        retry_failed_analysis_job(
            worker_b.job_id,
            approved_by="test-approver",
            reason="isolated retry validation",
            connection_factory=scheduler_test_connection,
        )
        worker_c = self.claim("worker-c")
        self.assertEqual(worker_c.job_id, worker_b.job_id)
        ingest_completed_analysis_job(
            worker_c, self.image_for_claim(worker_c), self.result([]),
            connection_factory=scheduler_test_connection,
        )
        self.assertIsNone(self.claim("completed-job-protected"))

    def test_duplicate_creation_sequential_concurrent_rollback_and_restart(self):
        payload = self.payload(source_image_identifier="duplicate-job")
        first, first_created = create_or_get_analysis_job(
            payload, connection_factory=scheduler_test_connection
        )
        second, second_created = create_or_get_analysis_job(
            payload, connection_factory=scheduler_test_connection
        )
        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first["job_id"], second["job_id"])
        with ThreadPoolExecutor(max_workers=6) as executor:
            results = list(executor.map(
                lambda _: create_or_get_analysis_job(
                    payload, connection_factory=scheduler_test_connection
                ),
                range(6),
            ))
        self.assertEqual({item[0]["job_id"] for item in results}, {first["job_id"]})
        self.assertFalse(any(item[1] for item in results))

        interrupted = self.payload(source_image_identifier="rolled-back-job")

        @contextmanager
        def rollback_connection():
            pool_context = scheduler_test_connection()
            connection = pool_context.__enter__()
            try:
                yield connection
            finally:
                connection.rollback()
                pool_context.__exit__(None, None, None)

        rolled_back, created = create_or_get_analysis_job(
            interrupted, connection_factory=rollback_connection
        )
        self.assertTrue(created)
        recreated, recreated_created = create_or_get_analysis_job(
            interrupted, connection_factory=scheduler_test_connection
        )
        self.assertTrue(recreated_created)
        self.assertNotEqual(rolled_back["job_id"], recreated["job_id"])
        restarted, restarted_created = create_or_get_analysis_job(
            interrupted, connection_factory=scheduler_test_connection
        )
        self.assertFalse(restarted_created)
        self.assertEqual(recreated["job_id"], restarted["job_id"])

    def test_model_and_configuration_changes_create_distinct_identities(self):
        base = self.payload(source_image_identifier="versioned-job")
        base_key = build_job_idempotency_key(base)
        config_key = build_job_idempotency_key(
            base.model_copy(update={"inference_config_version": "scheduler-test-v2"})
        )
        checksum_key = build_job_idempotency_key(
            base.model_copy(update={"model_sha256": "b" * 64})
        )
        version_key = build_job_idempotency_key(
            base.model_copy(update={"model_version": "yolo11m_v2"})
        )
        self.assertEqual(len({base_key, config_key, checksum_key, version_key}), 4)

    def test_transactional_ingestion_one_multiple_and_zero_detections(self):
        for index, detections in enumerate((
            [self.detection()],
            [self.detection(), self.detection(1, "electric_pole", 65, 90)],
            [],
        )):
            self.create_job(source_image_identifier=f"ingestion-{index}")
            claim = self.claim(f"ingestion-worker-{index}")
            ids = ingest_completed_analysis_job(
                claim, self.image_for_claim(claim), self.result(detections),
                connection_factory=scheduler_test_connection,
            )
            self.assertEqual(len(ids), len(detections))
        self.assertEqual(self.table_count("ai_observations"), 3)
        self.assertEqual(self.table_count("urban_observations"), 3)
        self.assertEqual(self.table_count("observation_evidence"), 3)
        self.assertEqual(self.table_count("canonical_objects"), 0)

    def test_invalid_detection_and_model_provenance_leave_no_observations(self):
        self.create_job(source_image_identifier="invalid-output")
        claim = self.claim("invalid-worker")
        invalid_cases = [
            self.result([self.detection(99, "unknown")]),
            self.result([self.detection(x1=70, x2=60)]),
            {**self.result([self.detection()]), "model": {
                "version": "wrong", "artifact_sha256": MODEL_SHA
            }},
        ]
        for result in invalid_cases:
            with self.assertRaises(AnalysisJobValidationError):
                ingest_completed_analysis_job(
                    claim, self.image_for_claim(claim), result,
                    connection_factory=scheduler_test_connection,
                )
        self.assertEqual(self.table_count("ai_observations"), 0)
        with self.assertRaises(ValidationError):
            self.image(evidence_source_type="streetview", panorama_id=None)

    def test_job_creation_rejects_invalid_registered_model_provenance(self):
        with self.assertRaisesRegex(AnalysisJobValidationError, "version mismatch"):
            self.create_job(
                source_image_identifier="wrong-model-version",
                model_version="yolo11m_v2",
            )
        with self.assertRaisesRegex(AnalysisJobValidationError, "checksum mismatch"):
            self.create_job(
                source_image_identifier="wrong-model-checksum",
                model_sha256="b" * 64,
            )
        self.assertEqual(self.table_count("urban_asset_analysis_jobs"), 0)

    def test_database_failure_rolls_back_partial_ingestion(self):
        self.create_job(source_image_identifier="trigger-failure")
        claim = self.claim("rollback-worker")
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    CREATE OR REPLACE FUNCTION fail_test_evidence() RETURNS trigger
                    LANGUAGE plpgsql AS $$ BEGIN
                        RAISE EXCEPTION 'isolated evidence failure';
                    END $$;
                    CREATE TRIGGER isolated_evidence_failure
                    BEFORE INSERT ON observation_evidence
                    FOR EACH ROW EXECUTE FUNCTION fail_test_evidence();
                    """
                )
        try:
            with self.assertRaises(psycopg.Error):
                ingest_completed_analysis_job(
                    claim, self.image_for_claim(claim),
                    self.result([self.detection()]),
                    connection_factory=scheduler_test_connection,
                )
            self.assertEqual(self.table_count("ai_observations"), 0)
            self.assertEqual(self.table_count("urban_observations"), 0)
            self.assertEqual(self.table_count("observation_evidence"), 0)
        finally:
            with scheduler_test_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DROP TRIGGER IF EXISTS isolated_evidence_failure ON observation_evidence"
                    )
                    cursor.execute("DROP FUNCTION IF EXISTS fail_test_evidence()")

    def test_duplicate_completion_and_stale_lease_cannot_duplicate_observations(self):
        self.create_job(source_image_identifier="complete-once")
        claim = self.claim("completion-worker")
        image = self.image_for_claim(claim)
        result = self.result([self.detection()])
        ingest_completed_analysis_job(
            claim, image, result, connection_factory=scheduler_test_connection
        )
        with self.assertRaises(AnalysisJobLeaseLost):
            ingest_completed_analysis_job(
                claim, image, result, connection_factory=scheduler_test_connection
            )
        self.assertEqual(self.table_count("ai_observations"), 1)

    def test_geospatial_validation_and_optional_street(self):
        missing_street, _ = self.create_job(
            source_image_identifier="road-only", street_id=None
        )
        self.assertIsNotNone(missing_street)
        with self.assertRaises(AnalysisJobValidationError):
            self.create_job(
                source_image_identifier="outside",
                camera_location={"latitude": 12.0, "longitude": 78.0},
            )
        with self.assertRaises(ValidationError):
            self.payload(
                source_image_identifier="invalid-coordinate",
                camera_location={"latitude": 120.0, "longitude": 78.0},
            )
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT ST_SRID(camera_geometry), GeometryType(camera_geometry) FROM urban_asset_analysis_jobs LIMIT 1"
                )
                self.assertEqual(cursor.fetchone(), (4326, "POINT"))


if __name__ == "__main__":
    unittest.main()
