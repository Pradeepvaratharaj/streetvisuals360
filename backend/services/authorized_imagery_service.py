from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlencode

import httpx
import psycopg

from database import get_database_connection
from schemas.urban_asset_analysis import (
    AuthorizedImage,
    AuthorizedImageRequest,
    ImageryAuthorization,
)
from services.imagery_quota_service import (
    ImageryQuotaConflictError,
    ImageryQuotaError,
    ImageryQuotaExhaustedError,
    ImageryQuotaExpiredError,
    ImageryQuotaNotFoundError,
    ImageryRetrieval,
    get_quota_status,
    mark_retrieval_consumed,
    mark_retrieval_uncertain,
    register_authorization_quota,
    release_retrieval,
    reserve_image_request,
    ImageryPhysicalDuplicateError,
)
from services.study_area_service import STUDY_AREA_PATH


class AuthorizedImageryError(RuntimeError):
    pass


class ImageryAuthorizationError(AuthorizedImageryError):
    pass


class ImageryUnavailableError(AuthorizedImageryError):
    """Permanent absence or unsupported source; the job should be skipped."""


class ImageryTemporaryError(AuthorizedImageryError):
    """Timeout, rate limit or transient provider failure; the job may be retried."""


class ImageryQuotaExceededError(ImageryAuthorizationError):
    """The authorization has no unallocated imagery capacity."""


class ImageryDuplicateRetrievalError(ImageryAuthorizationError):
    """The logical retrieval already has an auditable lifecycle record."""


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
            allow_image_retrieval=(
                os.getenv(
                    "GOOGLE_STREETVIEW_STATIC_IMAGE_RETRIEVAL_ENABLED",
                    "false",
                ).strip().lower()
                in TRUE_VALUES
            ),
        )

    @property
    def dedicated_key_configured(self) -> bool:
        return bool(self.api_key)


