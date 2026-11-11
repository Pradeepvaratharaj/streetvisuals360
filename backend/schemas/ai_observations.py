from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

IntelligenceType = Literal["urban", "building", "satellite"]
ReviewStatus = Literal[
    "pending",
    "auto_verified",
    "needs_review",
    "human_verified",
    "human_rejected",
]
RunStatus = Literal[
    "pending", "running", "completed", "partial", "failed", "cancelled"
]
TargetType = Literal["street", "road", "study_area", "location", "custom"]
EvidenceSourceType = Literal["streetview", "satellite", "other"]
SupportedUrbanAssetType = Literal[
    "road_sign",
    "electric_pole",
    "street_light",
    "transformer",
    "dustbin",
    "street_board",
    "tree",
    "ac_condenser",
    "government_building",
]
InventoryLocationRole = Literal["observation", "camera_observation"]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AIModelCreate(ContractModel):
    model_name: str = Field(min_length=1, max_length=200)
    model_version: str = Field(min_length=1, max_length=100)
    provider: str = Field(min_length=1, max_length=100)
    model_type: str = Field(min_length=1, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AIModelRead(AIModelCreate):
    model_id: int
    created_at: datetime


class AnalysisRunCreate(ContractModel):
    intelligence_type: IntelligenceType
    target_type: TargetType
    target_street_id: str | None = Field(default=None, max_length=120)
    target_road_id: int | None = Field(default=None, ge=1)
    target_reference: str | None = Field(default=None, max_length=500)
    status: RunStatus = "pending"
    requested_query: str | None = Field(default=None, max_length=2000)
    requested_language: str | None = Field(default=None, max_length=40)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    processing_metadata: dict[str, Any] = Field(default_factory=dict)


class AnalysisRunRead(AnalysisRunCreate):
    run_id: int
    created_at: datetime
    updated_at: datetime


class AnalysisRunUpdate(ContractModel):
    status: RunStatus
    started_at: datetime | None = None
    completed_at: datetime | None = None
    processing_metadata: dict[str, Any] | None = None


class AnalysisRunModelCreate(ContractModel):
    model_id: int = Field(ge=1)
    model_role: str = Field(default="primary", min_length=1, max_length=100)
    inference_metadata: dict[str, Any] = Field(default_factory=dict)


class CanonicalObjectCreate(ContractModel):
    object_type: str = Field(min_length=1, max_length=150)
    geometry: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AIObservationCreate(ContractModel):
    run_id: int = Field(ge=1)
    intelligence_type: IntelligenceType
    object_type: str = Field(min_length=1, max_length=150)
    object_subtype: str | None = Field(default=None, max_length=150)
    street_id: str | None = Field(default=None, max_length=120)
    road_id: int | None = Field(default=None, ge=1)
    geometry: dict[str, Any]
    confidence: float = Field(ge=0, le=1)
    model_id: int = Field(ge=1)
    canonical_object_id: int | None = Field(default=None, ge=1)
    deduplication_key: str | None = Field(default=None, max_length=500)
    review_status: ReviewStatus = "pending"
    observed_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("geometry")
    @classmethod
    def validate_geojson_geometry(cls, value: dict[str, Any]) -> dict[str, Any]:
        geometry_type = value.get("type")
        if geometry_type not in {
            "Point", "MultiPoint", "LineString", "MultiLineString",
            "Polygon", "MultiPolygon", "GeometryCollection",
        }:
            raise ValueError("geometry must be a valid GeoJSON geometry")
        if geometry_type == "GeometryCollection":
            if not isinstance(value.get("geometries"), list):
                raise ValueError("GeometryCollection requires geometries")
        elif not isinstance(value.get("coordinates"), list):
            raise ValueError("GeoJSON geometry requires coordinates")
        return value


class AIObservationRead(AIObservationCreate):
    observation_id: int
    created_at: datetime
    updated_at: datetime


class UrbanObservationCreate(ContractModel):
    observation: AIObservationCreate
    asset_type: str = Field(min_length=1, max_length=150)
    asset_subtype: str | None = Field(default=None, max_length=150)
    condition: str | None = Field(default=None, max_length=150)
    condition_confidence: float | None = Field(default=None, ge=0, le=1)
    attributes: dict[str, Any] = Field(default_factory=dict)


class BuildingObservationCreate(ContractModel):
    observation: AIObservationCreate
    building_use: str | None = Field(default=None, max_length=150)
    visible_floors: int | None = Field(default=None, ge=0)
    commercial_activity: str | None = Field(default=None, max_length=250)
    building_condition: str | None = Field(default=None, max_length=150)
    frontage_type: str | None = Field(default=None, max_length=150)
    use_confidence: float | None = Field(default=None, ge=0, le=1)
    floor_confidence: float | None = Field(default=None, ge=0, le=1)
    condition_confidence: float | None = Field(default=None, ge=0, le=1)
    attributes: dict[str, Any] = Field(default_factory=dict)


class SatelliteObservationCreate(ContractModel):
    observation: AIObservationCreate
    analysis_type: str = Field(min_length=1, max_length=150)
    class_name: str | None = Field(default=None, max_length=150)
    class_confidence: float | None = Field(default=None, ge=0, le=1)
    area_m2: float | None = Field(default=None, ge=0)
    source_date: date | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class OCRObservationCreate(ContractModel):
    observation_id: int = Field(ge=1)
    text: str = Field(min_length=1)
    normalized_text: str | None = None
    language: str = Field(default="und", min_length=2, max_length=40)
    ocr_confidence: float = Field(ge=0, le=1)
    bounding_region: dict[str, Any] | None = None
    model_id: int = Field(ge=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ObservationEvidenceCreate(ContractModel):
    observation_id: int = Field(ge=1)
    source_type: EvidenceSourceType
    checkpoint_sample_id: int | None = Field(default=None, ge=1)
    streetview_location_cache_id: int | None = Field(default=None, ge=1)
    panorama_id: str | None = Field(default=None, max_length=500)
    heading: float | None = Field(default=None, ge=0, le=360)
    pitch: float | None = Field(default=None, ge=-90, le=90)
    field_of_view: float | None = Field(default=None, gt=0, le=180)
    bounding_region: dict[str, Any] | None = None
    source_metadata: dict[str, Any] = Field(default_factory=dict)


class ReviewStatusUpdate(ContractModel):
    review_status: ReviewStatus
    metadata: dict[str, Any] | None = None


class UrbanAssetModelReference(ContractModel):
    model_id: int
    model_name: str
    model_version: str
    provider: str
    model_type: str


class UrbanAssetPanoramaReference(ContractModel):
    evidence_id: int
    panorama_id: str
    checkpoint_sample_id: int | None = None
    streetview_location_cache_id: int | None = None
    camera_location: dict[str, Any] | None = None
    heading: float | None = None
    pitch: float | None = None
    field_of_view: float | None = None
    bounding_region: dict[str, Any] | None = None


class UrbanAssetInventoryItem(ContractModel):
    observation_id: int
    asset_type: SupportedUrbanAssetType
    confidence: float = Field(ge=0, le=1)
    street_id: str | None = None
    road_id: int | None = None
    observation_location: dict[str, Any]
    asset_location: dict[str, Any] | None = None
    location_role: InventoryLocationRole
    model: UrbanAssetModelReference
    review_status: ReviewStatus
    analysis_timestamp: datetime
    panorama: UrbanAssetPanoramaReference | None = None


class UrbanAssetInventoryListResponse(ContractModel):
    data_source: Literal["SAVED_AI_OBSERVATIONS"] = "SAVED_AI_OBSERVATIONS"
    is_mock: Literal[False] = False
    inference_triggered: Literal[False] = False
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    observations: list[UrbanAssetInventoryItem]


class UrbanAssetCategoryCounts(ContractModel):
    road_sign: int = Field(ge=0)
    electric_pole: int = Field(ge=0)
    street_light: int = Field(ge=0)
    transformer: int = Field(ge=0)
    dustbin: int = Field(ge=0)
    street_board: int = Field(ge=0)
    tree: int = Field(ge=0)
    ac_condenser: int = Field(ge=0)
    government_building: int = Field(ge=0)


class UrbanAssetInventoryCountsResponse(ContractModel):
    data_source: Literal["SAVED_AI_OBSERVATIONS"] = "SAVED_AI_OBSERVATIONS"
    is_mock: Literal[False] = False
    inference_triggered: Literal[False] = False
    total: int = Field(ge=0)
    counts: UrbanAssetCategoryCounts


class UrbanAssetEvidenceReference(ContractModel):
    evidence_id: int
    source_type: EvidenceSourceType
    checkpoint_sample_id: int | None = None
    streetview_location_cache_id: int | None = None
    panorama_id: str | None = None
    camera_location: dict[str, Any] | None = None
    heading: float | None = None
    pitch: float | None = None
    field_of_view: float | None = None
    bounding_region: dict[str, Any] | None = None
    source_metadata: dict[str, Any]
    created_at: datetime


class UrbanAssetAnalysisRunReference(ContractModel):
    run_id: int
    status: RunStatus
    target_type: TargetType
    target_street_id: str | None = None
    target_road_id: int | None = None
    target_reference: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class UrbanAssetInventoryDetail(UrbanAssetInventoryItem):
    asset_subtype: str | None = None
    condition: str | None = None
    condition_confidence: float | None = Field(default=None, ge=0, le=1)
    attributes: dict[str, Any]
    observation_metadata: dict[str, Any]
    run: UrbanAssetAnalysisRunReference
    evidence: list[UrbanAssetEvidenceReference]
