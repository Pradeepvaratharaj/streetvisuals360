from fastapi import APIRouter, HTTPException, Request, Response

from schemas.voice import SpeechSynthesisRequest, SpeechSynthesisResponse
from services.analysis_session_service import (
    MUTATION_LIMITER,
    AnalysisSessionSettings,
    audit_analysis_event,
    require_analysis_session,
    require_csrf,
)
from services.tts_service import SpeechSynthesisError, TextToSpeechService


router = APIRouter(prefix="/api/v1/voice", tags=["voice"])


@router.post("/synthesize", response_model=SpeechSynthesisResponse)
def synthesize_speech(
    payload: SpeechSynthesisRequest,
    request: Request,
    response: Response,
) -> SpeechSynthesisResponse:
    session = require_analysis_session(request)
    require_csrf(request, session)
    settings = AnalysisSessionSettings.from_environment()
    try:
        with MUTATION_LIMITER.acquire(session, settings):
            result = TextToSpeechService().synthesize(payload.text, payload.language)
        audit_analysis_event(
            "voice_synthesized",
            session,
            language=payload.language,
            provider=result.provider,
            characters=len(payload.text),
        )
        response.headers["Cache-Control"] = "no-store"
        return SpeechSynthesisResponse(
            success=True,
            audio_base64=result.as_data_url(),
            provider=result.provider,
        )
    except SpeechSynthesisError as error:
        audit_analysis_event("voice_synthesis_failed", session, reason=type(error).__name__)
        raise HTTPException(status_code=503, detail=str(error)) from error
