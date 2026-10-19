from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StreetBatchContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StreetBatchScheduleRequest(StreetBatchContract):
    street_id: str = Field(min_length=1, max_length=120)
    confidence_threshold: float = Field(default=0.25, gt=0, le=1)
    max_views_per_panorama: int = Field(default=4, ge=1, le=4)
    requested_query: str | None = Field(default=None, max_length=2000)
    confirm_billable_inference: Literal[True]


class StreetBatchRetryRequest(StreetBatchContract):
    approved_by: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=1000)


class StreetBatchFailure(StreetBatchContract):
    job_id: int
    panorama_id: str
    view_identifier: str
    status: Literal["failed", "skipped"]
    reason_code: str


class StreetBatchProgress(StreetBatchContract):
    run_id: int
    street_id: str
    street_name: str
    status: Literal["pending", "running", "completed", "partial", "failed"]
    total_viewpoints: int = Field(ge=0)
    pending_viewpoints: int = Field(ge=0)
    running_viewpoints: int = Field(ge=0)
    completed_viewpoints: int = Field(ge=0)
    failed_viewpoints: int = Field(ge=0)
    skipped_viewpoints: int = Field(ge=0)
    processed_viewpoints: int = Field(ge=0)
    raw_detection_count: int = Field(ge=0)
    raw_detection_counts_by_class: dict[str, int]
    raw_detection_counts_by_model: dict[str, dict[str, int]]
    verified_unique_asset_count: int = Field(ge=0)
    verified_unique_asset_counts_by_class: dict[str, int]
    unique_asset_count_basis: Literal["human_verified_canonical_objects"] = (
        "human_verified_canonical_objects"
    )
    duplicate_handling: Literal["conservative_no_cross_view_assumption"] = (
        "conservative_no_cross_view_assumption"
    )
    failures: list[StreetBatchFailure]
    processing_metadata: dict[str, Any]
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None


class StreetBatchScheduleResponse(StreetBatchProgress):
    created: bool
    unique_panoramas: int = Field(ge=0)
    scheduled_viewpoints: int = Field(ge=0)
    excluded_outside_authorized_scope: int = Field(ge=0)


class BuildingStreetBatchProgress(StreetBatchContract):
    run_id: int
    street_id: str
    street_name: str
    status: Literal["pending", "running", "completed", "partial", "failed"]
    total_viewpoints: int = Field(ge=0)
    pending_viewpoints: int = Field(ge=0)
    running_viewpoints: int = Field(ge=0)
    completed_viewpoints: int = Field(ge=0)
    failed_viewpoints: int = Field(ge=0)
    skipped_viewpoints: int = Field(ge=0)
    processed_viewpoints: int = Field(ge=0)
    building_observation_count: int = Field(ge=0)
    observation_counts_by_use: dict[str, int]
    observation_counts_by_model: dict[str, dict[str, int]]
    failures: list[StreetBatchFailure]
    processing_metadata: dict[str, Any]
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None


class BuildingStreetBatchScheduleResponse(BuildingStreetBatchProgress):
    created: bool
    unique_panoramas: int = Field(ge=0)
    scheduled_viewpoints: int = Field(ge=0)
    excluded_outside_authorized_scope: int = Field(ge=0)


class StreetBatchRetryResponse(StreetBatchContract):
    run_id: int
    retried_jobs: int = Field(ge=0)
    status: Literal["pending", "running", "completed", "partial", "failed"]
    quota_accounting: Literal["preserved"] = "preserved"
