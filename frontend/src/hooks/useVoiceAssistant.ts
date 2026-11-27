import { useCallback, useRef, useState } from 'react'
import { useAudioPlayback } from './useAudioPlayback'
import { browserSpeechSupported, requestSpeech, speakWithBrowser } from '../services/voiceService'
import { localeForLanguage, type VoiceLanguage, type VoiceStatus } from '../types/voice'

export function useVoiceAssistant() {
  const [status, setStatus] = useState<VoiceStatus>('idle')
  const [provider, setProvider] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [browserPaused, setBrowserPaused] = useState(false)
  const requestControllerRef = useRef<AbortController | null>(null)
  const browserPlaybackRef = useRef(false)
  const { isPlaying, isPaused, play, pause: pauseAudio, resume: resumeAudio, stop: stopAudio } = useAudioPlayback()

  const stop = useCallback(() => {
    requestControllerRef.current?.abort()
    requestControllerRef.current = null
    browserPlaybackRef.current = false
    setBrowserPaused(false)
    stopAudio()
    setStatus('idle')
  }, [stopAudio])

  const speak = useCallback(async (text: string, language: VoiceLanguage) => {
    requestControllerRef.current?.abort()
    stopAudio()
    browserPlaybackRef.current = false
    setBrowserPaused(false)
    const controller = new AbortController()
    requestControllerRef.current = controller
    setError('')
    setProvider(null)
    setStatus('generating_audio')
    try {
      const result = await requestSpeech(text, language, controller.signal)
      if (requestControllerRef.current !== controller) return
      if (!result.audio_base64) throw new Error(result.error || 'Server speech returned no audio.')
      setProvider(result.provider)
      setStatus('speaking')
      await play(result.audio_base64)
      if (requestControllerRef.current !== controller) return
      requestControllerRef.current = null
      setStatus('completed')
      return
    } catch (serverError) {
      if (controller.signal.aborted) return
      if (!browserSpeechSupported()) {
        setStatus('error')
        setError(serverError instanceof Error ? serverError.message : 'Speech output is unavailable.')
        return
      }
    }
    requestControllerRef.current = null
    browserPlaybackRef.current = true
    setProvider('Browser')
    setStatus('speaking')
    speakWithBrowser(text, localeForLanguage(language), {
      onEnd: () => {
        browserPlaybackRef.current = false
        setBrowserPaused(false)
        setStatus('completed')
      },
      onError: () => {
        browserPlaybackRef.current = false
        setBrowserPaused(false)
        setStatus('error')
        setError('Browser speech playback failed. The text response is still available.')
      },
    })
  }, [play, stopAudio])

  const pause = useCallback(() => {
    if (browserPlaybackRef.current) {
      window.speechSynthesis.pause()
      setBrowserPaused(true)
    }
    else pauseAudio()
  }, [pauseAudio])

  const resume = useCallback(() => {
    if (browserPlaybackRef.current) {
      window.speechSynthesis.resume()
      setBrowserPaused(false)
    }
    else void resumeAudio()
  }, [resumeAudio])

  return { status, provider, error, isPlaying: isPlaying || status === 'speaking', isPaused: isPaused || browserPaused, speak, pause, resume, stop }
}
