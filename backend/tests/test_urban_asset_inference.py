import hashlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
try:
    from fastapi.testclient import TestClient
except (ImportError, RuntimeError):
    TestClient = None
try:
    from PIL import Image
except ImportError:
    Image = None

from routers.intelligence import router
from services.urban_asset_inference_service import (
    EXPECTED_CLASSES,
    InferenceAccessError,
    InferenceBusyError,
    InferenceInputError,
    ModelArtifactError,
    UrbanAssetInferenceService,
    UrbanAssetInferenceSettings,
)


class FakeTensor:
    def __init__(self, values):
        self.values = values

    def cpu(self):
        return self

    def tolist(self):
        return self.values


class FakeBoxes:
    xyxy = FakeTensor([[10.0, 5.0, 60.0, 25.0]])
    conf = FakeTensor([0.9])
    cls = FakeTensor([2.0])


class FakeResult:
    boxes = FakeBoxes()


class FakeModel:
    names = EXPECTED_CLASSES

    def predict(self, **kwargs):
        self.predict_kwargs = kwargs
        return [FakeResult()]


class FakeS3Client:
    def __init__(self, payload: bytes):
        self.payload = payload

    def head_object(self, **kwargs):
        return {"ContentLength": len(self.payload)}

    def download_file(self, bucket, key, filename):
        Path(filename).write_bytes(self.payload)


def png_bytes(width=100, height=50):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color=(20, 40, 60)).save(
        buffer, format="PNG"
    )
    return buffer.getvalue()


INFERENCE_TEST_DEPENDENCIES_AVAILABLE = (
    Image is not None
    and TestClient is not None
    and importlib.util.find_spec("multipart") is not None
)


@unittest.skipUnless(
    INFERENCE_TEST_DEPENDENCIES_AVAILABLE,
    "Run inference tests from the isolated backend-ai-venv",
)
class UrbanAssetInferenceServiceTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temporary_directory.cleanup()

    def settings(self, artifact=b"trusted-model", **overrides):
        values = {
            "aws_region": "ap-south-1",
            "aws_profile": "farmwiseai",
            "bucket": "test-bucket",
            "model_key": "model/best.pt",
            "expected_sha256": hashlib.sha256(artifact).hexdigest(),
            "expected_size_bytes": len(artifact),
            "model_version": "yolo11m_v1",
            "cache_dir": Path(self.temporary_directory.name),
            "device": "cpu",
            "default_confidence": 0.25,
            "max_upload_bytes": 1_000_000,
            "max_image_width": 1000,
            "max_image_height": 1000,
            "max_image_pixels": 1_000_000,
            "concurrency": 1,
            "concurrency_timeout_seconds": 0.01,
        }
        values.update(overrides)
        return UrbanAssetInferenceSettings(**values)

    def service(self, artifact=b"trusted-model", **settings_overrides):
        model = FakeModel()
        service = UrbanAssetInferenceService(
            self.settings(artifact, **settings_overrides),
            s3_client_factory=lambda: FakeS3Client(artifact),
            model_factory=lambda path: model,
        )
        return service, model

    def test_downloads_verifies_and_caches_approved_artifact(self):
        artifact = b"approved-weights"
        service, _ = self.service(artifact)
        path = service.ensure_model_artifact()
        self.assertEqual(path.read_bytes(), artifact)
        self.assertEqual(path, service.ensure_model_artifact())

    def test_loads_model_only_once_per_process(self):
        artifact = b"approved-weights"
        load_count = 0

        def create_model(path):
            nonlocal load_count
            load_count += 1
            return FakeModel()

        service = UrbanAssetInferenceService(
            self.settings(artifact),
            s3_client_factory=lambda: FakeS3Client(artifact),
            model_factory=create_model,
        )
        first, _ = service.get_model()
        second, second_load_ms = service.get_model()
        self.assertIs(first, second)
        self.assertEqual(load_count, 1)
        self.assertEqual(second_load_ms, 0.0)

    def test_rejects_download_with_wrong_checksum(self):
        approved = b"approved-weights"
        service = UrbanAssetInferenceService(
            self.settings(approved),
            s3_client_factory=lambda: FakeS3Client(b"tampered-weights"),
            model_factory=lambda path: FakeModel(),
        )
        with self.assertRaises(ModelArtifactError):
            service.ensure_model_artifact()
        self.assertFalse(service.cached_model_path.exists())

    def test_inference_returns_expected_class_and_bounding_boxes(self):
        service, model = self.service()
        result = service.infer(png_bytes(), "image/png", 0.4)
        self.assertFalse(result["persisted"])
        self.assertEqual(result["source_type"], "independent_test")
        self.assertEqual(result["nms"], "yolo_builtin")
        self.assertEqual(result["detections"][0]["model_class"], "street_light")
        self.assertEqual(
            result["detections"][0]["bbox_normalized"],
            {"x1": 0.1, "y1": 0.1, "x2": 0.6, "y2": 0.5},
        )
        self.assertEqual(model.predict_kwargs["conf"], 0.4)
        self.assertFalse(model.predict_kwargs["save"])

    def test_rejects_mismatched_mime_and_excessive_dimensions(self):
        service, _ = self.service()
        with self.assertRaises(InferenceInputError):
            service.infer(png_bytes(), "image/jpeg")
        small_service, _ = self.service(max_image_width=20)
        with self.assertRaises(InferenceInputError):
            small_service.infer(png_bytes(), "image/png")

    def test_concurrency_limit_fails_fast(self):
        service, _ = self.service()
        service._inference_slots.acquire()
        try:
            with self.assertRaises(InferenceBusyError):
                service.infer(png_bytes(), "image/png")
        finally:
            service._inference_slots.release()


