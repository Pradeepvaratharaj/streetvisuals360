import unittest

from services.location_resolution_service import resolve_location
from services.observation_service import (
    filter_observations,
    get_mock_observations,
    mock_analytics,
    update_mock_review,
)
from services.query_routing_service import parse_query, route_query


class QueryParsingTests(unittest.TestCase):
    def test_plain_street_or_address_is_a_location_search(self):
        for value in (
            "Gandhi Nagar Main Road",
            "Sathy Main Road",
            "30 Avaram Palayam Rd",
        ):
            with self.subTest(value=value):
                parsed = parse_query(value)
                self.assertTrue(parsed["valid"])
                self.assertEqual(parsed["domain"], "location")
                self.assertEqual(parsed["intent"], "location_search")
                self.assertEqual(parsed["location_text"], value)
                self.assertIsNone(parsed["entity"])

    def test_supported_query_shapes(self):
        cases = [
            ("How many street lamps are in Sathy Main Road?", "count_asset", "streetlight"),
            ("Show commercial buildings in Sathy Main Road.", "find_buildings", "building"),
            ("Show commercial buildings with more than two floors in Sathy Main Road.", "find_buildings", "building"),
            ("Show unmatched commercial buildings in Sathy Main Road.", "find_unmatched_buildings", "building"),
            ("How many transformers are in Sathy Main Road?", "count_asset", "transformer"),
            ("Show streetlights in Sathy Main Road.", "find_assets", "streetlight"),
        ]
        for query, intent, entity in cases:
            with self.subTest(query=query):
                parsed = parse_query(query)
                self.assertTrue(parsed["valid"])
                self.assertEqual(parsed["intent"], intent)
                self.assertEqual(parsed["entity"], entity)
                self.assertEqual(parsed["location_text"], "Sathy Main Road")
                self.assertEqual(
                    parsed["domain"],
                    "building_property" if entity == "building" else "urban_intelligence",
                )

    def test_satellite_query_is_classified_without_fabricating_results(self):
        parsed = parse_query("Show solar potential in Sathy Main Road.")
        self.assertTrue(parsed["valid"])
        self.assertEqual(parsed["domain"], "satellite_intelligence")
        result = route_query("Show solar potential in Sathy Main Road.", False)
        self.assertEqual(result["status"], "domain_unavailable")
        self.assertEqual(result["resolution"]["street"]["street_id"], self._sathy_id())
        self.assertEqual(result["observations"], [])

    @staticmethod
    def _sathy_id():
        return resolve_location("Sathy Main Road", allow_google=False)["street"]["street_id"]

    def test_floor_and_match_filters(self):
        floors = parse_query(
            "Show commercial buildings with more than two floors in Sathy Main Road."
        )
        self.assertEqual(floors["usage"], "commercial")
        self.assertEqual(floors["min_visible_floors"], 3)
        unmatched = parse_query("Show unmatched commercial buildings in Sathy Main Road.")
        self.assertEqual(unmatched["match_status"], "unmatched")
        matched = parse_query("Show matched commercial buildings in Sathy Main Road.")
        self.assertEqual(matched["match_status"], "matched")

    def test_contradictory_match_filters_are_rejected(self):
        parsed = parse_query(
            "Show matched and unmatched commercial buildings in Sathy Main Road."
        )
        self.assertFalse(parsed["valid"])
        self.assertIn("Matched and unmatched filters cannot be combined", parsed["errors"])

    def test_missing_location_and_unknown_target_are_validation_errors(self):
        parsed = parse_query("Show everything")
        self.assertFalse(parsed["valid"])
        self.assertGreaterEqual(len(parsed["errors"]), 2)


class ObservationAndRoutingIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resolution = resolve_location("Sathy Main Road", allow_google=False)
        cls.street_id = cls.resolution["street"]["street_id"]

    def test_shared_mock_contract_and_filters(self):
        observations = get_mock_observations(self.street_id)
        self.assertTrue(observations)
        self.assertTrue(all(item["data_source"] == "MOCK_PRE_AI" for item in observations))
        query = parse_query(
            "Show commercial buildings with more than two floors in Sathy Main Road."
        )
        filtered = filter_observations(observations, query)
        self.assertEqual(len(filtered), 2)
        self.assertTrue(all(item["attributes"]["visible_floors"] >= 3 for item in filtered))

    def test_review_state_transitions(self):
        observation = get_mock_observations(self.street_id)[0]
        for status in ("approved", "rejected", "needs_review", "pending_review"):
            updated = update_mock_review(observation["observation_id"], status, "test")
            self.assertEqual(updated["review_status"], status)
            self.assertEqual(updated["reviewer_notes"], "test")

    def test_dashboard_metrics_are_computed_from_provider(self):
        analytics = mock_analytics(self.street_id)
        self.assertTrue(analytics["is_mock"])
        self.assertEqual(
            analytics["kpis"]["observation_count"],
            len(analytics["observations"]),
        )
        self.assertEqual(analytics["kpis"]["task_five_count"], 1)
        self.assertEqual(len(analytics["by_street"]), 1)

    def test_end_to_end_pre_ai_routes_without_ai_or_google(self):
        result = route_query(
            "How many street lamps are in Sathy Main Road?",
            allow_google=False,
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["result_count"], 4)
        self.assertTrue(result["is_mock"])
        self.assertEqual(result["resolution"]["google_requests"], 0)
        self.assertEqual(result["streetview_preparation"]["metadata_requests_made"], 0)

    def test_location_search_resolves_without_running_observations(self):
        result = route_query("Sathy Main Road", allow_google=False)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["structured_query"]["domain"], "location")
        self.assertEqual(result["resolution"]["street"]["road_ids"], [17, 65, 66, 67, 69])
        self.assertEqual(result["observations"], [])

    def test_current_analysis_street_is_reused_for_follow_up_queries(self):
        result = route_query(
            "Show electric poles in this street.",
            allow_google=False,
            context_street_id=self.street_id,
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["structured_query"]["domain"], "urban_intelligence")
        self.assertEqual(result["resolution"]["street"]["street_id"], self.street_id)

        buildings = route_query(
            "Show commercial buildings here",
            allow_google=False,
            context_street_id=self.street_id,
        )
        self.assertEqual(buildings["status"], "success")
        self.assertEqual(buildings["structured_query"]["domain"], "building_property")
        self.assertEqual(buildings["resolution"]["street"]["street_id"], self.street_id)


if __name__ == "__main__":
    unittest.main()
