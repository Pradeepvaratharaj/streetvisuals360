import unittest
from unittest.mock import patch

from services.field_area_query_service import _local_query_plan, query_field_area_observations
from services.urban_asset_inference_service import InferenceConfigurationError


def structured(**overrides):
    value = {
        "domain": "urban",
        "operation": "show",
        "asset_type": "all",
        "building_use": "all",
        "minimum_visible_floors": -1,
        "maximum_floor_confidence": 1,
        "property_match_status": "any",
        "interval_m": 0,
        "search_terms": [],
    }
    value.update(overrides)
    return value


class FieldAreaQueryServiceTest(unittest.TestCase):
    def test_local_building_plan_understands_houses_and_floor_operators(self):
        exact = _local_query_plan("Show houses with exactly 2 visible floors")
        self.assertEqual(exact["building_use"], "residential")
        self.assertEqual(exact["floor_operator"], "eq")
        self.assertEqual(exact["floor_value"], 2)
        fewer = _local_query_plan("Show buildings with fewer than 3 floors")
        self.assertEqual(fewer["floor_operator"], "lt")
        self.assertEqual(fewer["floor_value"], 3)
        ranged = _local_query_plan("Show buildings between 2 and 4 floors")
        self.assertEqual(ranged["floor_operator"], "between")
        self.assertEqual(ranged["floor_max"], 4)

    @patch("services.field_area_query_service.list_urban_asset_observations")
    @patch("services.field_area_query_service.get_nova_lite_inference_service")
    def test_dynamic_query_returns_all_saved_asset_observations(self, get_nova, list_assets):
        get_nova.return_value.interpret_intelligence_query.return_value = structured()
        list_assets.return_value = {
            "total": 2,
            "observations": [
                {"observation_id": 1, "asset_type": "road_sign"},
                {"observation_id": 2, "asset_type": "dustbin"},
            ],
        }
        result = query_field_area_observations("show every observation")
        get_nova.return_value.interpret_intelligence_query.assert_called_once_with(
            "show every observation",
            scope="field_area",
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["returned_count"], 2)
        self.assertFalse(result["inference_triggered"])

    @patch("services.field_area_query_service.list_building_observations")
    @patch("services.field_area_query_service.get_nova_lite_inference_service")
    def test_building_filters_are_applied_to_saved_records(self, get_nova, list_buildings):
        get_nova.return_value.interpret_intelligence_query.return_value = structured(
            domain="building",
            asset_type="unknown",
            building_use="commercial",
            minimum_visible_floors=3,
        )
        list_buildings.return_value = {
            "total": 2,
            "observations": [
                {"observation_id": 1, "building_use": "commercial", "visible_floors": 4},
                {"observation_id": 2, "building_use": "residential", "visible_floors": 4},
            ],
        }
        result = query_field_area_observations("show tall commercial buildings")
        self.assertEqual([item["observation_id"] for item in result["building_observations"]], [1])

    @patch("services.field_area_query_service.get_nova_lite_inference_service")
    def test_new_analysis_request_does_not_start_inference(self, get_nova):
        get_nova.return_value.interpret_intelligence_query.return_value = structured(operation="analyze")
        result = query_field_area_observations("analyse every street again")
        self.assertEqual(result["status"], "confirmation_required")
        self.assertTrue(result["requires_confirmation"])
        self.assertFalse(result["inference_triggered"])

    @patch("services.field_area_query_service.list_urban_asset_observations")
    @patch("services.field_area_query_service.get_nova_lite_inference_service")
    def test_basic_asset_query_falls_back_when_sso_is_expired(self, get_nova, list_assets):
        get_nova.return_value.interpret_intelligence_query.side_effect = (
            InferenceConfigurationError("expired SSO")
        )
        list_assets.return_value = {
            "total": 3,
            "observations": [
                {"observation_id": 1, "asset_type": "dustbin"},
                {"observation_id": 2, "asset_type": "dustbin"},
                {"observation_id": 3, "asset_type": "dustbin"},
            ],
        }
        result = query_field_area_observations("show all the dustbins")
        self.assertEqual(result["returned_count"], 3)
        self.assertEqual(result["query_interpretation"], "LOCAL_VALIDATED_FALLBACK")
        list_assets.assert_called_once_with(
            asset_type="dustbin",
            search_terms=[],
            limit=1000,
            offset=0,
        )


if __name__ == "__main__":
    unittest.main()
