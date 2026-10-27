import os
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from fastapi.testclient import TestClient
from shapely.geometry import Polygon

from main import app
from services import solar_potential_service as solar


SESSION_ENV = {
    "AI_ANALYSIS_LOCAL_SESSION_ENABLED": "true",
    "AI_ANALYSIS_SESSION_COOKIE_SECURE": "false",
    "AI_ANALYSIS_SESSION_SECRET": "test-only-session-secret-with-at-least-32-bytes",
    "AI_ANALYSIS_ALLOWED_ORIGINS": "http://localhost:5173",
    "AI_ANALYSIS_RATE_LIMIT_REQUESTS": "100",
    "AI_ANALYSIS_RATE_LIMIT_WINDOW_SECONDS": "60",
    "AI_ANALYSIS_PER_USER_CONCURRENCY": "1",
}


class SolarPotentialServiceTests(unittest.TestCase):
    def test_request_pacing_stays_within_the_configured_sixty_per_minute_quota(self):
        self.assertGreaterEqual(solar.REQUEST_INTERVAL_SECONDS, 60 / 60)

    def test_classifies_residential_commercial_and_unknown_buildings(self):
        self.assertEqual(solar.classify_building({"building": "house"}), "residential")
        self.assertEqual(solar.classify_building({"building": "retail"}), "commercial")
        self.assertEqual(solar.classify_building({"building": "yes"}), "unknown")
        self.assertEqual(solar.classify_building({"building": 7, "shop": None}), "unknown")

    def test_spatially_distributed_sample_is_deterministic_and_capped(self):
        buildings = [
            {
                "id": f"way/{latitude * 40 + longitude}",
                "latitude": float(latitude),
                "longitude": float(longitude),
            }
            for latitude in range(40)
            for longitude in range(40)
        ]

        first_sample = solar._select_spatially_distributed_buildings(buildings, limit=1000)
        second_sample = solar._select_spatially_distributed_buildings(buildings, limit=1000)

        self.assertEqual(len(first_sample), 1000)
        self.assertEqual(
            [building["id"] for building in first_sample],
            [building["id"] for building in second_sample],
        )
        self.assertEqual(len({building["id"] for building in first_sample}), 1000)
        self.assertEqual(
            {0.0, 39.0},
            {
                min(building["latitude"] for building in first_sample),
                max(building["latitude"] for building in first_sample),
            },
        )
        self.assertEqual(
            {0.0, 39.0},
            {
                min(building["longitude"] for building in first_sample),
                max(building["longitude"] for building in first_sample),
            },
        )

    def test_solar_capacity_uses_highest_panel_configuration(self):
        result = solar._solar_capacity(
            {
                "imageryQuality": "HIGH",
                "solarPotential": {
                    "panelCapacityWatts": 400,
                    "solarPanelConfigs": [
                        {"panelsCount": 4, "yearlyEnergyDcKwh": 2100},
                        {"panelsCount": 8, "yearlyEnergyDcKwh": 4200},
                    ],
                    "roofSegmentStats": [{
                        "stats": {"areaMeters2": 82.75},
                        "pitchDegrees": 18,
                        "azimuthDegrees": 135,
                        "planeHeightAtCenterMeters": 7.5,
                        "center": {"latitude": 11.2, "longitude": 76.9},
                    }],
                },
            },
            {"latitude": 11.2, "longitude": 76.9},
            {
                "id": "way/42",
                "latitude": 11.2,
                "longitude": 76.9,
                "building_type": "residential",
            },
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["panels_count"], 8)
        self.assertEqual(result["estimated_capacity_kw"], 3.2)
        self.assertEqual(result["estimated_monthly_generation_kwh"], 350.0)
        self.assertEqual(result["solar_status"], "potential")
        self.assertEqual(result["roof_segment_count"], 1)
        self.assertEqual(result["roof_area_m2"], 82.75)
        self.assertEqual(result["roof_segments"][0]["pitch_degrees"], 18.0)

    def test_solar_capacity_returns_none_when_no_usable_configuration_exists(self):
        result = solar._solar_capacity(
            {"solarPotential": {"panelCapacityWatts": 0, "solarPanelConfigs": []}},
            {},
            {"id": "way/42"},
        )
        self.assertIsNone(result)

    def test_overpass_query_handles_polygon_and_multipolygon(self):
        polygon = {
            "type": "Polygon",
            "coordinates": [[[76.9, 11.0], [77.0, 11.0], [77.0, 11.1], [76.9, 11.0]]],
        }
        multipolygon = {
            "type": "MultiPolygon",
            "coordinates": [[[[76.9, 11.0], [77.0, 11.0], [77.0, 11.1], [76.9, 11.0]]]],
        }
        self.assertIn("(11.0,76.9,11.1,77.0)", solar._overpass_query(polygon))
        self.assertIn("(11.0,76.9,11.1,77.0)", solar._overpass_query(multipolygon))

    def test_scan_status_is_private_to_its_owner(self):
        scan = solar.SolarPotentialScan(
            scan_id="private-scan",
            owner_session_id="owner-session",
            status="completed",
        )
        solar._SCANS[scan.scan_id] = scan
        try:
            with self.assertRaises(solar.SolarScanNotFoundError):
                solar.get_solar_potential_scan(scan.scan_id, "different-session")
            self.assertIs(
                solar.get_solar_potential_scan(scan.scan_id, "owner-session"),
                scan,
            )
        finally:
            solar._SCANS.pop(scan.scan_id, None)


class SolarPotentialFootprintTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limited_request_retries_after_server_delay(self):
        rate_limited = SimpleNamespace(
            status_code=429,
            headers={"Retry-After": "1"},
            is_error=True,
        )
        successful = SimpleNamespace(
            status_code=200,
            headers={},
            is_error=False,
            json=lambda: {
                "center": {"latitude": 11.2, "longitude": 76.9},
                "solarPotential": {
                    "panelCapacityWatts": 400,
                    "solarPanelConfigs": [
                        {"panelsCount": 5, "yearlyEnergyDcKwh": 2500},
                    ],
                },
            },
        )
        client = SimpleNamespace(get=AsyncMock(side_effect=[rate_limited, successful]))
        sleep = AsyncMock()
        building = {
            "id": "way/42",
            "latitude": 11.2,
            "longitude": 76.9,
            "building_type": "residential",
        }
        with patch.object(solar.asyncio, "sleep", sleep):
            result_type, result = await solar._fetch_building_solar_data(
                client,
                building,
                "test-key",
                solar.asyncio.Semaphore(1),
                solar.asyncio.Lock(),
                [0.0],
            )
        self.assertEqual(result_type, "potential")
        self.assertIsNotNone(result)
        self.assertEqual(client.get.await_count, 2)
        self.assertIn(call(1), sleep.await_args_list)

    async def test_footprints_are_filtered_to_study_area_and_classified(self):
        class Response:
            def raise_for_status(self):
                return None

            @staticmethod
            def json():
                return {
                    "elements": [
                        {
                            "type": "way",
                            "id": 1,
                            "center": {"lat": 0.5, "lon": 0.5},
                            "tags": {"building": "house"},
                        },
                        {
                            "type": "relation",
                            "id": 2,
                            "center": {"lat": 0.7, "lon": 0.7},
                            "tags": {"building": "retail"},
                        },
                        {
                            "type": "way",
                            "id": 3,
                            "center": {"lat": 0.4, "lon": 0.4},
                            "tags": {"building": "yes"},
                        },
                        {
                            "type": "way",
                            "id": 4,
                            "center": {"lat": 2.0, "lon": 2.0},
                            "tags": {"building": "house"},
                        },
                        {
                            "type": "way",
                            "id": 1,
                            "center": {"lat": 0.5, "lon": 0.5},
                            "tags": {"building": "house"},
                        },
                    ]
                }

        class Client:
            async def post(self, *_args, **_kwargs):
                return Response()

        geometry = {
            "type": "Polygon",
            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
        }
        buildings = await solar._load_osm_buildings(
            Client(),
            geometry,
            Polygon(geometry["coordinates"][0]),
        )
        self.assertEqual([building["id"] for building in buildings], ["way/1", "relation/2", "way/3"])
        self.assertEqual(
            [building["building_type"] for building in buildings],
            ["residential", "commercial", "unknown"],
        )

    async def test_scan_reports_when_all_google_estimates_fail(self):
        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

        scan = solar.SolarPotentialScan(
            scan_id="failed-scan",
            owner_session_id="owner-session",
        )
        buildings = [{
            "id": "way/1",
            "latitude": 11.0,
            "longitude": 77.0,
            "building_type": "residential",
        }]
        with (
            patch.dict(os.environ, {"GOOGLE_STREETVIEW_API_KEY": "test-key"}),
            patch.object(solar, "_study_area", return_value=({}, object())),
            patch.object(
                solar,
                "_load_osm_buildings",
                new=AsyncMock(return_value=buildings),
            ),
            patch.object(solar.httpx, "AsyncClient", return_value=Client()),
            patch.object(
                solar,
                "_fetch_building_solar_data",
                new=AsyncMock(return_value=("failed", None)),
            ),
        ):
            await solar._run_scan(scan)
        self.assertEqual(scan.status, "failed")
        self.assertEqual(scan.failed_buildings, 1)
        self.assertIn("All Google Solar API building lookups failed", scan.error)

    async def test_scan_limits_solar_lookups_to_distributed_sample(self):
        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

        buildings = [
            {
                "id": f"way/{index}",
                "latitude": 11.0 + index * 0.001,
                "longitude": 77.0 + index * 0.001,
                "building_type": "unknown",
            }
            for index in range(20)
        ]
        fetch = AsyncMock(return_value=("unavailable", None))
        scan = solar.SolarPotentialScan(
            scan_id="limited-scan",
            owner_session_id="owner-session",
        )
        self.assertEqual(
            solar.SOLAR_SCAN_PROFILE_KEY,
            "coimbatore-ward-29:spatial-farthest-point-v1:15:roof-segments-v1",
        )
        with (
            patch.dict(os.environ, {"GOOGLE_STREETVIEW_API_KEY": "test-key"}),
            patch.object(solar, "_study_area", return_value=({}, object())),
            patch.object(
                solar,
                "_load_osm_buildings",
                new=AsyncMock(return_value=buildings),
            ),
            patch.object(solar.httpx, "AsyncClient", return_value=Client()),
            patch.object(solar, "_fetch_building_solar_data", new=fetch),
            patch.object(solar, "_persist_completed_scan"),
        ):
            await solar._run_scan(scan)

        self.assertEqual(scan.status, "completed")
        self.assertEqual(scan.available_buildings, 20)
        self.assertEqual(scan.total_buildings, 15)
        self.assertEqual(scan.completed_buildings, 15)
        self.assertEqual(fetch.await_count, 15)


