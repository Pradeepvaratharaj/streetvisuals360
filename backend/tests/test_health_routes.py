import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app


class HealthRouteTests(unittest.TestCase):
    def test_liveness_does_not_require_database(self):
        response = TestClient(app).get("/health/live")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"application": "healthy"})

    @patch("routers.health.check_database_health")
    def test_readiness_requires_postgis(self, health):
        health.return_value = {"database": "connected", "postgis": "not_enabled"}
        response = TestClient(app).get("/health/ready")
        self.assertEqual(response.status_code, 503)

    @patch("routers.health.check_database_health")
    def test_readiness_succeeds_with_postgis(self, health):
        health.return_value = {"database": "connected", "postgis": "enabled"}
        response = TestClient(app).get("/health/ready")
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
