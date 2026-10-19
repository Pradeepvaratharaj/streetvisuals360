import hashlib
import json
import math
import os
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable
from urllib.parse import urlencode

from schemas.streetview_static_preparation import (
    ExcludedPanoramaCandidate,
    PreparedStaticView,
    StaticViewConfiguration,
    StaticViewDryRunReport,
)
from schemas.urban_asset_analysis import ImageryAuthorization, UrbanAssetJobCreate
from services.authorized_imagery_service import (
    ImageryAuthorizationError,
    validate_imagery_authorization,
)
from services.urban_asset_analysis_service import (
    build_job_idempotency_key,
    list_verified_panorama_candidates,
    normalize_identity_number,
)


STATIC_API_BASE_URL = "https://maps.googleapis.com/maps/api/streetview"
STATIC_API_KEY_ENV = "GOOGLE_STREETVIEW_API_KEY"
SOURCE_PROVIDER = "google_street_view_static_api"
MEANINGFUL_HEADING_OFFSETS = (0.0, 180.0, 90.0, 270.0)
CARDINAL_HEADINGS = (0.0, 90.0, 180.0, 270.0)


class StaticViewPreparationError(ValueError):
    pass


class StaticApiCredentialError(StaticViewPreparationError):
    pass


@dataclass(frozen=True)
class GoogleStreetViewStaticSettings:
    api_key: str | None = field(default=None, repr=False)
    api_key_environment: str = STATIC_API_KEY_ENV

    @classmethod
    def from_environment(cls) -> "GoogleStreetViewStaticSettings":
        value = os.getenv(STATIC_API_KEY_ENV, "").strip()
        return cls(api_key=value or None)

    @property
    def credential_configured(self) -> bool:
        return bool(self.api_key)

    def require_api_key(self) -> str:
        if not self.api_key:
            raise StaticApiCredentialError(
                f"Dedicated backend credential {self.api_key_environment} is not configured"
            )
        return self.api_key


def normalize_heading(value: float) -> float:
    if not math.isfinite(value):
        raise StaticViewPreparationError("heading must be finite")
    normalized = value % 360.0
    return float(normalize_identity_number(normalized))


