"""Validated API contracts for the Field Area conversational assistant."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class AssistantLocation(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class AssistantClientContext(BaseModel):
    selected_street_id: str | None = Field(default=None, max_length=120)
    selected_parcel_id: str | None = Field(default=None, max_length=120)
    selected_building_id: str | None = Field(default=None, max_length=120)
    current_location: AssistantLocation | None = None
    active_intelligence_category: Literal[
        "location",
        "urban_intelligence",
        "building_property",
        "satellite_intelligence",
    ] | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    language: Literal["en", "ta"] = "en"
    voice_output: bool = False


class AssistantChatRequest(BaseModel):
    conversation_id: str | None = Field(default=None, min_length=8, max_length=80)
    message: str = Field(min_length=1, max_length=4000)
    context: AssistantClientContext = Field(default_factory=AssistantClientContext)

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("message cannot be empty")
        return normalized


class AssistantToolCall(BaseModel):
    name: str
    status: Literal["success", "error"]
    duration_ms: int = Field(ge=0)


class AssistantUiState(BaseModel):
    domain: Literal[
        "location",
        "urban_intelligence",
        "building_property",
        "satellite_intelligence",
    ] | None = None
    asset_type: str | None = None
    street: dict[str, Any] | None = None
    urban_observations: list[dict[str, Any]] | None = None
    building_observations: list[dict[str, Any]] | None = None
    building_use: Literal[
        "residential", "commercial", "mixed_use", "other", "unclassified",
        "industrial", "educational", "government", "institutional", "religious",
    ] | None = None
    gap_locations: list[dict[str, float]] | None = None
    satellite_building_ids: list[str] | None = None
    satellite_analysis: Literal[
        "solar", "solar-detection", "rooftop", "open-space"
    ] | None = None
    spatial_analysis: dict[str, Any] | None = None


class AssistantChatResponse(BaseModel):
    conversation_id: str
    message_id: int
    message: str
    spoken_message: str
    query_id: str | None = None
    analysis_id: str | None = None
    ui: AssistantUiState = Field(default_factory=AssistantUiState)
    tools: list[AssistantToolCall] = Field(default_factory=list)
    model_id: str
    usage: dict[str, int] = Field(default_factory=dict)


class FloorReviewDecision(BaseModel):
    status: Literal["approved", "rejected", "corrected"]
    corrected_visible_floors: int | None = Field(default=None, ge=0, le=100)
    notes: str = Field(default="", max_length=1000)
