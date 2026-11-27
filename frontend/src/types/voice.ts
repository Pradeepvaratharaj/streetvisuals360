export type VoiceLanguage = 'en' | 'ta'
export type SpeechLocale = 'en-IN' | 'ta-IN'
export type VoiceStatus =
  | 'idle'
  | 'listening'
  | 'transcribing'
  | 'processing'
  | 'generating_audio'
  | 'speaking'
  | 'completed'
  | 'error'

export type SpeechSynthesisResult = {
  success: boolean
  audio_base64: string | null
  provider: string | null
  error: string | null
}

export const VOICE_LANGUAGES: ReadonlyArray<{
  code: VoiceLanguage
  label: string
  locale: SpeechLocale
}> = [
  { code: 'en', label: 'English', locale: 'en-IN' },
  { code: 'ta', label: 'தமிழ்', locale: 'ta-IN' },
]

export function localeForLanguage(language: VoiceLanguage): SpeechLocale {
  return VOICE_LANGUAGES.find((item) => item.code === language)?.locale ?? 'en-IN'
}
