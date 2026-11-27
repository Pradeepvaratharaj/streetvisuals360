import { synthesizeVoice } from './api'
import type { SpeechSynthesisResult, VoiceLanguage } from '../types/voice'

export async function requestSpeech(
  text: string,
  language: VoiceLanguage,
  signal?: AbortSignal,
): Promise<SpeechSynthesisResult> {
  return synthesizeVoice(text, language, signal)
}

export function browserSpeechSupported(): boolean {
  return 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window
}

export function speakWithBrowser(
  text: string,
  locale: string,
  handlers: { onEnd: () => void; onError: () => void },
): SpeechSynthesisUtterance {
  window.speechSynthesis.cancel()
  const utterance = new SpeechSynthesisUtterance(text)
  utterance.lang = locale
  utterance.onend = handlers.onEnd
  utterance.onerror = handlers.onError
  window.speechSynthesis.speak(utterance)
  return utterance
}