@unittest.skipUnless(
    INFERENCE_TEST_DEPENDENCIES_AVAILABLE,
    "Run inference tests from the isolated backend-ai-venv",
)
class UrbanAssetInferenceEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = FastAPI()
        app.include_router(router)
        cls.client = TestClient(app)

    @staticmethod
    def fake_result():
        return {
            "status": "success",
            "persisted": False,
            "source_type": "independent_test",
            "model": {
                "name": "yolo11m-urban-assets",
                "version": "yolo11m_v1",
                "artifact_sha256": "a" * 64,
                "device": "cpu",
            },
            "image": {
                "sha256": "b" * 64,
                "width": 100,
                "height": 50,
                "format": "PNG",
            },
            "confidence_threshold": 0.25,
            "nms": "yolo_builtin",
            "detections": [],
            "timings_ms": {
                "decode": 1.0,
                "model_load": 0.0,
                "inference": 2.0,
                "postprocess": 1.0,
                "total": 4.0,
            },
        }

    def test_feature_gate_blocks_endpoint(self):
        with patch("routers.intelligence.inference_is_enabled", return_value=False):
            response = self.client.post("/intelligence/urban-assets/infer")
        self.assertEqual(response.status_code, 503)

    def test_access_token_is_required(self):
        with (
            patch("routers.intelligence.inference_is_enabled", return_value=True),
            patch(
                "routers.intelligence.authorize_inference_request",
                side_effect=InferenceAccessError("denied"),
            ),
        ):
            response = self.client.post(
                "/intelligence/urban-assets/infer",
                headers={"X-Urban-Asset-Inference-Key": "wrong"},
            )
        self.assertEqual(response.status_code, 401)

    def test_independently_licensed_upload_returns_non_persisted_result(self):
        service = SimpleNamespace(
            settings=SimpleNamespace(max_upload_bytes=1_000_000),
            infer=lambda *args: self.fake_result(),
        )
        with (
            patch("routers.intelligence.inference_is_enabled", return_value=True),
            patch("routers.intelligence.authorize_inference_request"),
            patch(
                "routers.intelligence.get_urban_asset_inference_service",
                return_value=service,
            ),
        ):
            response = self.client.post(
                "/intelligence/urban-assets/infer",
                headers={"X-Urban-Asset-Inference-Key": "test-token"},
                data={
                    "source_type": "independent_test",
                    "license_reference": "Synthetic test fixture",
                },
                files={"image": ("test.png", png_bytes(), "image/png")},
            )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertFalse(payload["persisted"])
        self.assertEqual(payload["license_reference"], "Synthetic test fixture")


if __name__ == "__main__":
    unittest.main()
