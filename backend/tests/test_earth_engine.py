import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers.earth_engine import router
from services import earth_engine_service as service


class EarthEngineServiceTests(unittest.TestCase):
    def test_missing_project_is_reported_without_initializing(self):
        ee = MagicMock()
        with patch.dict(os.environ, {}, clear=True), patch.object(
            service, "_load_earth_engine_module", return_value=ee
        ), patch.object(service, "earth_engine_credentials_present", return_value=False):
            result = service.get_earth_engine_status(probe=True)

        self.assertEqual(result["status"], "not_configured")
        self.assertFalse(result["connected"])
        ee.Initialize.assert_not_called()

    def test_credentials_are_required_before_probe(self):
        ee = MagicMock()
        with patch.dict(os.environ, {"GEE_PROJECT_ID": "registered-project"}, clear=True), patch.object(
            service, "_load_earth_engine_module", return_value=ee
        ), patch.object(service, "earth_engine_credentials_present", return_value=False):
            result = service.get_earth_engine_status(probe=True)

        self.assertEqual(result["status"], "authentication_required")
        ee.Initialize.assert_not_called()

    def test_status_check_does_not_probe_by_default(self):
        ee = MagicMock()
        with patch.dict(os.environ, {"GEE_PROJECT_ID": "registered-project"}, clear=True), patch.object(
            service, "_load_earth_engine_module", return_value=ee
        ), patch.object(service, "earth_engine_credentials_present", return_value=True):
            result = service.get_earth_engine_status()

        self.assertEqual(result["status"], "ready_to_probe")
        ee.Initialize.assert_not_called()

    def test_explicit_probe_initializes_configured_project(self):
        ee = MagicMock()
        ee.Number.return_value.getInfo.return_value = 1
        with patch.dict(os.environ, {"GEE_PROJECT_ID": "registered-project"}, clear=True), patch.object(
            service, "_load_earth_engine_module", return_value=ee
        ), patch.object(service, "earth_engine_credentials_present", return_value=True):
            result = service.get_earth_engine_status(probe=True)

        self.assertEqual(result["status"], "connected")
        self.assertTrue(result["connected"])
        ee.Initialize.assert_called_once_with(project="registered-project")

    def test_provider_errors_are_sanitized(self):
        ee = MagicMock()
        ee.Initialize.side_effect = RuntimeError("403 secret provider payload")
        with patch.dict(os.environ, {"GEE_PROJECT_ID": "registered-project"}, clear=True), patch.object(
            service, "_load_earth_engine_module", return_value=ee
        ), patch.object(service, "earth_engine_credentials_present", return_value=True):
            result = service.get_earth_engine_status(probe=True)

        self.assertEqual(result["status"], "permission_denied")
        self.assertNotIn("secret", result["message"])

    def test_endpoint_requires_analysis_session(self):
        app = FastAPI()
        app.include_router(router)
        response = TestClient(app).get("/intelligence/satellite/earth-engine/status")
        self.assertEqual(response.status_code, 401)

    def test_rooftop_inputs_default_to_requested_assets_and_window(self):
        with patch.dict(os.environ, {}, clear=True):
            inputs = service.get_rooftop_analysis_inputs()
        self.assertEqual(inputs["buildings_asset"], "GOOGLE/Research/open-buildings/v3/polygons")
        self.assertEqual(inputs["imagery_asset"], "COPERNICUS/S2_SR_HARMONIZED")
        self.assertEqual((inputs["start_date"], inputs["end_date"]), ("2025-01-01", "2026-03-01"))
        self.assertEqual(inputs["area_of_interest"], "official_study_area_geojson")
        self.assertEqual(inputs["nominal_pixel_size_m"], 10)

    def test_rooftop_inputs_reject_inverted_window(self):
        env = {"GEE_IMAGERY_START_DATE": "2026-03-01", "GEE_IMAGERY_END_DATE": "2025-01-01"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ValueError):
                service.get_rooftop_analysis_inputs()


if __name__ == "__main__":
    unittest.main()
