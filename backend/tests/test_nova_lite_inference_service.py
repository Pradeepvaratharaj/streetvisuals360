import io
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from botocore.exceptions import UnauthorizedSSOTokenError

from services.nova_lite_inference_service import (
    NOVA_LITE_MODEL_ID_DEFAULT,
    NovaLiteInferenceService,
    NovaLiteSettings,
)
from services.urban_asset_inference_service import (
    InferenceConfigurationError,
    InferenceInputError,
    UrbanAssetInferenceError,
)


def image_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (200, 100), color="white").save(buffer, format="JPEG")
    return buffer.getvalue()


def _with_valid_urban_evidence(detections):
    evidence = {
        "road_sign": "red circular traffic sign face mounted on a post",
        "electric_pole": "utility pole carrying visible wires and insulators",
        "street_light": "lamp head and lighting arm visible on the pole",
        "transformer": "transformer body with visible bushings and cables",
        "dustbin": "waste bin with a visible lid and container body",
        "street_board": "street name board with visible lettering",
        "tree": "rooted trunk and tree canopy are both visible",
    }
    normalized = []
    for item in detections:
        item = dict(item)
        if item.get("evidence_text") == "" and item.get("asset_type") in evidence:
            item["evidence_text"] = evidence[item["asset_type"]]
        normalized.append(item)
    return normalized


def response(detections=None):
    detections = detections if detections is not None else [{
        "asset_type": "road_sign",
        "confidence": 0.96,
        "bbox_1000": {"x1": 100, "y1": 200, "x2": 400, "y2": 800},
        "evidence_text": "",
    }]
    return {
        "stopReason": "tool_use",
        "output": {
            "message": {
                "content": [{
                    "toolUse": {
                        "name": "report_asset_detections",
                        "input": {
                            "detections": _with_valid_urban_evidence(detections),
                        },
                    },
                }],
            },
        },
        "usage": {"inputTokens": 230, "outputTokens": 42},
    }


def building_response(buildings=None):
    buildings = buildings if buildings is not None else [{
        "bbox_1000": {
            "x1": 100, "y1": 50, "x2": 900, "y2": 950,
        },
        "confidence": 0.94,
        "building_use": "commercial",
        "use_confidence": 0.83,
        "visible_floors": 3,
        "floor_confidence": 0.91,
        "commercial_activity": "shopfront",
        "building_condition": "normal",
        "frontage_type": "ground_floor_shop",
        "signage_text": "Textile Shop",
        "visible_indicators": ["shop signage", "open storefront"],
        "air_conditioners": [{
            "bbox_1000": {
                "x1": 700, "y1": 300,
                "x2": 850, "y2": 450,
            },
            "confidence": 0.92,
            "evidence_text": "outdoor unit with condenser cabinet and fan grille",
        }],
    }]
    normalized_buildings = []
    for building in buildings:
        building = dict(building)
        air_conditioners = []
        for detection in building.get("air_conditioners", []):
            detection = dict(detection)
            detection.setdefault(
                "evidence_text",
                "outdoor unit with condenser cabinet and fan grille",
            )
            air_conditioners.append(detection)
        building["air_conditioners"] = air_conditioners
        normalized_buildings.append(building)
    return {
        "stopReason": "tool_use",
        "output": {
            "message": {
                "content": [{
                    "toolUse": {
                        "name": "report_building_observations",
                        "input": {
                            "buildings": normalized_buildings,
                        },
                    },
                }],
            },
        },
        "usage": {"inputTokens": 320, "outputTokens": 80},
    }


def combined_response(detections=None, buildings=None):
    urban = response(detections)["output"]["message"]["content"][0]["toolUse"]["input"]
    building = building_response(buildings)["output"]["message"]["content"][0]["toolUse"]["input"]
    return {
        "stopReason": "tool_use",
        "output": {"message": {"content": [{"toolUse": {
            "name": "report_combined_observations",
            "input": {**urban, **building},
        }}]}},
        "usage": {"inputTokens": 320, "outputTokens": 80},
    }


def combined_visual_response(detections=None, buildings=None, *, road=None, findings=None):
    result = combined_response(detections, buildings)
    tool = result["output"]["message"]["content"][0]["toolUse"]
    tool["name"] = "report_combined_visual_observations"
    tool["input"].update({
        "road": road or {"status": "unknown", "material": "unknown", "evidence": ""},
        "findings": findings or [],
    })
    return result


