import io
import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from PIL import Image

from schemas.urban_asset_analysis import (
    AuthorizedImage,
    AuthorizedImageRequest,
    ImageryAuthorization,
)
from services.authorized_imagery_service import (
    GOOGLE_STATIC_PROVIDER,
    GoogleStreetViewAdapterSettings,
    GoogleStreetViewStaticApiAdapter,
    ImageryAuthorizationError,
    ImageryDuplicateRetrievalError,
    ImageryQuotaExceededError,
    ImageryTemporaryError,
    ImageryUnavailableError,
    SafeTestImageryAdapter,
)
from services.imagery_quota_service import (
    get_quota_status,
    list_unresolved_retrievals,
    register_authorization_quota,
    reserve_image_request,
)
from tests.scheduler_postgis_harness import (
    EXPECTED_TEST_DATABASE,
    MIGRATIONS_DIR,
    TEST_DATABASE_ENV,
    apply_scheduler_test_schema,
    clear_scheduler_test_data,
    scheduler_test_connection,
)


def png_fixture(width=64, height=32) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (20, 80, 120)).save(buffer, format="PNG")
    return buffer.getvalue()


def scope_polygon(
    minimum_longitude=76.96,
    minimum_latitude=11.01,
    maximum_longitude=77.00,
    maximum_latitude=11.05,
):
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [minimum_longitude, minimum_latitude],
                [maximum_longitude, minimum_latitude],
                [maximum_longitude, maximum_latitude],
                [minimum_longitude, maximum_latitude],
                [minimum_longitude, minimum_latitude],
            ]
        ],
    }


def authorization(
    provider: str,
    reference: str,
    *,
    geographical_scope=None,
    maximum_images=10,
    expires_at=None,
) -> ImageryAuthorization:
    return ImageryAuthorization(
        reference=reference,
        source_provider=provider,
        access_mechanism="documented test authorization",
        permits_pixel_access=True,
        permits_custom_model_processing=True,
        permits_study_area_processing=True,
        permits_derived_observation_retention=True,
        permits_output_metadata_storage=True,
        permits_batch_processing=True,
        expires_at=expires_at,
        restrictions={
            "geographical_scope": geographical_scope or scope_polygon(),
            "maximum_images": maximum_images,
            "processing_scope": "urban asset integration tests",
            "attribution_requirements": "none for synthetic fixture",
            "usage_restrictions": "test database only",
        },
    )


@contextmanager
def mocked_quota_lifecycle(*, uncertain=False):
    retrieval = SimpleNamespace(retrieval_id=1, retrieval_status="reserved")
    with (
        patch(
            "services.authorized_imagery_service.register_authorization_quota"
        ),
        patch(
            "services.authorized_imagery_service.reserve_image_request",
            return_value=(retrieval, True),
        ),
        patch("services.authorized_imagery_service.mark_retrieval_consumed"),
        patch("services.authorized_imagery_service.mark_retrieval_uncertain") as mark,
    ):
        yield mark if uncertain else retrieval


