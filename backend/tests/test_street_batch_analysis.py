import hashlib
import io
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from uuid import uuid4

from PIL import Image

from schemas.streetview_static_preparation import StaticViewConfiguration
from schemas.urban_asset_analysis import AuthorizedImage, ImageryAuthorization
from services.authorized_imagery_service import (
    GOOGLE_STATIC_PROVIDER,
    AuthorizedImageryAdapter,
)
from services.imagery_quota_service import (
    mark_retrieval_consumed,
    register_authorization_quota,
    reserve_image_request,
)
from services.street_batch_analysis_service import (
    _batch_identity,
    StreetBatchModel,
    StreetBatchQuotaError,
    get_street_batch_progress,
    retry_failed_street_batch_jobs,
    schedule_street_batch,
)
from services.nova_lite_inference_service import NovaLiteSettings
from services.urban_asset_analysis_service import (
    UrbanAssetBatchWorker,
    claim_next_analysis_job,
)
from tests.scheduler_postgis_harness import (
    EXPECTED_TEST_DATABASE,
    MIGRATIONS_DIR,
    TEST_DATABASE_ENV,
    apply_scheduler_test_schema,
    clear_scheduler_test_data,
    scheduler_test_connection,
)


MODEL_SHA = "35344c03e2598c5b6c10e4378931929c9db702bc7aa415e3f63f663f2bbc0b90"


def png_fixture() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 32), (40, 80, 120)).save(buffer, format="PNG")
    return buffer.getvalue()


class MockInference:
    def infer(self, image_bytes, content_type, confidence_threshold):
        return {
            "status": "success",
            "persisted": False,
            "source_type": "authorized_image",
            "model": {
                "name": "yolo11m-urban-assets",
                "version": "yolo11m_v1",
                "artifact_sha256": MODEL_SHA,
                "device": "mock",
            },
            "image": {
                "sha256": hashlib.sha256(image_bytes).hexdigest(),
                "width": 64,
                "height": 32,
                "format": "PNG",
            },
            "confidence_threshold": confidence_threshold,
            "nms": "yolo_builtin",
            "detections": [{
                "class_id": 2,
                "model_class": "street_light",
                "confidence": 0.9,
                "bbox_pixels": {"x1": 8, "y1": 4, "x2": 28, "y2": 20},
                "bbox_normalized": {
                    "x1": 0.125, "y1": 0.125, "x2": 0.4375, "y2": 0.625,
                },
            }],
            "timings_ms": {
                "decode": 0, "model_load": 0, "inference": 0,
                "postprocess": 0, "total": 0,
            },
        }


class MockNovaLiteInference:
    def infer(self, image_bytes, content_type, confidence_threshold):
        image = Image.open(io.BytesIO(image_bytes))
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
                "width": image.width,
                "height": image.height,
                "format": "PNG",
            },
            "confidence_threshold": confidence_threshold,
            "detections": [],
            "timings_ms": {"inference": 0},
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }


class StreetBatchBuildingUnitTests(unittest.TestCase):
    def test_building_identity_is_isolated_from_urban_batches(self):
        settings = NovaLiteSettings(
            region="ap-south-1",
            profile=None,
            model_id="apac.amazon.nova-lite-v1:0",
            max_tokens=400,
        )
        model = StreetBatchModel(
            name="nova-lite-building-intelligence",
            version=settings.model_id,
            artifact_sha256=MODEL_SHA,
            provider="amazon-bedrock",
            model_type="vision_language",
        )
        configuration = StaticViewConfiguration(max_views_per_panorama=4)
        urban = _batch_identity(
            "street-1", model, settings, configuration, 0.25, "urban"
        )
        building = _batch_identity(
            "street-1", model, settings, configuration, 0.25, "building"
        )
        self.assertNotEqual(urban[0], building[0])
        self.assertTrue(building[1].startswith("building-street-batch:"))


