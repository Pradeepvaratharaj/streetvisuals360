from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
from typing import Mapping
from urllib.parse import urlencode

from schemas.urban_asset_analysis import (
    AuthorizedImage,
    AuthorizedImageRequest,
    ImageryAuthorization,
)


class AuthorizedImageryError(RuntimeError):
    pass


class ImageryAuthorizationError(AuthorizedImageryError):
    pass


class ImageryUnavailableError(AuthorizedImageryError):
    """Permanent absence or unsupported source; the job should be skipped."""


class ImageryTemporaryError(AuthorizedImageryError):
    """Timeout, rate limit or transient provider failure; the job may be retried."""


GOOGLE_STATIC_PROVIDER = "google_street_view_static_api"
GOOGLE_STATIC_BASE_URL = "https://maps.googleapis.com/maps/api/streetview"
GOOGLE_STATIC_KEY_ENV = "GOOGLE_STREETVIEW_API_KEY"
GOOGLE_ADAPTER_ENABLED_ENV = "GOOGLE_STREETVIEW_STATIC_ADAPTER_ENABLED"
GOOGLE_AUTHORIZATION_RECORD_ENV = "GOOGLE_STREETVIEW_AI_AUTHORIZATION_RECORD"
SAFE_TEST_PROVIDERS = frozenset(
    {"synthetic_test_fixture", "independent_test_fixture"}
)
SUPPORTED_IMAGE_CONTENT_TYPES = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
}
TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


class AuthorizedImageryAdapter(ABC):
    @abstractmethod
    def fetch(
        self,
        request: AuthorizedImageRequest,
        *,
        timeout_seconds: float,
    ) -> AuthorizedImage:
        """Return pixels only through the provider's explicitly authorized interface."""


def validate_imagery_authorization(
    authorization: ImageryAuthorization,
    *,
    expected_reference: str,
    expected_provider: str | None = None,
    now: datetime | None = None,
) -> None:
    if authorization.reference != expected_reference:
        raise ImageryAuthorizationError("Authorization reference does not match the job")
    if expected_provider is not None and authorization.source_provider != expected_provider:
        raise ImageryAuthorizationError(
            "Authorization source provider does not match the requested imagery provider"
        )
    required_permissions = {
        "pixel_access": authorization.permits_pixel_access,
        "custom_model_processing": authorization.permits_custom_model_processing,
        "study_area_processing": authorization.permits_study_area_processing,
        "derived_observation_retention": (
            authorization.permits_derived_observation_retention
        ),
        "output_metadata_storage": authorization.permits_output_metadata_storage,
        "batch_processing": authorization.permits_batch_processing,
    }
    missing = sorted(name for name, permitted in required_permissions.items() if not permitted)
    if missing:
        raise ImageryAuthorizationError(
            "Imagery authorization is missing required permissions: " + ", ".join(missing)
        )
    current = now or datetime.now(timezone.utc)
    expiry = authorization.expires_at
    if expiry is not None:
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= current:
            raise ImageryAuthorizationError("Imagery authorization has expired")


class UnconfiguredAuthorizedImageryAdapter(AuthorizedImageryAdapter):
    def fetch(
        self,
        request: AuthorizedImageRequest,
        *,
        timeout_seconds: float,
    ) -> AuthorizedImage:
        del request, timeout_seconds
        raise ImageryUnavailableError(
            "No authorized imagery provider adapter has been configured"
        )


def _authorization_scope_is_documented(authorization: ImageryAuthorization) -> bool:
    restrictions = authorization.restrictions
    required = {
        "geographical_scope",
        "maximum_images",
        "processing_scope",
        "attribution_requirements",
        "usage_restrictions",
    }
    if not required.issubset(restrictions):
        return False
    maximum_images = restrictions.get("maximum_images")
    return (
        bool(restrictions.get("geographical_scope"))
        and isinstance(maximum_images, int)
        and not isinstance(maximum_images, bool)
        and maximum_images > 0
        and bool(restrictions.get("processing_scope"))
    )


def load_imagery_authorization_record(
    path: Path,
    *,
    expected_provider: str,
    expected_reference: str,
) -> ImageryAuthorization:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        authorization = ImageryAuthorization.model_validate(payload)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise ImageryAuthorizationError(
            "The imagery authorization record is missing or invalid"
        ) from error
    validate_imagery_authorization(
        authorization,
        expected_reference=expected_reference,
        expected_provider=expected_provider,
    )
    if not _authorization_scope_is_documented(authorization):
        raise ImageryAuthorizationError(
            "The imagery authorization record does not document volume, geography, "
            "processing, attribution, and usage restrictions"
        )
    return authorization


