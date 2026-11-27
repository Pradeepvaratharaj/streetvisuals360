import { VOICE_LANGUAGES, type VoiceLanguage } from '../../types/voice'

type LanguageSelectorProps = {
  value: VoiceLanguage
  onChange: (language: VoiceLanguage) => void
  disabled?: boolean
}

export function LanguageSelector({ value, onChange, disabled = false }: LanguageSelectorProps) {
  return (
    <label className="voice-language">
      <span className="sr-only">Assistant language</span>
      <select
        aria-label="Assistant language"
        disabled={disabled}
        onChange={(event) => onChange(event.target.value as VoiceLanguage)}
        value={value}
      >
        {VOICE_LANGUAGES.map((language) => (
          <option key={language.code} value={language.code}>{language.label}</option>
        ))}
      </select>
    </label>
  )
}
