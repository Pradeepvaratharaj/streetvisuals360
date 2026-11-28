import io
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock

from PIL import Image

from services.nova_lite_inference_service import NovaLiteInferenceService, NovaLiteSettings
from services.urban_asset_inference_service import UrbanAssetInferenceError
from services.urban_visual_analysis_service import (
    analyze_urban_visual_image,
    list_urban_visual_analysis,
    update_urban_visual_maintenance,
)


def image_bytes():
    output = io.BytesIO()
    Image.new("RGB", (200, 100), "white").save(output, "JPEG")
    return output.getvalue()


def finding(**overrides):
    return {
        "category": "road_condition",
        "feature": "road_surface",
        "status": "damaged",
        "description": "Visible pothole",
        "recommendation": "",
        "confidence": 0.9,
        "bbox_1000": [100, 500, 300, 800],
        **overrides,
    }


def service(payload, *, stop_reason="tool_use"):
    client = Mock()
    client.converse.return_value = {
        "stopReason": stop_reason,
        "output": {"message": {"content": [{"toolUse": {
            "name": "report_urban_visual_analysis", "input": payload,
        }}]}},
        "usage": {"inputTokens": 100, "outputTokens": 50},
    }
    nova = NovaLiteInferenceService(
        NovaLiteSettings("ap-south-1", None, "test-model", 100),
        client_factory=lambda *_: client,
    )
    return nova, client