def _canonical_json(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build_candidate_identifier(panorama_id: str) -> str:
    value = {"panorama_id": panorama_id.strip(), "source_provider": SOURCE_PROVIDER}
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def build_view_identifier(
    *,
    panorama_id: str,
    heading: float,
    pitch: float,
    field_of_view: float,
    width: int,
    height: int,
    configuration_version: str,
) -> str:
    identity = {
        "configuration_version": configuration_version.strip(),
        "field_of_view": normalize_identity_number(field_of_view),
        "heading": normalize_identity_number(normalize_heading(heading)),
        "height": int(height),
        "panorama_id": panorama_id.strip(),
        "pitch": normalize_identity_number(pitch),
        "width": int(width),
    }
    return hashlib.sha256(_canonical_json(identity).encode("utf-8")).hexdigest()


def validate_static_request_parameters(
    *,
    panorama_id: str,
    heading: float,
    pitch: float,
    field_of_view: float,
    width: int,
    height: int,
) -> None:
    if not panorama_id.strip() or len(panorama_id.strip()) > 500:
        raise StaticViewPreparationError("pano must contain 1 to 500 characters")
    normalized_heading = normalize_heading(heading)
    if not 0 <= normalized_heading < 360:
        raise StaticViewPreparationError("heading must normalize to [0, 360)")
    if not math.isfinite(pitch) or not -90 <= pitch <= 90:
        raise StaticViewPreparationError("pitch must be between -90 and 90")
    if not math.isfinite(field_of_view) or not 0 < field_of_view <= 120:
        raise StaticViewPreparationError("fov must be greater than 0 and at most 120")
    if not 1 <= width <= 640 or not 1 <= height <= 640:
        raise StaticViewPreparationError("size must not exceed 640x640")


def _request_parameters(view: PreparedStaticView) -> dict[str, str]:
    validate_static_request_parameters(
        panorama_id=view.panorama_id,
        heading=view.heading,
        pitch=view.pitch,
        field_of_view=view.field_of_view,
        width=view.width,
        height=view.height,
    )
    return {
        "pano": view.panorama_id,
        "heading": normalize_identity_number(view.heading),
        "pitch": normalize_identity_number(view.pitch),
        "fov": normalize_identity_number(view.field_of_view),
        "size": f"{view.width}x{view.height}",
        "return_error_code": "true",
    }


def build_static_api_request_url(
    view: PreparedStaticView,
    settings: GoogleStreetViewStaticSettings,
) -> str:
    parameters = _request_parameters(view)
    parameters["key"] = settings.require_api_key()
    return f"{STATIC_API_BASE_URL}?{urlencode(parameters)}"


def build_safe_request_preview(view: PreparedStaticView) -> str:
    parameters = _request_parameters(view)
    parameters["key"] = "REDACTED"
    return f"{STATIC_API_BASE_URL}?{urlencode(parameters)}"


def _candidate_exclusion(candidate: dict) -> str | None:
    panorama_id = candidate.get("panorama_id")
    if not isinstance(panorama_id, str) or not panorama_id.strip():
        return "missing_panorama_id"
    latitude = candidate.get("camera_latitude")
    longitude = candidate.get("camera_longitude")
    if not isinstance(latitude, (float, int)) or not -90 <= latitude <= 90:
        return "invalid_panorama_latitude"
    if not isinstance(longitude, (float, int)) or not -180 <= longitude <= 180:
        return "invalid_panorama_longitude"
    if not candidate.get("inside_study_area"):
        return "outside_official_study_area"
    if not candidate.get("road_verified"):
        return "road_association_not_verified"
    if not isinstance(candidate.get("road_id"), int) or candidate["road_id"] < 1:
        return "missing_road_association"
    heading = candidate.get("candidate_heading")
    if not isinstance(heading, (float, int)) or not math.isfinite(heading):
        return "missing_candidate_heading"
    return None


def _choose_unique_candidates(candidates: Iterable[dict]) -> tuple[list[dict], list[dict]]:
    grouped: dict[str, list[dict]] = {}
    excluded: list[dict] = []
    for candidate in candidates:
        reason = _candidate_exclusion(candidate)
        if reason:
            excluded.append({**candidate, "exclusion_reason": reason})
            continue
        panorama_id = candidate["panorama_id"].strip()
        grouped.setdefault(panorama_id, []).append(candidate)
    selected = []
    for panorama_id in sorted(grouped):
        rows = sorted(
            grouped[panorama_id],
            key=lambda row: (
                float(row.get("road_distance_m") or float("inf")),
                int(row["checkpoint_sample_id"]),
                int(row["road_id"]),
            ),
        )
        chosen = dict(rows[0])
        chosen["checkpoint_reference_count"] = max(
            int(row.get("checkpoint_reference_count") or 1) for row in rows
        )
        selected.append(chosen)
    return selected, excluded


def prepare_static_view_dry_run(
    *,
    configuration: StaticViewConfiguration | None = None,
    candidates: Iterable[dict] | None = None,
    authorization: ImageryAuthorization | None = None,
    settings: GoogleStreetViewStaticSettings | None = None,
) -> StaticViewDryRunReport:
    config = configuration or StaticViewConfiguration()
    static_settings = settings or GoogleStreetViewStaticSettings.from_environment()
    source_candidates = (
        list(candidates) if candidates is not None
        else list_verified_panorama_candidates()
    )
    unique_candidates, invalid_candidates = _choose_unique_candidates(source_candidates)

    authorization_status = "not_verified"
    authorization_block = "custom_inference_authorization_not_verified"
    if authorization is not None:
        try:
            validate_imagery_authorization(
                authorization,
                expected_reference=authorization.reference,
                expected_provider=SOURCE_PROVIDER,
            )
            authorization_status = "verified"
            authorization_block = ""
        except ImageryAuthorizationError:
            authorization_status = "rejected"
            authorization_block = "custom_inference_authorization_rejected"

    views: list[PreparedStaticView] = []
    views_by_road: Counter[str] = Counter()
    views_by_street: Counter[str] = Counter()
    street_states: Counter[str] = Counter()
    unique_view_ids: set[str] = set()
    for candidate in unique_candidates:
        street_ids = sorted(set(candidate.get("street_ids") or []))
        if len(street_ids) == 1:
            street_id = street_ids[0]
            association = "stable"
        elif not street_ids:
            street_id = None
            association = "unresolved"
        else:
            street_id = None
            association = "ambiguous"
        street_states[association] += 1
        base_heading = normalize_heading(float(candidate["candidate_heading"]))
        headings = (
            CARDINAL_HEADINGS
            if config.heading_mode == "cardinal"
            else tuple(
                normalize_heading(base_heading + offset)
                for offset in MEANINGFUL_HEADING_OFFSETS
            )
        )
        for heading in headings[: config.max_views_per_panorama]:
            view_id = build_view_identifier(
                panorama_id=candidate["panorama_id"],
                heading=heading,
                pitch=config.pitch,
                field_of_view=config.field_of_view,
                width=config.width,
                height=config.height,
                configuration_version=config.configuration_version,
            )
            if view_id in unique_view_ids:
                continue
            blocking_reasons = []
            if not static_settings.credential_configured:
                blocking_reasons.append("dedicated_static_api_key_not_configured")
            if authorization_block:
                blocking_reasons.append(authorization_block)
            placeholder = PreparedStaticView(
                panorama_id=candidate["panorama_id"],
                panorama_latitude=candidate["camera_latitude"],
                panorama_longitude=candidate["camera_longitude"],
                checkpoint_sample_id=candidate["checkpoint_sample_id"],
                road_id=candidate["road_id"],
                street_id=street_id,
                street_association=association,
                heading=heading,
                pitch=config.pitch,
                field_of_view=config.field_of_view,
                width=config.width,
                height=config.height,
                source_provider=SOURCE_PROVIDER,
                candidate_identifier=build_candidate_identifier(candidate["panorama_id"]),
                view_identifier=view_id,
                configuration_version=config.configuration_version,
                authorization_status=authorization_status,
                execution_eligible=not blocking_reasons,
                blocking_reasons=blocking_reasons,
                request_preview="pending",
            )
            view = placeholder.model_copy(
                update={"request_preview": build_safe_request_preview(placeholder)}
            )
            views.append(view)
            unique_view_ids.add(view_id)
            views_by_road[str(view.road_id)] += 1
            if view.street_id:
                views_by_street[view.street_id] += 1

    input_references = sum(
        int(candidate.get("checkpoint_reference_count") or 1)
        for candidate in unique_candidates
    )
    baseline_requests = input_references * config.max_views_per_panorama
    hypothetical_request_reduction = max(0, baseline_requests - len(views))
    estimated_batches = math.ceil(len(views) / config.batch_size) if views else 0
    exclusions = [
        ExcludedPanoramaCandidate(
            panorama_id=item.get("panorama_id"),
            road_id=item.get("road_id"),
            reason=item["exclusion_reason"],
        )
        for item in invalid_candidates
    ]
    return StaticViewDryRunReport(
        unique_panorama_candidates=len(unique_candidates),
        proposed_view_specifications=len(views),
        estimated_future_image_requests=len(views),
        hypothetical_checkpoint_view_requests=baseline_requests,
        hypothetical_checkpoint_request_reduction=hypothetical_request_reduction,
        input_checkpoint_references=input_references,
        unresolved_street_candidates=street_states["unresolved"],
        ambiguous_street_candidates=street_states["ambiguous"],
        stable_street_candidates=street_states["stable"],
        dedicated_api_key_configured=static_settings.credential_configured,
        authorization_status=authorization_status,
        max_views_per_panorama=config.max_views_per_panorama,
        batch_size=config.batch_size,
        estimated_batches=estimated_batches,
        views_per_road=dict(sorted(views_by_road.items(), key=lambda item: int(item[0]))),
        views_per_resolved_street=dict(sorted(views_by_street.items())),
        excluded_candidates=exclusions,
        views=views,
    )


def authorized_view_to_scheduler_payload(
    view: PreparedStaticView,
    authorization: ImageryAuthorization,
    *,
    analysis_run_id: int,
    model_id: int,
    model_version: str,
    model_sha256: str,
    inference_config_version: str,
    confidence_threshold: float,
) -> tuple[UrbanAssetJobCreate, str]:
    validate_imagery_authorization(
        authorization,
        expected_reference=authorization.reference,
        expected_provider=SOURCE_PROVIDER,
    )
    if not view.execution_eligible or view.authorization_status != "verified":
        raise StaticViewPreparationError(
            "Prepared view is not eligible for authorized scheduler creation"
        )
    payload = UrbanAssetJobCreate(
        analysis_run_id=analysis_run_id,
        model_id=model_id,
        checkpoint_sample_id=view.checkpoint_sample_id,
        source_provider=view.source_provider,
        source_image_identifier=view.panorama_id,
        view_identifier=view.view_identifier,
        camera_location={
            "latitude": view.panorama_latitude,
            "longitude": view.panorama_longitude,
        },
        heading=view.heading,
        pitch=view.pitch,
        field_of_view=view.field_of_view,
        model_version=model_version,
        model_sha256=model_sha256,
        inference_config_version=inference_config_version,
        confidence_threshold=confidence_threshold,
        road_id=view.road_id,
        street_id=view.street_id,
        source_authorization_reference=authorization.reference,
        source_metadata={
            "candidate_identifier": view.candidate_identifier,
            "view_configuration_version": view.configuration_version,
            "requested_size": {"width": view.width, "height": view.height},
            "request_parameters": {
                "pano": view.panorama_id,
                "heading": view.heading,
                "pitch": view.pitch,
                "fov": view.field_of_view,
            },
        },
    )
    return payload, build_job_idempotency_key(payload)
