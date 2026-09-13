import { useState, type FormEvent } from 'react'

const searchModes = ['Location', 'Survey Number', 'Patta'] as const
type SearchMode = (typeof searchModes)[number]

const placeholders: Record<SearchMode, string> = {
  Location: 'Enter an area or street',
  'Survey Number': 'Enter a survey number',
  Patta: 'Enter a patta reference',
}

type SearchPanelProps = {
  compact?: boolean
}

function SearchPanel({ compact = false }: SearchPanelProps) {
  const [mode, setMode] = useState<SearchMode>('Location')
  const [notice, setNotice] = useState('')

  const submitSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setNotice('Demo only — parcel search will connect to PostGIS in a later step.')
  }

  return (
    <div className={`search-panel ${compact ? 'search-panel--compact' : ''}`}>
      <div className="search-tabs" role="tablist" aria-label="Parcel search type">
        {searchModes.map((searchMode) => (
          <button
            aria-selected={mode === searchMode}
            className={mode === searchMode ? 'is-active' : ''}
            key={searchMode}
            onClick={() => {
              setMode(searchMode)
              setNotice('')
            }}
            role="tab"
            type="button"
          >
            {searchMode}
          </button>
        ))}
      </div>
      <form className="search-form" onSubmit={submitSearch}>
        <label className="sr-only" htmlFor={compact ? 'workspace-search' : 'landing-search'}>
          Search by {mode}
        </label>
        <span className="search-form__icon" aria-hidden="true">⌖</span>
        <input
          id={compact ? 'workspace-search' : 'landing-search'}
          placeholder={placeholders[mode]}
          type="search"
        />
        <button type="submit">Search</button>
      </form>
      <p className="search-note" aria-live="polite">
        {notice || 'Preview interface — no live parcel lookup is performed yet.'}
      </p>
    </div>
  )
}

export default SearchPanel