@unittest.skipUnless(
    os.getenv(TEST_DATABASE_ENV) == EXPECTED_TEST_DATABASE,
    "Requires explicit isolated scheduler PostGIS test database",
)
class StreetBatchAnalysisIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        apply_scheduler_test_schema()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    (MIGRATIONS_DIR / "004_imagery_retrieval_quota.sql").read_text(
                        encoding="utf-8"
                    )
                )

    def setUp(self):
        clear_scheduler_test_data()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    TRUNCATE TABLE imagery_retrieval_ledger,
                        imagery_authorization_quotas RESTART IDENTITY CASCADE
                    """
                )
                cursor.execute(
                    """
                    INSERT INTO study_areas (
                        townname, ward_lgd_name, state, zone, geometry, data_source
                    ) VALUES (
                        'Batch Test Town', 'Batch Test Ward', 'Test State',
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
                        88001, 'Batch Test Road', 'residential',
                        ST_GeomFromText(
                            'MULTILINESTRING((76.98 11.03, 76.99 11.03))', 4326
                        )
                    ) RETURNING id
                    """
                )
                self.road_id = cursor.fetchone()[0]
                self.street_id = f"batch-street-{uuid4().hex}"
                cursor.execute(
                    """
                    INSERT INTO resolved_streets (
                        street_id, display_name, normalized_name,
                        resolution_source, resolution_confidence
                    ) VALUES (%s, 'Batch Test Road', 'batch test road', 'osm', 1)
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
                samples = (
                    (0, "batch-panorama-a", 76.983, 0.3),
                    (1, "batch-panorama-a", 76.9831, 0.31),
                    (2, "batch-panorama-b", 76.987, 0.7),
                )
                for sample_index, panorama_id, longitude, measure in samples:
                    cursor.execute(
                        """
                        INSERT INTO streetview_samples (
                            road_id, sample_index, sample_geometry, panorama_id,
                            panorama_geometry, availability, status_detail,
                            component_index, measure_fraction, checkpoint_kind
                        ) VALUES (
                            %s, %s,
                            ST_SetSRID(ST_MakePoint(%s, 11.03), 4326), %s,
                            ST_SetSRID(ST_MakePoint(%s, 11.03), 4326),
                            'available', 'OK_ASSOCIATED_V3', 1, %s, 'regular'
                        )
                        """,
                        (
                            self.road_id,
                            sample_index,
                            longitude,
                            panorama_id,
                            longitude,
                            measure,
                        ),
                    )
        self.model = StreetBatchModel(
            name="yolo11m-urban-assets",
            version="yolo11m_v1",
            artifact_sha256=MODEL_SHA,
            provider="test-provider",
        )

    def tearDown(self):
        clear_scheduler_test_data()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    TRUNCATE TABLE imagery_retrieval_ledger,
                        imagery_authorization_quotas RESTART IDENTITY CASCADE
                    """
                )

    @staticmethod
    def authorization(maximum_images=20):
        return ImageryAuthorization(
            reference="BATCH-TEST-AUTHORIZATION",
            source_provider=GOOGLE_STATIC_PROVIDER,
            access_mechanism="mocked Google adapter only",
            permits_pixel_access=True,
            permits_custom_model_processing=True,
            permits_study_area_processing=True,
            permits_derived_observation_retention=True,
            permits_output_metadata_storage=True,
            permits_batch_processing=True,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            restrictions={
                "maximum_images": maximum_images,
                "geographical_scope": {
                    "type": "Polygon",
                    "coordinates": [[
                        [76.9, 10.9], [77.1, 10.9], [77.1, 11.1],
                        [76.9, 11.1], [76.9, 10.9],
                    ]],
                },
                "processing_scope": "isolated batch integration tests",
                "attribution_requirements": "test fixture",
                "usage_restrictions": "no network access",
            },
        )

    @staticmethod
    def configuration(**changes):
        values = {
            "configuration_version": "batch-test-v1",
            "width": 64,
            "height": 32,
            "max_views_per_panorama": 1,
            "batch_size": 10,
        }
        values.update(changes)
        return StaticViewConfiguration(**values)

    def schedule(self, **changes):
        values = {
            "street_id": self.street_id,
            "authorization": self.authorization(),
            "model": self.model,
            "configuration": self.configuration(),
            "connection_factory": scheduler_test_connection,
            "scope_validator": lambda location, authorization: None,
        }
        values.update(changes)
        with patch.dict(os.environ, {"GOOGLE_STREETVIEW_API_KEY": "test-only-key"}):
            return schedule_street_batch(**values)

    def test_scheduling_deduplicates_panoramas_and_is_idempotent(self):
        first = self.schedule()
        second = self.schedule()

        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(first["run_id"], second["run_id"])
        self.assertEqual(first["unique_panoramas"], 2)
        self.assertEqual(first["scheduled_viewpoints"], 2)
        self.assertEqual(first["total_viewpoints"], 2)
        with scheduler_test_connection() as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM urban_asset_analysis_jobs"
                ).fetchone()[0],
                2,
            )

    def test_global_worker_does_not_claim_jobs_from_paused_street_batch(self):
        batch = self.schedule()
        with scheduler_test_connection() as connection:
            connection.execute(
                """
                UPDATE analysis_runs
                SET processing_metadata = processing_metadata || '{"paused": true}'::jsonb
                WHERE run_id=%s
                """,
                (batch["run_id"],),
            )

        claim = claim_next_analysis_job(
            "global-worker",
            connection_factory=scheduler_test_connection,
        )

        self.assertIsNone(claim)

        explicit_claim = claim_next_analysis_job(
            "explicit-run-worker",
            allow_paused_run_id=batch["run_id"],
            connection_factory=scheduler_test_connection,
        )

        self.assertIsNotNone(explicit_claim)
        self.assertEqual(explicit_claim.analysis_run_id, batch["run_id"])

    def test_expanded_batch_reuses_completed_views_and_their_observations(self):
        original = self.schedule()
        with scheduler_test_connection() as connection:
            jobs = connection.execute(
                'SELECT job_id,model_id FROM urban_asset_analysis_jobs ORDER BY job_id'
            ).fetchall()
            connection.execute("UPDATE urban_asset_analysis_jobs SET status='completed',completed_at=NOW()")
            connection.execute("""
                INSERT INTO ai_observations(run_id,intelligence_type,object_type,street_id,road_id,
                    geom,confidence,model_id,review_status,metadata)
                VALUES (%s,'urban','street_light',%s,%s,
                    ST_SetSRID(ST_MakePoint(76.983,11.03),4326),.95,%s,'needs_review',
                    jsonb_build_object('analysis_job_id',%s::bigint))
            """, (original['run_id'],self.street_id,self.road_id,jobs[0][1],jobs[0][0]))
        expanded = self.schedule(configuration=self.configuration(max_views_per_panorama=4))
        self.assertEqual(expanded['total_viewpoints'],8)
        self.assertEqual(expanded['completed_viewpoints'],2)
        self.assertEqual(expanded['pending_viewpoints'],6)
        self.assertEqual(expanded['raw_detection_count'],1)
        from services.asset_identity_review_service import review_queue
        self.assertEqual(len(review_queue(expanded['run_id'],connection_factory=scheduler_test_connection)['observations']),1)
        repeated = self.schedule(configuration=self.configuration(max_views_per_panorama=4))
        self.assertEqual(repeated['run_id'],expanded['run_id'])
        with scheduler_test_connection() as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM urban_asset_analysis_jobs').fetchone()[0],8)
            self.assertEqual(connection.execute('SELECT analysis_run_id FROM urban_asset_analysis_jobs WHERE job_id=%s',(jobs[0][0],)).fetchone()[0],original['run_id'])
            self.assertEqual(connection.execute('SELECT count(*) FROM imagery_retrieval_ledger').fetchone()[0],0)

    def test_expansion_budgets_only_new_views_and_reuses_pending_jobs(self):
        self.schedule()
        with patch('services.street_batch_analysis_service._remaining_quota',return_value=6):
            expanded=self.schedule(configuration=self.configuration(max_views_per_panorama=4))
        self.assertEqual(expanded['pending_viewpoints'],8)
        self.assertEqual(expanded['total_viewpoints'],8)

    def test_authorized_scope_exclusion_happens_before_scheduling(self):
        def scope_validator(location, authorization):
            del authorization
            if location.longitude > 76.985:
                from services.authorized_imagery_service import ImageryAuthorizationError

                raise ImageryAuthorizationError("outside authorized scope")

        result = self.schedule(scope_validator=scope_validator)

        self.assertEqual(result["excluded_outside_authorized_scope"], 1)
        self.assertEqual(result["scheduled_viewpoints"], 1)

    def test_quota_exhaustion_prevents_batch_creation(self):
        with self.assertRaises(StreetBatchQuotaError):
            self.schedule(authorization=self.authorization(maximum_images=1))
        with scheduler_test_connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0],
                0,
            )

    def test_scheduling_uses_newly_increased_authorization_capacity(self):
        authorization = self.authorization(maximum_images=20)
        register_authorization_quota(
            GOOGLE_STATIC_PROVIDER,
            authorization.reference,
            1,
            authorization.expires_at,
            connection_factory=scheduler_test_connection,
        )

        result = self.schedule(authorization=authorization)

        self.assertEqual(result["scheduled_viewpoints"], 2)
        with scheduler_test_connection() as connection:
            quota = connection.execute(
                """
                SELECT maximum_image_count, reserved_requests, consumed_requests
                FROM imagery_authorization_quotas
                WHERE source_provider=%s AND authorization_reference=%s
                """,
                (GOOGLE_STATIC_PROVIDER, authorization.reference),
            ).fetchone()
        self.assertEqual(quota, (2, 0, 0))

    def test_new_model_excludes_view_with_existing_retrieval_record(self):
        authorization = self.authorization(maximum_images=20)
        first = self.schedule(authorization=authorization)
        with scheduler_test_connection() as connection:
            job = connection.execute(
                """
                SELECT job_id, source_image_identifier, view_identifier
                FROM urban_asset_analysis_jobs
                WHERE analysis_run_id=%s ORDER BY job_id LIMIT 1
                """,
                (first["run_id"],),
            ).fetchone()
        register_authorization_quota(
            GOOGLE_STATIC_PROVIDER,
            authorization.reference,
            20,
            authorization.expires_at,
            connection_factory=scheduler_test_connection,
        )
        retrieval, created = reserve_image_request(
            GOOGLE_STATIC_PROVIDER,
            authorization.reference,
            job[1],
            job[2],
            analysis_job_id=job[0],
            connection_factory=scheduler_test_connection,
        )
        self.assertTrue(created)
        mark_retrieval_consumed(
            retrieval.retrieval_id,
            connection_factory=scheduler_test_connection,
        )
        replacement_model = StreetBatchModel(
            name="replacement-model",
            version="replacement-v1",
            artifact_sha256="4" * 64,
            provider="test-provider",
        )

        replacement = self.schedule(
            authorization=authorization,
            model=replacement_model,
        )

        self.assertEqual(replacement["scheduled_viewpoints"], 1)
        self.assertEqual(
            replacement["processing_metadata"]["excluded_previously_retrieved"],
            1,
        )

    def test_partial_progress_reports_raw_and_verified_counts_separately(self):
        batch = self.schedule()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT job_id, model_id FROM urban_asset_analysis_jobs
                    WHERE analysis_run_id=%s ORDER BY job_id
                    """,
                    (batch["run_id"],),
                )
                jobs = cursor.fetchall()
                cursor.execute(
                    """
                    UPDATE urban_asset_analysis_jobs
                    SET status='completed', completed_at=NOW()
                    WHERE job_id=%s
                    """,
                    (jobs[0][0],),
                )
                cursor.execute(
                    """
                    UPDATE urban_asset_analysis_jobs
                    SET status='failed', failure_reason='mock_inference_failure'
                    WHERE job_id=%s
                    """,
                    (jobs[1][0],),
                )
                for confidence in (0.91, 0.82):
                    cursor.execute(
                        """
                        INSERT INTO ai_observations (
                            run_id, intelligence_type, object_type, street_id,
                            road_id, geom, confidence, model_id, review_status,
                            metadata
                        ) VALUES (
                            %s, 'urban', 'street_light', %s, %s,
                            ST_SetSRID(ST_MakePoint(76.983, 11.03), 4326),
                            %s, %s, 'needs_review', '{}'::jsonb
                        )
                        """,
                        (
                            batch["run_id"], self.street_id, self.road_id,
                            confidence, jobs[0][1],
                        ),
                    )

        progress = get_street_batch_progress(
            batch["run_id"], connection_factory=scheduler_test_connection
        )

        self.assertEqual(progress["status"], "partial")
        self.assertEqual(progress["processed_viewpoints"], 2)
        self.assertEqual(progress["failed_viewpoints"], 1)
        self.assertEqual(progress["raw_detection_count"], 2)
        self.assertEqual(progress["raw_detection_counts_by_class"]["street_light"], 2)
        self.assertEqual(
            progress["raw_detection_counts_by_model"]["yolo11m-urban-assets"]["street_light"],
            2,
        )
        self.assertEqual(progress["verified_unique_asset_count"], 0)
        self.assertEqual(
            progress["duplicate_handling"],
            "conservative_no_cross_view_assumption",
        )

    def test_worker_processes_one_mocked_google_view_without_retaining_pixels(self):
        batch = self.schedule()
        authorization = self.authorization()
        pixels = png_fixture()
        adapter = Mock(spec=AuthorizedImageryAdapter)

        def fetch(request, *, timeout_seconds):
            self.assertGreater(timeout_seconds, 0)
            return AuthorizedImage(
                pixels=pixels,
                content_type="image/png",
                source_provider=request.source_provider,
                source_image_identifier=request.source_image_identifier,
                view_identifier=request.view_identifier,
                evidence_source_type="streetview",
                panorama_id=request.source_image_identifier,
                camera_location=request.camera_location,
                heading=request.heading,
                pitch=request.pitch,
                field_of_view=request.field_of_view,
                width=request.width,
                height=request.height,
                authorization=authorization,
                source_metadata={"mocked_google_response": True},
            )

        adapter.fetch.side_effect = fetch
        worker = UrbanAssetBatchWorker(
            "mocked-google-batch-worker",
            adapter,
            connection_factory=scheduler_test_connection,
            inference_service_factory=MockInference,
            nova_lite_service_factory=MockNovaLiteInference,
            lease_seconds=30,
        )

        result = worker.run_one()
        progress = get_street_batch_progress(
            batch["run_id"], connection_factory=scheduler_test_connection
        )

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.detection_count, 1)
        self.assertEqual(adapter.fetch.call_count, 1)
        self.assertEqual(progress["completed_viewpoints"], 1)
        self.assertEqual(progress["raw_detection_count"], 1)
        self.assertEqual(
            progress["raw_detection_counts_by_model"]["yolo11m-urban-assets"]["street_light"],
            1,
        )
        self.assertEqual(progress["verified_unique_asset_count"], 0)
        self.assertEqual(progress["status"], "running")

    def test_retry_and_expired_lease_recovery_preserve_job_identity(self):
        batch = self.schedule()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE urban_asset_analysis_jobs
                    SET status='failed', failure_reason='mock_worker_failure'
                    WHERE analysis_run_id=%s
                    """,
                    (batch["run_id"],),
                )
        retry = retry_failed_street_batch_jobs(
            batch["run_id"],
            approved_by="integration-test",
            reason="controlled retry",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(retry["retried_jobs"], 2)
        self.assertEqual(retry["quota_accounting"], "preserved")

        claim = claim_next_analysis_job(
            "crashed-worker",
            lease_seconds=30,
            connection_factory=scheduler_test_connection,
        )
        with scheduler_test_connection() as connection:
            connection.execute(
                """
                UPDATE urban_asset_analysis_jobs
                SET lease_expires_at=NOW()-INTERVAL '1 second'
                WHERE job_id=%s
                """,
                (claim.job_id,),
            )
        recovered = claim_next_analysis_job(
            "recovery-worker",
            lease_seconds=30,
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(recovered.job_id, claim.job_id)
        self.assertEqual(recovered.attempt_count, claim.attempt_count + 1)


if __name__ == "__main__":
    unittest.main()