class GoogleStreetViewStaticApiAdapter(AuthorizedImageryAdapter):
    """Retrieve Google Street View images only after explicit authorization checks."""

    def __init__(
        self,
        settings: GoogleStreetViewAdapterSettings | None = None,
        *,
        quota_connection_factory: Callable[[], Any] = get_database_connection,
        study_area_path: Path = STUDY_AREA_PATH,
    ):
        self.settings = settings or GoogleStreetViewAdapterSettings.from_environment()
        self.quota_connection_factory = quota_connection_factory
        self.study_area_path = study_area_path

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

    def require_image_retrieval_permission(
        self,
        request: AuthorizedImageRequest,
    ) -> ImageryAuthorization:
        authorization = self._authorization(request)
        if not self.settings.allow_image_retrieval:
            raise ImageryAuthorizationError(
                "Google Street View image retrieval is disabled."
            )
        if not self.settings.api_key:
            raise ImageryUnavailableError(
                f"{GOOGLE_STATIC_KEY_ENV} is not configured."
            )
        return authorization

    def _validate_retrieval_preconditions(
        self,
        request: AuthorizedImageRequest,
    ) -> tuple[ImageryAuthorization, dict[str, str]]:
        authorization = self.require_image_retrieval_permission(request)
        # Local import avoids a module cycle because scope errors intentionally
        # inherit the adapter's public ImageryAuthorizationError.
        from services.imagery_authorization_scope_service import (
            validate_imagery_authorization_scope,
        )

        validate_imagery_authorization_scope(
            request.camera_location,
            authorization,
            study_area_path=self.study_area_path,
        )
        return authorization, self._request_parameters(request)

    def _reserve_retrieval(
        self,
        request: AuthorizedImageRequest,
        authorization: ImageryAuthorization,
    ) -> ImageryRetrieval:
        maximum_images = authorization.restrictions.get("maximum_images")
        if (
            isinstance(maximum_images, bool)
            or not isinstance(maximum_images, int)
            or maximum_images <= 0
        ):
            raise ImageryAuthorizationError(
                "Imagery authorization maximum_images must be a positive integer"
            )
        expiry = authorization.expires_at
        if expiry is not None and expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        try:
            try:
                quota = get_quota_status(
                    request.source_provider,
                    authorization.reference,
                    connection_factory=self.quota_connection_factory,
                )
            except ImageryQuotaNotFoundError:
                register_authorization_quota(
                    request.source_provider,
                    authorization.reference,
                    maximum_images,
                    expiry,
                    connection_factory=self.quota_connection_factory,
                )
            else:
                if (
                    quota.maximum_image_count > maximum_images
                    or quota.authorization_expires_at != expiry
                ):
                    register_authorization_quota(
                        request.source_provider,
                        authorization.reference,
                        maximum_images,
                        expiry,
                        connection_factory=self.quota_connection_factory,
                    )
            retrieval, created = reserve_image_request(
                request.source_provider,
                authorization.reference,
                request.source_image_identifier,
                request.view_identifier,
                analysis_job_id=request.job_id,
                require_fresh_physical_view=request.require_fresh_physical_view,
                require_fresh_panorama=request.require_fresh_panorama,
                connection_factory=self.quota_connection_factory,
            )
        except ImageryPhysicalDuplicateError as error:
            raise ImageryDuplicateRetrievalError(
                "A matching physical view is already recorded"
            ) from error
        except ImageryQuotaExhaustedError as error:
            raise ImageryQuotaExceededError(
                "Imagery authorization quota is exhausted"
            ) from error
        except ImageryQuotaExpiredError as error:
            raise ImageryAuthorizationError(
                "Imagery authorization quota has expired"
            ) from error
        except ImageryQuotaConflictError as error:
            raise ImageryAuthorizationError(
                "Imagery authorization conflicts with its registered quota"
            ) from error
        except ImageryQuotaError as error:
            raise ImageryTemporaryError("Imagery quota reservation failed") from error
        except (psycopg.Error, OSError) as error:
            raise ImageryTemporaryError("Imagery quota service is unavailable") from error
        if not created:
            raise ImageryDuplicateRetrievalError(
                "Imagery retrieval already exists with status "
                f"{retrieval.retrieval_status}; another HTTP request is not permitted"
            )
        return retrieval

    def _settle_failed_retrieval(
        self,
        retrieval: ImageryRetrieval,
        *,
        transmission_attempted: bool,
        reason_code: str,
    ) -> None:
        try:
            if transmission_attempted:
                mark_retrieval_uncertain(
                    retrieval.retrieval_id,
                    reason_code,
                    connection_factory=self.quota_connection_factory,
                )
            else:
                release_retrieval(
                    retrieval.retrieval_id,
                    reason_code,
                    request_not_sent_confirmed=True,
                    connection_factory=self.quota_connection_factory,
                )
        except (ImageryQuotaError, psycopg.Error, OSError) as error:
            # A failed settlement deliberately leaves the original reservation
            # charged for later recovery rather than risking an unsafe refund.
            raise ImageryTemporaryError(
                "Imagery quota outcome could not be settled"
            ) from error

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
            self._validate_retrieval_preconditions(request)
        except (ImageryAuthorizationError, ImageryUnavailableError, ValueError) as error:
            return {
                "status": "blocked",
                "reason": str(error),
                "request_made": False,
                "dedicated_key_configured": self.settings.dedicated_key_configured,
            }
        return {
            "status": "ready",
            "reason": (
                "Local authorization, geographic, configuration, and request checks "
                "passed; this does not independently verify Google permission"
            ),
            "request_made": False,
            "dedicated_key_configured": True,
            "quota_reservation": "deferred_until_fetch",
            "request_preview": self.safe_request_preview(request),
        }

    def fetch(
        self,
        request: AuthorizedImageRequest,
        *,
        timeout_seconds: float,
    ) -> AuthorizedImage:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")
        authorization, params = self._validate_retrieval_preconditions(request)
        params["key"] = self.settings.api_key
        max_bytes = 15_000_000
        retrieval = self._reserve_retrieval(request, authorization)
        transmission_attempted = False
        try:
            with httpx.Client(
                timeout=httpx.Timeout(timeout_seconds),
                follow_redirects=False,
            ) as client:
                transmission_attempted = True
                with client.stream(
                    "GET",
                    GOOGLE_STATIC_BASE_URL,
                    params=params,
                ) as response:
                    if response.status_code in (429, 500, 502, 503, 504):
                        raise ImageryTemporaryError(
                            "Google Street View temporary HTTP error: "
                            f"{response.status_code}"
                        )
                    if response.status_code in (400, 404):
                        raise ImageryUnavailableError(
                            "Google Street View unavailable: HTTP "
                            f"{response.status_code}"
                        )
                    if response.status_code in (401, 403):
                        raise ImageryAuthorizationError(
                            "Google Street View access denied: HTTP "
                            f"{response.status_code}"
                        )
                    if response.is_redirect:
                        raise ImageryUnavailableError(
                            "Unexpected Google Street View redirect"
                        )
                    response.raise_for_status()
                    content_type = (
                        response.headers.get("content-type", "")
                        .split(";")[0]
                        .strip()
                        .lower()
                    )
                    if content_type not in SUPPORTED_IMAGE_CONTENT_TYPES:
                        raise ImageryUnavailableError(
                            "Google Street View returned an unsupported content type"
                        )
                    image_bytes = bytearray()
                    for chunk in response.iter_bytes():
                        image_bytes.extend(chunk)
                        if len(image_bytes) > max_bytes:
                            raise ImageryUnavailableError(
                                "Google Street View image exceeds the configured byte limit"
                            )
            image = AuthorizedImage(
                pixels=bytes(image_bytes),
                content_type=content_type,
                source_provider=request.source_provider,
                source_image_identifier=request.source_image_identifier,
                view_identifier=request.view_identifier,
                evidence_source_type="streetview",
                panorama_id=request.source_image_identifier,
                camera_location=request.camera_location,
                heading=request.heading,
                pitch=request.pitch,
                field_of_view=request.field_of_view,
                width=request.width,
                height=request.height,
                authorization=authorization,
                source_metadata={
                    "access_mechanism": authorization.access_mechanism,
                    "configuration_version": request.configuration_version,
                    "requested_size": {
                        "width": request.width,
                        "height": request.height,
                    },
                    "imagery_retrieval_id": retrieval.retrieval_id,
                },
            )
            validate_image_payload(image, max_bytes=max_bytes)
        except ImageryAuthorizationError:
            self._settle_failed_retrieval(
                retrieval,
                transmission_attempted=transmission_attempted,
                reason_code="PROVIDER_AUTHORIZATION_FAILURE",
            )
            raise
        except ImageryUnavailableError:
            self._settle_failed_retrieval(
                retrieval,
                transmission_attempted=transmission_attempted,
                reason_code="PROVIDER_OR_IMAGE_UNAVAILABLE",
            )
            raise
        except ImageryTemporaryError:
            self._settle_failed_retrieval(
                retrieval,
                transmission_attempted=transmission_attempted,
                reason_code="PROVIDER_TEMPORARY_FAILURE",
            )
            raise
        except httpx.TimeoutException as error:
            self._settle_failed_retrieval(
                retrieval,
                transmission_attempted=transmission_attempted,
                reason_code="HTTP_TIMEOUT_AMBIGUOUS",
            )
            raise ImageryTemporaryError(
                "Google Street View image request timed out"
            ) from error
        except httpx.TransportError as error:
            self._settle_failed_retrieval(
                retrieval,
                transmission_attempted=transmission_attempted,
                reason_code="HTTP_TRANSPORT_AMBIGUOUS",
            )
            raise ImageryTemporaryError(
                "Google Street View image request failed"
            ) from error
        except httpx.HTTPStatusError as error:
            self._settle_failed_retrieval(
                retrieval,
                transmission_attempted=transmission_attempted,
                reason_code="HTTP_STATUS_FAILURE",
            )
            if error.response.status_code >= 500:
                raise ImageryTemporaryError(
                    "Google Street View temporary HTTP error: "
                    f"{error.response.status_code}"
                ) from error
            raise ImageryUnavailableError(
                "Google Street View request failed: HTTP "
                f"{error.response.status_code}"
            ) from error
        except Exception as error:
            self._settle_failed_retrieval(
                retrieval,
                transmission_attempted=transmission_attempted,
                reason_code=(
                    "UNEXPECTED_FAILURE_AFTER_TRANSMISSION"
                    if transmission_attempted
                    else "LOCAL_FAILURE_BEFORE_TRANSMISSION"
                ),
            )
            raise ImageryTemporaryError(
                "Google Street View retrieval failed before completion"
            ) from error

        try:
            mark_retrieval_consumed(
                retrieval.retrieval_id,
                connection_factory=self.quota_connection_factory,
            )
        except (ImageryQuotaError, psycopg.Error, OSError) as error:
            try:
                mark_retrieval_uncertain(
                    retrieval.retrieval_id,
                    "QUOTA_SETTLEMENT_FAILED_AFTER_SUCCESS",
                    connection_factory=self.quota_connection_factory,
                )
            except (ImageryQuotaError, psycopg.Error, OSError):
                pass
            raise ImageryTemporaryError(
                "Image was retrieved but quota settlement was not confirmed"
            ) from error
        return image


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
