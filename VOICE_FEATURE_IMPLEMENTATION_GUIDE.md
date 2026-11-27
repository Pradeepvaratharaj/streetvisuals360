# Voice Input (STT) and Voice Output (TTS) Implementation Guide

A complete, production‑grade guide to building **Voice Input (Speech‑to‑Text)** and **Voice Output (Text‑to‑Speech)** features in web and mobile applications, based on the architecture implemented in AgriPilot.

---

## 1. High‑Level Architecture
```
┌────────────────────────────────────────────────────────────────────────┐
│                          USER'S BROWSER / CLIENT                       │
├────────────────────────────────────────────────────────────────────────┤
│ 1. VOICE INPUT (STT):                                                  │
│    Microphone ──► Web Speech API (Browser Native) ──► Real‑Time Text   │
│                                                                        │
│ 2. VOICE OUTPUT (TTS):                                                 │
│    Base64 MP3 Audio ◄── HTML5 <audio> Player ◄── Synthesized Audio     │
└──────────────────┬─────────────────────────────────▲───────────────────┘
                    │ HTTP POST (Text query)          │ HTTP POST (TTS Audio)
                    ▼                                 │
┌────────────────────────────────────────────────────┴───────────────────┐
│                           BACKEND SERVER                               │
├────────────────────────────────────────────────────────────────────────┤
│  AI / Business Logic ──► Text Output ──► TTS Provider Router           │
│                                           ├── Primary: AWS Polly       │
│                                           └── Fallback: gTTS (Free)    │
└────────────────────────────────────────────────────────────────────────┘
``` 
---

## 2. Voice Input (Speech‑to‑Text / STT)
Voice input runs **directly on the client‑side** using the native browser **Web Speech API** (`SpeechRecognition` / `webkitSpeechRecognition`).

### Advantages
- **Completely Free:** No paid API keys or external cloud STT services needed for basic speech capture.
- **Instantaneous (Zero Server Latency):** Live interim speech transcription renders word‑by‑word as the user speaks.
- **Multilingual Support:** Supports hundreds of regional accents and languages natively (e.g., `en‑IN`, `ta‑IN`, `hi‑IN`, `en‑US`, `es‑ES`).

---

### Step 2.1: Speech Recognition Service Wrapper (`speechRecognition.ts`)
Create a dedicated wrapper to handle browser engine differences, continuous recognition, interim streaming, and human‑friendly error mapping:
```typescript
// speechRecognition.ts
export type VoiceInputStatus = 'IDLE' | 'LISTENING' | 'SUCCESS' | 'ERROR' | 'UNSUPPORTED';

export interface SpeechCallbacks {
  onStart?: () => void;
  onInterimResult?: (transcript: string) => void;
  onFinalResult?: (transcript: string) => void;
  onError?: (errorMessage: string, errorCode: string) => void;
  onEnd?: () => void;
}

export function isSpeechRecognitionSupported(): boolean {
  const root = (typeof window !== 'undefined' ? window : globalThis) as any;
  return Boolean(root.SpeechRecognition || root.webkitSpeechRecognition);
}

export function mapSpeechError(error: any): { message: string; code: string } {
  const code = (error?.error || error?.name || 'unknown').toLowerCase();
  switch (code) {
    case 'not-allowed':
    case 'permission-denied':
      return { code, message: 'Microphone permission was denied. Please allow microphone access in your browser settings.' };
    case 'no-speech':
      return { code, message: 'No speech was detected. Please click the microphone again and speak clearly.' };
    case 'network':
      return { code, message: 'Speech recognition network error. Please check your internet connection.' };
    case 'audio-capture':
      return { code, message: 'No microphone found or the audio input device is busy.' };
    case 'aborted':
      return { code, message: 'Speech recognition was cancelled.' };
    default:
      return { code, message: error?.message || 'Voice recognition error occurred. Please try again.' };
  }
}

export class SpeechSession {
  private recognition: any = null;
  private langLocale: string;
  private callbacks: SpeechCallbacks;
  private accumulatedFinalText: string = '';

  constructor(langLocale: string = 'en-US', callbacks: SpeechCallbacks = {}) {
    this.langLocale = langLocale;
    this.callbacks = callbacks;
  }

  public start(): boolean {
    const root = (typeof window !== 'undefined' ? window : globalThis) as any;
    const SpeechConstructor = root.SpeechRecognition || root.webkitSpeechRecognition;
    if (!SpeechConstructor) {
      this.callbacks.onError?.('Speech recognition is not supported in this browser.', 'unsupported');
      return false;
    }
    try {
      this.stop(); // Stop any dangling session
      const recognition = new SpeechConstructor();
      recognition.continuous = true; // Keep listening across natural pauses
      recognition.interimResults = true; // Stream uncommitted words in real time
      recognition.lang = this.langLocale; // e.g. "en-IN", "hi-IN", "ta-IN"
      recognition.maxAlternatives = 1;
      this.accumulatedFinalText = '';

      recognition.onstart = () => { this.callbacks.onStart?.(); };
      recognition.onresult = (event: any) => {
        let sessionFinal = '';
        let sessionInterim = '';
        for (let i = 0; i < event.results.length; i++) {
          const res = event.results[i];
          const text = res[0]?.transcript || '';
          if (res.isFinal) {
            sessionFinal += text + ' ';
          } else {
            sessionInterim += text + ' ';
          }
        }
        if (sessionFinal) {
          this.accumulatedFinalText = sessionFinal.trim();
          this.callbacks.onFinalResult?.(this.accumulatedFinalText);
        }
        if (sessionInterim) {
          const combined = `${this.accumulatedFinalText} ${sessionInterim}`.trim();
          this.callbacks.onInterimResult?.(combined);
        }
      };
      recognition.onerror = (event: any) => {
        const mapped = mapSpeechError(event);
        if (mapped.code !== 'aborted') {
          this.callbacks.onError?.(mapped.message, mapped.code);
        }
      };
      recognition.onend = () => { this.callbacks.onEnd?.(); };

      this.recognition = recognition;
      recognition.start();
      return true;
    } catch (err: any) {
      const mapped = mapSpeechError(err);
      this.callbacks.onError?.(mapped.message, mapped.code);
      return false;
    }
  }

  public stop(): void {
    if (this.recognition) {
      try { this.recognition.stop(); } catch {}
      this.recognition = null;
    }
  }

  public cancel(): void {
    if (this.recognition) {
      try { this.recognition.abort(); } catch {}
      this.recognition = null;
    }
    this.accumulatedFinalText = '';
  }
}
```
---