@dataclass(frozen=True)
class GoogleStreetViewAdapterSettings:
    enabled: bool = False
    api_key: str | None = field(default=None, repr=False)
    authorization_record_path: Path | None = None
    allow_image_retrieval: bool = False

    @classmethod
    def from_environment(cls) -> "GoogleStreetViewAdapterSettings":
        authorization_path = os.getenv(GOOGLE_AUTHORIZATION_RECORD_ENV, "").strip()
        return cls(
            enabled=(
                os.getenv(GOOGLE_ADAPTER_ENABLED_ENV, "false").strip().lower()
                in TRUE_VALUES
            ),
            api_key=os.getenv(GOOGLE_STATIC_KEY_ENV, "").strip() or None,
            authorization_record_path=(
                Path(authorization_path) if authorization_path else None
            ),
            # Stage 11B.6A intentionally has no network retrieval implementation.
            allow_image_retrieval=False,
        )

    @property
    def dedicated_key_configured(self) -> bool:
        return bool(self.api_key)


class GoogleStreetViewStaticApiAdapter(AuthorizedImageryAdapter):
    """Validated Google adapter shell; network retrieval is disabled in Stage 11B.6A."""

    def __init__(self, settings: GoogleStreetViewAdapterSettings | None = None):
        self.settings = settings or GoogleStreetViewAdapterSettings.from_environment()

    @staticmethod
    def _request_parameters(request: AuthorizedImageRequest) -> dict[str, str]:
        from services.streetview_static_preparation_service import (
            normalize_heading,
            normalize_identity_number,
            validate_static_request_parameters,
        )

        if request.width is None or request.height is None:
            raise ImageryUnavailableError(
                "Prepared Google views require explicit image dimensions"
            )
        validate_static_request_parameters(
            panorama_id=request.source_image_identifier,
            heading=request.heading,
            pitch=request.pitch,
            field_of_view=request.field_of_view,
            width=request.width,
            height=request.height,
        )
        return {
            "pano": request.source_image_identifier,
            "heading": normalize_identity_number(normalize_heading(request.heading)),
            "pitch": normalize_identity_number(request.pitch),
            "fov": normalize_identity_number(request.field_of_view),
            "size": f"{request.width}x{request.height}",
            "return_error_code": "true",
        }

    def _authorization(self, request: AuthorizedImageRequest) -> ImageryAuthorization:
        if request.source_provider != GOOGLE_STATIC_PROVIDER:
            raise ImageryAuthorizationError("Google adapter provider mismatch")
        if not self.settings.enabled:
            raise ImageryAuthorizationError("Google imagery adapter is disabled")
        path = self.settings.authorization_record_path
        if path is None:
            raise ImageryAuthorizationError(
                "Google imagery authorization evidence is not configured"
            )
        return load_imagery_authorization_record(
            path,
            expected_provider=GOOGLE_STATIC_PROVIDER,
            expected_reference=request.authorization_reference,
        )

    def build_request_url(self, request: AuthorizedImageRequest) -> str:
        self._authorization(request)
        if not self.settings.api_key:
            raise ImageryUnavailableError(
                f"Dedicated backend credential {GOOGLE_STATIC_KEY_ENV} is not configured"
            )
        parameters = self._request_parameters(request)
        parameters["key"] = self.settings.api_key
        return f"{GOOGLE_STATIC_BASE_URL}?{urlencode(parameters)}"

    def safe_request_preview(self, request: AuthorizedImageRequest) -> str:
        parameters = self._request_parameters(request)
        parameters["key"] = "REDACTED"
        return f"{GOOGLE_STATIC_BASE_URL}?{urlencode(parameters)}"

    def preflight(self, request: AuthorizedImageRequest) -> dict[str, object]:
        try:
            self._authorization(request)
            self.build_request_url(request)
        except (ImageryAuthorizationError, ImageryUnavailableError) as error:
            return {
                "status": "blocked",
                "reason": str(error),
                "request_made": False,
                "dedicated_key_configured": self.settings.dedicated_key_configured,
            }
        return {
            "status": "blocked",
            "reason": "Google image retrieval is disabled for Stage 11B.6A",
            "request_made": False,
            "dedicated_key_configured": True,
            "request_preview": self.safe_request_preview(request),
        }

    def fetch(
        self,
        request: AuthorizedImageRequest,
        *,
        timeout_seconds: float,
    ) -> AuthorizedImage:
        del timeout_seconds
        status = self.preflight(request)
        if status["status"] == "blocked":
            if "authorization" in str(status["reason"]).lower() or not self.settings.enabled:
                raise ImageryAuthorizationError(str(status["reason"]))
            raise ImageryUnavailableError(str(status["reason"]))
        raise ImageryUnavailableError(
            "Google image retrieval is disabled for Stage 11B.6A"
        )


