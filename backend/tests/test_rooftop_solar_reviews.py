import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app
from services import rooftop_solar_review_service as service
from services import rooftop_inference_batch_service as batch_service


SESSION_ENV = {
    "AI_ANALYSIS_LOCAL_SESSION_ENABLED": "true",
    "AI_ANALYSIS_SESSION_COOKIE_SECURE": "false",
    "AI_ANALYSIS_SESSION_SECRET": "test-only-session-secret-with-at-least-32-bytes",
    "AI_ANALYSIS_ALLOWED_ORIGINS": "http://localhost:5173",
    "AI_ANALYSIS_RATE_LIMIT_REQUESTS": "100",
    "AI_ANALYSIS_RATE_LIMIT_WINDOW_SECONDS": "60",
    "AI_ANALYSIS_PER_USER_CONCURRENCY": "1",
}


class RooftopSolarReviewRouteTests(unittest.TestCase):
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

    def test_read_requires_authenticated_session(self):
        with patch("routers.rooftop_solar_reviews.list_buildings") as listing:
            response = self.client.get("/intelligence/satellite/rooftops")
        self.assertEqual(response.status_code, 401)
        listing.assert_not_called()

    def test_rooftop_review_uses_session_reviewer_and_handles_osm_path(self):
        csrf = self.create_session()
        saved = {"building_id": "osm:way/123", "rooftop_observation": {"id": 9}}
        with patch(
            "routers.rooftop_solar_reviews.save_rooftop_review", return_value=saved
        ) as save:
            response = self.client.post(
                "/intelligence/satellite/rooftops/osm:way/123/review",
                headers={"X-SV360-CSRF-Token": csrf},
                json={
                    "roof_shape": "flat",
                    "roof_material": "concrete",
                    "review_status": "reviewed",
                    "confidence": 0.8,
                    "notes": "Human-visible roof surface",
                    "observation_date": "2026-10-28",
                },
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(save.call_args.args[0], "osm:way/123")
        self.assertEqual(save.call_args.args[1], "local-development-user")
        self.assertNotIn("reviewer_id", save.call_args.args[2])

    def test_solar_estimate_fields_rejected_when_panels_not_visible(self):
        csrf = self.create_session()
        response = self.client.post(
            "/intelligence/satellite/solar/open_buildings:5/review",
            headers={"X-SV360-CSRF-Token": csrf},
            json={
                "solar_status": "not_visible",
                "approximate_panel_count": 4,
                "review_status": "reviewed",
                "observation_date": "2026-10-28",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_saved_review_query_does_not_trigger_inference(self):
        self.create_session()
        result = {
            "items": [{"building_id": "open_buildings:7"}],
            "total": 1,
            "limit": 10000,
            "offset": 0,
        }
        with patch("routers.rooftop_solar_reviews.list_buildings", return_value=result) as listing:
            response = self.client.post(
                "/intelligence/satellite/query",
                json={"query": "Show buildings with visible solar panels."},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["inference_triggered"])
        self.assertEqual(response.json()["matched_building_ids"], ["open_buildings:7"])
        self.assertEqual(listing.call_args.kwargs["solar_status"], "visible")

    def test_rooftop_nova_pipeline_is_disabled_by_default(self):
        csrf = self.create_session()
        response = self.client.post(
            "/intelligence/satellite/nova/analyze-authorized",
            headers={"X-SV360-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Rooftop Nova inference is disabled")

    def test_batch_preview_requires_session_and_never_invokes_inference(self):
        with patch("routers.rooftop_solar_reviews.preview_rooftop_inference_batch") as preview:
            response = self.client.get(
                "/intelligence/satellite/nova/batches/preview?limit=25"
            )
        self.assertEqual(response.status_code, 401)
        preview.assert_not_called()

    def test_preview_selects_both_sources_without_duplicate_canonical_ids(self):
        rows = []
        for index in range(30):
            rows.append((
                f"open_buildings:{index}", "open_buildings", str(index),
                "open-buildings-3bb", 11 + index * 0.0001,
                76.97 + index * 0.0001, 80.0, 0.9, [f"way/{index}"],
            ))
        for index in range(20):
            rows.append((
                f"osm:way/{100 + index}", "osm", f"way/{100 + index}",
                "OpenStreetMap", 11.001 + index * 0.0001,
                76.975 + index * 0.0001, 75.0, None, [],
            ))
        cursor = MagicMock()
        cursor.fetchall.return_value = rows
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value = cursor
        with patch.object(batch_service, "ensure_schema"), patch.object(
            batch_service, "get_database_connection", return_value=connection
        ):
            result = batch_service.preview_rooftop_inference_batch(25)
        ids = [item["canonical_id"] for item in result["candidates"]]
        self.assertEqual(len(ids), 25)
        self.assertEqual(len(set(ids)), 25)
        self.assertEqual(result["source_counts"], {"open_buildings": 13, "osm_only": 12})
        self.assertEqual(result["estimated_nova_requests"], 25)
        self.assertEqual(len(result["manifest"]["entries"]), 25)
        self.assertEqual(len(result["manifest"]["manifest_id"]), 64)
        self.assertTrue(all(
            item["inside_official_study_area"]
            for item in result["manifest"]["entries"]
        ))
        self.assertTrue(all(
            item["original_source_id"]
            and item["matched_reconciled_source_ids"]
            for item in result["manifest"]["entries"]
        ))
        query, parameters = cursor.execute.call_args.args
        self.assertIn("ST_Covers(b.geom, c.geom)", query)
        self.assertIn("ST_Area(ST_Intersection", query)
        self.assertIn("boundary_geojson", parameters)
        self.assertFalse(result["can_start"])
        self.assertFalse(result["inference_triggered"])

    def test_migration_preserves_source_tables_and_versions_active_reviews(self):
        sql = service.MIGRATION_PATH.read_text(encoding="utf-8").upper()
        self.assertIn("SATELLITE_REVIEW_BUILDINGS", sql)
        self.assertIn("ROOFTOP_OBSERVATIONS_ONE_ACTIVE_IDX", sql)
        self.assertIn("SOLAR_OBSERVATIONS_ONE_ACTIVE_IDX", sql)
        self.assertIn("SATELLITE_REVIEW_EVENTS", sql)
        for forbidden in (
            "DROP TABLE OPEN_BUILDING_FOOTPRINTS",
            "DROP TABLE OSM_BUILDING_FOOTPRINT_SNAPSHOT",
            "DELETE FROM OPEN_BUILDING_FOOTPRINTS",
            "DELETE FROM OSM_BUILDING_FOOTPRINT_SNAPSHOT",
        ):
            self.assertNotIn(forbidden, sql)

    def test_tamil_nadu_tariff_value_range_is_conservative_and_explicit(self):
        minimum, maximum = service.solar_bill_value_range(100)
        self.assertEqual(minimum, 495.0)
        self.assertEqual(maximum, 1215.0)
        self.assertIn("TNERC", service.TN_TARIFF_REFERENCE)


if __name__ == "__main__":
    unittest.main()