### Step 2.2: Frontend Voice Input UI Component (`VoiceInputControl.tsx`)
```tsx
// VoiceInputControl.tsx
import React, { useState, useRef, useEffect, useCallback } from 'react';
import { SpeechSession, isSpeechRecognitionSupported } from './speechRecognition';

interface VoiceInputControlProps {
  currentText: string;
  onTextChange: (newText: string) => void;
  locale?: string; // Default: 'en-US' or 'en-IN'
  disabled?: boolean;
}

export const VoiceInputControl: React.FC<VoiceInputControlProps> = ({
  currentText,
  onTextChange,
  locale = 'en-US',
  disabled = false,
}) => {
  const [isListening, setIsListening] = useState<boolean>(false);
  const [interimText, setInterimText] = useState<string>('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const sessionRef = useRef<SpeechSession | null>(null);
  const baseTextRef = useRef<string>('');
  const supported = isSpeechRecognitionSupported();

  useEffect(() => {
    return () => {
      sessionRef.current?.cancel();
    };
  }, []);

  const handleStart = useCallback(() => {
    if (disabled || !supported) return;
    setErrorMessage(null);
    setInterimText('');
    baseTextRef.current = currentText;
    const session = new SpeechSession(locale, {
      onStart: () => setIsListening(true),
      onInterimResult: (text) => setInterimText(text),
      onFinalResult: (finalText) => {
        setInterimText('');
        const prefix = baseTextRef.current ? `${baseTextRef.current.trim()} ` : '';
        onTextChange(`${prefix}${finalText}`.trim());
      },
      onError: (msg) => {
        setErrorMessage(msg);
        setIsListening(false);
      },
      onEnd: () => setIsListening(false),
    });
    sessionRef.current = session;
    session.start();
  }, [currentText, disabled, locale, onTextChange, supported]);

  const handleStop = useCallback(() => {
    sessionRef.current?.stop();
    setIsListening(false);
    setInterimText('');
  }, []);

  return (
    <div style={{ position: 'relative', display: 'inline-flex', alignItems: 'center' }}>
      <button
        type="button"
        onClick={isListening ? handleStop : handleStart}
        disabled={disabled || !supported}
        style={{
          padding: '8px 14px',
          borderRadius: '20px',
          backgroundColor: isListening ? '#ef4444' : '#2563eb',
          color: '#ffffff',
          border: 'none',
          cursor: disabled ? 'not-allowed' : 'pointer',
          display: 'flex',
          alignItems: 'center',
          gap: '6px',
          fontWeight: 600,
        }}
        title={!supported ? 'Speech not supported in this browser' : isListening ? 'Stop recording' : 'Start speaking'}
      >
        <span>{isListening ? '⏹ Stop' : '🎙️ Speak'}</span>
      </button>

      {/* Real‑time speaking banner */}
      {isListening && (
        <div
          style={{
            position: 'absolute',
            bottom: '120%',
            left: 0,
            backgroundColor: '#1f2937',
            color: '#f9fafb',
            padding: '8px 12px',
            borderRadius: '8px',
            fontSize: '0.85rem',
            whiteSpace: 'nowrap',
            boxShadow: '0 4px 6px -1px rgba(0, 0, 0, 0.1)',
          }}
        >
          {interimText ? `"${interimText}"` : 'Listening... Speak now.'}
        </div>
      )}

      {/* Error notification */}
      {errorMessage && (
        <div style={{ color: '#dc2626', fontSize: '0.8rem', marginLeft: '8px' }}>
          ⚠️ {errorMessage}
        </div>
      )}
    </div>
  );
};
```
---

