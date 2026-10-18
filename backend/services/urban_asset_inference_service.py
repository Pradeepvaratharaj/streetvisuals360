import hashlib
import hmac
import io
import os
import re
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from schemas.urban_asset_analysis import AuthorizedImage, AuthorizedImageRequest
from services.authorized_imagery_service import (
    AuthorizedImageryAdapter,
    ImageryAuthorizationError,
    ImageryUnavailableError,
    validate_imagery_authorization,
)


EXPECTED_CLASSES = {
    0: "road_sign",
    1: "electric_pole",
    2: "street_light",
    3: "dustbin",
    4: "street_board",
}
ALLOWED_CONTENT_TYPES = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
}
TRUE_VALUES = {"1", "true", "yes", "on"}
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class UrbanAssetInferenceError(RuntimeError):
    pass


class InferenceDisabledError(UrbanAssetInferenceError):
    pass


class InferenceAccessError(UrbanAssetInferenceError):
    pass


class InferenceConfigurationError(UrbanAssetInferenceError):
    pass


class InferenceDependencyError(UrbanAssetInferenceError):
    pass


class ModelArtifactError(UrbanAssetInferenceError):
    pass


class InferenceInputError(UrbanAssetInferenceError):
    pass


class InferenceBusyError(UrbanAssetInferenceError):
    pass


def _positive_int(name: str, default: int) -> int:
    value = os.getenv(name, str(default))
    try:
        parsed = int(value)
    except ValueError as error:
        raise InferenceConfigurationError(f"{name} must be an integer") from error
    if parsed <= 0:
        raise InferenceConfigurationError(f"{name} must be greater than zero")
    return parsed


def _positive_float(name: str, default: float) -> float:
    value = os.getenv(name, str(default))
    try:
        parsed = float(value)
    except ValueError as error:
        raise InferenceConfigurationError(f"{name} must be a number") from error
    if parsed <= 0:
        raise InferenceConfigurationError(f"{name} must be greater than zero")
    return parsed


def inference_is_enabled() -> bool:
    return os.getenv("URBAN_ASSET_INFERENCE_ENABLED", "false").strip().lower() in TRUE_VALUES


def authorize_inference_request(provided_token: str | None) -> None:
    expected_token = os.getenv("URBAN_ASSET_INFERENCE_TOKEN", "")
    if not expected_token:
        raise InferenceConfigurationError("Inference access token is not configured")
    if not provided_token or not hmac.compare_digest(provided_token, expected_token):
        raise InferenceAccessError("Invalid inference access token")