def rooftop_response(solar_status="visible"):
    return {
        "stopReason": "tool_use",
        "output": {"message": {"content": [{"toolUse": {
            "name": "report_rooftop_observation",
            "input": {
                "roof_shape": "flat",
                "roof_material": "concrete",
                "solar_status": solar_status,
                "approximate_visible_panel_count": 8,
                "approximate_coverage_percent": 24.5,
                "confidence": 0.82,
                "visible_evidence": ["rectangular panel-like modules"],
            },
        }}]}},
        "usage": {"inputTokens": 200, "outputTokens": 50},
    }


def intelligence_query_response(payload=None):
    payload = payload or {
        "domain": "building",
        "operation": "review_queue",
        "asset_type": "all",
        "building_use": "all",
        "minimum_visible_floors": -1,
        "maximum_floor_confidence": 0.7,
        "property_match_status": "any",
        "interval_m": 0,
        "search_terms": [],
    }
    return {
        "stopReason": "tool_use",
        "output": {"message": {"content": [{"toolUse": {
            "name": "classify_street_intelligence_query",
            "input": payload,
        }}]}},
    }


class NovaLiteInferenceTests(unittest.TestCase):
    def service(self, result=None):
        client = Mock()
        client.converse.return_value = result or response()
        service = NovaLiteInferenceService(
            NovaLiteSettings("ap-south-1", "streetvisuals-bedrock",
                             NOVA_LITE_MODEL_ID_DEFAULT, 400),
            client_factory=lambda *_: client,
        )
        return service, client

    def test_interprets_intelligence_query_as_validated_tool_payload(self):
        service, client = self.service(intelligence_query_response())

        parsed = service.interpret_intelligence_query(
            "Display only low-confidence floor-count predictions"
        )

        self.assertEqual(parsed["operation"], "review_queue")
        self.assertEqual(parsed["maximum_floor_confidence"], 0.7)
        request = client.converse.call_args.kwargs
        self.assertEqual(request["toolConfig"]["toolChoice"]["tool"]["name"],
                         "classify_street_intelligence_query")
        self.assertLessEqual(request["inferenceConfig"]["maxTokens"], 320)

    def test_rejects_intelligence_query_payload_with_extra_key(self):
        payload = intelligence_query_response()["output"]["message"]["content"][0]["toolUse"]["input"]
        payload["sql"] = "SELECT * FROM ai_observations"
        service, _ = self.service(intelligence_query_response(payload))

        with self.assertRaises(UrbanAssetInferenceError):
            service.interpret_intelligence_query("show buildings")

    def test_expired_sso_is_detected_before_client_is_created(self):
        session = Mock()
        session.get_credentials.return_value.get_frozen_credentials.side_effect = (
            UnauthorizedSSOTokenError(error_msg="Expired")
        )
        service = NovaLiteInferenceService(NovaLiteSettings(
            "ap-south-1", "streetvisuals-bedrock", NOVA_LITE_MODEL_ID_DEFAULT, 400,
        ))
        with patch("boto3.Session", return_value=session):
            with self.assertRaisesRegex(InferenceConfigurationError, "SSO session"):
                service.validate_configuration()
        session.client.assert_not_called()

    def test_combined_inference_uses_one_call_and_preserves_both_domains(self):
        service, client = self.service(combined_response())
        result = service.analyze_combined_image(image_bytes(), "image/jpeg")

        client.converse.assert_called_once()
        self.assertEqual(result["urban"]["detections"][0]["model_class"], "road_sign")
        self.assertEqual(result["building"]["buildings"][0]["building_use"], "commercial")
        self.assertEqual(len(result["building"]["buildings"][0]["air_conditioners"]), 1)
        self.assertEqual(result["urban"]["image"]["sha256"], result["building"]["image"]["sha256"])
        self.assertEqual(result["building"]["usage"], {})
        schema = client.converse.call_args.kwargs["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"]["json"]
        self.assertEqual(schema["required"], ["detections", "buildings"])

    def test_combined_inference_accepts_empty_arrays(self):
        service, _ = self.service(combined_response([], []))
        result = service.analyze_combined_image(image_bytes(), "image/jpeg")
        self.assertEqual(result["urban"]["detections"], [])
        self.assertEqual(result["building"]["buildings"], [])

    def test_combined_inference_rejects_truncation_or_missing_domain(self):
        truncated = combined_response()
        truncated["stopReason"] = "max_tokens"
        missing = combined_response()
        del missing["output"]["message"]["content"][0]["toolUse"]["input"]["buildings"]
        for result in (truncated, missing):
            with self.subTest(result=result), self.assertRaises(UrbanAssetInferenceError):
                self.service(result)[0].analyze_combined_image(image_bytes(), "image/jpeg")

    def test_combined_inference_rejects_invalid_domain(self):
        invalid = combined_response()
        invalid["output"]["message"]["content"][0]["toolUse"]["input"]["buildings"][0]["building_use"] = "unrecognized"
        result = self.service(invalid)[0].analyze_combined_image(
            image_bytes(), "image/jpeg"
        )
        self.assertEqual(result["building"]["buildings"], [])
        self.assertEqual(
            result["building"]["rejected_detection_reasons"],
            {"invalid_building_use": 1},
        )

    def test_combined_visual_one_call_and_direction_fencing(self):
        response_data = combined_visual_response(
            road={"status": "damaged", "material": "asphalt", "evidence": "pothole"},
            findings=[{
                "category": "road_condition", "feature": "road_surface", "status": "damaged",
                "description": "pothole", "recommendation": "", "confidence": .9,
                "bbox_1000": [10, 200, 200, 500],
            }],
        )
        service, client = self.service(response_data)
        forward = service.analyze_combined_image(image_bytes(), "image/jpeg", road_forward=True)
        client.converse.assert_called_once()
        self.assertEqual(forward["visual"]["analysis"]["road"]["status"], "damaged")
        self.assertEqual(len(forward["visual"]["analysis"]["findings"]), 1)
        self.assertEqual(forward["urban"]["image"]["sha256"], forward["visual"]["image_sha256"])
        schema = client.converse.call_args.kwargs["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"]["json"]
        self.assertEqual(schema["required"], ["detections", "buildings", "road", "findings"])
        side = service.analyze_combined_image(image_bytes(), "image/jpeg", road_forward=False)
        self.assertEqual(side["visual"]["analysis"]["road"]["status"], "unknown")
        self.assertEqual(side["visual"]["analysis"]["findings"], [])
        self.assertEqual(side["visual"]["rejected_finding_reasons"], {"wrong_direction": 1})

    def test_combined_visual_prioritizes_pedestrian_evidence_without_changing_legacy_prompt(self):
        service, client = self.service(combined_visual_response())
        service.analyze_combined_image(image_bytes(), "image/jpeg", road_forward=True)
        current = client.converse.call_args.kwargs["system"][0]["text"]
        self.assertIn("Examine visible pedestrian space in every image", current)
        self.assertIn("Do not infer accessibility, compliance", current)
        service.analyze_combined_image(
            image_bytes(), "image/jpeg", road_forward=True, accessibility_priority=False,
        )
        previous = client.converse.call_args.kwargs["system"][0]["text"]
        self.assertNotIn("Examine visible pedestrian space in every image", previous)

    def test_combined_visual_accepts_infrastructure_maintenance_findings(self):
        response_data = combined_visual_response(findings=[{
            "category": "infrastructure_condition",
            "feature": "electric_pole",
            "status": "maintenance_required",
            "description": "Pole is visibly leaning",
            "recommendation": "",
            "confidence": .9,
            "bbox_1000": [100, 100, 400, 900],
        }])
        service, client = self.service(response_data)

        result = service.analyze_combined_image(
            image_bytes(), "image/jpeg", road_forward=False,
        )

        self.assertEqual(client.converse.call_count, 1)
        self.assertEqual(
            result["visual"]["analysis"]["findings"][0]["status"],
            "maintenance_required",
        )

    def test_combined_visual_rejects_road_status_without_evidence_only(self):
        response_data = combined_visual_response(
            road={"status": "good", "material": "asphalt", "evidence": ""},
            findings=[{
                "category": "infrastructure_condition",
                "feature": "electric_pole",
                "status": "maintenance_required",
                "description": "Pole is visibly leaning",
                "recommendation": "",
                "confidence": .9,
                "bbox_1000": [100, 100, 400, 900],
            }],
        )
        service, client = self.service(response_data)

        result = service.analyze_combined_image(
            image_bytes(), "image/jpeg", road_forward=True,
        )

        self.assertEqual(result["visual"]["analysis"]["road"]["status"], "unknown")
        self.assertTrue(result["visual"]["road_assessment_rejected"])
        self.assertEqual(
            result["visual"]["road_assessment_rejection_reason"],
            "missing_road_evidence",
        )
        self.assertEqual(len(result["visual"]["analysis"]["findings"]), 1)
        self.assertIn(
            "provide non-empty visible evidence",
            client.converse.call_args.kwargs["system"][0]["text"],
        )

    def test_combined_visual_requires_all_domains_and_complete_tool_result(self):
        for mutation in ("missing_visual", "truncated"):
            result = combined_visual_response()
            if mutation == "missing_visual":
                del result["output"]["message"]["content"][0]["toolUse"]["input"]["findings"]
            else:
                result["stopReason"] = "max_tokens"
            with self.subTest(mutation=mutation), self.assertRaises(UrbanAssetInferenceError):
                self.service(result)[0].analyze_combined_image(image_bytes(), "image/jpeg", road_forward=True)

    def test_emits_existing_class_and_converts_boxes_to_image_coordinates(self):
        service, client = self.service()
        result = service.infer(image_bytes(), "image/jpeg")

        detection = result["detections"][0]
        self.assertEqual(
            (detection["class_id"], detection["model_class"]),
            (0, "road_sign"),
        )
        self.assertEqual(
            detection["bbox_pixels"],
            {"x1": 20.0, "y1": 20.0, "x2": 80.0, "y2": 80.0},
        )
        self.assertEqual(
            detection["bbox_normalized"],
            {"x1": 0.1, "y1": 0.2, "x2": 0.4, "y2": 0.8},
        )
        request = client.converse.call_args.kwargs
        self.assertEqual(request["modelId"], NOVA_LITE_MODEL_ID_DEFAULT)
        self.assertEqual(request["inferenceConfig"]["maxTokens"], 400)
        self.assertEqual(
            request["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"]["json"]
            ["properties"]["detections"]["items"]["properties"]["asset_type"]["enum"],
            [
                "road_sign", "electric_pole", "street_light", "dustbin",
                "street_board", "transformer", "tree",
            ],
        )

    def test_detects_transformer_as_nova_only_urban_class(self):
        service, _ = self.service(response([{
            "asset_type": "transformer",
            "confidence": 0.91,
            "bbox_1000": {"x1": 100, "y1": 100, "x2": 400, "y2": 700},
            "evidence_text": "",
        }]))

        detection = service.infer(image_bytes(), "image/jpeg")["detections"][0]

        self.assertEqual(detection["class_id"], 5)
        self.assertEqual(detection["model_class"], "transformer")

    def test_tree_remains_an_urban_analysis_class(self):
        service, _ = self.service(response([{
            "asset_type": "tree",
            "confidence": 0.91,
            "bbox_1000": {"x1": 50, "y1": 100, "x2": 250, "y2": 900},
            "evidence_text": "",
        }]))

        detection = service.infer(image_bytes(), "image/jpeg")["detections"][0]

        self.assertEqual((detection["class_id"], detection["model_class"]), (6, "tree"))

    def test_rejects_ac_condenser_as_an_urban_detection(self):
        service, _ = self.service(response([{
            "asset_type": "ac_condenser",
            "confidence": 0.92,
            "bbox_1000": {"x1": 300, "y1": 200, "x2": 450, "y2": 500},
            "evidence_text": "",
        }]))

        result = service.infer(image_bytes(), "image/jpeg")
        self.assertEqual(result["detections"], [])
        self.assertEqual(result["rejected_detection_reasons"], {"unsupported_asset_class": 1})

    def test_government_building_is_not_an_urban_asset_class(self):
        service, _ = self.service(response([{
            "asset_type": "government_building",
            "confidence": 0.99,
            "bbox_1000": {"x1": 100, "y1": 100, "x2": 900, "y2": 900},
            "evidence_text": "",
        }]))

        result = service.infer(image_bytes(), "image/jpeg")
        self.assertEqual(result["detections"], [])
        self.assertEqual(result["rejected_detection_reasons"], {"unsupported_asset_class": 1})

    def test_deduplicates_overlapping_same_class_detections(self):
        service, _ = self.service(response([
            {
                "asset_type": "tree",
                "confidence": 0.81,
                "bbox_1000": {"x1": 100, "y1": 100, "x2": 500, "y2": 700},
                "evidence_text": "",
            },
            {
                "asset_type": "tree",
                "confidence": 0.94,
                "bbox_1000": {"x1": 110, "y1": 110, "x2": 490, "y2": 690},
                "evidence_text": "",
            },
        ]))

        result = service.infer(image_bytes(), "image/jpeg")

        self.assertEqual(len(result["detections"]), 1)
        self.assertEqual(result["detections"][0]["confidence"], 0.94)
        self.assertEqual(
            result["rejected_detection_reasons"], {"duplicate_detection": 1}
        )

    def test_skips_low_confidence_and_applies_existing_dustbin_threshold(self):
        service, _ = self.service(response([
            {"asset_type": "road_sign", "confidence": 0.2,
             "bbox_1000": {"x1": 0, "y1": 0, "x2": 100, "y2": 100},
             "evidence_text": ""},
            {"asset_type": "dustbin", "confidence": 0.9,
             "bbox_1000": {"x1": 0, "y1": 0, "x2": 100, "y2": 100},
             "evidence_text": ""},
        ]))
        result = service.infer(image_bytes(), "image/jpeg", 0.25)
        self.assertEqual(result["detections"], [])

    def test_rejects_unsupported_evidence_and_class_level_low_confidence(self):
        service, _ = self.service(response([
            {
                "asset_type": "electric_pole",
                "confidence": 0.95,
                "bbox_1000": {"x1": 100, "y1": 100, "x2": 300, "y2": 900},
                "evidence_text": "vertical object visible nearby",
            },
            {
                "asset_type": "road_sign",
                "confidence": 0.79,
                "bbox_1000": {"x1": 400, "y1": 200, "x2": 550, "y2": 500},
                "evidence_text": "red circular traffic sign face mounted on a post",
            },
        ]))

        result = service.infer(image_bytes(), "image/jpeg", 0.25)

        self.assertEqual(result["detections"], [])
        self.assertEqual(result["rejected_detections_count"], 2)
        self.assertEqual(result["rejected_detection_reasons"], {
            "below_class_confidence": 1,
            "unsupported_visual_evidence": 1,
        })

    def test_rejects_unsupported_class_and_invalid_box(self):
        service, _ = self.service(response([
            {
                "asset_type": "vehicle", "confidence": 0.9,
                "bbox_1000": {"x1": 0, "y1": 0, "x2": 100, "y2": 100},
                "evidence_text": "",
            },
            {
                "asset_type": "road_sign", "confidence": 0.9,
                "bbox_1000": {"x1": 300, "y1": 0, "x2": 100, "y2": 100},
                "evidence_text": "",
            },
            {
                "asset_type": "tree", "confidence": 0.9,
                "bbox_1000": {"x1": 100, "y1": 100, "x2": 200, "y2": 200},
                "evidence_text": "rooted trunk and tree canopy are visible",
            },
        ]))

        result = service.infer(image_bytes(), "image/jpeg")

        self.assertEqual(len(result["detections"]), 1)
        self.assertEqual(result["detections"][0]["model_class"], "tree")
        self.assertEqual(result["rejected_detections_count"], 2)
        self.assertEqual(
            result["rejected_detection_reasons"],
            {"invalid_bounding_box": 1, "unsupported_asset_class": 1},
        )

    def test_rejects_non_image_and_non_tool_model_output(self):
        service, _ = self.service()
        with self.assertRaises(InferenceInputError):
            service.infer(b"not an image", "image/jpeg")

        malformed, _ = self.service({"stopReason": "end_turn", "output": {"message": {"content": []}}})
        with self.assertRaisesRegex(UrbanAssetInferenceError, "no valid structured detections"):
            malformed.infer(image_bytes(), "image/jpeg")

    def test_interprets_urban_queries_as_validated_structured_filters(self):
        result = {
            "stopReason": "tool_use",
            "output": {
                "message": {
                    "content": [{
                        "toolUse": {
                            "name": "classify_urban_asset_query",
                            "input": {
                                "domain": "urban",
                                "asset_type": "road_sign",
                                "intent": "show",
                                "search_terms": ["speed limit"],
                            },
                        },
                    }],
                },
            },
        }
        service, client = self.service(result)

        parsed = service.interpret_urban_asset_query(
            "Show speed limit signs on this road"
        )

        self.assertEqual(parsed["asset_type"], "road_sign")
        self.assertEqual(parsed["search_terms"], ["speed limit"])
        request = client.converse.call_args.kwargs
        self.assertEqual(request["inferenceConfig"]["maxTokens"], 256)
        self.assertEqual(
            request["toolConfig"]["toolChoice"]["tool"]["name"],
            "classify_urban_asset_query",
        )

    def test_rejects_invalid_structured_query_payload(self):
        malformed = {
            "stopReason": "tool_use",
            "output": {
                "message": {
                    "content": [{
                        "toolUse": {
                            "name": "classify_urban_asset_query",
                            "input": {
                                "domain": "urban",
                                "asset_type": ["road_sign"],
                                "intent": "show",
                                "search_terms": [],
                            },
                        },
                    }],
                },
            },
        }
        service, _ = self.service(malformed)
        with self.assertRaisesRegex(UrbanAssetInferenceError, "invalid query payload"):
            service.interpret_urban_asset_query("Show signs")

    def test_reports_expired_aws_sso_session_for_query_interpretation(self):
        service, client = self.service()
        client.converse.side_effect = UnauthorizedSSOTokenError(
            error_msg="The SSO session has expired"
        )

        with self.assertRaisesRegex(
            InferenceConfigurationError,
            "AWS SSO session for Nova Lite has expired",
        ):
            service.interpret_urban_asset_query("Show dustbins")

    def test_analyzes_building_image_with_bounded_structured_output(self):
        service, client = self.service(building_response())

        result = service.analyze_building_image(image_bytes(), "image/jpeg")

        self.assertEqual(len(result["buildings"]), 1)
        building = result["buildings"][0]
        self.assertEqual(building["building_use"], "commercial")
        self.assertEqual(building["visible_floors"], 3)
        self.assertEqual(
            building["bbox_pixels"],
            {"x1": 20.0, "y1": 5.0, "x2": 180.0, "y2": 95.0},
        )
        self.assertEqual(len(building["air_conditioners"]), 1)
        self.assertEqual(
            building["air_conditioners"][0]["bbox_pixels"],
            {"x1": 140.0, "y1": 30.0, "x2": 170.0, "y2": 45.0},
        )
        request = client.converse.call_args.kwargs
        self.assertEqual(request["inferenceConfig"]["maxTokens"], 3000)
        self.assertEqual(request["inferenceConfig"]["temperature"], 0)
        self.assertEqual(
            request["additionalModelRequestFields"],
            {"inferenceConfig": {"topK": 1}},
        )
        self.assertEqual(
            request["toolConfig"]["toolChoice"]["tool"]["name"],
            "report_building_observations",
        )
        self.assertIn("Never infer ownership", request["system"][0]["text"])
        self.assertIn(
            "Use mixed_use when the same facade visibly combines a residence "
            "with a ground-floor shopfront",
            request["system"][0]["text"],
        )
        self.assertIn("no more than 20 units", request["system"][0]["text"])
        building_box = request["toolConfig"]["tools"][0]["toolSpec"][
            "inputSchema"
        ]["json"]["properties"]["buildings"]["items"]["properties"]["bbox_1000"]
        self.assertIn("x1 < x2", building_box["description"])

    def test_building_analysis_filters_low_confidence_and_rejects_invalid_floor_count(self):
        low_confidence = building_response()
        low_confidence["output"]["message"]["content"][0]["toolUse"]["input"][
            "buildings"
        ][0]["confidence"] = 0.1
        service, _ = self.service(low_confidence)
        self.assertEqual(
            service.analyze_building_image(image_bytes(), "image/jpeg")["buildings"],
            [],
        )

        invalid = building_response()
        invalid["output"]["message"]["content"][0]["toolUse"]["input"][
            "buildings"
        ][0]["visible_floors"] = -1
        service, _ = self.service(invalid)
        result = service.analyze_building_image(image_bytes(), "image/jpeg")
        self.assertEqual(result["buildings"], [])
        self.assertEqual(
            result["rejected_detection_reasons"], {"invalid_floor_count": 1}
        )

    def test_building_analysis_defaults_missing_attributes_and_ignores_unsupported_fields(self):
        payload = building_response()
        item = payload["output"]["message"]["content"][0]["toolUse"]["input"][
            "buildings"
        ][0]
        item.clear()
        item.update({
            "bbox_1000": {"x1": 100, "y1": 50, "x2": 900, "y2": 950},
            "confidence": 0.94,
            "model_explanation": "unstructured provider field",
        })
        service, client = self.service(payload)

        result = service.analyze_building_image(image_bytes(), "image/jpeg")

        building = result["buildings"][0]
        self.assertEqual(building["building_use"], "unknown")
        self.assertEqual(building["use_confidence"], 0)
        self.assertEqual(building["visible_floors"], 0)
        self.assertEqual(building["floor_confidence"], 0)
        self.assertEqual(building["commercial_activity"], "unknown")
        self.assertEqual(building["building_condition"], "unknown")
        self.assertEqual(building["frontage_type"], "unknown")
        self.assertEqual(building["signage_text"], "")
        self.assertEqual(building["visible_indicators"], [])
        self.assertEqual(building["air_conditioners"], [])
        self.assertNotIn("model_explanation", building)
        required = client.converse.call_args.kwargs["toolConfig"]["tools"][0][
            "toolSpec"
        ]["inputSchema"]["json"]["properties"]["buildings"]["items"]["required"]
        self.assertEqual(required, ["bbox_1000", "confidence"])

    def test_building_analysis_rejects_missing_evidence_critical_fields(self):
        payload = building_response()
        item = payload["output"]["message"]["content"][0]["toolUse"]["input"][
            "buildings"
        ][0]
        item.pop("bbox_1000")
        service, _ = self.service(payload)

        result = service.analyze_building_image(image_bytes(), "image/jpeg")
        self.assertEqual(result["buildings"], [])
        self.assertEqual(result["rejected_detections_count"], 1)
        self.assertEqual(
            result["rejected_detection_reasons"],
            {"invalid_building_fields": 1},
        )

    def test_building_analysis_rejects_bad_boxes_and_ac_units_individually(self):
        payload = building_response([
            {
                **building_response()["output"]["message"]["content"][0][
                    "toolUse"
                ]["input"]["buildings"][0],
                "bbox_1000": {"x1": 600, "y1": 100, "x2": 400, "y2": 800},
            },
            {
                **building_response()["output"]["message"]["content"][0][
                    "toolUse"
                ]["input"]["buildings"][0],
                "air_conditioners": [{
                    "bbox_1000": {"x1": 800, "y1": 300, "x2": 700, "y2": 400},
                    "confidence": 0.95,
                }],
            },
        ])
        service, _ = self.service(payload)

        result = service.analyze_building_image(image_bytes(), "image/jpeg")

        self.assertEqual(len(result["buildings"]), 1)
        self.assertEqual(result["buildings"][0]["air_conditioners"], [])
        self.assertEqual(result["rejected_detections_count"], 2)
        self.assertEqual(
            result["rejected_detection_reasons"],
            {"invalid_air_conditioner_box": 1, "invalid_building_box": 1},
        )

    def test_building_analysis_requires_resolvable_supported_ac_evidence(self):
        item = building_response()["output"]["message"]["content"][0]["toolUse"]["input"]["buildings"][0]
        item["air_conditioners"] = [
            {
                "bbox_1000": {"x1": 100, "y1": 100, "x2": 120, "y2": 120},
                "confidence": 0.98,
                "evidence_text": "outdoor unit with condenser cabinet and fan grille",
            },
            {
                "bbox_1000": {"x1": 200, "y1": 200, "x2": 320, "y2": 320},
                "confidence": 0.98,
                "evidence_text": "rectangular wall object beside a window",
            },
            {
                "bbox_1000": {"x1": 400, "y1": 200, "x2": 520, "y2": 320},
                "confidence": 0.89,
                "evidence_text": "outdoor unit with condenser cabinet and fan grille",
            },
        ]
        service, _ = self.service(building_response([item]))

        result = service.analyze_building_image(image_bytes(), "image/jpeg", 0.25)

        self.assertEqual(result["buildings"][0]["air_conditioners"], [])
        self.assertEqual(result["rejected_detection_reasons"], {
            "below_air_conditioner_confidence": 1,
            "unresolvable_air_conditioner_box": 1,
            "unsupported_air_conditioner_evidence": 1,
        })

    def test_building_analysis_rejects_invalid_signage_without_dropping_other_facades(
        self,
    ):
        valid = building_response()["output"]["message"]["content"][0][
            "toolUse"
        ]["input"]["buildings"][0]
        invalid = {**valid, "signage_text": "x" * 121}
        service, _ = self.service(building_response([invalid, valid]))

        result = service.analyze_building_image(image_bytes(), "image/jpeg")

        self.assertEqual(len(result["buildings"]), 1)
        self.assertEqual(result["rejected_detections_count"], 1)
        self.assertEqual(
            result["rejected_detection_reasons"], {"invalid_signage": 1}
        )

    def test_building_analysis_rejects_excess_ac_units_without_dropping_facade(self):
        item = building_response()["output"]["message"]["content"][0][
            "toolUse"
        ]["input"]["buildings"][0]
        item["air_conditioners"] = [{
            "bbox_1000": {"x1": 100, "y1": 100, "x2": 200, "y2": 200},
            "confidence": 0.9,
        }] * 21
        service, _ = self.service(building_response([item]))

        result = service.analyze_building_image(image_bytes(), "image/jpeg")

        self.assertEqual(len(result["buildings"]), 1)
        self.assertEqual(result["buildings"][0]["air_conditioners"], [])
        self.assertEqual(result["rejected_detections_count"], 21)
        self.assertEqual(
            result["rejected_detection_reasons"],
            {"too_many_air_conditioner_detections": 21},
        )

    def test_building_analysis_deduplicates_overlapping_facades(self):
        first = building_response()["output"]["message"]["content"][0][
            "toolUse"
        ]["input"]["buildings"][0]
        second = {
            **first,
            "confidence": 0.99,
            "bbox_1000": {"x1": 110, "y1": 55, "x2": 890, "y2": 945},
        }
        service, _ = self.service(building_response([first, second]))

        result = service.analyze_building_image(image_bytes(), "image/jpeg")

        self.assertEqual(len(result["buildings"]), 1)
        self.assertEqual(result["buildings"][0]["confidence"], 0.99)
        self.assertEqual(
            result["rejected_detection_reasons"], {"duplicate_building": 1}
        )

    def test_building_analysis_accepts_visible_special_use_categories(self):
        cases = {
            "educational": ("SCHOOL", "education signage"),
            "government": ("PUBLIC OFFICE", "government signage"),
            "religious": ("PLACE OF WORSHIP", "religious signage"),
        }
        for building_use, (signage, indicator) in cases.items():
            with self.subTest(building_use=building_use):
                payload = building_response()
                building = payload["output"]["message"]["content"][0][
                    "toolUse"
                ]["input"]["buildings"][0]
                building.update({
                    "building_use": building_use,
                    "commercial_activity": "none",
                    "frontage_type": "not_visible",
                    "signage_text": signage,
                    "visible_indicators": [indicator],
                })
                service, client = self.service(payload)

                result = service.analyze_building_image(
                    image_bytes(), "image/jpeg"
                )

                self.assertEqual(
                    result["buildings"][0]["building_use"], building_use
                )
                request = client.converse.call_args.kwargs
                allowed_uses = request["toolConfig"]["tools"][0]["toolSpec"][
                    "inputSchema"
                ]["json"]["properties"]["buildings"]["items"]["properties"][
                    "building_use"
                ]["enum"]
                self.assertIn(building_use, allowed_uses)
                self.assertIn(
                    "never infer denomination", request["system"][0]["text"]
                )

    def test_rooftop_analysis_is_separate_and_requires_human_review(self):
        service, client = self.service(rooftop_response())
        result = service.analyze_rooftop_image(image_bytes(), "image/jpeg")
        self.assertEqual(result["observation"]["solar_status"], "visible")
        self.assertEqual(result["observation_type"], "ai_authorized_imagery_suggestion")
        self.assertTrue(result["human_review_required"])
        request = client.converse.call_args.kwargs
        self.assertLessEqual(request["inferenceConfig"]["maxTokens"], 700)
        self.assertIn("non-Google", request["system"][0]["text"])
        self.assertNotIn("capacity", result["observation"])

    def test_rooftop_not_visible_clears_panel_estimates(self):
        service, _ = self.service(rooftop_response("not_visible"))
        result = service.analyze_rooftop_image(image_bytes(), "image/jpeg")
        self.assertIsNone(result["observation"]["approximate_visible_panel_count"])
        self.assertIsNone(result["observation"]["approximate_coverage_percent"])


if __name__ == "__main__":
    unittest.main()
