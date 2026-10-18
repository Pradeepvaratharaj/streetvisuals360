import hashlib
import importlib.util
import io
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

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
from schemas.urban_asset_analysis import (
    AuthorizedImage,
    AuthorizedImageRequest,
    ImageryAuthorization,
)
from services.authorized_imagery_service import (
    GOOGLE_STATIC_PROVIDER,
    AuthorizedImageryAdapter,
    ImageryAuthorizationError,
    ImageryQuotaExceededError,
    SafeTestImageryAdapter,
)
from services.urban_asset_inference_service import (
    EXPECTED_CLASSES,
    InferenceAccessError,
    InferenceBusyError,
    InferenceInputError,
    ModelArtifactError,
    UrbanAssetInferenceService,
    UrbanAssetInferenceSettings,
    infer_single_authorized_image,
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


class EmptyFakeModel(FakeModel):
    def predict(self, **kwargs):
        self.predict_kwargs = kwargs
        return [SimpleNamespace(boxes=None)]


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

    def test_dustbin_requires_strictly_above_ninety_percent(self):
        service, model = self.service()
        scores = [0.89, 0.90, 0.90000001, 0.900001, 0.95, 0.4, 0.4, 0.4, 0.4]
        classes = [3, 3, 3, 3, 3, 0, 1, 2, 4]
        model.predict = Mock(return_value=[SimpleNamespace(boxes=SimpleNamespace(
            xyxy=FakeTensor([[10, 5, 60, 25] for _ in scores]),
            conf=FakeTensor(scores),
            cls=FakeTensor(classes),
        ))])
        result = service.infer(png_bytes(), "image/png", 0.25)
        self.assertEqual(
            [(item["class_id"], item["confidence"]) for item in result["detections"]],
            [(3, 0.900001), (3, 0.95), (0, 0.4), (1, 0.4), (2, 0.4), (4, 0.4)],
        )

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

    def authorized_fixture(self, **image_changes):
        provider = "independent_test_fixture"
        reference = "INDEPENDENT-LICENSE-1"
        request = AuthorizedImageRequest(
            job_id=1,
            source_provider=provider,
            source_image_identifier="licensed-image-1",
            view_identifier="licensed-view-1",
            camera_location={"latitude": 11.03, "longitude": 76.98},
            heading=90,
            pitch=0,
            field_of_view=90,
            width=100,
            height=50,
            configuration_version="licensed-test-v1",
            authorization_reference=reference,
        )
        values = {
            "pixels": png_bytes(),
            "content_type": "image/png",
            "source_provider": provider,
            "source_image_identifier": "licensed-image-1",
            "view_identifier": "licensed-view-1",
            "evidence_source_type": "other",
            "camera_location": request.camera_location,
            "heading": 90,
            "pitch": 0,
            "field_of_view": 90,
            "width": 100,
            "height": 50,
            "authorization": ImageryAuthorization(
                reference=reference,
                source_provider=provider,
                access_mechanism="in-memory independently licensed fixture",
                permits_pixel_access=True,
                permits_custom_model_processing=True,
                permits_study_area_processing=True,
                permits_derived_observation_retention=True,
                permits_output_metadata_storage=True,
                permits_batch_processing=True,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            ),
            "source_metadata": {
                "test_fixture": True,
                "provenance_type": "independently_licensed",
                "provenance_reference": "dataset-owner-confirmation",
                "configuration_version": "licensed-test-v1",
            },
        }
        values.update(image_changes)
        image = AuthorizedImage(**values)
        adapter = SafeTestImageryAdapter(
            {(request.source_image_identifier, request.view_identifier): image}
        )
        return request, image, adapter

    def test_single_authorized_image_preserves_provenance_without_persistence(self):
        service, _ = self.service()
        request, image, adapter = self.authorized_fixture()
        result = infer_single_authorized_image(
            request,
            adapter,
            service,
            confidence_threshold=0.4,
        )
        self.assertFalse(result["persisted"])
        self.assertEqual(result["source_type"], "authorized_image")
        self.assertEqual(result["image"]["width"], image.width)
        self.assertEqual(result["image"]["height"], image.height)
        self.assertEqual(
            result["provenance"]["authorization_reference"],
            request.authorization_reference,
        )
        self.assertEqual(
            result["provenance"]["source_image_identifier"],
            request.source_image_identifier,
        )
        self.assertEqual(result["detections"][0]["model_class"], "street_light")
        self.assertEqual(adapter.fetch_count, 1)

    def test_single_authorized_image_rejects_provenance_mismatch(self):
        service, model = self.service()
        request, _, adapter = self.authorized_fixture(heading=180)
        with self.assertRaises(ImageryAuthorizationError):
            infer_single_authorized_image(request, adapter, service)
        self.assertFalse(hasattr(model, "predict_kwargs"))

    def test_single_mocked_google_panorama_preserves_viewpoint_provenance(self):
        service, _ = self.service()
        request = AuthorizedImageRequest(
            job_id=7,
            source_provider=GOOGLE_STATIC_PROVIDER,
            source_image_identifier="mock-panorama-1",
            view_identifier="heading-90-pitch-0-fov-90",
            camera_location={"latitude": 11.03, "longitude": 76.98},
            heading=90,
            pitch=0,
            field_of_view=90,
            width=100,
            height=50,
            configuration_version="mock-google-view-v1",
            authorization_reference="MOCK-GOOGLE-AUTHORIZATION",
        )
        image = AuthorizedImage(
            pixels=png_bytes(),
            content_type="image/png",
            source_provider=GOOGLE_STATIC_PROVIDER,
            source_image_identifier="mock-panorama-1",
            view_identifier="heading-90-pitch-0-fov-90",
            evidence_source_type="streetview",
            panorama_id="mock-panorama-1",
            camera_location=request.camera_location,
            heading=90,
            pitch=0,
            field_of_view=90,
            width=100,
            height=50,
            authorization=ImageryAuthorization(
                reference="MOCK-GOOGLE-AUTHORIZATION",
                source_provider=GOOGLE_STATIC_PROVIDER,
                access_mechanism="mocked adapter; no network request",
                permits_pixel_access=True,
                permits_custom_model_processing=True,
                permits_study_area_processing=True,
                permits_derived_observation_retention=True,
                permits_output_metadata_storage=True,
                permits_batch_processing=True,
            ),
            source_metadata={"mocked": True, "retain_pixels": False},
        )
        adapter = Mock(spec=AuthorizedImageryAdapter)
        adapter.fetch.return_value = image

        result = infer_single_authorized_image(request, adapter, service)

        adapter.fetch.assert_called_once_with(request, timeout_seconds=30.0)
        self.assertFalse(result["persisted"])
        self.assertEqual(result["provenance"]["panorama_id"], "mock-panorama-1")
        self.assertEqual(
            result["provenance"]["source_provider"], GOOGLE_STATIC_PROVIDER
        )
        self.assertEqual(result["image"]["width"], 100)
        self.assertEqual(result["image"]["height"], 50)

    def test_single_authorized_image_allows_zero_detections(self):
        artifact = b"trusted-model"
        service = UrbanAssetInferenceService(
            self.settings(artifact),
            s3_client_factory=lambda: FakeS3Client(artifact),
            model_factory=lambda path: EmptyFakeModel(),
        )
        request, _, adapter = self.authorized_fixture()

        result = infer_single_authorized_image(request, adapter, service)

        self.assertEqual(result["detections"], [])
        self.assertFalse(result["persisted"])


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

    def test_authorized_endpoint_uses_adapter_and_returns_provenance(self):
        provider = "independent_test_fixture"
        reference = "INDEPENDENT-LICENSE-1"
        request_payload = {
            "job_id": 1,
            "source_provider": provider,
            "source_image_identifier": "fixture-1",
            "view_identifier": "view-1",
            "camera_location": {"latitude": 11.03, "longitude": 76.98},
            "heading": 90,
            "pitch": 0,
            "field_of_view": 90,
            "width": 100,
            "height": 50,
            "configuration_version": "fixture-v1",
            "authorization_reference": reference,
        }
        image = AuthorizedImage(
            pixels=png_bytes(),
            content_type="image/png",
            source_provider=provider,
            source_image_identifier="fixture-1",
            view_identifier="view-1",
            evidence_source_type="other",
            camera_location=request_payload["camera_location"],
            heading=90,
            pitch=0,
            field_of_view=90,
            width=100,
            height=50,
            authorization=ImageryAuthorization(
                reference=reference,
                source_provider=provider,
                access_mechanism="in-memory independently licensed fixture",
                permits_pixel_access=True,
                permits_custom_model_processing=True,
                permits_study_area_processing=True,
                permits_derived_observation_retention=True,
                permits_output_metadata_storage=True,
                permits_batch_processing=True,
            ),
            source_metadata={
                "test_fixture": True,
                "provenance_type": "independently_licensed",
                "provenance_reference": "dataset-owner-confirmation",
                "configuration_version": "fixture-v1",
            },
        )
        adapter = SafeTestImageryAdapter({("fixture-1", "view-1"): image})
        service = SimpleNamespace(infer=lambda *args: self.fake_result())
        with (
            patch("routers.intelligence.inference_is_enabled", return_value=True),
            patch("routers.intelligence.authorize_inference_request"),
            patch(
                "routers.intelligence.get_urban_asset_inference_service",
                return_value=service,
            ),
            patch(
                "routers.intelligence.get_single_image_authorized_adapter",
                return_value=adapter,
            ),
        ):
            response = self.client.post(
                "/intelligence/urban-assets/infer-authorized",
                headers={"X-Urban-Asset-Inference-Key": "test-token"},
                json=request_payload,
            )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertFalse(payload["persisted"])
        self.assertEqual(payload["source_type"], "authorized_image")
        self.assertEqual(payload["provenance"]["source_provider"], provider)
        self.assertEqual(adapter.fetch_count, 1)

    def test_authorized_endpoint_reports_quota_exhaustion_before_inference(self):
        adapter = Mock(spec=AuthorizedImageryAdapter)
        adapter.fetch.side_effect = ImageryQuotaExceededError(
            "Imagery authorization quota is exhausted"
        )
        service = SimpleNamespace(infer=Mock())
        payload = {
            "job_id": 11,
            "source_provider": GOOGLE_STATIC_PROVIDER,
            "source_image_identifier": "mock-panorama-quota",
            "view_identifier": "heading-0-pitch-0-fov-90",
            "camera_location": {"latitude": 11.03, "longitude": 76.98},
            "heading": 0,
            "pitch": 0,
            "field_of_view": 90,
            "width": 100,
            "height": 50,
            "configuration_version": "mock-google-view-v1",
            "authorization_reference": "MOCK-GOOGLE-AUTHORIZATION",
        }
        with (
            patch("routers.intelligence.inference_is_enabled", return_value=True),
            patch("routers.intelligence.authorize_inference_request"),
            patch(
                "routers.intelligence.get_urban_asset_inference_service",
                return_value=service,
            ),
            patch(
                "routers.intelligence.get_single_image_authorized_adapter",
                return_value=adapter,
            ),
        ):
            response = self.client.post(
                "/intelligence/urban-assets/infer-authorized",
                headers={"X-Urban-Asset-Inference-Key": "test-token"},
                json=payload,
            )

        self.assertEqual(response.status_code, 403, response.text)
        self.assertIn("quota is exhausted", response.json()["detail"])
        service.infer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
