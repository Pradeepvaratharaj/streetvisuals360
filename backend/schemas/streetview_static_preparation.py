from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PreparationContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StaticViewConfiguration(PreparationContract):
    configuration_version: str = Field(
        default="gsv-static-views-v1", min_length=1, max_length=100
    )
    width: int = Field(default=640, ge=1, le=640)
    height: int = Field(default=640, ge=1, le=640)
    pitch: float = Field(default=0, ge=-90, le=90)
    field_of_view: float = Field(default=90, gt=0, le=120)
    max_views_per_panorama: int = Field(default=2, ge=1, le=4)
    heading_mode: Literal["road_relative", "cardinal"] = "road_relative"
    batch_size: int = Field(default=100, ge=1, le=1000)


class PreparedStaticView(PreparationContract):
    panorama_id: str
    panorama_latitude: float = Field(ge=-90, le=90)
    panorama_longitude: float = Field(ge=-180, le=180)
    checkpoint_sample_id: int = Field(ge=1)
    road_id: int = Field(ge=1)
    street_id: str | None = None
    street_association: Literal["stable", "unresolved", "ambiguous"]
    heading: float = Field(ge=0, lt=360)
    pitch: float = Field(ge=-90, le=90)
    field_of_view: float = Field(gt=0, le=120)
    width: int = Field(ge=1, le=640)
    height: int = Field(ge=1, le=640)
    source_provider: Literal["google_street_view_static_api"]
    candidate_identifier: str
    view_identifier: str
    configuration_version: str
    metadata_eligible: Literal[True] = True
    authorization_status: Literal["verified", "not_verified", "rejected"]
    execution_eligible: bool
    blocking_reasons: list[str]
    request_preview: str

    @field_validator("panorama_id")
    @classmethod
    def validate_panorama_id(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > 500:
            raise ValueError("panorama_id must contain 1 to 500 characters")
        return value


class ExcludedPanoramaCandidate(PreparationContract):
    panorama_id: str | None = None
    road_id: int | None = None
    reason: str


class StaticViewDryRunReport(PreparationContract):
    dry_run: Literal[True] = True
    api_requests_made: Literal[0] = 0
    inference_runs: Literal[0] = 0
    scheduler_jobs_created: Literal[0] = 0
    database_writes: Literal[0] = 0
    unique_panorama_candidates: int = Field(ge=0)
    proposed_view_specifications: int = Field(ge=0)
    estimated_future_image_requests: int = Field(ge=0)
    hypothetical_checkpoint_view_requests: int = Field(ge=0)
    hypothetical_checkpoint_request_reduction: int = Field(ge=0)
    request_reduction_basis: Literal[
        "two_or_more_configured_views_per_checkpoint_without_panorama_deduplication"
    ] = "two_or_more_configured_views_per_checkpoint_without_panorama_deduplication"
    input_checkpoint_references: int = Field(ge=0)
    unresolved_street_candidates: int = Field(ge=0)
    ambiguous_street_candidates: int = Field(ge=0)
    stable_street_candidates: int = Field(ge=0)
    dedicated_api_key_configured: bool
    authorization_status: Literal["verified", "not_verified", "rejected"]
    pricing_status: Literal["requires_current_verification"] = (
        "requires_current_verification"
    )
    quota_status: Literal["requires_project_verification"] = (
        "requires_project_verification"
    )
    max_views_per_panorama: int
    batch_size: int
    estimated_batches: int = Field(ge=0)
    views_per_road: dict[str, int]
    views_per_resolved_street: dict[str, int]
    excluded_candidates: list[ExcludedPanoramaCandidate]
    views: list[PreparedStaticView]
