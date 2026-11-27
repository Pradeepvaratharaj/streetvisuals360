import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers.voice import router
from services.analysis_session_service import AnalysisSessionSettings, COOKIE_NAME, issue_analysis_session
from services.tts_service import (
    SpeechSynthesisError,
    SynthesizedSpeech,
    TextToSpeechService,
    speech_text,
)


class StubProvider:
    def synthesize(self, text: str, language: str) -> SynthesizedSpeech:
        return SynthesizedSpeech(f"{language}:{text}".encode(), "stub")


class VoiceServiceTest(unittest.TestCase):
    def test_sanitizes_markup_before_synthesis(self):
        self.assertEqual(speech_text("**Four** <b>buildings</b> https://example.com"), "Four buildings")

    def test_uses_injected_provider_without_cloud_access(self):
        result = TextToSpeechService(provider=StubProvider()).synthesize("Hello", "en")
        self.assertEqual(result.audio_bytes, b"en:Hello")
        self.assertTrue(result.as_data_url().startswith("data:audio/mpeg;base64,"))

    def test_rejects_unsupported_language(self):
        with self.assertRaises(SpeechSynthesisError):
            TextToSpeechService(provider=StubProvider()).synthesize("Hello", "fr")

    def test_disabled_provider_fails_without_cloud_access(self):
        with self.assertRaisesRegex(SpeechSynthesisError, "not configured"):
            TextToSpeechService(provider_name="disabled").synthesize("Hello", "en")

    def test_endpoint_requires_session_and_returns_audio_without_cloud_access(self):
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app, base_url="https://testserver")
        settings = AnalysisSessionSettings.from_environment()
        token, session = issue_analysis_session("voice-test", settings)
        client.cookies.set(COOKIE_NAME, token)
        with patch(
            "routers.voice.TextToSpeechService.synthesize",
            return_value=SynthesizedSpeech(b"audio", "stub"),
        ):
            response = client.post(
                "/api/v1/voice/synthesize",
                headers={"X-SV360-CSRF-Token": session.csrf_token},
                json={"text": "Saved observations found.", "language": "en"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["provider"], "stub")
        self.assertTrue(response.json()["audio_base64"].startswith("data:audio/mpeg;base64,"))


if __name__ == "__main__":
    unittest.main()
