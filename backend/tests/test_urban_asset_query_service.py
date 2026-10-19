import unittest
from unittest.mock import patch

from services.urban_asset_query_service import (
    UrbanAssetQueryStreetNotFound,
    query_urban_asset_inventory,
)


class UrbanAssetQueryServiceTests(unittest.TestCase):
    @patch("services.urban_asset_query_service.list_urban_asset_observations")
    @patch("services.urban_asset_query_service.get_nova_lite_inference_service")
    @patch("services.urban_asset_query_service.get_complete_resolved_street")
    def test_searches_only_the_selected_street_and_its_segments(
        self,
        get_street,
        get_nova,
        list_observations,
    ):
        get_street.return_value = {
            "street_id": "selected-street",
            "display_name": "Selected Street",
            "road_ids": [12, 34],
        }
        get_nova.return_value.interpret_urban_asset_query.return_value = {
            "domain": "urban",
            "asset_type": "road_sign",
            "intent": "show",
            "search_terms": ["speed limit"],
        }
        list_observations.return_value = {
            "data_source": "SAVED_AI_OBSERVATIONS",
            "is_mock": False,
            "total": 1,
            "observations": [{"observation_id": 99}],
        }

        result = query_urban_asset_inventory(
            "Show speed limit signs",
            "selected-street",
            "amazon-bedrock",
        )

        list_observations.assert_called_once_with(
            street_id="selected-street",
            road_ids=[12, 34],
            asset_type="road_sign",
            model_provider="amazon-bedrock",
            search_terms=["speed limit"],
            limit=1000,
            offset=0,
        )
        self.assertEqual(result["observations"], [{"observation_id": 99}])
        self.assertEqual(result["result_count"], 1)
        self.assertIn("Selected Street", result["message"])

    @patch("services.urban_asset_query_service.get_nova_lite_inference_service")
    @patch("services.urban_asset_query_service.get_complete_resolved_street")
    def test_requires_a_resolved_street_before_invoking_nova(self, get_street, get_nova):
        get_street.return_value = None

        with self.assertRaises(UrbanAssetQueryStreetNotFound):
            query_urban_asset_inventory("Show road signs", "missing")

        get_nova.assert_not_called()

    @patch("services.urban_asset_query_service.list_urban_asset_observations")
    @patch("services.urban_asset_query_service.get_nova_lite_inference_service")
    @patch("services.urban_asset_query_service.get_complete_resolved_street")
    def test_does_not_query_inventory_for_building_or_satellite_questions(
        self,
        get_street,
        get_nova,
        list_observations,
    ):
        get_street.return_value = {
            "street_id": "selected-street",
            "display_name": "Selected Street",
            "road_ids": [12],
        }
        get_nova.return_value.interpret_urban_asset_query.return_value = {
            "domain": "satellite",
            "asset_type": "unknown",
            "intent": "show",
            "search_terms": ["solar"],
        }

        result = query_urban_asset_inventory("Show solar panels", "selected-street")

        self.assertEqual(result["status"], "domain_unavailable")
        list_observations.assert_not_called()

    @patch("services.urban_asset_query_service.list_urban_asset_observations")
    @patch("services.urban_asset_query_service.get_nova_lite_inference_service")
    @patch("services.urban_asset_query_service.get_complete_resolved_street")
    def test_removes_asset_class_name_from_redundant_search_terms(
        self,
        get_street,
        get_nova,
        list_observations,
    ):
        get_street.return_value = {
            "street_id": "selected-street",
            "display_name": "Selected Street",
            "road_ids": [12],
        }
        get_nova.return_value.interpret_urban_asset_query.return_value = {
            "domain": "urban",
            "asset_type": "dustbin",
            "intent": "show",
            "search_terms": ["dustbin"],
        }
        list_observations.return_value = {
            "data_source": "SAVED_AI_OBSERVATIONS",
            "is_mock": False,
            "total": 2,
            "observations": [{"observation_id": 10}, {"observation_id": 11}],
        }

        result = query_urban_asset_inventory("dustbin", "selected-street")

        self.assertEqual(result["result_count"], 2)
        self.assertEqual(result["structured_query"]["search_terms"], [])
        self.assertEqual(
            list_observations.call_args.kwargs["search_terms"],
            [],
        )


if __name__ == "__main__":
    unittest.main()
