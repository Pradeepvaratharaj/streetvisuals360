import { useEffect } from 'react'
import { useVoiceAssistant } from '../../hooks/useVoiceAssistant'
import type { VoiceLanguage } from '../../types/voice'
import { VoiceStatusIndicator } from './VoiceStatusIndicator'

type VoicePlayerProps = {
  text: string
  language: VoiceLanguage
  autoPlayToken?: number
  onSpeakingChange?: (speaking: boolean) => void
}

export function VoicePlayer({ text, language, autoPlayToken = 0, onSpeakingChange }: VoicePlayerProps) {
  const { status, provider, error, isPlaying, isPaused, speak, pause, resume, stop } = useVoiceAssistant()

  useEffect(() => {
    onSpeakingChange?.(isPlaying)
  }, [isPlaying, onSpeakingChange])

  useEffect(() => {
    if (autoPlayToken > 0 && text) void speak(text, language)
  }, [autoPlayToken, language, speak, text])

  useEffect(() => stop, [stop, text, language])

  const copy = async () => navigator.clipboard.writeText(text)
  return (
    <div className="voice-player">
      <button
        aria-label="Play response audio"
        disabled={!text}
        onClick={() => void speak(text, language)}
        type="button"
      >
        ▶
      </button>
      {isPlaying && (
        <>
          <button aria-label={isPaused ? 'Resume response audio' : 'Pause response audio'} onClick={isPaused ? resume : pause} type="button">
            {isPaused ? '▶' : 'Ⅱ'}
          </button>
          <button aria-label="Stop response audio" onClick={stop} type="button">■</button>
        </>
      )}
      <button aria-label="Copy response" disabled={!text} onClick={() => void copy()} type="button">⧉</button>
      <VoiceStatusIndicator status={status} detail={error || (provider && status === 'completed' ? `Audio: ${provider}` : undefined)} />
    </div>
  )
}