class SolarPotentialRouteTests(unittest.TestCase):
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

    def test_start_requires_an_analysis_session_and_csrf(self):
        url = "/intelligence/satellite/solar-potential/scans"
        self.assertEqual(self.client.post(url).status_code, 401)

        self.create_session()
        response = self.client.post(
            url,
            headers={"Origin": "http://localhost:5173"},
        )
        self.assertEqual(response.status_code, 403)

    def test_authorized_scan_start_returns_accepted_job(self):
        csrf_token = self.create_session()
        scan = SimpleNamespace(scan_id="scan-123")
        payload = {
            "scan_id": "scan-123",
            "status": "queued",
            "available_buildings": 0,
            "total_buildings": 0,
            "completed_buildings": 0,
            "potential_buildings": 0,
            "unavailable_buildings": 0,
            "failed_buildings": 0,
            "error": None,
            "buildings": [],
            "attribution": "Google Solar API and OpenStreetMap contributors.",
        }
        with (
            patch("routers.solar_potential.MUTATION_LIMITER.acquire", return_value=nullcontext()),
            patch("routers.solar_potential.start_solar_potential_scan", return_value=scan),
            patch("routers.solar_potential.serialize_solar_potential_scan", return_value=payload),
            patch("routers.solar_potential.audit_analysis_event"),
        ):
            response = self.client.post(
                "/intelligence/satellite/solar-potential/scans",
                headers={
                    "Origin": "http://localhost:5173",
                    "X-SV360-CSRF-Token": csrf_token,
                },
            )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["scan_id"], "scan-123")