def validate_image_payload(
    image: AuthorizedImage,
    *,
    max_bytes: int = 15_000_000,
    max_width: int = 12_000,
    max_height: int = 12_000,
    max_pixels: int = 40_000_000,
) -> None:
    expected_format = SUPPORTED_IMAGE_CONTENT_TYPES.get(image.content_type.lower())
    if expected_format is None:
        raise ImageryUnavailableError("Unsupported test image content type")
    if len(image.pixels) > max_bytes:
        raise ImageryUnavailableError("Test image exceeds the configured byte limit")
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as error:
        raise ImageryUnavailableError("Pillow is required for safe image validation") from error
    try:
        with Image.open(io.BytesIO(image.pixels)) as probe:
            actual_format = (probe.format or "").upper()
            width, height = probe.size
            if actual_format != expected_format:
                raise ImageryUnavailableError(
                    "Test image content does not match its declared content type"
                )
            if (width, height) != (image.width, image.height):
                raise ImageryUnavailableError("Test image dimensions do not match metadata")
            if (
                width <= 0
                or height <= 0
                or width > max_width
                or height > max_height
                or width * height > max_pixels
            ):
                raise ImageryUnavailableError("Test image dimensions exceed safe limits")
            probe.verify()
        with Image.open(io.BytesIO(image.pixels)) as orientation_probe:
            orientation = orientation_probe.getexif().get(274, 1)
            if orientation not in (None, 1):
                raise ImageryUnavailableError(
                    "Test images must be normalized to top-left orientation"
                )
    except ImageryUnavailableError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as error:
        raise ImageryUnavailableError("Test image data is corrupt or unsupported") from error


class SafeTestImageryAdapter(AuthorizedImageryAdapter):
    """In-memory adapter for synthetic or independently licensed test fixtures."""

    def __init__(self, images: Mapping[tuple[str, str], AuthorizedImage]):
        self._images = dict(images)
        self.fetch_count = 0

    def fetch(
        self,
        request: AuthorizedImageRequest,
        *,
        timeout_seconds: float,
    ) -> AuthorizedImage:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")
        if request.source_provider not in SAFE_TEST_PROVIDERS:
            raise ImageryAuthorizationError(
                "The safe test adapter accepts test-only providers"
            )
        key = (request.source_image_identifier, request.view_identifier)
        image = self._images.get(key)
        if image is None:
            raise ImageryUnavailableError("Authorized test fixture is unavailable")
        validate_imagery_authorization(
            image.authorization,
            expected_reference=request.authorization_reference,
            expected_provider=request.source_provider,
        )
        if image.source_provider != request.source_provider:
            raise ImageryAuthorizationError("Test fixture provider mismatch")
        metadata = image.source_metadata
        if (
            metadata.get("test_fixture") is not True
            or metadata.get("provenance_type")
            not in {"synthetic", "independently_licensed"}
            or not str(metadata.get("provenance_reference", "")).strip()
        ):
            raise ImageryAuthorizationError(
                "Test fixture provenance is incomplete or not approved"
            )
        if image.evidence_source_type != "other" or image.panorama_id is not None:
            raise ImageryAuthorizationError(
                "Test fixtures cannot be represented as Google Street View evidence"
            )
        if request.width is not None and image.width != request.width:
            raise ImageryUnavailableError("Test fixture width does not match the job")
        if request.height is not None and image.height != request.height:
            raise ImageryUnavailableError("Test fixture height does not match the job")
        if request.configuration_version is not None and (
            metadata.get("configuration_version") != request.configuration_version
        ):
            raise ImageryUnavailableError(
                "Test fixture configuration version does not match the job"
            )
        validate_image_payload(image)
        self.fetch_count += 1
        return image
