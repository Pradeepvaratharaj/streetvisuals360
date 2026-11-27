import unittest
from unittest.mock import patch

from services.urban_asset_query_service import query_street_intelligence


def structured(**changes):
    value = {
        "domain": "building",
        "operation": "show",
        "asset_type": "all",
        "building_use": "all",
        "minimum_visible_floors": -1,
        "maximum_floor_confidence": 1,
        "property_match_status": "any",
        "interval_m": 0,
        "search_terms": [],
    }
    value.update(changes)
    return value


class StreetIntelligenceQueryServiceTests(unittest.TestCase):
    @patch("services.urban_asset_query_service.list_building_observations")
    @patch("services.urban_asset_query_service.get_nova_lite_inference_service")
    @patch("services.urban_asset_query_service.get_complete_resolved_street")
    def test_filters_commercial_buildings_and_visible_floors(
        self, get_street, get_nova, list_buildings,
    ):
        get_street.return_value = {
            "street_id": "street-1", "display_name": "Test Street", "road_ids": [8],
        }
        get_nova.return_value.interpret_intelligence_query.return_value = structured(
            building_use="commercial", minimum_visible_floors=3,
        )
        list_buildings.return_value = {"observations": [
            {"observation_id": 1, "building_use": "commercial", "visible_floors": 3},
            {"observation_id": 2, "building_use": "commercial", "visible_floors": 2},
            {"observation_id": 3, "building_use": "residential", "visible_floors": 4},
        ]}

        result = query_street_intelligence("commercial above two floors", "street-1")

        self.assertEqual([item["observation_id"] for item in result["building_observations"]], [1])
        self.assertFalse(result["inference_triggered"])

    @patch("services.urban_asset_query_service.list_building_observations")
    @patch("services.urban_asset_query_service.get_nova_lite_inference_service")
    @patch("services.urban_asset_query_service.get_complete_resolved_street")
    def test_property_unmatched_is_not_inferred_without_authoritative_records(
        self, get_street, get_nova, list_buildings,
    ):
        get_street.return_value = {
            "street_id": "street-1", "display_name": "Test Street", "road_ids": [8],
        }
        get_nova.return_value.interpret_intelligence_query.return_value = structured(
            property_match_status="unmatched",
        )
        list_buildings.return_value = {"observations": [{
            "observation_id": 1, "building_use": "commercial", "visible_floors": 3,
        }]}

        result = query_street_intelligence("buildings without a property record", "street-1")

        self.assertEqual(result["status"], "property_records_unavailable")
        self.assertEqual(result["building_observations"], [])
        self.assertFalse(result["property_records_available"])

    @patch("services.urban_asset_query_service.get_nova_lite_inference_service")
    @patch("services.urban_asset_query_service.get_complete_resolved_street")
    def test_analyze_request_is_preview_only(self, get_street, get_nova):
        get_street.return_value = {
            "street_id": "street-1", "display_name": "Test Street", "road_ids": [8],
        }
        get_nova.return_value.interpret_intelligence_query.return_value = structured(
            domain="combined", operation="analyze",
        )

        result = query_street_intelligence("analyse the selected street", "street-1")

        self.assertEqual(result["status"], "confirmation_required")
        self.assertTrue(result["requires_confirmation"])
        self.assertFalse(result["inference_triggered"])


if __name__ == "__main__":
    unittest.main()