@dataclass(frozen=True)
class UrbanAssetInferenceSettings:
    aws_region: str
    aws_profile: str | None
    bucket: str
    model_key: str
    expected_sha256: str
    expected_size_bytes: int
    model_version: str
    cache_dir: Path
    device: str
    default_confidence: float
    max_upload_bytes: int
    max_image_width: int
    max_image_height: int
    max_image_pixels: int
    concurrency: int
    concurrency_timeout_seconds: float

    @classmethod
    def from_environment(cls) -> "UrbanAssetInferenceSettings":
        required = {
            "aws_region": os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION"),
            "bucket": os.getenv("URBAN_ASSET_MODEL_BUCKET"),
            "model_key": os.getenv("URBAN_ASSET_MODEL_KEY"),
            "expected_sha256": os.getenv("URBAN_ASSET_MODEL_SHA256"),
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise InferenceConfigurationError(
                "Missing urban asset inference settings: " + ", ".join(missing)
            )
        expected_sha256 = str(required["expected_sha256"]).strip().lower()
        if not SHA256_PATTERN.fullmatch(expected_sha256):
            raise InferenceConfigurationError(
                "URBAN_ASSET_MODEL_SHA256 must be a lowercase or uppercase SHA-256 hex digest"
            )
        default_cache_root = Path(
            os.getenv("LOCALAPPDATA") or tempfile.gettempdir()
        ) / "StreetVisuals360" / "models"
        default_confidence = _positive_float("URBAN_ASSET_DEFAULT_CONFIDENCE", 0.25)
        if default_confidence > 1:
            raise InferenceConfigurationError(
                "URBAN_ASSET_DEFAULT_CONFIDENCE must not exceed 1"
            )
        return cls(
            aws_region=str(required["aws_region"]),
            aws_profile=os.getenv("AWS_PROFILE") or None,
            bucket=str(required["bucket"]),
            model_key=str(required["model_key"]),
            expected_sha256=expected_sha256,
            expected_size_bytes=_positive_int(
                "URBAN_ASSET_MODEL_SIZE_BYTES", 40_508_460
            ),
            model_version=os.getenv("URBAN_ASSET_MODEL_VERSION", "yolo11m_v1"),
            cache_dir=Path(
                os.getenv("URBAN_ASSET_MODEL_CACHE_DIR", str(default_cache_root))
            ),
            device=os.getenv("URBAN_ASSET_DEVICE", "cpu"),
            default_confidence=default_confidence,
            max_upload_bytes=_positive_int("URBAN_ASSET_MAX_UPLOAD_BYTES", 15_000_000),
            max_image_width=_positive_int("URBAN_ASSET_MAX_IMAGE_WIDTH", 12_000),
            max_image_height=_positive_int("URBAN_ASSET_MAX_IMAGE_HEIGHT", 12_000),
            max_image_pixels=_positive_int("URBAN_ASSET_MAX_IMAGE_PIXELS", 40_000_000),
            concurrency=_positive_int("URBAN_ASSET_INFERENCE_CONCURRENCY", 1),
            concurrency_timeout_seconds=_positive_float(
                "URBAN_ASSET_CONCURRENCY_TIMEOUT_SECONDS", 1.0
            ),
        )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file_handle:
        for chunk in iter(lambda: file_handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class UrbanAssetInferenceService:
    def __init__(
        self,
        settings: UrbanAssetInferenceSettings,
        *,
        s3_client_factory: Callable[[], Any] | None = None,
        model_factory: Callable[[Path], Any] | None = None,
    ):
        self.settings = settings
        self._s3_client_factory = s3_client_factory
        self._model_factory = model_factory
        self._model: Any | None = None
        self._model_lock = threading.Lock()
        self._inference_slots = threading.BoundedSemaphore(settings.concurrency)

    @property
    def cached_model_path(self) -> Path:
        return (
            self.settings.cache_dir
            / self.settings.model_version
            / self.settings.expected_sha256
            / "best.pt"
        )

    def _create_s3_client(self):
        if self._s3_client_factory is not None:
            return self._s3_client_factory()
        try:
            import boto3
        except ImportError as error:
            raise InferenceDependencyError("boto3 is not installed") from error
        session = boto3.Session(
            profile_name=self.settings.aws_profile,
            region_name=self.settings.aws_region,
        )
        return session.client("s3")

    def _cached_artifact_is_valid(self, path: Path) -> bool:
        return (
            path.is_file()
            and path.stat().st_size == self.settings.expected_size_bytes
            and _sha256_file(path) == self.settings.expected_sha256
        )

    def ensure_model_artifact(self) -> Path:
        destination = self.cached_model_path
        if self._cached_artifact_is_valid(destination):
            return destination
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(
            f".{destination.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        )
        try:
            client = self._create_s3_client()
            head = client.head_object(
                Bucket=self.settings.bucket,
                Key=self.settings.model_key,
                ChecksumMode="ENABLED",
            )
            if int(head.get("ContentLength", -1)) != self.settings.expected_size_bytes:
                raise ModelArtifactError("S3 model size does not match the approved artifact")
            client.download_file(
                self.settings.bucket,
                self.settings.model_key,
                str(temporary),
            )
            if temporary.stat().st_size != self.settings.expected_size_bytes:
                raise ModelArtifactError("Downloaded model size is invalid")
            if _sha256_file(temporary) != self.settings.expected_sha256:
                raise ModelArtifactError("Downloaded model checksum is invalid")
            os.replace(temporary, destination)
        except ModelArtifactError:
            raise
        except Exception as error:
            raise ModelArtifactError("Unable to retrieve the approved model artifact") from error
        finally:
            if temporary.exists():
                temporary.unlink()
        return destination

    @staticmethod
    def _normalise_model_names(names: Any) -> dict[int, str]:
        if isinstance(names, dict):
            return {int(key): str(value) for key, value in names.items()}
        if isinstance(names, (list, tuple)):
            return {index: str(value) for index, value in enumerate(names)}
        raise ModelArtifactError("The model does not expose a valid class mapping")

    def get_model(self) -> tuple[Any, float]:
        if self._model is not None:
            return self._model, 0.0
        with self._model_lock:
            if self._model is not None:
                return self._model, 0.0
            started = time.perf_counter()
            artifact_path = self.ensure_model_artifact()
            if self._model_factory is not None:
                model = self._model_factory(artifact_path)
            else:
                try:
                    from ultralytics import YOLO
                except ImportError as error:
                    raise InferenceDependencyError("Ultralytics is not installed") from error
                model = YOLO(str(artifact_path))
            if self._normalise_model_names(model.names) != EXPECTED_CLASSES:
                raise ModelArtifactError("Model classes do not match the approved class mapping")
            self._model = model
            return model, (time.perf_counter() - started) * 1000

    def _decode_image(self, image_bytes: bytes, content_type: str):
        expected_format = ALLOWED_CONTENT_TYPES.get(content_type.lower())
        if expected_format is None:
            raise InferenceInputError("Only JPEG, PNG, and WEBP images are accepted")
        if len(image_bytes) > self.settings.max_upload_bytes:
            raise InferenceInputError("Image exceeds the configured upload limit")
        try:
            from PIL import Image, UnidentifiedImageError
        except ImportError as error:
            raise InferenceDependencyError("Pillow is not installed") from error
        try:
            with Image.open(io.BytesIO(image_bytes)) as probe:
                image_format = (probe.format or "").upper()
                width, height = probe.size
                if image_format != expected_format:
                    raise InferenceInputError(
                        "Image content does not match its declared content type"
                    )
                if width <= 0 or height <= 0:
                    raise InferenceInputError("Image dimensions are invalid")
                if (
                    width > self.settings.max_image_width
                    or height > self.settings.max_image_height
                    or width * height > self.settings.max_image_pixels
                ):
                    raise InferenceInputError("Image dimensions exceed configured limits")
                probe.verify()
            with Image.open(io.BytesIO(image_bytes)) as source:
                image = source.convert("RGB").copy()
        except InferenceInputError:
            raise
        except (UnidentifiedImageError, OSError, ValueError) as error:
            raise InferenceInputError("Uploaded content is not a valid image") from error
        return image, image_format, width, height

    def infer(
        self,
        image_bytes: bytes,
        content_type: str,
        confidence_threshold: float | None = None,
    ) -> dict[str, Any]:
        total_started = time.perf_counter()
        threshold = (
            self.settings.default_confidence
            if confidence_threshold is None
            else confidence_threshold
        )
        if not 0 < threshold <= 1:
            raise InferenceInputError("Confidence threshold must be greater than 0 and at most 1")
        decode_started = time.perf_counter()
        image, image_format, width, height = self._decode_image(image_bytes, content_type)
        decode_ms = (time.perf_counter() - decode_started) * 1000
        model, model_load_ms = self.get_model()
        acquired = self._inference_slots.acquire(
            timeout=self.settings.concurrency_timeout_seconds
        )
        if not acquired:
            image.close()
            raise InferenceBusyError("The inference worker is busy")
        try:
            inference_started = time.perf_counter()
            predictions = model.predict(
                source=image,
                conf=threshold,
                device=self.settings.device,
                verbose=False,
                save=False,
            )
            inference_ms = (time.perf_counter() - inference_started) * 1000
        except UrbanAssetInferenceError:
            raise
        except Exception as error:
            raise UrbanAssetInferenceError("Model inference failed") from error
        finally:
            self._inference_slots.release()
            image.close()

        postprocess_started = time.perf_counter()
        detections: list[dict[str, Any]] = []
        if predictions:
            boxes = predictions[0].boxes
            if boxes is not None:
                coordinates = boxes.xyxy.cpu().tolist()
                confidences = boxes.conf.cpu().tolist()
                class_ids = boxes.cls.cpu().tolist()
                for raw_box, raw_confidence, raw_class_id in zip(
                    coordinates, confidences, class_ids, strict=True
                ):
                    class_id = int(raw_class_id)
                    model_class = EXPECTED_CLASSES.get(class_id)
                    if model_class is None:
                        raise ModelArtifactError("Inference returned an unknown model class")
                    confidence = round(float(raw_confidence), 6)
                    # Apply the strict dustbin threshold to the published score too.
                    if model_class == "dustbin" and confidence <= 0.90:
                        continue
                    x1, y1, x2, y2 = [float(value) for value in raw_box]
                    detections.append(
                        {
                            "class_id": class_id,
                            "model_class": model_class,
                            "confidence": confidence,
                            "bbox_pixels": {
                                "x1": round(x1, 3),
                                "y1": round(y1, 3),
                                "x2": round(x2, 3),
                                "y2": round(y2, 3),
                            },
                            "bbox_normalized": {
                                "x1": round(max(0.0, min(1.0, x1 / width)), 6),
                                "y1": round(max(0.0, min(1.0, y1 / height)), 6),
                                "x2": round(max(0.0, min(1.0, x2 / width)), 6),
                                "y2": round(max(0.0, min(1.0, y2 / height)), 6),
                            },
                        }
                    )
        postprocess_ms = (time.perf_counter() - postprocess_started) * 1000
        return {
            "status": "success",
            "persisted": False,
            "source_type": "independent_test",
            "model": {
                "name": "yolo11m-urban-assets",
                "version": self.settings.model_version,
                "artifact_sha256": self.settings.expected_sha256,
                "device": self.settings.device,
            },
            "image": {
                "sha256": hashlib.sha256(image_bytes).hexdigest(),
                "width": width,
                "height": height,
                "format": image_format,
            },
            "confidence_threshold": threshold,
            "nms": "yolo_builtin",
            "detections": detections,
            "timings_ms": {
                "decode": round(decode_ms, 3),
                "model_load": round(model_load_ms, 3),
                "inference": round(inference_ms, 3),
                "postprocess": round(postprocess_ms, 3),
                "total": round((time.perf_counter() - total_started) * 1000, 3),
            },
        }


def _validate_authorized_image_matches_request(
    request: AuthorizedImageRequest,
    image: AuthorizedImage,
) -> None:
    """Defend against an adapter returning pixels for a different logical view."""
    validate_imagery_authorization(
        image.authorization,
        expected_reference=request.authorization_reference,
        expected_provider=request.source_provider,
    )
    if (
        image.source_provider != request.source_provider
        or image.source_image_identifier != request.source_image_identifier
        or image.view_identifier != request.view_identifier
    ):
        raise ImageryAuthorizationError(
            "Authorized image provenance does not match the requested view"
        )
    if image.camera_location != request.camera_location:
        raise ImageryAuthorizationError(
            "Authorized image camera location does not match the request"
        )
    if (
        image.heading != request.heading
        or image.pitch != request.pitch
        or image.field_of_view != request.field_of_view
    ):
        raise ImageryAuthorizationError(
            "Authorized image orientation does not match the request"
        )
    if request.width is not None and image.width != request.width:
        raise ImageryUnavailableError(
            "Authorized image width does not match the request"
        )
    if request.height is not None and image.height != request.height:
        raise ImageryUnavailableError(
            "Authorized image height does not match the request"
        )


def infer_single_authorized_image(
    request: AuthorizedImageRequest,
    imagery_adapter: AuthorizedImageryAdapter,
    inference_service: UrbanAssetInferenceService,
    *,
    confidence_threshold: float | None = None,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Fetch and infer one authorized image without retaining pixels or results."""
    image = imagery_adapter.fetch(request, timeout_seconds=timeout_seconds)
    _validate_authorized_image_matches_request(request, image)
    result = inference_service.infer(
        image.pixels,
        image.content_type,
        confidence_threshold,
    )
    if (
        result["image"]["width"] != image.width
        or result["image"]["height"] != image.height
    ):
        raise InferenceInputError(
            "Decoded image dimensions do not match authorized provenance"
        )
    result["source_type"] = "authorized_image"
    result["provenance"] = {
        "source_provider": image.source_provider,
        "source_image_identifier": image.source_image_identifier,
        "view_identifier": image.view_identifier,
        "evidence_source_type": image.evidence_source_type,
        "panorama_id": image.panorama_id,
        "authorization_reference": image.authorization.reference,
        "camera_latitude": image.camera_location.latitude,
        "camera_longitude": image.camera_location.longitude,
        "heading": image.heading,
        "pitch": image.pitch,
        "field_of_view": image.field_of_view,
        "captured_at": image.captured_at,
    }
    return result


_service: UrbanAssetInferenceService | None = None
_service_lock = threading.Lock()


def get_urban_asset_inference_service() -> UrbanAssetInferenceService:
    global _service
    if _service is not None:
        return _service
    with _service_lock:
        if _service is None:
            if not inference_is_enabled():
                raise InferenceDisabledError("Urban asset inference is disabled")
            _service = UrbanAssetInferenceService(
                UrbanAssetInferenceSettings.from_environment()
            )
    return _service


def reset_urban_asset_inference_service() -> None:
    global _service
    with _service_lock:
        _service = None