## 3. Voice Output (Text‑to‑Speech / TTS)
For consistent, high‑fidelity audio across all devices, generate speech on the **backend** and stream/return audio data to the browser.

### Dual‑Provider Fallback Architecture
1. **Primary Provider (AWS Polly or OpenAI TTS / Google Cloud TTS):** High‑quality neural synthesis.
2. **Fallback Provider (`gTTS` – Google Text‑to‑Speech Python library):** Free, no credentials, used when primary fails.

---

### Step 3.1: Python Backend TTS Service (`tts_service.py`)
```python
# tts_service.py
from abc import ABC, abstractmethod
import base64, io, logging
from typing import Any, Dict
import boto3
from gtts import gTTS

logger = logging.getLogger(__name__)

class BaseTTSProvider(ABC):
    @abstractmethod
    def generate_speech(self, text: str, language: str) -> Dict[str, Any]:
        """Returns {'success': bool, 'audio_base64': str, 'error': str, 'provider': str}"""
        pass

class PollyTTSProvider(BaseTTSProvider):
    """Primary AWS Polly TTS Provider."""
    VOICE_MAP = {
        "en": ("en-IN", "Aditi"),
        "hi": ("hi-IN", "Aditi"),
        "en-US": ("en-US", "Joanna"),
    }
    def __init__(self, region_name: str = "ap-south-1"):
        self.region_name = region_name
    def generate_speech(self, text: str, language: str) -> Dict[str, Any]:
        if language not in self.VOICE_MAP:
            return {"success": False, "audio_base64": None, "error": f"Language '{language}' not configured for AWS Polly.", "provider": "AWS_Polly"}
        lang_code, voice_id = self.VOICE_MAP[language]
        try:
            client = boto3.client("polly", region_name=self.region_name)
            res = client.synthesize_speech(
                Text=text[:2000],
                OutputFormat="mp3",
                VoiceId=voice_id,
                LanguageCode=lang_code,
            )
            audio_bytes = res["AudioStream"].read()
            b64_audio = base64.b64encode(audio_bytes).decode("utf-8")
            return {"success": True, "audio_base64": f"data:audio/mp3;base64,{b64_audio}", "error": None, "provider": "AWS_Polly"}
        except Exception as err:
            logger.warning("AWS Polly failed: %s", err)
            return {"success": False, "audio_base64": None, "error": str(err), "provider": "AWS_Polly"}

class GTTSProvider(BaseTTSProvider):
    """Zero‑configuration fallback using Google Text‑to‑Speech (gTTS)."""
    def generate_speech(self, text: str, language: str) -> Dict[str, Any]:
        try:
            tts = gTTS(text=text[:2000], lang=language, slow=False)
            fp = io.BytesIO()
            tts.write_to_fp(fp)
            audio_bytes = fp.getvalue()
            b64_audio = base64.b64encode(audio_bytes).decode("utf-8")
            return {"success": True, "audio_base64": f"data:audio/mp3;base64,{b64_audio}", "error": None, "provider": "gTTS"}
        except Exception as err:
            logger.warning("gTTS failed: %s", err)
            return {"success": False, "audio_base64": None, "error": str(err), "provider": "gTTS"}

class TTSService:
    """Unified Service: Tries primary Polly first, then gracefully falls back to gTTS."""
    def __init__(self):
        self.primary = PollyTTSProvider()
        self.fallback = GTTSProvider()
    def generate_speech(self, text: str, language: str = "en") -> Dict[str, Any]:
        if not text or not text.strip():
            return {"success": False, "audio_base64": None, "error": "Empty text provided."}
        # Primary
        res = self.primary.generate_speech(text, language)
        if res.get("success"):
            return res
        # Fallback
        fb_res = self.fallback.generate_speech(text, language)
        if fb_res.get("success"):
            return fb_res
        return {"success": False, "audio_base64": None, "error": "Both primary and fallback voice synthesis providers failed.", "provider": "Failed"}

default_tts_service = TTSService()
```
---

