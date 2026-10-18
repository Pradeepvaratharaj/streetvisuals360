import hashlib
import io
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

from schemas.urban_asset_analysis import AuthorizedImage, ImageryAuthorization, UrbanAssetJobCreate
from services.ai_observation_service import (
    count_urban_asset_observations,
    get_urban_asset_observation,
    list_urban_asset_observations,
)
from services.authorized_imagery_service import SafeTestImageryAdapter
from services.urban_asset_analysis_service import (
    AnalysisJobLeaseLost,
    AnalysisJobValidationError,
    UrbanAssetBatchWorker,
    claim_next_analysis_job,
    create_or_get_analysis_job,
    ingest_completed_analysis_job,
)
from tests.scheduler_postgis_harness import (
    EXPECTED_TEST_DATABASE,
    TEST_DATABASE_ENV,
    apply_scheduler_test_schema,
    clear_scheduler_test_data,
    scheduler_test_connection,
)


MODEL_SHA = "35344c03e2598c5b6c10e4378931929c9db702bc7aa415e3f63f663f2bbc0b90"
TEST_PROVIDER = "synthetic_test_fixture"
TEST_AUTHORIZATION = "SYNTHETIC-PIPELINE-AUTH"


def png_fixture() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 32), (30, 90, 140)).save(buffer, format="PNG")
    return buffer.getvalue()


class DeterministicInference:
    def __init__(self, detections, *, model_sha=MODEL_SHA, image_bytes=None):
        self.detections = detections
        self.model_sha = model_sha
        self.image_bytes = image_bytes or png_fixture()
        self.calls = 0

    def infer(self, image_bytes, content_type, confidence_threshold):
        self.calls += 1
        if image_bytes != self.image_bytes or content_type != "image/png":
            raise AssertionError("The inference input did not match the authorized fixture")
        return {
            "status": "success",
            "persisted": False,
            "source_type": "independent_test",
            "model": {
                "name": "yolo11m-urban-assets",
                "version": "yolo11m_v1",
                "artifact_sha256": self.model_sha,
                "device": "synthetic",
            },
            "image": {
                "sha256": hashlib.sha256(image_bytes).hexdigest(),
                "width": 64,
                "height": 32,
                "format": "PNG",
            },
            "confidence_threshold": confidence_threshold,
            "nms": "yolo_builtin",
            "detections": self.detections,
            "timings_ms": {
                "decode": 0,
                "model_load": 0,
                "inference": 0,
                "postprocess": 0,
                "total": 0,
            },
        }


class DeterministicNovaLiteInference:
    def __init__(self, image_bytes):
        self.image_bytes = image_bytes
        self.calls = 0

    def infer(self, image_bytes, content_type, confidence_threshold):
        self.calls += 1
        if image_bytes != self.image_bytes or content_type != "image/png":
            raise AssertionError("Nova Lite input did not match the authorized fixture")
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
                "sha256": hashlib.sha256(image_bytes).hexdigest(),
                "width": 64,
                "height": 32,
                "format": "PNG",
            },
            "detections": [],
            "timings_ms": {"inference": 0},
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }


@unittest.skipUnless(
    os.getenv(TEST_DATABASE_ENV) == EXPECTED_TEST_DATABASE,
    "Requires explicit isolated scheduler PostGIS test database",
)
class UrbanAssetPipelineIntegrationTests(unittest.TestCase):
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
                        'Pipeline Test Town', 'Pipeline Test Ward', 'Test State',
                        'Test Zone',
                        ST_Multi(ST_MakeEnvelope(76.9, 10.9, 77.1, 11.1, 4326)),
                        'FARMWISEAI_PROVIDED'
                    )
                    """
                )
                cursor.execute(
                    """
                    INSERT INTO roads (source_id, name, highway, geometry)
                    VALUES (
                        99001, 'Pipeline Test Road', 'residential',
                        ST_GeomFromText(
                            'LINESTRING(76.98 11.03, 76.99 11.03)', 4326
                        )
                    ) RETURNING id
                    """
                )
                self.road_id = cursor.fetchone()[0]
                self.street_id = f"pipeline-street-{uuid4().hex}"
                cursor.execute(
                    """
                    INSERT INTO resolved_streets (
                        street_id, display_name, normalized_name,
                        resolution_source, resolution_confidence
                    ) VALUES (%s, 'Pipeline Test Road', 'pipeline test road', 'osm', 1)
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
                        'synthetic-metadata-only',
                        ST_SetSRID(ST_MakePoint(76.985, 11.03), 4326),
                        'available', 'SYNTHETIC_PIPELINE_FIXTURE'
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
                        'urban', 'study_area', 'pipeline-integration-test', 'running',
                        '{"isolated_test":true}'::jsonb
                    ) RETURNING run_id
                    """
                )
                self.run_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO analysis_run_models (
                        run_id, model_id, model_role, inference_metadata
                    ) VALUES (%s, %s, 'primary', '{}'::jsonb)
                    """,
                    (self.run_id, self.model_id),
                )
                cursor.execute(
                    """
                    INSERT INTO ai_models (
                        model_name, model_version, provider, model_type, metadata
                    ) VALUES (
                        'nova-lite-urban-assets', 'apac.amazon.nova-lite-v1:0',
                        'amazon-bedrock', 'object_detection', '{}'::jsonb
                    ) RETURNING model_id
                    """
                )
                nova_model_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO analysis_run_models (
                        run_id, model_id, model_role, inference_metadata
                    ) VALUES (%s, %s, 'comparison', '{}'::jsonb)
                    """,
                    (self.run_id, nova_model_id),
                )

    def tearDown(self):
        clear_scheduler_test_data()

    @staticmethod
    def detection(class_id=2, model_class="street_light", x1=8, x2=28):
        return {
            "class_id": class_id,
            "model_class": model_class,
            "confidence": 0.9,
            "bbox_pixels": {"x1": x1, "y1": 4, "x2": x2, "y2": 20},
            "bbox_normalized": {
                "x1": x1 / 64,
                "y1": 0.125,
                "x2": x2 / 64,
                "y2": 0.625,
            },
        }

    def payload(self, source_identifier, **changes):
        values = {
            "analysis_run_id": self.run_id,
            "model_id": self.model_id,
            "checkpoint_sample_id": self.checkpoint_id,
            "source_provider": TEST_PROVIDER,
            "source_image_identifier": source_identifier,
            "view_identifier": "synthetic-view-90",
            "camera_location": {"latitude": 11.03, "longitude": 76.985},
            "heading": 90,
            "pitch": 0,
            "field_of_view": 90,
            "model_version": "yolo11m_v1",
            "model_sha256": MODEL_SHA,
            "inference_config_version": "pipeline-test-v1",
            "confidence_threshold": 0.25,
            "road_id": self.road_id,
            "street_id": self.street_id,
            "source_authorization_reference": TEST_AUTHORIZATION,
            "source_metadata": {
                "test_fixture": True,
                "view_configuration_version": "synthetic-v1",
                "requested_size": {"width": 64, "height": 32},
            },
        }
        values.update(changes)
        return UrbanAssetJobCreate(**values)

    def image(self, source_identifier, **changes):
        values = {
            "pixels": png_fixture(),
            "content_type": "image/png",
            "source_provider": TEST_PROVIDER,
            "source_image_identifier": source_identifier,
            "view_identifier": "synthetic-view-90",
            "evidence_source_type": "other",
            "camera_location": {"latitude": 11.03, "longitude": 76.985},
            "heading": 90,
            "pitch": 0,
            "field_of_view": 90,
            "captured_at": datetime.now(timezone.utc),
            "width": 64,
            "height": 32,
            "authorization": ImageryAuthorization(
                reference=TEST_AUTHORIZATION,
                source_provider=TEST_PROVIDER,
                access_mechanism="in-memory synthetic fixture",
                permits_pixel_access=True,
                permits_custom_model_processing=True,
                permits_study_area_processing=True,
                permits_derived_observation_retention=True,
                permits_output_metadata_storage=True,
                permits_batch_processing=True,
                restrictions={"test_database_only": True, "retain_pixels": False},
            ),
            "source_metadata": {
                "test_fixture": True,
                "provenance_type": "synthetic",
                "provenance_reference": "generated-by-pipeline-test",
                "configuration_version": "synthetic-v1",
            },
        }
        values.update(changes)
        return AuthorizedImage(**values)

    def create_job(self, source_identifier, **changes):
        return create_or_get_analysis_job(
            self.payload(source_identifier, **changes),
            connection_factory=scheduler_test_connection,
        )

    def worker(self, source_identifier, detections, *, image=None, model_sha=MODEL_SHA):
        fixture = image or self.image(source_identifier)
        adapter = SafeTestImageryAdapter(
            {(source_identifier, "synthetic-view-90"): fixture}
        )
        inference = DeterministicInference(
            detections, model_sha=model_sha, image_bytes=fixture.pixels
        )
        nova_inference = DeterministicNovaLiteInference(fixture.pixels)
        worker = UrbanAssetBatchWorker(
            f"pipeline-worker-{uuid4().hex}",
            adapter,
            connection_factory=scheduler_test_connection,
            inference_service_factory=lambda: inference,
            nova_lite_service_factory=lambda: nova_inference,
            lease_seconds=30,
        )
        return worker, adapter, inference

    def count(self, table):
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT COUNT(*) FROM {table}")
                return cursor.fetchone()[0]

    def job_status(self, job_id):
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT status, failure_reason, skip_reason FROM urban_asset_analysis_jobs WHERE job_id=%s",
                    (job_id,),
                )
                return cursor.fetchone()

    def test_success_multiple_zero_and_inventory_visibility(self):
        cases = [
            ("one-detection", [self.detection()]),
            (
                "multiple-detections",
                [
                    self.detection(),
                    self.detection(1, "electric_pole", 32, 52),
                ],
            ),
            ("zero-detections", []),
        ]
        completed_ids = []
        for source, detections in cases:
            job, created = self.create_job(source)
            self.assertTrue(created)
            worker, adapter, inference = self.worker(source, detections)
            result = worker.run_one()
            self.assertEqual(result.status, "completed")
            self.assertEqual(result.detection_count, len(detections))
            self.assertEqual(adapter.fetch_count, 1)
            self.assertEqual(inference.calls, 1)
            completed_ids.extend(result.observation_ids)
            self.assertEqual(self.job_status(job["job_id"])[0], "completed")

        self.assertEqual(len(completed_ids), 3)
        self.assertEqual(self.count("ai_observations"), 3)
        self.assertEqual(self.count("urban_observations"), 3)
        self.assertEqual(self.count("observation_evidence"), 3)
        self.assertEqual(self.count("canonical_objects"), 0)

        with patch(
            "services.ai_observation_service.get_database_connection",
            scheduler_test_connection,
        ):
            counts = count_urban_asset_observations()
            listing = list_urban_asset_observations(limit=20, offset=0)
            detail = get_urban_asset_observation(completed_ids[0])
        self.assertEqual(counts["total"], 3)
        self.assertEqual(counts["counts"]["street_light"], 2)
        self.assertEqual(counts["counts"]["electric_pole"], 1)
        self.assertEqual(listing["total"], 3)
        self.assertIsNone(listing["observations"][0]["asset_location"])
        self.assertEqual(detail["location_role"], "observation")
        self.assertEqual(detail["evidence"][0]["source_type"], "other")

    def test_authorization_failure_stops_before_inference(self):
        job, _ = self.create_job("denied-authorization")
        denied = self.image(
            "denied-authorization",
            authorization=self.image("denied-authorization").authorization.model_copy(
                update={"permits_custom_model_processing": False}
            ),
        )
        worker, adapter, inference = self.worker(
            "denied-authorization", [self.detection()], image=denied
        )
        result = worker.run_one()
        self.assertEqual(result.status, "skipped")
        self.assertEqual(result.reason_code, "imagery_authorization_rejected")
        self.assertEqual(adapter.fetch_count, 0)
        self.assertEqual(inference.calls, 0)
        self.assertEqual(self.count("ai_observations"), 0)
        self.assertEqual(self.job_status(job["job_id"])[0], "skipped")

    def test_invalid_imagery_and_model_provenance_do_not_persist(self):
        corrupt_job, _ = self.create_job("corrupt-image")
        corrupt = self.image("corrupt-image", pixels=b"not-an-image")
        worker, _, inference = self.worker(
            "corrupt-image", [self.detection()], image=corrupt
        )
        result = worker.run_one()
        self.assertEqual(result.status, "skipped")
        self.assertEqual(result.reason_code, "imagery_unavailable")
        self.assertEqual(inference.calls, 0)
        self.assertEqual(self.job_status(corrupt_job["job_id"])[0], "skipped")

        provenance_job, _ = self.create_job("bad-model-result")
        worker, _, _ = self.worker(
            "bad-model-result", [self.detection()], model_sha="b" * 64
        )
        result = worker.run_one()
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.reason_code, "analysis_validation_failure")
        self.assertEqual(self.job_status(provenance_job["job_id"])[0], "failed")
        self.assertEqual(self.count("ai_observations"), 0)

    def test_duplicate_job_and_concurrent_workers_process_once(self):
        first, created = self.create_job("duplicate-concurrent")
        duplicate, duplicate_created = self.create_job("duplicate-concurrent")
        self.assertTrue(created)
        self.assertFalse(duplicate_created)
        self.assertEqual(first["job_id"], duplicate["job_id"])
        fixture = self.image("duplicate-concurrent")
        adapter = SafeTestImageryAdapter(
            {("duplicate-concurrent", "synthetic-view-90"): fixture}
        )
        inference = DeterministicInference(
            [self.detection()], image_bytes=fixture.pixels
        )
        nova_inference = DeterministicNovaLiteInference(fixture.pixels)

        def run(worker_number):
            return UrbanAssetBatchWorker(
                f"concurrent-pipeline-{worker_number}",
                adapter,
                connection_factory=scheduler_test_connection,
                inference_service_factory=lambda: inference,
                nova_lite_service_factory=lambda: nova_inference,
                lease_seconds=30,
            ).run_one()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(run, range(2)))
        self.assertEqual(sorted(result.status for result in results), ["completed", "idle"])
        self.assertEqual(inference.calls, 1)
        self.assertEqual(adapter.fetch_count, 1)
        self.assertEqual(self.count("ai_observations"), 1)

    def test_stale_lease_cannot_commit(self):
        self.create_job("stale-lease")
        stale = claim_next_analysis_job(
            "stale-worker", lease_seconds=30,
            connection_factory=scheduler_test_connection,
        )
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE urban_asset_analysis_jobs SET lease_expires_at=NOW()-INTERVAL '1 second' WHERE job_id=%s",
                    (stale.job_id,),
                )
        current = claim_next_analysis_job(
            "current-worker", lease_seconds=30,
            connection_factory=scheduler_test_connection,
        )
        fixture = self.image("stale-lease")
        result = DeterministicInference(
            [self.detection()], image_bytes=fixture.pixels
        ).infer(fixture.pixels, fixture.content_type, 0.25)
        with self.assertRaises(AnalysisJobLeaseLost):
            ingest_completed_analysis_job(
                stale, fixture, result,
                connection_factory=scheduler_test_connection,
            )
        ids = ingest_completed_analysis_job(
            current, fixture, result,
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(len(ids), 1)
        self.assertEqual(self.count("ai_observations"), 1)

    def test_transaction_failure_rolls_back_pipeline_records(self):
        job, _ = self.create_job("rollback-pipeline")
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    CREATE OR REPLACE FUNCTION fail_pipeline_evidence() RETURNS trigger
                    LANGUAGE plpgsql AS $$ BEGIN
                        RAISE EXCEPTION 'isolated pipeline evidence failure';
                    END $$;
                    CREATE TRIGGER pipeline_evidence_failure
                    BEFORE INSERT ON observation_evidence
                    FOR EACH ROW EXECUTE FUNCTION fail_pipeline_evidence();
                    """
                )
        try:
            worker, _, _ = self.worker("rollback-pipeline", [self.detection()])
            result = worker.run_one()
            self.assertEqual(result.status, "failed")
            self.assertEqual(result.reason_code, "worker_unexpected_failure")
            self.assertEqual(self.count("ai_observations"), 0)
            self.assertEqual(self.count("urban_observations"), 0)
            self.assertEqual(self.count("observation_evidence"), 0)
            self.assertEqual(self.job_status(job["job_id"])[0], "failed")
        finally:
            with scheduler_test_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DROP TRIGGER IF EXISTS pipeline_evidence_failure ON observation_evidence"
                    )
                    cursor.execute("DROP FUNCTION IF EXISTS fail_pipeline_evidence()")

    def test_missing_street_is_allowed_and_invalid_geography_is_rejected(self):
        job, _ = self.create_job("road-only", street_id=None)
        worker, adapter, _ = self.worker("road-only", [self.detection()])
        result = worker.run_one()
        self.assertEqual(result.status, "completed")
        self.assertEqual(adapter.fetch_count, 1)
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT street_id FROM ai_observations WHERE observation_id=%s",
                    (result.observation_ids[0],),
                )
                self.assertIsNone(cursor.fetchone()[0])
        with self.assertRaisesRegex(AnalysisJobValidationError, "outside"):
            self.create_job(
                "outside-area",
                camera_location={"latitude": 12.0, "longitude": 78.0},
            )
        self.assertEqual(self.job_status(job["job_id"])[0], "completed")

    def test_provider_isolation_never_invokes_google(self):
        self.create_job("provider-isolation")
        worker, adapter, _ = self.worker("provider-isolation", [])
        with patch(
            "services.authorized_imagery_service.GoogleStreetViewStaticApiAdapter.fetch",
            side_effect=AssertionError("Google adapter must not run"),
        ) as google_fetch:
            result = worker.run_one()
        self.assertEqual(result.status, "completed")
        self.assertEqual(adapter.fetch_count, 1)
        google_fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