class GoogleStreetViewAdapterTests(unittest.TestCase):
    def request(self):
        return AuthorizedImageRequest(
            job_id=1,
            source_provider=GOOGLE_STATIC_PROVIDER,
            source_image_identifier="test-panorama-id",
            view_identifier="view-id",
            camera_location={"latitude": 11.03, "longitude": 76.98},
            heading=90,
            pitch=0,
            field_of_view=90,
            width=640,
            height=640,
            configuration_version="gsv-static-views-v1",
            authorization_reference="AUTH-DOC-1",
        )

    def test_disabled_by_default_and_environment_flag_is_not_authorization(self):
        with patch.dict(
            "os.environ",
            {"GOOGLE_STREETVIEW_STATIC_ADAPTER_ENABLED": "true"},
            clear=True,
        ):
            adapter = GoogleStreetViewStaticApiAdapter()
        status = adapter.preflight(self.request())
        self.assertEqual(status["status"], "blocked")
        self.assertIn("authorization evidence", status["reason"])
        self.assertFalse(status["request_made"])

    def test_image_retrieval_flag_is_loaded_from_environment(self):
        with patch.dict(
            "os.environ",
            {"GOOGLE_STREETVIEW_STATIC_IMAGE_RETRIEVAL_ENABLED": "true"},
            clear=True,
        ):
            settings = GoogleStreetViewAdapterSettings.from_environment()
        self.assertTrue(settings.allow_image_retrieval)

    def test_image_retrieval_requires_explicit_permission_and_api_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "authorization.json"
            path.write_text(
                json.dumps(
                    authorization(
                        GOOGLE_STATIC_PROVIDER, "AUTH-DOC-1"
                    ).model_dump(mode="json")
                ),
                encoding="utf-8",
            )
            disabled = GoogleStreetViewStaticApiAdapter(
                GoogleStreetViewAdapterSettings(
                    enabled=True,
                    api_key="private-test-key",
                    authorization_record_path=path,
                    allow_image_retrieval=False,
                )
            )
            with self.assertRaisesRegex(
                ImageryAuthorizationError, "image retrieval is disabled"
            ):
                disabled.require_image_retrieval_permission(self.request())

            enabled = GoogleStreetViewStaticApiAdapter(
                GoogleStreetViewAdapterSettings(
                    enabled=True,
                    api_key="private-test-key",
                    authorization_record_path=path,
                    allow_image_retrieval=True,
                )
            )
            granted = enabled.require_image_retrieval_permission(self.request())
            self.assertEqual(granted.reference, "AUTH-DOC-1")

    def test_existing_stricter_quota_is_reused_when_authorization_limit_increases(self):
        adapter = GoogleStreetViewStaticApiAdapter(
            quota_connection_factory=lambda: None
        )
        grant = authorization(
            GOOGLE_STATIC_PROVIDER, "AUTH-DOC-1", maximum_images=20
        )
        quota = SimpleNamespace(
            maximum_image_count=10,
            authorization_expires_at=None,
        )
        retrieval = SimpleNamespace(retrieval_id=1, retrieval_status="reserved")
        with (
            patch(
                "services.authorized_imagery_service.get_quota_status",
                return_value=quota,
            ),
            patch(
                "services.authorized_imagery_service.register_authorization_quota"
            ) as register,
            patch(
                "services.authorized_imagery_service.reserve_image_request",
                return_value=(retrieval, True),
            ) as reserve,
        ):
            result = adapter._reserve_retrieval(self.request(), grant)
        self.assertEqual(result.retrieval_id, retrieval.retrieval_id)
        register.assert_not_called()
        reserve.assert_called_once()

    def test_authorized_configuration_builds_safe_ready_preflight(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "authorization.json"
            path.write_text(
                json.dumps(
                    authorization(
                        GOOGLE_STATIC_PROVIDER, "AUTH-DOC-1"
                    ).model_dump(mode="json")
                ),
                encoding="utf-8",
            )
            adapter = GoogleStreetViewStaticApiAdapter(
                GoogleStreetViewAdapterSettings(
                    enabled=True,
                    api_key="private-test-key",
                    authorization_record_path=path,
                    allow_image_retrieval=True,
                )
            )
            status = adapter.preflight(self.request())
            self.assertEqual(status["status"], "ready")
            self.assertIn("checks passed", status["reason"])
            self.assertIn(
                "does not independently verify Google permission", status["reason"]
            )
            self.assertFalse(status["request_made"])
            self.assertEqual(status["quota_reservation"], "deferred_until_fetch")
            self.assertNotIn("private-test-key", status["request_preview"])
            self.assertIn("REDACTED", status["request_preview"])

    def test_fetch_streams_and_validates_authorized_google_image(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "authorization.json"
            path.write_text(
                json.dumps(
                    authorization(
                        GOOGLE_STATIC_PROVIDER, "AUTH-DOC-1"
                    ).model_dump(mode="json")
                ),
                encoding="utf-8",
            )
            adapter = GoogleStreetViewStaticApiAdapter(
                GoogleStreetViewAdapterSettings(
                    enabled=True,
                    api_key="private-test-key",
                    authorization_record_path=path,
                    allow_image_retrieval=True,
                )
            )
            transport = httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    headers={"content-type": "image/png"},
                    content=png_fixture(640, 640),
                    request=request,
                )
            )
            real_client = httpx.Client

            def client_factory(**kwargs):
                return real_client(transport=transport, **kwargs)

            with patch(
                "services.authorized_imagery_service.httpx.Client",
                side_effect=client_factory,
            ), mocked_quota_lifecycle():
                image = adapter.fetch(self.request(), timeout_seconds=5)

            self.assertEqual(image.content_type, "image/png")
            self.assertEqual(image.panorama_id, "test-panorama-id")
            self.assertEqual((image.width, image.height), (640, 640))
            self.assertEqual(image.authorization.reference, "AUTH-DOC-1")

    def test_fetch_classifies_temporary_google_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "authorization.json"
            path.write_text(
                json.dumps(
                    authorization(
                        GOOGLE_STATIC_PROVIDER, "AUTH-DOC-1"
                    ).model_dump(mode="json")
                ),
                encoding="utf-8",
            )
            adapter = GoogleStreetViewStaticApiAdapter(
                GoogleStreetViewAdapterSettings(
                    enabled=True,
                    api_key="private-test-key",
                    authorization_record_path=path,
                    allow_image_retrieval=True,
                )
            )
            transport = httpx.MockTransport(
                lambda request: httpx.Response(429, request=request)
            )
            real_client = httpx.Client

            def client_factory(**kwargs):
                return real_client(transport=transport, **kwargs)

            with patch(
                "services.authorized_imagery_service.httpx.Client",
                side_effect=client_factory,
            ), mocked_quota_lifecycle(uncertain=True) as mark_uncertain:
                with self.assertRaisesRegex(ImageryTemporaryError, "HTTP error: 429"):
                    adapter.fetch(self.request(), timeout_seconds=5)
            mark_uncertain.assert_called_once()

    def test_incomplete_scope_record_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "authorization.json"
            payload = authorization(
                GOOGLE_STATIC_PROVIDER, "AUTH-DOC-1"
            ).model_dump(mode="json")
            payload["restrictions"] = {"maximum_images": 10}
            path.write_text(json.dumps(payload), encoding="utf-8")
            adapter = GoogleStreetViewStaticApiAdapter(
                GoogleStreetViewAdapterSettings(
                    enabled=True,
                    api_key="private-test-key",
                    authorization_record_path=path,
                )
            )
            with self.assertRaises(ImageryAuthorizationError):
                adapter.build_request_url(self.request())


