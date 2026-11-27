from typing import Literal

from pydantic import BaseModel, Field, field_validator


VoiceLanguage = Literal["en", "ta"]


class SpeechSynthesisRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    language: VoiceLanguage = "en"

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Speech text cannot be empty")
        return normalized


class SpeechSynthesisResponse(BaseModel):
    success: bool
    audio_base64: str | None = None
    provider: str | None = None
    error: str | None = None
