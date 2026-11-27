# Unified text and voice assistant

The field-area chat uses one query submission path for typed text and browser-transcribed speech. Voice playback synthesizes the text already returned by that query; it never issues a second intelligence query.

## Interaction modes

- Text to text: type a question and press Enter or Send.
- Voice to text: choose English or Tamil, press the microphone, stop when finished, review the transcript, then submit it.
- Text to voice and voice to voice: enable automatic voice output or use the play control on an answer.
- Shift+Enter inserts a line break. The language and voice-output preferences are stored in browser local storage.

Speech recognition uses the browser Web Speech API and therefore depends on browser support, microphone permission, HTTPS in production, and the browser vendor's recognition service. Raw microphone audio is not uploaded to this backend or stored by the application.

## Server speech configuration

`POST /api/v1/voice/synthesize` requires the existing signed analysis session and CSRF header. Requests are validated, rate limited with the existing per-user limiter, capped at 4,000 characters, and returned with `Cache-Control: no-store`.

Server speech is disabled by default:

```env
VOICE_TTS_PROVIDER=disabled
VOICE_AWS_REGION=ap-south-1
VOICE_POLLY_ENGLISH_VOICE=Kajal
VOICE_POLLY_ENGINE=neural
VOICE_ALLOW_GTTS=false
```

After AWS access, voice availability, and cost authorization are verified, set `VOICE_TTS_PROVIDER=polly`. Credentials come only from the normal AWS credential provider chain or an IAM role and are never sent to the frontend. English is configured for Polly. Tamil intentionally falls back to browser speech unless an approved provider is configured.

For an explicitly approved prototype, install the optional `gTTS` package, set `VOICE_TTS_PROVIDER=gtts`, and set `VOICE_ALLOW_GTTS=true`. Do not send confidential property, owner, or tenant information to that unofficial provider.

When the backend provider is disabled or unavailable, the frontend uses the browser Speech Synthesis API where supported. Text remains visible if every speech provider fails.

## Validation

Run:

```powershell
cd frontend
npm run lint
npm run build

cd ..
$env:PYTHONPATH='E:\FAIPROJECT\backend'
& 'E:\FAIPROJECT\backend-ai-venv\Scripts\python.exe' -m unittest backend.tests.test_voice
```

Manual checks require a browser because microphone permission, interim transcription, autoplay restrictions, English/Tamil voice availability, pause/stop behavior, and unsupported-browser handling cannot be proven by unit tests.

## Current boundaries

- The assistant only reports data returned by the existing saved-observation, rooftop/solar, location, and map-query services.
- Field-area questions are interpreted by the existing Nova Lite natural-language query engine without requiring a selected street. The validated plan can select saved urban assets, buildings, filters, counts, and review queues; it cannot generate SQL or arbitrary map code.
- Queries such as "show every observation" and "show all road signs" return every matching saved record up to `FIELD_AREA_QUERY_MAX_RESULTS` (10,000 by default). Selecting a street narrows the same query workflow.
- Selected street and current map state provide follow-up context. General cross-session conversational memory and translation are not enabled.
- Tamil speech input and output controls are present, but the underlying saved-data query service does not yet guarantee Tamil intent recognition or translated answers.
- Image attachment is a visible reference only; image analysis remains disconnected and is labelled as such in the interface.
- Map actions remain the existing typed allowlisted callbacks. Arbitrary model-generated JavaScript or SQL is not executed.
