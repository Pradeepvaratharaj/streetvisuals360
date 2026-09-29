import { useState, type FormEvent } from 'react'
import type { PropertySearchContext, PropertySearchMode } from '../types/intelligence'

const searchModes = ['Location', 'Survey Number', 'Patta', 'ULPIN', 'Shop Name'] as const
type SearchMode = (typeof searchModes)[number] & PropertySearchMode

const placeholders: Record<SearchMode, string> = {
  Location: 'Enter an area or street',
  'Survey Number': 'Enter a survey number',
  Patta: 'Enter a patta reference',
  ULPIN: 'Enter a ULPIN',
  'Shop Name': 'Enter a shop name',
}

type SearchPanelProps = {
  compact?: boolean
  onSearch?: (context: PropertySearchContext) => void
}

function SearchPanel({ compact = false, onSearch }: SearchPanelProps) {
  const [mode, setMode] = useState<SearchMode>('Location')
  const [query, setQuery] = useState('')
  const [notice, setNotice] = useState('')

  const submitSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const normalized = query.trim()
    if (!normalized) {
      setNotice(`Enter a ${mode.toLowerCase()} to search.`)
      return
    }
    onSearch?.({ mode, query: normalized })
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
          onChange={(event) => setQuery(event.target.value)}
          placeholder={placeholders[mode]}
          type="search"
          value={query}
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
