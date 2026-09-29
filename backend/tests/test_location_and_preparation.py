import unittest
from unittest.mock import patch

from services.location_resolution_service import resolve_location
from services.street_preparation_service import prepare_resolved_street


class LocationResolutionIntegrationTests(unittest.TestCase):
    def test_multiple_genuine_osm_streets_resolve_without_google(self):
        for name in (
            "Ganapathy - Avarampalayam Road",
            "Gandhi Nagar Main Road",
            "Sathy Main Road",
            "Sakthi Main Road",
        ):
            with self.subTest(name=name):
                result = resolve_location(name, allow_google=False)
                self.assertEqual(result["status"], "resolved")
                self.assertEqual(result["google_requests"], 0)
                self.assertTrue(result["street"]["within_study_area"])
                self.assertGreaterEqual(len(result["street"]["road_ids"]), 1)
                self.assertEqual(result["street"]["geometry"]["type"], "MultiLineString")

    def test_numbered_address_alias_resolves_to_unique_in_boundary_osm_road(self):
        result = resolve_location("30 Avaram Palayam Rd", allow_google=False)
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["google_requests"], 0)
        self.assertEqual(
            result["street"]["display_name"],
            "Ganapathy - Avarampalayam Road",
        )
        self.assertTrue(result["street"]["within_study_area"])

    def test_unknown_local_name_requires_controlled_google_lookup(self):
        result = resolve_location("Definitely Missing Example Street", allow_google=False)
        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(result["error_code"], "GOOGLE_LOOKUP_REQUIRED")
        self.assertEqual(result["google_requests"], 0)

    def test_name_normalization_reuses_the_same_street_identity(self):
        canonical = resolve_location("Sathy Main Road", allow_google=False)
        normalized = resolve_location("  SATHY   MAIN ROAD  ", allow_google=False)
        self.assertEqual(normalized["status"], "resolved")
        self.assertEqual(
            normalized["street"]["street_id"], canonical["street"]["street_id"]
        )

    @patch("services.location_resolution_service._cached_result", return_value=None)
    @patch("services.location_resolution_service._local_road_candidates", return_value=[])
    @patch(
        "services.location_resolution_service._google_candidates",
        side_effect=RuntimeError("network blocked"),
    )
    def test_google_network_error_is_not_cached_as_unresolved(
        self, _google, _local, _cached
    ):
        result = resolve_location("Network Failure Test Road", allow_google=True)
        self.assertEqual(result["status"], "api_error")
        self.assertEqual(result["google_requests"], 1)
        self.assertIn("network", result["error_code"].casefold())

    @patch("services.location_resolution_service._cache_result")
    @patch("services.location_resolution_service._cached_result", return_value=None)
    @patch("services.location_resolution_service._local_road_candidates")
    def test_duplicate_local_name_is_ambiguous(
        self, candidates, _cached, _cache
    ):
        base = {
            "display_name": "Duplicate Test Avenue",
            "road_ids": [1],
            "bounds": {"south": 11.03, "west": 76.97, "north": 11.031, "east": 76.971},
            "center": {"lat": 11.0305, "lng": 76.9705},
        }
        candidates.return_value = [base, {**base, "road_ids": [2]}]
        result = resolve_location("Duplicate Test Avenue", allow_google=False)
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(len(result["candidates"]), 2)

    @patch("services.location_resolution_service._point_in_study_area", return_value=False)
    @patch("services.location_resolution_service._google_candidates")
    @patch("services.location_resolution_service._local_road_candidates", return_value=[])
    @patch("services.location_resolution_service._cache_result")
    @patch("services.location_resolution_service._cached_result", return_value=None)
    def test_google_candidate_outside_boundary_is_rejected(
        self, _cached, _cache, _local, google, _inside
    ):
        google.return_value = [{
            "display_name": "Outside Test Road",
            "latitude": 12.0,
            "longitude": 77.0,
            "place_id": "test-place",
            "provider_types": ["route"],
            "provider_bounds": None,
        }]
        result = resolve_location("Outside Test Road", allow_google=True)
        self.assertEqual(result["status"], "outside_study_area")
        self.assertEqual(result["google_requests"], 1)

    def test_resolved_street_preparation_reuses_cache_without_requests(self):
        resolution = resolve_location("Ganapathy - Avarampalayam Road", False)
        prepared = prepare_resolved_street(resolution["street"]["street_id"])
        self.assertEqual(prepared["status"], "ready")
        self.assertEqual(prepared["metadata_requests_made"], 0)
        self.assertGreater(prepared["unique_panorama_count"], 0)
        panorama_ids = [item["panorama_id"] for item in prepared["analysis_locations"]]
        self.assertEqual(len(panorama_ids), len(set(panorama_ids)))
        self.assertTrue(all(item["road_id"] in prepared["road_ids"] for item in prepared["analysis_locations"]))

    def test_numbered_street_uses_every_persisted_matching_road(self):
        resolution = resolve_location("8th Street", allow_google=False)
        self.assertEqual(resolution["status"], "resolved")
        self.assertEqual(set(resolution["street"]["road_ids"]), {8, 51})

        prepared = prepare_resolved_street(resolution["street"]["street_id"])
        self.assertEqual(set(prepared["road_ids"]), {8, 51})
        self.assertEqual(
            {item["road_id"] for item in prepared["analysis_locations"]},
            {8, 51},
        )

    def test_current_location_abbreviation_reuses_complete_numbered_street(self):
        resolution = resolve_location("8th St", allow_google=False)
        self.assertEqual(resolution["status"], "resolved")
        self.assertEqual(resolution["google_requests"], 0)
        self.assertEqual(set(resolution["street"]["road_ids"]), {8, 51})

    def test_complete_street_does_not_absorb_disconnected_same_name_roads(self):
        resolution = resolve_location("Gandhi Nagar Main Road", allow_google=False)
        self.assertEqual(resolution["status"], "resolved")
        self.assertEqual(resolution["google_requests"], 0)
        self.assertEqual(resolution["street"]["road_ids"], [28, 33, 188, 189])

    def test_clicked_road_disambiguates_same_name_street_instances(self):
        main_route = resolve_location(
            "Gandhi Nagar Main Road",
            allow_google=False,
            preferred_road_id=33,
        )
        nearby_instance = resolve_location(
            "Gandhi Nagar Main Road",
            allow_google=False,
            preferred_road_id=150,
        )
        self.assertEqual(main_route["street"]["road_ids"], [28, 33, 188, 189])
        self.assertEqual(set(nearby_instance["street"]["road_ids"]), {102, 150})
        self.assertEqual(main_route["google_requests"], 0)
        self.assertEqual(nearby_instance["google_requests"], 0)

    def test_live_marker_selects_covered_gandhi_nagar_route_not_cross_street(self):
        resolution = resolve_location(
            "Gandhi Nagar Main Rd",
            allow_google=False,
            preferred_road_id=33,
            preferred_latitude=11.034349,
            preferred_longitude=76.981068,
        )
        self.assertEqual(resolution["street"]["road_ids"], [28, 33, 188, 189])

        prepared = prepare_resolved_street(resolution["street"]["street_id"])
        self.assertEqual(prepared["road_ids"], [28, 33, 188, 189])
        self.assertEqual(
            {item["road_id"] for item in prepared["analysis_locations"]},
            {28, 33, 188, 189},
        )
        self.assertGreater(prepared["unique_panorama_count"], 1)


if __name__ == "__main__":
    unittest.main()
