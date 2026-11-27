type VoiceOutputToggleProps = {
  enabled: boolean
  onChange: (enabled: boolean) => void
}

export function VoiceOutputToggle({ enabled, onChange }: VoiceOutputToggleProps) {
  return (
    <label className="voice-output-toggle" title="Automatically read new answers aloud">
      <input
        checked={enabled}
        onChange={(event) => onChange(event.target.checked)}
        type="checkbox"
      />
      <svg aria-hidden="true" viewBox="0 0 24 24">
        <path d="M4 10v4h4l5 4V6l-5 4H4Z" />
        {enabled ? <path d="M16 9a4 4 0 0 1 0 6m2-8a7 7 0 0 1 0 10" /> : <path d="m17 10 4 4m0-4-4 4" />}
      </svg>
      <span className="sr-only">Voice output</span>
    </label>
  )
}
