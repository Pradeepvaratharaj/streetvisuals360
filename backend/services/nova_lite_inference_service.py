import hashlib
import io
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from services.urban_asset_inference_service import (
    ALLOWED_CONTENT_TYPES,
    EXPECTED_CLASSES,
    InferenceConfigurationError,
    InferenceInputError,
    UrbanAssetInferenceError,
)


NOVA_LITE_MODEL_NAME = "nova-lite-urban-assets"
NOVA_LITE_PROVIDER = "amazon-bedrock"
NOVA_LITE_MODEL_ID_DEFAULT = "apac.amazon.nova-lite-v1:0"
NOVA_LITE_CONFIG_VERSION = "nova-lite-urban-assets-v1"
_CLASS_IDS = {asset_type: class_id for class_id, asset_type in EXPECTED_CLASSES.items()}


@dataclass(frozen=True)
class NovaLiteSettings:
    region: str
    profile: str | None
    model_id: str
    max_tokens: int

    @classmethod
    def from_environment(cls) -> "NovaLiteSettings":
        region = (os.getenv("NOVA_LITE_AWS_REGION") or os.getenv("AWS_REGION")
                  or os.getenv("AWS_DEFAULT_REGION") or "ap-south-1").strip()
        profile = os.getenv("NOVA_LITE_AWS_PROFILE") or os.getenv("AWS_PROFILE") or None
        model_id = os.getenv("NOVA_LITE_MODEL_ID", NOVA_LITE_MODEL_ID_DEFAULT).strip()
        try:
            max_tokens = int(os.getenv("NOVA_LITE_MAX_TOKENS", "1200"))
        except ValueError as error:
            raise InferenceConfigurationError("NOVA_LITE_MAX_TOKENS must be an integer") from error
        if not region or not model_id or max_tokens <= 0:
            raise InferenceConfigurationError("Nova Lite configuration is invalid")
        return cls(region, profile, model_id, max_tokens)