class SimulatedWorkerCrash(BaseException):
    pass


@unittest.skipUnless(
    os.getenv(TEST_DATABASE_ENV) == EXPECTED_TEST_DATABASE,
    "Requires explicit isolated scheduler PostGIS test database",
)
class GoogleStreetViewQuotaIntegrationTests(unittest.TestCase):
    provider = GOOGLE_STATIC_PROVIDER
    reference = "AUTH-GOOGLE-INTEGRATION"

    @classmethod
    def setUpClass(cls):
        apply_scheduler_test_schema()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database()")
                if cursor.fetchone()[0] != EXPECTED_TEST_DATABASE:
                    raise RuntimeError("Adapter tests targeted an unexpected database")
                cursor.execute(
                    (MIGRATIONS_DIR / "004_imagery_retrieval_quota.sql").read_text(
                        encoding="utf-8"
                    )
                )

    def setUp(self):
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    TRUNCATE TABLE imagery_retrieval_ledger,
                        imagery_authorization_quotas RESTART IDENTITY CASCADE
                    """
                )
        clear_scheduler_test_data()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO roads (source_id, name, highway, geometry)
                    VALUES (
                        110011, 'Quota Integration Road', 'residential',
                        ST_GeomFromText(
                            'LINESTRING(76.979 11.03, 76.981 11.03)', 4326
                        )
                    ) RETURNING id
                    """
                )
                road_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO ai_models (
                        model_name, model_version, provider, model_type, metadata
                    ) VALUES (
                        'quota-test-model', 'quota-test-v1', 'test-provider',
                        'object_detection', '{}'::jsonb
                    ) RETURNING model_id
                    """
                )
                model_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO analysis_runs (
                        intelligence_type, target_type, target_reference, status
                    ) VALUES (
                        'urban', 'road', 'quota-adapter-test', 'pending'
                    ) RETURNING run_id
                    """
                )
                run_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO urban_asset_analysis_jobs (
                        idempotency_key, analysis_run_id, model_id,
                        source_provider, source_image_identifier, view_identifier,
                        camera_geometry, heading, pitch, field_of_view,
                        model_version, model_sha256, inference_config_version,
                        confidence_threshold, road_id,
                        source_authorization_reference
                    ) VALUES (
                        %s, %s, %s, %s, 'integration-panorama', 'heading-90',
                        ST_SetSRID(ST_MakePoint(76.98, 11.03), 4326),
                        90, 0, 90, 'quota-test-v1', %s,
                        'quota-test-config-v1', 0.25, %s, %s
                    ) RETURNING job_id
                    """,
                    (
                        "a" * 64,
                        run_id,
                        model_id,
                        self.provider,
                        "b" * 64,
                        road_id,
                        self.reference,
                    ),
                )
                self.job_id = cursor.fetchone()[0]
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.authorization_path = (
            Path(self.temporary_directory.name) / "authorization.json"
        )

    def tearDown(self):
        self.temporary_directory.cleanup()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    TRUNCATE TABLE imagery_retrieval_ledger,
                        imagery_authorization_quotas RESTART IDENTITY CASCADE
                    """
                )
        clear_scheduler_test_data()

    def request(self, **changes):
        values = {
            "job_id": self.job_id,
            "source_provider": self.provider,
            "source_image_identifier": "integration-panorama",
            "view_identifier": "heading-90",
            "camera_location": {"latitude": 11.03, "longitude": 76.98},
            "heading": 90,
            "pitch": 0,
            "field_of_view": 90,
            "width": 64,
            "height": 32,
            "configuration_version": "gsv-static-views-v1",
            "authorization_reference": self.reference,
        }
        values.update(changes)
        return AuthorizedImageRequest(**values)

    def adapter(self, *, scope=None, maximum_images=10, expires_at=None):
        record = authorization(
            self.provider,
            self.reference,
            geographical_scope=scope or scope_polygon(),
            maximum_images=maximum_images,
            expires_at=expires_at,
        )
        self.authorization_path.write_text(
            json.dumps(record.model_dump(mode="json")), encoding="utf-8"
        )
        return GoogleStreetViewStaticApiAdapter(
            GoogleStreetViewAdapterSettings(
                enabled=True,
                api_key="private-integration-test-key",
                authorization_record_path=self.authorization_path,
                allow_image_retrieval=True,
            ),
            quota_connection_factory=scheduler_test_connection,
        )

    @contextmanager
    def mock_http(self, handler):
        transport = httpx.MockTransport(handler)
        real_client = httpx.Client

        def client_factory(**kwargs):
            return real_client(transport=transport, **kwargs)

        with patch(
            "services.authorized_imagery_service.httpx.Client",
            side_effect=client_factory,
        ):
            yield

    @staticmethod
    def success_response(request):
        return httpx.Response(
            200,
            headers={"content-type": "image/png"},
            content=png_fixture(),
            request=request,
        )

    def quota_status(self):
        return get_quota_status(
            self.provider,
            self.reference,
            connection_factory=scheduler_test_connection,
        )

    def ledger_row(self):
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT retrieval_status, failure_reason_code, analysis_job_id
                    FROM imagery_retrieval_ledger
                    ORDER BY retrieval_id DESC LIMIT 1
                    """
                )
                return cursor.fetchone()

    def test_authorized_in_scope_retrieval_is_consumed(self):
        adapter = self.adapter()
        with self.mock_http(self.success_response):
            image = adapter.fetch(self.request(), timeout_seconds=5)

        self.assertEqual(image.panorama_id, "integration-panorama")
        self.assertEqual(image.source_metadata["imagery_retrieval_id"], 1)
        status = self.quota_status()
        self.assertEqual(status.reserved_requests, 0)
        self.assertEqual(status.consumed_requests, 1)
        ledger = self.ledger_row()
        self.assertEqual(ledger[0], "consumed")
        self.assertEqual(ledger[2], self.job_id)

    def test_out_of_study_area_is_rejected_before_http(self):
        calls = []
        adapter = self.adapter(scope=scope_polygon(70, 5, 80, 20))
        with self.mock_http(lambda request: calls.append(request)):
            with self.assertRaisesRegex(ImageryAuthorizationError, "outside the official"):
                adapter.fetch(
                    self.request(
                        camera_location={"latitude": 10.9, "longitude": 76.98}
                    ),
                    timeout_seconds=5,
                )
        self.assertEqual(calls, [])

    def test_out_of_authorization_area_is_rejected_before_http(self):
        calls = []
        adapter = self.adapter(scope=scope_polygon(77.1, 11.1, 77.2, 11.2))
        with self.mock_http(lambda request: calls.append(request)):
            with self.assertRaisesRegex(ImageryAuthorizationError, "outside the authorized"):
                adapter.fetch(self.request(), timeout_seconds=5)
        self.assertEqual(calls, [])

    def test_missing_authorization_geography_is_rejected_before_http(self):
        record = authorization(self.provider, self.reference)
        del record.restrictions["geographical_scope"]
        self.authorization_path.write_text(
            json.dumps(record.model_dump(mode="json")), encoding="utf-8"
        )
        adapter = GoogleStreetViewStaticApiAdapter(
            GoogleStreetViewAdapterSettings(
                enabled=True,
                api_key="private-integration-test-key",
                authorization_record_path=self.authorization_path,
                allow_image_retrieval=True,
            ),
            quota_connection_factory=scheduler_test_connection,
        )
        with self.assertRaisesRegex(ImageryAuthorizationError, "does not document"):
            adapter.fetch(self.request(), timeout_seconds=5)

    def test_expired_authorization_is_rejected_before_http(self):
        adapter = self.adapter(
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)
        )
        with self.assertRaisesRegex(ImageryAuthorizationError, "expired"):
            adapter.fetch(self.request(), timeout_seconds=5)

    def test_exhausted_quota_blocks_http(self):
        adapter = self.adapter(maximum_images=1)
        register_authorization_quota(
            self.provider,
            self.reference,
            1,
            None,
            connection_factory=scheduler_test_connection,
        )
        reserve_image_request(
            self.provider,
            self.reference,
            "already-allocated-panorama",
            "heading-0",
            connection_factory=scheduler_test_connection,
        )
        calls = []
        with self.mock_http(lambda request: calls.append(request)):
            with self.assertRaises(ImageryQuotaExceededError):
                adapter.fetch(self.request(), timeout_seconds=5)
        self.assertEqual(calls, [])

    def test_duplicate_consumed_identity_never_repeats_http(self):
        calls = []

        def handler(request):
            calls.append(request)
            return self.success_response(request)

        adapter = self.adapter()
        with self.mock_http(handler):
            adapter.fetch(self.request(), timeout_seconds=5)
            with self.assertRaisesRegex(
                ImageryDuplicateRetrievalError, "status consumed"
            ):
                adapter.fetch(self.request(), timeout_seconds=5)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.quota_status().consumed_requests, 1)

    def test_concurrent_duplicate_attempts_send_one_http_request(self):
        entered_http = threading.Event()
        release_http = threading.Event()
        calls = []

        def handler(request):
            calls.append(request)
            entered_http.set()
            release_http.wait(timeout=5)
            return self.success_response(request)

        adapter = self.adapter()
        with self.mock_http(handler), ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(adapter.fetch, self.request(), timeout_seconds=5)
            self.assertTrue(entered_http.wait(timeout=5))
            with self.assertRaisesRegex(
                ImageryDuplicateRetrievalError, "status reserved"
            ):
                adapter.fetch(self.request(), timeout_seconds=5)
            release_http.set()
            image = first.result(timeout=5)
        self.assertEqual(image.panorama_id, "integration-panorama")
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.quota_status().consumed_requests, 1)

    def test_local_failure_before_transmission_safely_releases_quota(self):
        adapter = self.adapter(maximum_images=1)
        with patch(
            "services.authorized_imagery_service.httpx.Client",
            side_effect=RuntimeError("synthetic client construction failure"),
        ):
            with self.assertRaises(ImageryTemporaryError):
                adapter.fetch(self.request(), timeout_seconds=5)
        status = self.quota_status()
        self.assertEqual(status.reserved_requests, 0)
        self.assertEqual(status.remaining_capacity, 1)
        self.assertEqual(self.ledger_row()[0], "released")

    def test_timeout_is_uncertain_and_retains_quota(self):
        calls = []

        def timeout(request):
            calls.append(request)
            raise httpx.ReadTimeout("synthetic ambiguous timeout", request=request)

        adapter = self.adapter(maximum_images=1)
        with self.mock_http(timeout):
            with self.assertRaisesRegex(ImageryTemporaryError, "timed out"):
                adapter.fetch(self.request(), timeout_seconds=5)
            with self.assertRaisesRegex(
                ImageryDuplicateRetrievalError, "status uncertain"
            ):
                adapter.fetch(self.request(), timeout_seconds=5)
        status = self.quota_status()
        self.assertEqual(status.reserved_requests, 1)
        self.assertEqual(status.remaining_capacity, 0)
        self.assertEqual(self.ledger_row()[0], "uncertain")
        self.assertEqual(len(calls), 1)

    def test_worker_crash_leaves_recoverable_reservation_without_refund(self):
        def crash(_request):
            raise SimulatedWorkerCrash()

        adapter = self.adapter(maximum_images=1)
        with self.mock_http(crash):
            with self.assertRaises(SimulatedWorkerCrash):
                adapter.fetch(self.request(), timeout_seconds=5)

        recoverable = list_unresolved_retrievals(
            connection_factory=scheduler_test_connection
        )
        self.assertEqual(len(recoverable), 1)
        self.assertEqual(recoverable[0].retrieval_status, "reserved")
        self.assertEqual(self.quota_status().remaining_capacity, 0)
        with self.assertRaisesRegex(
            ImageryDuplicateRetrievalError, "status reserved"
        ):
            adapter.fetch(self.request(), timeout_seconds=5)


class SafeTestImageryAdapterTests(unittest.TestCase):
    provider = "synthetic_test_fixture"
    reference = "SYNTHETIC-AUTH-1"

    def request(self):
        return AuthorizedImageRequest(
            job_id=1,
            source_provider=self.provider,
            source_image_identifier="fixture-1",
            view_identifier="fixture-view-1",
            camera_location={"latitude": 11.03, "longitude": 76.98},
            heading=90,
            pitch=0,
            field_of_view=90,
            width=64,
            height=32,
            configuration_version="synthetic-v1",
            authorization_reference=self.reference,
        )

    def image(self, **changes):
        values = {
            "pixels": png_fixture(),
            "content_type": "image/png",
            "source_provider": self.provider,
            "source_image_identifier": "fixture-1",
            "view_identifier": "fixture-view-1",
            "evidence_source_type": "other",
            "camera_location": {"latitude": 11.03, "longitude": 76.98},
            "heading": 90,
            "pitch": 0,
            "field_of_view": 90,
            "width": 64,
            "height": 32,
            "authorization": authorization(self.provider, self.reference),
            "source_metadata": {
                "test_fixture": True,
                "provenance_type": "synthetic",
                "provenance_reference": "generated-in-test",
                "configuration_version": "synthetic-v1",
            },
        }
        values.update(changes)
        return AuthorizedImage(**values)

    def test_valid_fixture_is_returned_without_persistence(self):
        image = self.image()
        adapter = SafeTestImageryAdapter(
            {("fixture-1", "fixture-view-1"): image}
        )
        returned = adapter.fetch(self.request(), timeout_seconds=5)
        self.assertIs(returned, image)
        self.assertEqual(adapter.fetch_count, 1)
        self.assertNotEqual(returned.source_provider, GOOGLE_STATIC_PROVIDER)

    def test_corrupt_image_and_missing_provenance_are_rejected(self):
        corrupt = self.image(pixels=b"not-an-image")
        adapter = SafeTestImageryAdapter(
            {("fixture-1", "fixture-view-1"): corrupt}
        )
        with self.assertRaisesRegex(ImageryUnavailableError, "corrupt"):
            adapter.fetch(self.request(), timeout_seconds=5)
        incomplete = self.image(source_metadata={"test_fixture": True})
        adapter = SafeTestImageryAdapter(
            {("fixture-1", "fixture-view-1"): incomplete}
        )
        with self.assertRaises(ImageryAuthorizationError):
            adapter.fetch(self.request(), timeout_seconds=5)


if __name__ == "__main__":
    unittest.main()
