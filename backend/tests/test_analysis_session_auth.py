import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app
from services.analysis_session_service import AnalysisSession, claim_analysis_run_access
from services.street_batch_analysis_service import StreetBatchQuotaError


SESSION_ENV = {
    "AI_ANALYSIS_LOCAL_SESSION_ENABLED": "true",
    "AI_ANALYSIS_SESSION_COOKIE_SECURE": "false",
    "AI_ANALYSIS_SESSION_SECRET": "test-only-session-secret-with-at-least-32-bytes",
    "AI_ANALYSIS_ALLOWED_ORIGINS": "http://localhost:5173",
    "AI_ANALYSIS_RATE_LIMIT_REQUESTS": "100",
    "AI_ANALYSIS_RATE_LIMIT_WINDOW_SECONDS": "60",
    "AI_ANALYSIS_PER_USER_CONCURRENCY": "1",
}


def batch_response():
    now = datetime.now(timezone.utc).isoformat()
    return {
        "run_id": 71,
        "street_id": "secure-street",
        "street_name": "Secure Street",
        "status": "pending",
        "total_viewpoints": 2,
        "pending_viewpoints": 2,
        "running_viewpoints": 0,
        "completed_viewpoints": 0,
        "failed_viewpoints": 0,
        "skipped_viewpoints": 0,
        "processed_viewpoints": 0,
        "raw_detection_count": 0,
        "raw_detection_counts_by_class": {},
        "raw_detection_counts_by_model": {},
        "verified_unique_asset_count": 0,
        "verified_unique_asset_counts_by_class": {},
        "unique_asset_count_basis": "human_verified_canonical_objects",
        "duplicate_handling": "conservative_no_cross_view_assumption",
        "failures": [],
        "processing_metadata": {"mocked": True},
        "created_at": now,
        "started_at": None,
        "completed_at": None,
        "created": True,
        "unique_panoramas": 2,
        "scheduled_viewpoints": 2,
        "excluded_outside_authorized_scope": 0,
    }


class AnalysisSessionRouteTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, SESSION_ENV)
        self.environment.start()
        self.client = TestClient(app)

    def tearDown(self):
        self.environment.stop()

    def create_session(self):
        response = self.client.post(
            "/auth/analysis/session",
            headers={"Origin": "http://localhost:5173"},
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["csrf_token"]

    @staticmethod
    def payload():
        return {
            "street_id": "secure-street",
            "confidence_threshold": 0.25,
            "confirm_billable_inference": True,
        }

    def route_patches(self, schedule_result=None):
        return (
            patch(
                "routers.intelligence.GoogleStreetViewAdapterSettings.from_environment",
                return_value=SimpleNamespace(enabled=True, allow_image_retrieval=True),
            ),
            patch("routers.intelligence.load_configured_google_authorization", return_value=object()),
            patch("routers.intelligence.StreetBatchModel.from_environment", return_value=object()),
            patch(
                "routers.intelligence.schedule_street_batch",
                return_value=schedule_result or batch_response(),
            ),
            patch("routers.intelligence.claim_analysis_run_access"),
        )

    def test_unauthorized_batch_start_is_rejected(self):
        response = self.client.post(
            "/intelligence/urban-assets/street-batches", json=self.payload()
        )
        self.assertEqual(response.status_code, 401)

    def test_csrf_is_required(self):
        self.create_session()
        response = self.client.post(
            "/intelligence/urban-assets/street-batches", json=self.payload()
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"], "CSRF validation failed")

    def test_billable_dual_model_inference_requires_explicit_confirmation(self):
        csrf = self.create_session()
        with patch("routers.intelligence.schedule_street_batch") as schedule:
            response = self.client.post(
                "/intelligence/urban-assets/street-batches",
                json={"street_id": "secure-street"},
                headers={
                    "Origin": "http://localhost:5173",
                    "X-SV360-CSRF-Token": csrf,
                },
            )
        self.assertEqual(response.status_code, 422)
        schedule.assert_not_called()

    def test_authorized_mocked_batch_start(self):
        csrf = self.create_session()
        patches = self.route_patches()
        with patches[0], patches[1], patches[2], patches[3] as schedule, patches[4] as claim:
            response = self.client.post(
                "/intelligence/urban-assets/street-batches",
                json=self.payload(),
                headers={"X-SV360-CSRF-Token": csrf},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["run_id"], 71)
        schedule.assert_called_once()
        claim.assert_called_once()

    def test_quota_error_is_preserved(self):
        csrf = self.create_session()
        patches = self.route_patches()
        quota_patch = patch(
            "routers.intelligence.schedule_street_batch",
            side_effect=StreetBatchQuotaError("Authorized imagery quota is exhausted"),
        )
        with patches[0], patches[1], patches[2], quota_patch, patches[4]:
            response = self.client.post(
                "/intelligence/urban-assets/street-batches",
                json=self.payload(),
                headers={"X-SV360-CSRF-Token": csrf},
            )
        self.assertEqual(response.status_code, 409)
        self.assertIn("quota", response.json()["detail"].lower())

    def test_disabled_live_retrieval_blocks_before_scheduling(self):
        csrf = self.create_session()
        with patch(
            "routers.intelligence.GoogleStreetViewAdapterSettings.from_environment",
            return_value=SimpleNamespace(enabled=False, allow_image_retrieval=False),
        ), patch("routers.intelligence.schedule_street_batch") as schedule:
            response = self.client.post(
                "/intelligence/urban-assets/street-batches",
                json=self.payload(),
                headers={"X-SV360-CSRF-Token": csrf},
            )
        self.assertEqual(response.status_code, 503)
        schedule.assert_not_called()

    def test_authenticated_progress_and_retry_use_run_access_control(self):
        csrf = self.create_session()
        progress_payload = batch_response()
        for field in (
            "created", "unique_panoramas", "scheduled_viewpoints",
            "excluded_outside_authorized_scope",
        ):
            progress_payload.pop(field)
        with patch("routers.intelligence.require_analysis_run_access") as access, patch(
            "routers.intelligence.get_street_batch_progress",
            return_value=progress_payload,
        ):
            progress = self.client.get(
                "/intelligence/urban-assets/street-batches/71"
            )
        self.assertEqual(progress.status_code, 200)
        access.assert_called_once()

        with patch("routers.intelligence.require_analysis_run_access") as access, patch(
            "routers.intelligence.retry_failed_street_batch_jobs",
            return_value={
                "run_id": 71,
                "retried_jobs": 1,
                "status": "pending",
                "quota_accounting": "preserved",
            },
        ) as retry:
            response = self.client.post(
                "/intelligence/urban-assets/street-batches/71/retry",
                json={"approved_by": "ignored-browser-value", "reason": "controlled retry"},
                headers={"X-SV360-CSRF-Token": csrf},
            )
        self.assertEqual(response.status_code, 200)
        access.assert_called_once()
        self.assertEqual(retry.call_args.kwargs["approved_by"], "local-development-user")


class AnalysisRunAccessTests(unittest.TestCase):
    def test_claim_casts_user_id_for_jsonb_update(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (None,)
        connection_context = MagicMock()
        connection_context.__enter__.return_value = connection
        session = AnalysisSession(
            session_id="test-session",
            user_id="local-development-user",
            csrf_token="test-csrf",
            expires_at=9_999_999_999,
        )

        with patch(
            "services.analysis_session_service.get_database_connection",
            return_value=connection_context,
        ):
            claim_analysis_run_access(71, session)

        update_sql = cursor.execute.call_args_list[1].args[0]
        self.assertIn("'requested_by_user_id', %s::text", update_sql)


if __name__ == "__main__":
    unittest.main()