class NovaLiteInferenceService:
    def __init__(
        self,
        settings: NovaLiteSettings | None = None,
        *,
        client_factory: Callable[[str, str | None], Any] | None = None,
    ):
        self.settings = settings or NovaLiteSettings.from_environment()
        self._client_factory = client_factory
        self._client: Any | None = None

    def validate_configuration(self) -> None:
        self._get_client()

    def _get_client(self):
        if self._client is not None:
            return self._client
        if self._client_factory is not None:
            self._client = self._client_factory(
                self.settings.region, self.settings.profile
            )
            return self._client
        try:
            import boto3
            from botocore.config import Config
            from botocore.exceptions import BotoCoreError
        except ImportError as error:
            raise InferenceConfigurationError("boto3 is required for Nova Lite inference") from error

        try:
            session = boto3.Session(
                profile_name=self.settings.profile,
                region_name=self.settings.region,
            )
            if session.get_credentials() is None:
                raise InferenceConfigurationError("AWS credentials are unavailable for Nova Lite")
            self._client = session.client(
                "bedrock-runtime",
                config=Config(
                    connect_timeout=10,
                    read_timeout=120,
                    retries={"max_attempts": 5, "mode": "adaptive"},
                ),
            )
        except InferenceConfigurationError:
            raise
        except BotoCoreError as error:
            raise InferenceConfigurationError(
                "AWS credentials or Bedrock Runtime configuration are unavailable"
            ) from error
        return self._client

    @staticmethod
    def _tool_config() -> dict[str, Any]:
        coordinates = {
            "type": "integer",
            "minimum": 0,
            "maximum": 1000,
        }
        return {
            "tools": [{
                "toolSpec": {
                    "name": "report_asset_detections",
                    "description": (
                        "Return only clearly visible instances of the five allowed "
                        "urban-asset classes and their image bounding boxes."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["detections"],
                            "properties": {
                                "detections": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "additionalProperties": False,
                                        "required": [
                                            "asset_type", "confidence", "bbox_1000"
                                        ],
                                        "properties": {
                                            "asset_type": {
                                                "type": "string",
                                                "enum": list(_CLASS_IDS),
                                            },
                                            "confidence": {
                                                "type": "number",
                                                "minimum": 0,
                                                "maximum": 1,
                                            },
                                            "bbox_1000": {
                                                "type": "object",
                                                "additionalProperties": False,
                                                "required": ["x1", "y1", "x2", "y2"],
                                                "properties": {
                                                    "x1": coordinates,
                                                    "y1": coordinates,
                                                    "x2": coordinates,
                                                    "y2": coordinates,
                                                },
                                            },
                                        },
                                    },
                                },
                            },
                        },
                    },
                },
            }],
            "toolChoice": {"tool": {"name": "report_asset_detections"}},
        }

    def infer(
        self,
        image_bytes: bytes,
        content_type: str,
        confidence_threshold: float = 0.25,
    ) -> dict[str, Any]:
        if not 0 < confidence_threshold <= 1:
            raise InferenceInputError(
                "Confidence threshold must be greater than 0 and at most 1"
            )
        image_format = ALLOWED_CONTENT_TYPES.get(content_type.lower())
        if image_format not in {"JPEG", "PNG", "WEBP"}:
            raise InferenceInputError("Nova Lite accepts JPEG, PNG, or WEBP images")
        if not image_bytes:
            raise InferenceInputError("Image is empty")
        try:
            from PIL import Image, UnidentifiedImageError
        except ImportError as error:
            raise InferenceConfigurationError("Pillow is required for Nova Lite inference") from error
        try:
            with Image.open(io.BytesIO(image_bytes)) as image:
                if (image.format or "").upper() != image_format:
                    raise InferenceInputError(
                        "Image content does not match its declared content type"
                    )
                width, height = image.size
                if width <= 0 or height <= 0 or width * height > 40_000_000:
                    raise InferenceInputError("Image dimensions are invalid or too large")
                image.verify()
        except InferenceInputError:
            raise
        except (UnidentifiedImageError, OSError, ValueError) as error:
            raise InferenceInputError("Uploaded content is not a valid image") from error

        prompt = (
            "Inspect this street image and detect only these exact asset_type values: "
            "road_sign, electric_pole, street_light, dustbin, street_board. "
            "Do not return any other classes. Include each clearly visible instance "
            "once. Do not infer objects hidden or too unclear to identify. "
            "For each detection, give a confidence estimate from 0 to 1 and "
            "bbox_1000 as integer x1,y1,x2,y2 coordinates scaled from 0 to 1000, "
            "with (0,0) at the top-left. Tight boxes must enclose the visible asset. "
            "If none are clearly visible, return an empty detections array."
        )
        started = time.perf_counter()
        client = self._get_client()
        try:
            from botocore.exceptions import BotoCoreError, ClientError
        except ImportError as error:
            raise InferenceConfigurationError("boto3 is required for Nova Lite inference") from error
        try:
            response = client.converse(
                modelId=self.settings.model_id,
                messages=[{
                    "role": "user",
                    "content": [
                        {"text": prompt},
                        {
                            "image": {
                                "format": image_format.lower(),
                                "source": {"bytes": image_bytes},
                            },
                        },
                    ],
                }],
                toolConfig=self._tool_config(),
                inferenceConfig={
                    "maxTokens": self.settings.max_tokens,
                    "temperature": 0.1,
                },
            )
        except (BotoCoreError, ClientError) as error:
            raise UrbanAssetInferenceError("Nova Lite request failed") from error
        blocks = response.get("output", {}).get("message", {}).get("content", [])
        tool_calls = [block["toolUse"] for block in blocks if "toolUse" in block]
        if (response.get("stopReason") != "tool_use" or len(tool_calls) != 1
                or tool_calls[0].get("name") != "report_asset_detections"):
            raise UrbanAssetInferenceError("Nova Lite returned no valid structured detections")
        payload = tool_calls[0].get("input")
        if not isinstance(payload, dict) or set(payload) != {"detections"}:
            raise UrbanAssetInferenceError("Nova Lite returned an invalid detection payload")
        raw_detections = payload["detections"]
        if not isinstance(raw_detections, list):
            raise UrbanAssetInferenceError("Nova Lite detections must be a list")

        detections = []
        for item in raw_detections:
            if not isinstance(item, dict) or set(item) != {
                "asset_type", "confidence", "bbox_1000"
            }:
                raise UrbanAssetInferenceError("Nova Lite detection fields are invalid")
            asset_type = item["asset_type"]
            confidence = item["confidence"]
            box = item["bbox_1000"]
            if asset_type not in _CLASS_IDS:
                raise UrbanAssetInferenceError("Nova Lite returned an unsupported asset class")
            if (isinstance(confidence, bool) or not isinstance(confidence, (float, int))
                    or not 0 <= confidence <= 1):
                raise UrbanAssetInferenceError("Nova Lite confidence is invalid")
            if not isinstance(box, dict) or set(box) != {"x1", "y1", "x2", "y2"}:
                raise UrbanAssetInferenceError("Nova Lite bounding box fields are invalid")
            values = [box[key] for key in ("x1", "y1", "x2", "y2")]
            if any(isinstance(value, bool) or not isinstance(value, int)
                   or not 0 <= value <= 1000 for value in values):
                raise UrbanAssetInferenceError("Nova Lite bounding box coordinates are invalid")
            x1, y1, x2, y2 = values
            if not x1 < x2 or not y1 < y2:
                raise UrbanAssetInferenceError("Nova Lite bounding box is empty")
            confidence = float(confidence)
            if confidence < confidence_threshold:
                continue
            if asset_type == "dustbin" and confidence <= 0.90:
                continue
            bbox_normalized = {
                "x1": round(x1 / 1000, 6),
                "y1": round(y1 / 1000, 6),
                "x2": round(x2 / 1000, 6),
                "y2": round(y2 / 1000, 6),
            }
            detections.append({
                "class_id": _CLASS_IDS[asset_type],
                "model_class": asset_type,
                "confidence": round(confidence, 6),
                "bbox_pixels": {
                    "x1": round(x1 * width / 1000, 3),
                    "y1": round(y1 * height / 1000, 3),
                    "x2": round(x2 * width / 1000, 3),
                    "y2": round(y2 * height / 1000, 3),
                },
                "bbox_normalized": bbox_normalized,
            })

        metadata = response.get("usage", {})
        return {
            "status": "success",
            "persisted": False,
            "model": {
                "name": NOVA_LITE_MODEL_NAME,
                "version": self.settings.model_id,
                "provider": NOVA_LITE_PROVIDER,
                "artifact_sha256": None,
                "region": self.settings.region,
                "profile": self.settings.profile,
            },
            "image": {
                "sha256": hashlib.sha256(image_bytes).hexdigest(),
                "width": width,
                "height": height,
                "format": image_format,
            },
            "confidence_threshold": confidence_threshold,
            "detections": detections,
            "usage": {
                "input_tokens": metadata.get("inputTokens"),
                "output_tokens": metadata.get("outputTokens"),
            },
            "timings_ms": {
                "inference": round((time.perf_counter() - started) * 1000, 3),
            },
        }


_service: NovaLiteInferenceService | None = None
_service_lock = threading.Lock()


def get_nova_lite_inference_service() -> NovaLiteInferenceService:
    global _service
    if _service is not None:
        return _service
    with _service_lock:
        if _service is None:
            _service = NovaLiteInferenceService()
    return _service


def reset_nova_lite_inference_service() -> None:
    global _service
    with _service_lock:
        _service = None
