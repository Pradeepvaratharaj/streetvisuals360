import io
import unittest
from unittest.mock import Mock

from PIL import Image

from services.nova_lite_inference_service import (
    NOVA_LITE_MODEL_ID_DEFAULT,
    NovaLiteInferenceService,
    NovaLiteSettings,
)
from services.urban_asset_inference_service import InferenceInputError, UrbanAssetInferenceError


def image_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (200, 100), color="white").save(buffer, format="JPEG")
    return buffer.getvalue()


def response(detections=None):
    return {
        "stopReason": "tool_use",
        "output": {
            "message": {
                "content": [{
                    "toolUse": {
                        "name": "report_asset_detections",
                        "input": {
                            "detections": detections if detections is not None else [{
                                "asset_type": "road_sign",
                                "confidence": 0.96,
                                "bbox_1000": {"x1": 100, "y1": 200, "x2": 400, "y2": 800},
                            }],
                        },
                    },
                }],
            },
        },
        "usage": {"inputTokens": 230, "outputTokens": 42},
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
            ["road_sign", "electric_pole", "street_light", "dustbin", "street_board"],
        )

    def test_skips_low_confidence_and_applies_existing_dustbin_threshold(self):
        service, _ = self.service(response([
            {"asset_type": "road_sign", "confidence": 0.2,
             "bbox_1000": {"x1": 0, "y1": 0, "x2": 100, "y2": 100}},
            {"asset_type": "dustbin", "confidence": 0.9,
             "bbox_1000": {"x1": 0, "y1": 0, "x2": 100, "y2": 100}},
        ]))
        result = service.infer(image_bytes(), "image/jpeg", 0.25)
        self.assertEqual(result["detections"], [])

    def test_rejects_unsupported_class_and_invalid_box(self):
        unsupported, _ = self.service(response([{
            "asset_type": "vehicle", "confidence": 0.9,
            "bbox_1000": {"x1": 0, "y1": 0, "x2": 100, "y2": 100},
        }]))
        with self.assertRaisesRegex(UrbanAssetInferenceError, "unsupported asset class"):
            unsupported.infer(image_bytes(), "image/jpeg")

        invalid_box, _ = self.service(response([{
            "asset_type": "road_sign", "confidence": 0.9,
            "bbox_1000": {"x1": 300, "y1": 0, "x2": 100, "y2": 100},
        }]))
        with self.assertRaisesRegex(UrbanAssetInferenceError, "bounding box is empty"):
            invalid_box.infer(image_bytes(), "image/jpeg")

    def test_rejects_non_image_and_non_tool_model_output(self):
        service, _ = self.service()
        with self.assertRaises(InferenceInputError):
            service.infer(b"not an image", "image/jpeg")

        malformed, _ = self.service({"stopReason": "end_turn", "output": {"message": {"content": []}}})
        with self.assertRaisesRegex(UrbanAssetInferenceError, "no valid structured detections"):
            malformed.infer(image_bytes(), "image/jpeg")


if __name__ == "__main__":
    unittest.main()
