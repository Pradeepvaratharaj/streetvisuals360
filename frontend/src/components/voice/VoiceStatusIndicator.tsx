import type { VoiceStatus } from '../../types/voice'

const STATUS_LABELS: Partial<Record<VoiceStatus, string>> = {
  listening: 'Listening…',
  transcribing: 'Transcribing…',
  processing: 'Processing…',
  generating_audio: 'Preparing audio…',
  speaking: 'Speaking…',
  completed: 'Ready',
  error: 'Voice unavailable',
}

export function VoiceStatusIndicator({ status, detail }: { status: VoiceStatus; detail?: string }) {
  const label = detail || STATUS_LABELS[status]
  if (!label || status === 'idle') return null
  return (
    <div className={`voice-status voice-status--${status}`} role={status === 'error' ? 'alert' : 'status'}>
      {(status === 'listening' || status === 'processing' || status === 'generating_audio') && (
        <span aria-hidden="true" className="voice-status__dot" />
      )}
      {label}
    </div>
  )
}
