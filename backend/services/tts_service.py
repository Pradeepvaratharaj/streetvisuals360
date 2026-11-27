"""Configuration-gated speech synthesis for assistant responses."""

from __future__ import annotations

import base64
import html
import io
import os
import re
from dataclasses import dataclass
from typing import Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


MAX_SPEECH_CHARACTERS = 4000
SUPPORTED_LANGUAGES = frozenset({"en", "ta"})


class SpeechSynthesisError(RuntimeError):
    """A safe, user-presentable speech synthesis failure."""


@dataclass(frozen=True)
class SynthesizedSpeech:
    audio_bytes: bytes
    provider: str
    content_type: str = "audio/mpeg"

    def as_data_url(self) -> str:
        encoded = base64.b64encode(self.audio_bytes).decode("ascii")
        return f"data:{self.content_type};base64,{encoded}"


class SpeechProvider(Protocol):
    def synthesize(self, text: str, language: str) -> SynthesizedSpeech: ...


def speech_text(value: str) -> str:
    """Remove markup and formatting that should not be read aloud."""
    value = re.sub(r"```.*?```", " ", value, flags=re.DOTALL)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"[`*_#>|{}\[\]]", " ", value)
    return " ".join(html.unescape(value).split())[:MAX_SPEECH_CHARACTERS]


class PollySpeechProvider:
    VOICES = {
        "en": (os.getenv("VOICE_POLLY_ENGLISH_VOICE", "Kajal"), "en-IN"),
    }

    def __init__(self) -> None:
        region = os.getenv("VOICE_AWS_REGION") or os.getenv("AWS_REGION") or "ap-south-1"
        session = boto3.Session(region_name=region)
        self._client = session.client(
            "polly",
            config=Config(
                retries={"total_max_attempts": 2, "mode": "adaptive"},
                connect_timeout=4,
                read_timeout=15,
            ),
        )

    def synthesize(self, text: str, language: str) -> SynthesizedSpeech:
        configured = self.VOICES.get(language)
        if configured is None:
            raise SpeechSynthesisError(
                "The configured AWS Polly provider does not support this language."
            )
        voice_id, language_code = configured
        engine = os.getenv("VOICE_POLLY_ENGINE", "neural")
        try:
            response = self._client.synthesize_speech(
                Engine=engine,
                LanguageCode=language_code,
                OutputFormat="mp3",
                Text=text,
                TextType="text",
                VoiceId=voice_id,
            )
            stream = response.get("AudioStream")
            if stream is None:
                raise SpeechSynthesisError("AWS Polly returned no audio.")
            audio = stream.read()
            if not audio:
                raise SpeechSynthesisError("AWS Polly returned empty audio.")
            return SynthesizedSpeech(audio_bytes=audio, provider="AWS_Polly")
        except SpeechSynthesisError:
            raise
        except (BotoCoreError, ClientError) as error:
            raise SpeechSynthesisError("AWS Polly could not generate speech.") from error


class GttsSpeechProvider:
    def synthesize(self, text: str, language: str) -> SynthesizedSpeech:
        try:
            from gtts import gTTS
        except ImportError as error:
            raise SpeechSynthesisError("The configured gTTS provider is not installed.") from error
        try:
            output = io.BytesIO()
            gTTS(text=text, lang=language, slow=False).write_to_fp(output)
            return SynthesizedSpeech(audio_bytes=output.getvalue(), provider="gTTS")
        except Exception as error:
            raise SpeechSynthesisError("The configured gTTS provider could not generate speech.") from error


class TextToSpeechService:
    """Select exactly one explicitly configured backend provider."""

    def __init__(self, provider: SpeechProvider | None = None, provider_name: str | None = None) -> None:
        self._provider = provider
        self._provider_name = (provider_name or os.getenv("VOICE_TTS_PROVIDER", "disabled")).strip().lower()

    def _configured_provider(self) -> SpeechProvider:
        if self._provider is not None:
            return self._provider
        if self._provider_name == "polly":
            self._provider = PollySpeechProvider()
        elif self._provider_name == "gtts":
            if os.getenv("VOICE_ALLOW_GTTS", "false").strip().lower() not in {"1", "true", "yes", "on"}:
                raise SpeechSynthesisError("gTTS is not explicitly enabled.")
            self._provider = GttsSpeechProvider()
        else:
            raise SpeechSynthesisError("Server speech synthesis is not configured.")
        return self._provider

    def synthesize(self, text: str, language: str) -> SynthesizedSpeech:
        if language not in SUPPORTED_LANGUAGES:
            raise SpeechSynthesisError("This speech language is not supported.")
        normalized = speech_text(text)
        if not normalized:
            raise SpeechSynthesisError("There is no readable text to synthesize.")
        return self._configured_provider().synthesize(normalized, language)
