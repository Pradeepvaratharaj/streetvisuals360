from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


JobStatus = Literal["pending", "running", "completed", "failed", "skipped"]
EvidenceSourceType = Literal["streetview", "other"]


class AnalysisContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CameraLocation(AnalysisContract):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class ImageryAuthorization(AnalysisContract):
    reference: str = Field(min_length=1, max_length=1000)
    source_provider: str | None = Field(default=None, min_length=1, max_length=200)
    access_mechanism: str = Field(min_length=1, max_length=500)
    permits_pixel_access: bool
    permits_custom_model_processing: bool
    permits_study_area_processing: bool
    permits_derived_observation_retention: bool
    permits_output_metadata_storage: bool
    permits_batch_processing: bool
    expires_at: datetime | None = None
    restrictions: dict[str, Any] = Field(default_factory=dict)


class AuthorizedImageRequest(AnalysisContract):
    job_id: int = Field(ge=1)
    source_provider: str = Field(min_length=1, max_length=200)
    source_image_identifier: str = Field(min_length=1, max_length=1000)
    view_identifier: str = Field(min_length=1, max_length=500)
    camera_location: CameraLocation
    heading: float = Field(ge=0, lt=360)
    pitch: float = Field(ge=-90, le=90)
    field_of_view: float = Field(gt=0, le=180)
    width: int | None = Field(default=None, ge=1, le=640)
    height: int | None = Field(default=None, ge=1, le=640)
    configuration_version: str | None = Field(default=None, min_length=1, max_length=100)
    authorization_reference: str = Field(min_length=1, max_length=1000)
    require_fresh_physical_view: bool = False
    require_fresh_panorama: bool = False


class AuthorizedImage(AnalysisContract):
    pixels: bytes = Field(min_length=1, repr=False)
    content_type: str = Field(min_length=1, max_length=100)
    source_provider: str = Field(min_length=1, max_length=200)
    source_image_identifier: str = Field(min_length=1, max_length=1000)
    view_identifier: str = Field(min_length=1, max_length=500)
    evidence_source_type: EvidenceSourceType
    panorama_id: str | None = Field(default=None, max_length=500)
    camera_location: CameraLocation
    heading: float = Field(ge=0, lt=360)
    pitch: float = Field(ge=-90, le=90)
    field_of_view: float = Field(gt=0, le=180)
    captured_at: datetime | None = None
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    authorization: ImageryAuthorization
    source_metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_panorama_reference(self):
        if self.evidence_source_type == "streetview" and not self.panorama_id:
            raise ValueError("Street View evidence requires a panorama ID")
        if self.evidence_source_type != "streetview" and self.panorama_id is not None:
            raise ValueError("Non-Street-View imagery cannot carry a panorama ID")
        return self


class UrbanAssetJobCreate(AnalysisContract):
    analysis_run_id: int = Field(ge=1)
    model_id: int = Field(ge=1)
    checkpoint_sample_id: int | None = Field(default=None, ge=1)
    source_provider: str = Field(min_length=1, max_length=200)
    source_image_identifier: str = Field(min_length=1, max_length=1000)
    view_identifier: str = Field(min_length=1, max_length=500)
    camera_location: CameraLocation
    heading: float = Field(ge=0, le=360)
    pitch: float = Field(ge=-90, le=90)
    field_of_view: float = Field(gt=0, le=180)
    model_version: str = Field(min_length=1, max_length=100)
    model_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    inference_config_version: str = Field(min_length=1, max_length=100)
    confidence_threshold: float = Field(gt=0, le=1)
    road_id: int = Field(ge=1)
    street_id: str | None = Field(default=None, max_length=120)
    source_authorization_reference: str = Field(min_length=1, max_length=1000)
    source_metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("heading")
    @classmethod
    def normalize_heading(cls, value: float) -> float:
        return 0.0 if value == 360 else value

    @field_validator("model_sha256")
    @classmethod
    def normalize_sha256(cls, value: str) -> str:
        return value.lower()


class UrbanAssetJobClaim(AnalysisContract):
    job_id: int
    idempotency_key: str
    analysis_run_id: int
    model_id: int
    checkpoint_sample_id: int | None = None
    source_provider: str
    source_image_identifier: str
    view_identifier: str
    camera_location: CameraLocation
    heading: float
    pitch: float
    field_of_view: float
    model_version: str
    model_sha256: str
    inference_config_version: str
    confidence_threshold: float
    road_id: int
    street_id: str | None = None
    source_authorization_reference: str
    source_metadata: dict[str, Any]
    attempt_count: int
    lease_owner: str
    lease_token: str
    lease_generation: int
    lease_expires_at: datetime
    intelligence_type: Literal["urban", "building", "satellite"] = "urban"


class BatchWorkerResult(AnalysisContract):
    status: Literal["idle", "completed", "failed", "skipped", "lease_lost"]
    job_id: int | None = None
    observation_ids: list[int] = Field(default_factory=list)
    detection_count: int = Field(default=0, ge=0)
    reason_code: str | None = None