class UrbanVisualAnalysisTests(unittest.TestCase):
    def test_list_views_returns_associated_and_missing_road_ids(self):
        cursor = Mock()
        cursor.fetchall.side_effect = [
            [(7,)],
            [
                (10, "pano1", 0, 0, 90, 1, 2, {}, "640", "640", 0, False, 123, "Gandhi Nagar Main Road"),
                (11, "pano2", 0, 0, 90, 1, 2, {}, "640", "640", 0, False, None, None),
            ],
            [(7, 42, "10", {"category": "infrastructure_condition", "feature": "electric_pole",
                            "status": "damaged"}, "in_progress", "Field visit scheduled",
              datetime(2026, 11, 19, tzinfo=timezone.utc))],
        ]
        connection = Mock()
        connection.cursor.return_value.__enter__ = Mock(return_value=cursor)
        connection.cursor.return_value.__exit__ = Mock(return_value=False)
        factory = Mock()
        factory.return_value.__enter__ = Mock(return_value=connection)
        factory.return_value.__exit__ = Mock(return_value=False)
        result = list_urban_visual_analysis(connection_factory=factory)
        self.assertEqual([view["road_id"] for view in result["views"]], [123, None])
        self.assertEqual(
            [view["street_name"] for view in result["views"]],
            ["Gandhi Nagar Main Road", None],
        )
        self.assertEqual(result["views"][0]["findings"][0]["run_id"], 7)
        self.assertEqual(result["views"][0]["findings"][0]["maintenance_status"], "in_progress")
        self.assertIn("job.road_id", cursor.execute.call_args_list[1].args[0])
        self.assertIn(
            "nova-lite-combined-urban-building-visual-v4",
            cursor.execute.call_args_list[0].args[1][0],
        )

    def test_maintenance_update_is_scoped_to_a_saved_condition_finding(self):
        cursor = Mock()
        cursor.fetchone.return_value = (
            42, "rectified", "Repaired during field visit",
            datetime(2026, 11, 19, tzinfo=timezone.utc),
        )
        connection = Mock()
        cursor_context = Mock()
        cursor_context.__enter__ = Mock(return_value=cursor)
        cursor_context.__exit__ = Mock(return_value=False)
        connection.cursor.return_value = cursor_context
        factory = Mock()
        connection_context = Mock()
        connection_context.__enter__ = Mock(return_value=connection)
        connection_context.__exit__ = Mock(return_value=False)
        factory.return_value = connection_context

        result = update_urban_visual_maintenance(
            7, 42, "rectified", "Repaired during field visit", "reviewer",
            connection_factory=factory,
        )

        self.assertEqual(result["observation_id"], 42)
        self.assertEqual(result["maintenance_status"], "rectified")
        query = cursor.execute.call_args.args[0]
        self.assertIn("observation.run_id=%s", query)
        self.assertIn("urban.attributes->>'category'='infrastructure_condition'", query)

    def test_maintenance_update_rejects_an_observation_outside_its_run(self):
        cursor = Mock()
        cursor.fetchone.return_value = None
        connection = Mock()
        cursor_context = Mock()
        cursor_context.__enter__ = Mock(return_value=cursor)
        cursor_context.__exit__ = Mock(return_value=False)
        connection.cursor.return_value = cursor_context
        factory = Mock()
        connection_context = Mock()
        connection_context.__enter__ = Mock(return_value=connection)
        connection_context.__exit__ = Mock(return_value=False)
        factory.return_value = connection_context

        with self.assertRaisesRegex(ValueError, "not found in this run"):
            update_urban_visual_maintenance(
                7, 42, "rectified", "", "reviewer", connection_factory=factory,
            )

    def test_one_call_records_boxed_damage_and_image_provenance(self):
        payload = {
            "road": {"status": "damaged", "material": "asphalt", "evidence": "pothole"},
            "findings": [finding()],
        }
        nova, client = service(payload)
        result = analyze_urban_visual_image(nova, image_bytes(), "image/jpeg", road_forward=True)
        client.converse.assert_called_once()
        self.assertEqual(result["analysis"], payload)
        self.assertEqual((result["image_width"], result["image_height"]), (200, 100))
        self.assertEqual(len(result["image_sha256"]), 64)
        self.assertEqual(client.converse.call_args.kwargs["inferenceConfig"]["maxTokens"], 3000)

    def test_side_views_cannot_produce_road_assessments(self):
        payload = {
            "road": {"status": "good", "material": "asphalt", "evidence": "clear road"},
            "findings": [],
        }
        result = analyze_urban_visual_image(service(payload)[0], image_bytes(), "image/jpeg", road_forward=False)
        self.assertEqual(result["analysis"]["road"]["status"], "unknown")
        self.assertTrue(result["road_assessment_rejected"])

    def test_unknown_road_and_image_scoped_gap_are_preserved(self):
        payload = {
            "road": {"status": "unknown", "material": "unknown", "evidence": ""},
            "findings": [finding(
                category="infrastructure_gap", feature="street_light",
                status="not_visible", description="No streetlight in this view",
                bbox_1000=[],
            )],
        }
        result = analyze_urban_visual_image(service(payload)[0], image_bytes(), "image/jpeg", road_forward=False)
        self.assertEqual(result["analysis"]["findings"][0]["status"], "not_visible")

    def test_infrastructure_condition_is_saved_as_maintenance_evidence(self):
        condition = finding(
            category="infrastructure_condition",
            feature="electric_pole",
            status="maintenance_required",
            description="Pole is visibly leaning toward the road",
            bbox_1000=[100, 100, 400, 900],
        )
        payload = {
            "road": {"status": "unknown", "material": "unknown", "evidence": ""},
            "findings": [condition],
        }
        result = analyze_urban_visual_image(
            service(payload)[0], image_bytes(), "image/jpeg", road_forward=False,
        )
        self.assertEqual(result["analysis"]["findings"][0]["category"], "infrastructure_condition")
        self.assertEqual(result["analysis"]["findings"][0]["status"], "maintenance_required")

    def test_same_detected_feature_and_box_is_not_saved_twice_for_different_statuses(self):
        first = finding(
            category="infrastructure_condition", feature="street_light",
            status="damaged", description="Broken lamp housing",
        )
        duplicate = {
            **first,
            "status": "maintenance_required",
            "description": "Lamp housing needs repair",
        }
        payload = {
            "road": {"status": "unknown", "material": "unknown", "evidence": ""},
            "findings": [first, duplicate],
        }
        result = analyze_urban_visual_image(
            service(payload)[0], image_bytes(), "image/jpeg", road_forward=False,
        )
        self.assertEqual(len(result["analysis"]["findings"]), 1)
        self.assertEqual(result["rejected_finding_reasons"], {"duplicate": 1})

    def test_rejects_unsupported_or_malformed_evidence(self):
        invalid_findings = [
            finding(bbox_1000=[400, 500, 300, 800]),
            finding(feature="unsupported_feature"),
            finding(feature=[]),
            finding(status="suggestion", recommendation=""),
        ]
        for item in invalid_findings:
            payload = {
                "road": {"status": "unknown", "material": "unknown", "evidence": ""},
                "findings": [item],
            }
            with self.subTest(item=item):
                result = analyze_urban_visual_image(service(payload)[0], image_bytes(), "image/jpeg", road_forward=True)
                self.assertEqual(result["analysis"]["findings"], [])
                self.assertEqual(result["rejected_findings_count"], 1)

    def test_saves_valid_findings_and_counts_rejected_and_duplicate_evidence(self):
        valid = finding(category="accessibility", feature="footpath", status="visible")
        payload = {
            "road": {"status": "good", "material": "asphalt", "evidence": "smooth surface"},
            "findings": [valid, valid.copy(), finding(bbox_1000=[400, 500, 300, 800])],
        }
        result = analyze_urban_visual_image(service(payload)[0], image_bytes(), "image/jpeg", road_forward=True)
        self.assertEqual(len(result["analysis"]["findings"]), 1)
        self.assertEqual(result["rejected_findings_count"], 2)
        self.assertEqual(result["rejected_finding_reasons"], {"duplicate": 1, "invalid_box": 1})
        self.assertEqual(result["analysis"]["road"]["status"], "unknown")
        self.assertTrue(result["road_assessment_rejected"])

    def test_derives_category_from_unambiguous_feature(self):
        payload = {
            "road": {"status": "unknown", "material": "unknown", "evidence": ""},
            "findings": [finding(
                category="road_features", feature="footpath", status="visible",
                description="Visible footpath",
            )],
        }
        result = analyze_urban_visual_image(service(payload)[0], image_bytes(), "image/jpeg", road_forward=False)
        self.assertEqual(result["analysis"]["findings"][0]["category"], "accessibility")

    def test_rejects_truncated_response_and_unboxed_road_damage(self):
        payload = {
            "road": {"status": "damaged", "material": "asphalt", "evidence": "damage"},
            "findings": [],
        }
        result = analyze_urban_visual_image(service(payload)[0], image_bytes(), "image/jpeg", road_forward=True)
        self.assertEqual(result["analysis"]["road"]["status"], "unknown")
        self.assertTrue(result["road_assessment_rejected"])
        with self.assertRaises(UrbanAssetInferenceError):
            analyze_urban_visual_image(
                service(payload, stop_reason="max_tokens")[0],
                image_bytes(), "image/jpeg", road_forward=True,
            )

    def test_government_building_is_not_an_urban_visual_finding(self):
        payload = {
            "road": {"status": "unknown", "material": "unknown", "evidence": ""},
            "findings": [finding(
                category="infrastructure_gap", feature="government_building",
                status="visible", description="Sign says Government office",
            )],
        }
        result = analyze_urban_visual_image(
            service(payload)[0], image_bytes(), "image/jpeg", road_forward=False,
        )
        self.assertEqual(result["analysis"]["findings"], [])
        self.assertEqual(result["rejected_findings_count"], 1)


if __name__ == "__main__":
    unittest.main()
