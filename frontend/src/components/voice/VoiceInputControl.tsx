type VoiceInputControlProps = {
  supported: boolean
  isListening: boolean
  onStart: () => void
  onStop: () => void
  onCancel: () => void
  disabled?: boolean
}

export function VoiceInputControl({
  supported,
  isListening,
  onStart,
  onStop,
  onCancel,
  disabled = false,
}: VoiceInputControlProps) {
  return (
    <div className="voice-input-controls">
      <button
        aria-label={isListening ? 'Stop voice input' : 'Start voice input'}
        aria-pressed={isListening}
        className={`map-chat-tool${isListening ? ' is-active' : ''}`}
        disabled={disabled || !supported}
        onClick={isListening ? onStop : onStart}
        title={!supported ? 'Speech recognition is unavailable in this browser' : isListening ? 'Stop voice input' : 'Start voice input'}
        type="button"
      >
        {isListening ? (
          <svg aria-hidden="true" viewBox="0 0 24 24"><rect height="10" rx="1.5" width="10" x="7" y="7" /></svg>
        ) : (
          <svg aria-hidden="true" viewBox="0 0 24 24">
            <rect height="11" rx="4" width="7" x="8.5" y="3" />
            <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3m-3 0h6" />
          </svg>
        )}
      </button>
      {isListening && (
        <button className="voice-cancel" onClick={onCancel} type="button">Cancel</button>
      )}
    </div>
  )
}
