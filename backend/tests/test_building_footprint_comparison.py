import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers.building_footprint_comparison import router
from services import building_footprint_comparison_service as service


def _connection_returning(rows):
    cursor = MagicMock()
    cursor.fetchone.side_effect = rows
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor
    return connection


class BuildingFootprintComparisonTests(unittest.TestCase):
    def test_endpoint_requires_session(self):
        app = FastAPI()
        app.include_router(router)
        with patch("routers.building_footprint_comparison.compute_comparison") as compute:
            response = TestClient(app).get(
                "/intelligence/satellite/building-footprints/comparison"
            )
        self.assertEqual(response.status_code, 401)
        compute.assert_not_called()

    def test_overlay_requires_session(self):
        app = FastAPI()
        app.include_router(router)
        with patch("routers.building_footprint_comparison.compute_overlay") as compute:
            response = TestClient(app).get(
                "/intelligence/satellite/building-footprints/overlay"
            )
        self.assertEqual(response.status_code, 401)
        compute.assert_not_called()

    def test_use_classification_picks_dominant_use(self):
        self.assertEqual(service.classify_use(0, 0, 0), "unclassified")
        self.assertEqual(service.classify_use(3, 1, 0), "residential")
        self.assertEqual(service.classify_use(0, 1, 0), "commercial")
        self.assertEqual(service.classify_use(0, 0, 2), "other")
        self.assertEqual(service.classify_use(1, 1, 0, 0), "commercial")
        self.assertEqual(service.classify_use(0, 0, 0, 2), "mixed_use")

    def test_use_overlay_exposes_matching_saved_evidence_observation(self):
        cursor = MagicMock()
        cursor.fetchall.side_effect = [[(
            "footprint-1", 120.0, 0.8,
            '{"type":"Polygon","coordinates":[[[0,0],[1,0],[1,1],[0,0]]]}',
            2.0, 5.0, 0.0, 0.0, 3, 101, 202, None, None, 2, 202,
            None,
        )], [
            (101, "street-1", "Test Street", 0.88, "pending", 0.75, 0.7),
            (202, "street-1", "Test Street", 0.92, "human_verified", 0.9, 0.82),
        ]]
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value = cursor
        with patch.object(service, "ensure_schema"), patch.object(
            service, "get_database_connection", return_value=connection
        ):
            result = service.compute_use_overlay()

        feature = result["features"][0]
        self.assertEqual(feature["properties"]["use_class"], "commercial")
        self.assertEqual(feature["properties"]["evidence_observation_id"], 202)
        self.assertEqual(feature["properties"]["visible_floors"], 2)
        self.assertEqual(feature["properties"]["floor_evidence_observation_id"], 202)
        self.assertEqual(feature["properties"]["street_id"], "street-1")
        self.assertEqual(feature["properties"]["floor_confidence"], 0.82)
        self.assertEqual(feature["properties"]["geometry_source"], "Open Buildings")

    def test_use_overlay_preserves_exact_other_building_subtype(self):
        cursor = MagicMock()
        cursor.fetchall.side_effect = [[(
            "footprint-religious", 180.0, 0.9,
            '{"type":"Polygon","coordinates":[[[0,0],[1,0],[1,1],[0,0]]]}',
            0.0, 0.0, 0.0, 4.0, 1, None, None, None, 303, None, None,
            "religious",
        )], [
            (303, "street-1", "Test Street", 0.91, "pending", 0.88, None),
        ]]
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value = cursor
        with patch.object(service, "ensure_schema"), patch.object(
            service, "get_database_connection", return_value=connection
        ):
            result = service.compute_use_overlay()

        properties = result["features"][0]["properties"]
        self.assertEqual(properties["use_class"], "other")
        self.assertEqual(properties["building_subtype"], "religious")

    def test_use_overlay_requires_session(self):
        app = FastAPI()
        app.include_router(router)
        response = TestClient(app).get(
            "/intelligence/satellite/building-footprints/use-overlay"
        )
        self.assertEqual(response.status_code, 401)

    def test_comparison_derives_unmatched_counts(self):
        connection = _connection_returning([
            (100, 60, 80, 50, 1000.0, 900.0),
            (datetime(2026, 1, 1, tzinfo=timezone.utc),),
        ])
        with patch.object(service, "ensure_schema"), patch.object(
            service, "get_database_connection", return_value=connection
        ):
            result = service.compute_comparison()

        self.assertEqual(result["open_buildings_not_in_osm"], 40)
        self.assertEqual(result["osm_buildings_not_in_open_buildings"], 30)
        self.assertIn("no rooftop or solar-panel detections", result["attribution"])

    def test_migration_only_creates_new_tables(self):
        sql = service.MIGRATION_PATH.read_text(encoding="utf-8").upper()
        for forbidden in ("DROP ", "ALTER TABLE", "DELETE ", "TRUNCATE"):
            self.assertNotIn(forbidden, sql)


if __name__ == "__main__":
    unittest.main()
