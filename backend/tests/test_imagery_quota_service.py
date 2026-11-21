import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from services.imagery_quota_service import (
    ImageryQuotaConflictError,
    ImageryQuotaExhaustedError,
    ImageryQuotaExpiredError,
    ImageryPhysicalDuplicateError,
    ImageryRetrievalReleaseError,
    build_retrieval_idempotency_key,
    get_quota_status,
    increase_authorization_quota,
    list_unresolved_retrievals,
    mark_retrieval_consumed,
    mark_retrieval_consumed,
    mark_retrieval_uncertain,
    register_authorization_quota,
    release_retrieval,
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


class FreshPanoramaReservationTests(unittest.TestCase):
    def test_existing_panorama_is_rejected_before_reservation(self):
        cursor = MagicMock()
        cursor.fetchone.side_effect = [(1, None, False), None, (True,)]
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        context = MagicMock()
        context.__enter__.return_value = connection

        with self.assertRaises(ImageryPhysicalDuplicateError):
            reserve_image_request(
                "google_street_view_static_api", "auth", "pano", "view",
                analysis_job_id=1, require_fresh_panorama=True,
                connection_factory=lambda: context,
            )
        self.assertEqual(cursor.execute.call_count, 4)


@unittest.skipUnless(
    os.getenv(TEST_DATABASE_ENV) == EXPECTED_TEST_DATABASE,
    "Requires explicit isolated scheduler PostGIS test database",
)
class ImageryQuotaServiceIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        apply_scheduler_test_schema()
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database()")
                if cursor.fetchone()[0] != EXPECTED_TEST_DATABASE:
                    raise RuntimeError("Quota tests targeted an unexpected database")
                cursor.execute(
                    (MIGRATIONS_DIR / "004_imagery_retrieval_quota.sql").read_text(
                        encoding="utf-8"
                    )
                )

    def setUp(self):
        self._clear_data()

    def tearDown(self):
        self._clear_data()

    @staticmethod
    def _clear_data():
        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    TRUNCATE TABLE imagery_retrieval_ledger,
                        imagery_authorization_quotas RESTART IDENTITY CASCADE
                    """
                )
        clear_scheduler_test_data()

    @staticmethod
    def _register(reference="authorization-1", maximum=10, expires_at=None):
        if expires_at is None:
            expires_at = datetime.now(timezone.utc) + timedelta(days=1)
        return register_authorization_quota(
            "google_street_view_static",
            reference,
            maximum,
            expires_at,
            connection_factory=scheduler_test_connection,
        )

    @staticmethod
    def _reserve(reference="authorization-1", panorama="pano-1", view="heading-0"):
        return reserve_image_request(
            "google_street_view_static",
            reference,
            panorama,
            view,
            connection_factory=scheduler_test_connection,
        )

    def test_idempotency_key_is_deterministic_and_uses_canonical_provider(self):
        first = build_retrieval_idempotency_key(
            " Google_Street_View_Static ", "authorization-1", "pano-1", "heading-0"
        )
        second = build_retrieval_idempotency_key(
            "google_street_view_static", "authorization-1", "pano-1", "heading-0"
        )
        different = build_retrieval_idempotency_key(
            "google_street_view_static", "authorization-1", "pano-1", "heading-90"
        )
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)
        self.assertNotEqual(first, different)

    def test_quota_registration_is_idempotent_and_rejects_conflicts(self):
        expiry = datetime.now(timezone.utc) + timedelta(days=1)
        status, created = self._register(maximum=3, expires_at=expiry)
        same, created_again = self._register(maximum=3, expires_at=expiry)

        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(status.quota_id, same.quota_id)
        self.assertEqual(same.remaining_capacity, 3)
        with self.assertRaises(ImageryQuotaConflictError):
            self._register(maximum=4, expires_at=expiry)

    def test_quota_can_increase_without_changing_accounted_requests(self):
        expiry = datetime.now(timezone.utc) + timedelta(days=1)
        self._register(maximum=3, expires_at=expiry)
        retrieval, _created = self._reserve(panorama="consumed-pano")
        mark_retrieval_consumed(
            retrieval.retrieval_id,
            connection_factory=scheduler_test_connection,
        )
        self._reserve(panorama="reserved-pano")
        before = get_quota_status(
            "google_street_view_static",
            "authorization-1",
            connection_factory=scheduler_test_connection,
        )
        expanded = increase_authorization_quota(
            "google_street_view_static",
            "authorization-1",
            10,
            expiry,
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(expanded.consumed_requests, before.consumed_requests)
        self.assertEqual(expanded.reserved_requests, before.reserved_requests)
        self.assertEqual(expanded.remaining_capacity, 8)

    def test_concurrent_distinct_requests_never_exceed_quota(self):
        self._register(maximum=5)

        def reserve(index):
            try:
                retrieval, created = self._reserve(
                    panorama=f"pano-{index}", view="heading-0"
                )
                return "created", retrieval.retrieval_id, created
            except ImageryQuotaExhaustedError:
                return "exhausted", None, False

        with ThreadPoolExecutor(max_workers=10) as executor:
            results = list(executor.map(reserve, range(20)))

        self.assertEqual(sum(result[0] == "created" for result in results), 5)
        self.assertEqual(sum(result[0] == "exhausted" for result in results), 15)
        status = get_quota_status(
            "google_street_view_static",
            "authorization-1",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(status.reserved_requests, 5)
        self.assertEqual(status.consumed_requests, 0)
        self.assertEqual(status.remaining_capacity, 0)

    def test_concurrent_duplicate_request_consumes_one_reservation(self):
        self._register(maximum=10)

        def reserve_duplicate(_index):
            return self._reserve(panorama="same-pano", view="same-view")

        with ThreadPoolExecutor(max_workers=10) as executor:
            results = list(executor.map(reserve_duplicate, range(20)))

        retrieval_ids = {retrieval.retrieval_id for retrieval, _created in results}
        self.assertEqual(len(retrieval_ids), 1)
        self.assertEqual(sum(created for _retrieval, created in results), 1)
        status = get_quota_status(
            "google_street_view_static",
            "authorization-1",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(status.reserved_requests, 1)
        self.assertEqual(status.remaining_capacity, 9)

    def test_quota_exhaustion_rolls_back_extra_ledger_insert(self):
        self._register(maximum=1)
        self._reserve(panorama="pano-1")
        with self.assertRaises(ImageryQuotaExhaustedError):
            self._reserve(panorama="pano-2")

        with scheduler_test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM imagery_retrieval_ledger")
                self.assertEqual(cursor.fetchone()[0], 1)

    def test_expired_authorization_cannot_reserve(self):
        self._register(
            maximum=2,
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        with self.assertRaises(ImageryQuotaExpiredError):
            self._reserve()
        status = get_quota_status(
            "google_street_view_static",
            "authorization-1",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(status.reserved_requests, 0)
        self.assertEqual(status.remaining_capacity, 2)

    def test_successful_consumption_moves_reserved_to_consumed(self):
        self._register(maximum=2)
        retrieval, _created = self._reserve()
        consumed = mark_retrieval_consumed(
            retrieval.retrieval_id, connection_factory=scheduler_test_connection
        )
        consumed_again = mark_retrieval_consumed(
            retrieval.retrieval_id, connection_factory=scheduler_test_connection
        )

        self.assertEqual(consumed.retrieval_status, "consumed")
        self.assertEqual(consumed_again.retrieval_status, "consumed")
        status = get_quota_status(
            "google_street_view_static",
            "authorization-1",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(status.reserved_requests, 0)
        self.assertEqual(status.consumed_requests, 1)
        self.assertEqual(status.remaining_capacity, 1)

    def test_release_requires_proof_no_request_was_sent(self):
        self._register(maximum=1)
        retrieval, _created = self._reserve()
        with self.assertRaises(ImageryRetrievalReleaseError):
            release_retrieval(
                retrieval.retrieval_id,
                "LOCAL_VALIDATION_FAILED",
                connection_factory=scheduler_test_connection,
            )

        released = release_retrieval(
            retrieval.retrieval_id,
            "LOCAL_VALIDATION_FAILED",
            request_not_sent_confirmed=True,
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(released.retrieval_status, "released")
        status = get_quota_status(
            "google_street_view_static",
            "authorization-1",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(status.reserved_requests, 0)
        self.assertEqual(status.remaining_capacity, 1)

    def test_uncertain_request_retains_capacity_and_can_be_reconciled_consumed(self):
        self._register(maximum=1)
        retrieval, _created = self._reserve()
        uncertain = mark_retrieval_uncertain(
            retrieval.retrieval_id,
            "PROVIDER_TIMEOUT_AFTER_SEND",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(uncertain.retrieval_status, "uncertain")
        with self.assertRaises(ImageryQuotaExhaustedError):
            self._reserve(panorama="another-pano")

        status = get_quota_status(
            "google_street_view_static",
            "authorization-1",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(status.reserved_requests, 1)
        self.assertEqual(status.remaining_capacity, 0)

        consumed = mark_retrieval_consumed(
            retrieval.retrieval_id, connection_factory=scheduler_test_connection
        )
        self.assertEqual(consumed.retrieval_status, "consumed")
        status = get_quota_status(
            "google_street_view_static",
            "authorization-1",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(status.reserved_requests, 0)
        self.assertEqual(status.consumed_requests, 1)

    def test_crash_recovery_lists_without_refunding_or_duplicating(self):
        quota, _created = self._register(maximum=2)
        reserved, _created = self._reserve(panorama="crash-before-outcome")
        uncertain, _created = self._reserve(panorama="timeout-after-send")
        mark_retrieval_uncertain(
            uncertain.retrieval_id,
            "WORKER_LOST_AFTER_SEND",
            connection_factory=scheduler_test_connection,
        )

        recoverable = list_unresolved_retrievals(
            quota_id=quota.quota_id,
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(
            {item.retrieval_status for item in recoverable}, {"reserved", "uncertain"}
        )
        self.assertEqual(
            {item.retrieval_id for item in recoverable},
            {reserved.retrieval_id, uncertain.retrieval_id},
        )
        duplicate, created = self._reserve(panorama="crash-before-outcome")
        self.assertFalse(created)
        self.assertEqual(duplicate.retrieval_id, reserved.retrieval_id)

        status = get_quota_status(
            "google_street_view_static",
            "authorization-1",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(status.reserved_requests, 2)
        self.assertEqual(status.remaining_capacity, 0)


if __name__ == "__main__":
    unittest.main()
