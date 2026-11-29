import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError

from services import spatial_analysis_service
from services.assistant_query_service import (
    AssistantSettings,
    _analyze_buildings_tool,
    _asset_intervals_tool,
    _answer_text,
    _building_observations_tool,
    _building_footprints_tool,
    _calculation_tool,
    _floor_review_queue_tool,
    _map_view_tool,
    _direct_building_footprint_arguments,
    _direct_satellite_request,
    _direct_urban_asset_arguments,
    run_assistant_query,
)


SETTINGS = AssistantSettings(
    region="ap-south-1",
    profile=None,
    model_id="test-model",
    max_tokens=512,
    max_tool_rounds=3,
    history_messages=10,
    timeout_seconds=30,
)


class FakeBedrockClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def converse(self, **request):
        self.calls.append(request)
        return self.responses.pop(0)


class FailingBedrockClient:
    def converse(self, **_request):
        raise ClientError(
            {"Error": {"Code": "ExpiredTokenException", "Message": "expired"}},
            "Converse",
        )


class AssistantQueryServiceTest(unittest.TestCase):
    def spatial_context(self):
        return {
            "_conversation_id": "00000000-0000-0000-0000-000000000010",
            "_user_id": "test-user",
            "selected_street_id": "street-1",
        }

    def test_calculator_accepts_arithmetic_without_code_execution(self):
        result = _calculation_tool({"expression": "(12 + 8) * 2.5"}, {})
        self.assertEqual(result.result["result"], 50.0)
        with self.assertRaises(ValueError):
            _calculation_tool({"expression": "__import__('os').system('whoami')"}, {})

    def test_hidden_thinking_tags_are_not_returned_to_the_user(self):
        text = _answer_text({"content": [{"text": (
            "<thinking>Internal tool narration</thinking>"
            "Residential polygons are displayed."
        )}]})
        self.assertEqual(text, "Residential polygons are displayed.")

    def test_direct_building_map_request_preserves_use_and_floor_filters(self):
        self.assertEqual(
            _direct_building_footprint_arguments("Show residential buildings"),
            {"use_class": "residential", "floor_operator": "any"},
        )
        self.assertEqual(
            _direct_building_footprint_arguments("residential buildings"),
            {"use_class": "residential", "floor_operator": "any"},
        )
        self.assertEqual(
            _direct_building_footprint_arguments("how the residential buildings"),
            {"use_class": "residential", "floor_operator": "any"},
        )
        self.assertEqual(
            _direct_building_footprint_arguments("குடியிருப்பு கட்டிடங்களைக் காட்டு"),
            {"use_class": "residential", "floor_operator": "any"},
        )
        self.assertEqual(
            _direct_building_footprint_arguments("கமர்ஷியல் பில்டிங்ஸை காட்டு."),
            {"use_class": "commercial", "floor_operator": "any"},
        )
        self.assertEqual(
            _direct_building_footprint_arguments("show religious places"),
            {"use_class": "religious", "floor_operator": "any"},
        )
        self.assertEqual(
            _direct_building_footprint_arguments(
                "Display commercial buildings with more than 2 visible floors"
            ),
            {"use_class": "commercial", "floor_operator": "gt", "floor_value": 2},
        )
        self.assertEqual(
            _direct_building_footprint_arguments("Show visible floors"),
            {"use_class": "all", "floor_operator": "gte", "floor_value": 1},
        )
        self.assertIsNone(
            _direct_building_footprint_arguments("What is a residential building?")
        )

    def test_direct_satellite_request_selects_the_correct_map_view(self):
        self.assertEqual(
            _direct_satellite_request("Show buildings with visible solar panels"),
            ({"solar_status": "visible"}, "solar-detection"),
        )
        self.assertEqual(
            _direct_satellite_request("Show flat rooftops"),
            ({"roof_shape": "flat"}, "rooftop"),
        )
        self.assertEqual(
            _direct_satellite_request("with slop"),
            ({"roof_shape": "sloped"}, "rooftop"),
        )
        self.assertEqual(
            _direct_satellite_request("Show solar potential"),
            (None, "solar"),
        )
        self.assertIsNone(
            _direct_building_footprint_arguments("Show buildings with solar panels")
        )
        self.assertEqual(
            _direct_satellite_request("சோலார் பேனல்கள் உள்ள கட்டிடங்களைக் காட்டு"),
            ({"solar_status": "visible"}, "solar-detection"),
        )

    def test_direct_urban_asset_request_supports_both_languages(self):
        self.assertEqual(
            _direct_urban_asset_arguments("Show all dustbins"),
            {"asset_type": "dustbin", "limit": 500},
        )
        self.assertEqual(
            _direct_urban_asset_arguments("Show the dust bins."),
            {"asset_type": "dustbin", "limit": 500},
        )
        self.assertEqual(
            _direct_urban_asset_arguments("குப்பைத்தொட்டிகளைக் காட்டு"),
            {"asset_type": "dustbin", "limit": 500},
        )
        self.assertEqual(
            _direct_urban_asset_arguments("டஸ்ட்பின்ஸை காட்டு."),
            {"asset_type": "dustbin", "limit": 500},
        )
        self.assertIsNone(_direct_urban_asset_arguments("What is a dustbin?"))

    def test_map_view_tool_returns_validated_urban_analysis_selection(self):
        result = _map_view_tool({
            "domain": "urban_intelligence",
            "urban_analysis": "road-condition",
        }, {})
        self.assertEqual(result.ui["domain"], "urban_intelligence")
        self.assertEqual(result.ui["urban_analysis"], "road-condition")
        with self.assertRaises(ValueError):
            _map_view_tool({
                "domain": "urban_intelligence",
                "urban_analysis": "unsupported-analysis",
            }, {})

    @patch("services.assistant_query_service.analyze_building_footprints")
    @patch("services.assistant_query_service.list_building_observations")
    def test_residential_observation_filter_also_activates_polygon_geometry(
        self, list_observations, analyze_footprints,
    ):
        list_observations.return_value = {"total": 1, "observations": [{
            "observation_id": 10, "building_use": "residential",
            "visible_floors": 2, "confidence": 0.9,
            "floor_confidence": 0.8, "review_status": "pending",
        }]}
        analyze_footprints.return_value = {
            "analysis_id": "analysis-residential", "query_id": "query-residential",
            "operation": "filter_classified_building_footprints",
            "counts": {"matching_footprints": 1},
        }
        context = {
            "_conversation_id": self.spatial_context()["_conversation_id"],
            "_user_id": "test-user",
        }
        result = _building_observations_tool({
            "building_use": "residential", "limit": 100,
        }, context)
        self.assertEqual(result.ui["building_use"], "residential")
        self.assertIsNone(result.ui["building_observations"])
        self.assertEqual(
            result.ui["spatial_analysis"]["operation"],
            "filter_classified_building_footprints",
        )

    @patch("services.assistant_query_service.analyze_building_footprints")
    def test_polygon_request_uses_classified_footprint_tool(self, analyze):
        analyze.return_value = {
            "analysis_id": "analysis-polygons", "query_id": "query-polygons",
            "operation": "filter_classified_building_footprints",
            "counts": {"matching_footprints": 3},
        }
        result = _building_footprints_tool(
            {"use_class": "residential"}, self.spatial_context(),
        )
        analyze.assert_called_once_with(
            conversation_id=self.spatial_context()["_conversation_id"],
            user_id="test-user", use_class="residential",
            floor_operator="any", floor_value=None, floor_max=None,
            maximum_floor_confidence=None, street_id="street-1",
            road_buffer_m=None, property_match_status="any",
        )
        self.assertEqual(result.ui["building_use"], "residential")

    @patch.object(
        spatial_analysis_service,
        "_save_analysis",
        side_effect=lambda **kwargs: kwargs["response"],
    )
    @patch.object(spatial_analysis_service, "compute_use_overlay")
    def test_religious_footprints_filter_exact_other_subtype(self, overlay, _save):
        overlay.return_value = {
            "counts": {"residential": 0, "commercial": 0, "mixed_use": 0, "other": 2},
            "features": [
                {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": []},
                 "properties": {"footprint_id": "religious-1", "use_class": "other",
                                "building_subtype": "religious", "visible_floors": 1}},
                {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": []},
                 "properties": {"footprint_id": "industrial-1", "use_class": "other",
                                "building_subtype": "industrial", "visible_floors": 1}},
            ],
        }

        result = spatial_analysis_service.analyze_building_footprints(
            conversation_id="00000000-0000-0000-0000-000000000010",
            user_id="test-user",
            use_class="religious",
        )

        self.assertEqual(result["counts"]["matching_footprints"], 1)
        self.assertEqual(result["geojson"]["features"][0]["properties"]["footprint_id"], "religious-1")
        self.assertEqual(result["geojson"]["features"][0]["properties"]["style_class"], "religious")

    @patch("services.assistant_query_service.analyze_building_footprints")
    @patch("services.assistant_query_service.analyze_building_observations")
    def test_property_discrepancy_uses_conservative_spatial_analysis(self, analyze, footprints):
        analyze.return_value = {"analysis_id": "analysis-1", "query_id": "query-1"}
        footprints.return_value = {
            "analysis_id": "analysis-footprints", "query_id": "query-footprints",
            "operation": "filter_classified_building_footprints",
            "counts": {"matching_footprints": 0},
        }
        result = _analyze_buildings_tool({
            "building_use": "commercial",
            "more_than_visible_floors": 2,
            "compare_property_records": True,
        }, self.spatial_context())
        analyze.assert_called_once_with(
            conversation_id=self.spatial_context()["_conversation_id"],
            user_id="test-user", street_id="street-1", building_use="commercial",
            minimum_floors=2, maximum_floor_confidence=None,
            property_comparison=True,
            road_buffer_m=None,
        )
        footprints.assert_called_once_with(
            conversation_id=self.spatial_context()["_conversation_id"],
            user_id="test-user", use_class="commercial",
            floor_operator="gt", floor_value=2,
            maximum_floor_confidence=None, street_id="street-1",
            road_buffer_m=None, property_match_status="potentially_unmatched",
        )
        self.assertEqual(result.ui["domain"], "building_property")

    @patch("services.assistant_query_service.analyze_asset_intervals")
    def test_interval_analysis_requires_validated_asset_and_threshold(self, analyze):
        analyze.return_value = {"analysis_id": "analysis-2", "query_id": "query-2"}
        result = _asset_intervals_tool({
            "asset_type": "street_light", "threshold_m": 100,
        }, self.spatial_context())
        self.assertEqual(result.ui["asset_type"], "street_light")
        with self.assertRaises(ValueError):
            _asset_intervals_tool({"asset_type": "street_light", "threshold_m": 0}, self.spatial_context())

    @patch("services.assistant_query_service.analyze_building_footprints")
    @patch("services.assistant_query_service.create_floor_review_queue")
    def test_low_confidence_request_creates_review_queue(self, create_queue, footprints):
        create_queue.return_value = {
            "analysis_id": "analysis-3", "query_id": "query-3",
            "review_queue": {"task_type": "building_floor_prediction", "count": 2, "tasks": []},
            "counts": {"review_tasks": 2},
        }
        footprints.return_value = {
            "analysis_id": "analysis-low-confidence", "query_id": "query-low-confidence",
            "operation": "filter_classified_building_footprints",
            "counts": {"matching_footprints": 2},
        }
        result = _floor_review_queue_tool({"maximum_floor_confidence": 0.55}, self.spatial_context())
        create_queue.assert_called_once_with(
            conversation_id=self.spatial_context()["_conversation_id"],
            user_id="test-user", maximum_confidence=0.55, street_id="street-1",
        )
        footprints.assert_called_once_with(
            conversation_id=self.spatial_context()["_conversation_id"],
            user_id="test-user", use_class="all",
            maximum_floor_confidence=0.55, street_id="street-1",
        )
        self.assertEqual(result.ui["spatial_analysis"]["analysis_id"], "analysis-low-confidence")
        self.assertEqual(result.ui["spatial_analysis"]["counts"]["review_tasks"], 2)

    @patch("services.assistant_query_service.append_conversation_message")
    @patch("services.assistant_query_service.load_conversation_history")
    @patch("services.assistant_query_service.load_conversation_context")
    @patch("services.assistant_query_service.get_or_create_conversation")
    def test_general_question_is_answered_without_forcing_a_tool(
        self, get_conversation, load_context, load_history, append_message,
    ):
        get_conversation.return_value = "00000000-0000-0000-0000-000000000001"
        load_context.return_value = {"language": "en"}
        load_history.return_value = []
        append_message.side_effect = [1, 2]
        client = FakeBedrockClient([{
            "stopReason": "end_turn",
            "output": {"message": {
                "role": "assistant",
                "content": [{"text": "Photosynthesis converts light into chemical energy."}],
            }},
            "usage": {"inputTokens": 20, "outputTokens": 9, "totalTokens": 29},
        }])

        result = run_assistant_query(
            message="What is photosynthesis?",
            conversation_id=None,
            user_id="test-user",
            context={"language": "en"},
            client=client,
            settings=SETTINGS,
        )

        self.assertEqual(result["message_id"], 2)
        self.assertEqual(result["tools"], [])
        self.assertEqual(result["usage"]["total_tokens"], 29)
        self.assertIn("general knowledge", client.calls[0]["system"][0]["text"])
        self.assertEqual(client.calls[0]["inferenceConfig"]["maxTokens"], 512)

    @patch("services.assistant_query_service.append_conversation_message")
    @patch("services.assistant_query_service.load_conversation_history")
    @patch("services.assistant_query_service.load_conversation_context")
    @patch("services.assistant_query_service.get_or_create_conversation")
    def test_expired_model_session_returns_normal_bilingual_fallback_response(
        self, get_conversation, load_context, load_history, append_message,
    ):
        get_conversation.return_value = "00000000-0000-0000-0000-000000000021"
        load_context.return_value = {"language": "ta"}
        load_history.return_value = []
        append_message.side_effect = [70, 71]

        result = run_assistant_query(
            message="என்ன உதவி செய்ய முடியும்?",
            conversation_id=None,
            user_id="test-user",
            context={"language": "ta"},
            client=FailingBedrockClient(),
            settings=SETTINGS,
        )

        self.assertEqual(result["message_id"], 71)
        self.assertNotIn("AWS", result["message"])
        self.assertIn("நேரடி உரையாடல் சேவை", result["message"])
        self.assertEqual(result["usage"]["total_tokens"], 0)
        self.assertEqual(result["tools"], [])

    @patch("services.assistant_query_service.analyze_building_footprints")
    @patch("services.assistant_query_service.append_conversation_message")
    @patch("services.assistant_query_service.load_conversation_history")
    @patch("services.assistant_query_service.load_conversation_context")
    @patch("services.assistant_query_service.get_or_create_conversation")
    def test_text_only_model_reply_cannot_drop_required_residential_map_ui(
        self, get_conversation, load_context, load_history, append_message, analyze,
    ):
        get_conversation.return_value = "00000000-0000-0000-0000-000000000012"
        load_context.return_value = {"language": "en"}
        load_history.return_value = []
        append_message.side_effect = [30, 31]
        analyze.return_value = {
            "analysis_id": "analysis-residential",
            "query_id": "query-residential",
            "operation": "filter_classified_building_footprints",
            "counts": {"matching_footprints": 819},
            "geojson": {"type": "FeatureCollection", "features": []},
        }
        client = FakeBedrockClient([{
            "stopReason": "end_turn",
            "output": {"message": {
                "role": "assistant",
                "content": [{"text": "Here are the residential buildings."}],
            }},
            "usage": {"inputTokens": 20, "outputTokens": 8, "totalTokens": 28},
        }])

        result = run_assistant_query(
            message="Show residential buildings",
            conversation_id=None,
            user_id="test-user",
            context={"language": "en"},
            client=client,
            settings=SETTINGS,
        )

        self.assertEqual(result["ui"]["building_use"], "residential")
        self.assertEqual(
            result["ui"]["spatial_analysis"]["operation"],
            "filter_classified_building_footprints",
        )
        self.assertEqual(result["tools"][0]["name"], "get_building_footprints")
        self.assertIn("819", result["message"])

    @patch("services.assistant_query_service.list_satellite_reviews")
    @patch("services.assistant_query_service.append_conversation_message")
    @patch("services.assistant_query_service.load_conversation_history")
    @patch("services.assistant_query_service.load_conversation_context")
    @patch("services.assistant_query_service.get_or_create_conversation")
    def test_text_only_model_reply_cannot_drop_required_solar_map_ui(
        self, get_conversation, load_context, load_history, append_message, reviews,
    ):
        get_conversation.return_value = "00000000-0000-0000-0000-000000000013"
        load_context.return_value = {"language": "en"}
        load_history.return_value = []
        append_message.side_effect = [40, 41]
        reviews.return_value = {
            "total": 2,
            "items": [
                {"building_id": "open_buildings:1", "street_name": "A Street"},
                {"building_id": "open_buildings:2", "street_name": "B Street"},
            ],
        }
        client = FakeBedrockClient([{
            "stopReason": "end_turn",
            "output": {"message": {
                "role": "assistant",
                "content": [{"text": "Showing buildings with solar panels."}],
            }},
            "usage": {"inputTokens": 20, "outputTokens": 8, "totalTokens": 28},
        }])

        result = run_assistant_query(
            message="Show buildings with visible solar panels",
            conversation_id=None,
            user_id="test-user",
            context={"language": "en"},
            client=client,
            settings=SETTINGS,
        )

        self.assertEqual(result["ui"]["domain"], "satellite_intelligence")
        self.assertEqual(result["ui"]["satellite_analysis"], "solar-detection")
        self.assertEqual(
            result["ui"]["satellite_building_ids"],
            ["open_buildings:1", "open_buildings:2"],
        )
        self.assertEqual(result["tools"][0]["name"], "get_satellite_reviews")
        self.assertEqual(client.calls, [])

    @patch("services.assistant_query_service.append_conversation_message")
    @patch("services.assistant_query_service.load_conversation_history")
    @patch("services.assistant_query_service.load_conversation_context")
    @patch("services.assistant_query_service.get_or_create_conversation")
    def test_model_can_call_a_validated_tool_then_answer(
        self, get_conversation, load_context, load_history, append_message,
    ):
        get_conversation.return_value = "00000000-0000-0000-0000-000000000002"
        load_context.return_value = {"language": "en"}
        load_history.return_value = [
            {"role": "user", "content": [{"text": "Earlier question"}]},
            {"role": "assistant", "content": [{"text": "Earlier answer"}]},
        ]
        append_message.side_effect = [10, 11]
        client = FakeBedrockClient([
            {
                "stopReason": "tool_use",
                "output": {"message": {
                    "role": "assistant",
                    "content": [{"toolUse": {
                        "toolUseId": "tool-1",
                        "name": "perform_calculation",
                        "input": {"expression": "40 / 5"},
                    }}],
                }},
                "usage": {"inputTokens": 30, "outputTokens": 5, "totalTokens": 35},
            },
            {
                "stopReason": "end_turn",
                "output": {"message": {
                    "role": "assistant",
                    "content": [{"text": "The result is 8."}],
                }},
                "usage": {"inputTokens": 40, "outputTokens": 6, "totalTokens": 46},
            },
        ])

        result = run_assistant_query(
            message="Calculate it",
            conversation_id=get_conversation.return_value,
            user_id="test-user",
            context={"language": "en"},
            client=client,
            settings=SETTINGS,
        )

        self.assertEqual(result["message"], "The result is 8.")
        self.assertEqual(result["tools"][0]["name"], "perform_calculation")
        self.assertEqual(result["tools"][0]["status"], "success")
        tool_result = client.calls[1]["messages"][-2]["content"][0]["toolResult"]
        self.assertEqual(tool_result["content"][0]["json"]["result"], 8.0)
        self.assertEqual(result["usage"]["total_tokens"], 81)


if __name__ == "__main__":
    unittest.main()