### Step 3.2: FastAPI Endpoint (`routers/voice.py`)
```python
# routers/voice.py
from fastapi import APIRouter
from pydantic import BaseModel
from tts_service import default_tts_service

router = APIRouter()

class VoiceSynthesizeRequest(BaseModel):
    text: str
    language: str = "en"

class VoiceSynthesizeResponse(BaseModel):
    success: bool
    audio_base64: str | None = None
    provider: str | None = None
    error: str | None = None

@router.post("/api/v1/voice/synthesize", response_model=VoiceSynthesizeResponse)
def synthesize_voice(req: VoiceSynthesizeRequest):
    result = default_tts_service.generate_speech(text=req.text, language=req.language)
    return VoiceSynthesizeResponse(**result)
```
---

### Step 3.3: Frontend Voice Player Component (`VoicePlayer.tsx`)
```tsx
// VoicePlayer.tsx
import React, { useState, useRef } from 'react';

interface VoicePlayerProps {
  textToSpeak: string;
  language?: string;
}

export const VoicePlayer: React.FC<VoicePlayerProps> = ({ textToSpeak, language = 'en' }) => {
  const [loading, setLoading] = useState<boolean>(false);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const handlePlay = async () => {
    if (audioUrl && audioRef.current) {
      audioRef.current.play();
      return;
    }
    setLoading(true);
    try {
      const response = await fetch('/api/v1/voice/synthesize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: textToSpeak, language }),
      });
      const data = await response.json();
      if (data.success && data.audio_base64) {
        setAudioUrl(data.audio_base64);
        setTimeout(() => audioRef.current?.play(), 50);
      } else {
        alert(data.error || 'Failed to synthesize audio.');
      }
    } catch (err) {
      console.error('TTS request error:', err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', maxWidth: '320px' }}>
      <button
        onClick={handlePlay}
        disabled={loading || !textToSpeak}
        style={{
          padding: '8px 16px',
          backgroundColor: '#10b981',
          color: '#ffffff',
          borderRadius: '8px',
          fontWeight: 600,
          border: 'none',
          cursor: loading ? 'wait' : 'pointer',
        }}
      >
        {loading ? '⏳ Generating Audio...' : '🔊 Listen to Response'}
      </button>
      {audioUrl && (
        <audio ref={audioRef} controls src={audioUrl} style={{ width: '100%', height: '36px' }} />
      )}
    </div>
  );
};
```
---

## 4. Multi‑Language & Locale Reference
To support multilingual voice recognition (STT) and speech synthesis (TTS), pair ISO language codes with BCP‑47 locale codes:
| Language | ISO Code | STT Browser Locale (`recognition.lang`) | AWS Polly Voice | gTTS Code |
| :--- | :--- | :--- | :--- | :--- |
| **English (India)** | `en` | `en-IN` | Aditi / Raveena | `en` |
| **English (US)** | `en-US` | `en-US` | Joanna / Matthew | `en` |
| **Hindi** | `hi` | `hi-IN` | Aditi | `hi` |
| **Tamil** | `ta` | `ta-IN` | *(fallback to gTTS)* | `ta` |
| **Telugu** | `te` | `te-IN` | *(fallback to gTTS)* | `te` |
| **Kannada** | `kn` | `kn-IN` | *(fallback to gTTS)* | `kn` |
| **Marathi** | `mr` | `mr-IN` | *(fallback to gTTS)* | `mr` |
| **Spanish** | `es` | `es-ES` | Lucia / Enrique | `es` |
---

## 5. Production Checklist & Pitfalls
1. **HTTPS Requirement:** Chrome, Safari, Edge, and Android WebView will block microphone access on non‑secure origins. Run over `https://` in staging/production (only `localhost` is exempt).
2. **Autoplay Policy:** Modern browsers block `<audio>.play()` unless triggered by a user click. Always attach audio fetching/playback to an explicit button.
3. **Audio Transport via Base64 Data URI:** Returning `data:audio/mp3;base64,...` avoids temporary S3 files.
4. **Text Truncation for Voice:** Keep spoken summaries under 1‑2 k characters; strip markdown/links before sending to TTS.
5. **Continuous Transcription Cleanup:** Call `session.stop()` or `session.cancel()` in a React `useEffect` cleanup to release the microphone when the component unmounts.
---

*End of Guide*
