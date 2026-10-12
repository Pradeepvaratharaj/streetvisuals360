from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class InferenceContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PixelBoundingBox(InferenceContract):
    x1: float
    y1: float
    x2: float
    y2: float


class NormalizedBoundingBox(InferenceContract):
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)
    x2: float = Field(ge=0, le=1)
    y2: float = Field(ge=0, le=1)


class UrbanAssetDetection(InferenceContract):
    class_id: int = Field(ge=0, le=4)
    model_class: Literal[
        "road_sign",
        "electric_pole",
        "street_light",
        "dustbin",
        "street_board",
    ]
    confidence: float = Field(ge=0, le=1)
    bbox_pixels: PixelBoundingBox
    bbox_normalized: NormalizedBoundingBox


class InferenceModelInfo(InferenceContract):
    name: str
    version: str
    artifact_sha256: str
    device: str


class InferenceImageInfo(InferenceContract):
    sha256: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    format: Literal["JPEG", "PNG", "WEBP"]


class InferenceTiming(InferenceContract):
    decode: float = Field(ge=0)
    model_load: float = Field(ge=0)
    inference: float = Field(ge=0)
    postprocess: float = Field(ge=0)
    total: float = Field(ge=0)


class UrbanAssetInferenceResponse(InferenceContract):
    status: Literal["success"] = "success"
    persisted: Literal[False] = False
    source_type: Literal["independent_test"] = "independent_test"
    license_reference: str
    model: InferenceModelInfo
    image: InferenceImageInfo
    confidence_threshold: float = Field(ge=0, le=1)
    nms: Literal["yolo_builtin"] = "yolo_builtin"
    detections: list[UrbanAssetDetection]
    timings_ms: InferenceTiming


class AuthorizedImageProvenance(InferenceContract):
    source_provider: str
    source_image_identifier: str
    view_identifier: str
    evidence_source_type: Literal["streetview", "other"]
    panorama_id: str | None = None
    authorization_reference: str
    camera_latitude: float = Field(ge=-90, le=90)
    camera_longitude: float = Field(ge=-180, le=180)
    heading: float = Field(ge=0, lt=360)
    pitch: float = Field(ge=-90, le=90)
    field_of_view: float = Field(gt=0, le=180)
    captured_at: datetime | None = None


class AuthorizedUrbanAssetInferenceResponse(InferenceContract):
    status: Literal["success"] = "success"
    persisted: Literal[False] = False
    source_type: Literal["authorized_image"] = "authorized_image"
    provenance: AuthorizedImageProvenance
    model: InferenceModelInfo
    image: InferenceImageInfo
    confidence_threshold: float = Field(gt=0, le=1)
    nms: Literal["yolo_builtin"] = "yolo_builtin"
    detections: list[UrbanAssetDetection]
    timings_ms: InferenceTiming
