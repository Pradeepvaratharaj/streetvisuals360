import { useState, type FormEvent } from 'react'
import Brand from './Brand'
import SearchPanel from './SearchPanel'
import StudyAreaMap from './StudyAreaMap'

type PlatformWorkspaceProps = {
  onExit: () => void
}

function PlatformWorkspace({ onExit }: PlatformWorkspaceProps) {
  const [queryNotice, setQueryNotice] = useState('')

  const submitQuery = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setQueryNotice('Query processing is a future integration.')
  }

  return (
    <main className="workspace">
      <header className="workspace-header">
        <Brand compact />
        <div className="workspace-state">
          <span className="status-dot" /> Interface preview · connections pending
        </div>
        <button className="back-button" onClick={onExit} type="button">
          <span aria-hidden="true">←</span> Return to website
        </button>
      </header>

      <div className="workspace-grid">
        <aside className="workspace-tools">
          <div className="workspace-panel-heading">
            <span className="section-kicker">Explore an area</span>
            <h1>Urban intelligence</h1>
          </div>
          <SearchPanel compact />
          <div className="workspace-divider" />
          <form className="query-box" onSubmit={submitQuery}>
            <label htmlFor="workspace-query">Ask about an area</label>
            <textarea
              id="workspace-query"
              placeholder="Example: Show observations that require review…"
              rows={4}
            />
            <button type="submit">Run query <span aria-hidden="true">→</span></button>
            <p aria-live="polite">{queryNotice || 'Natural-language queries are not connected yet.'}</p>
          </form>
          <div className="layer-preview">
            <span>Future layers</span>
            <label><input disabled type="checkbox" /> Parcels</label>
            <label><input disabled type="checkbox" /> Buildings</label>
            <label><input disabled type="checkbox" /> Urban assets</label>
            <label><input disabled type="checkbox" /> Review status</label>
          </div>
        </aside>

        <StudyAreaMap />

        <aside className="workspace-inspector">
          <div className="inspector-heading">
            <div>
              <span className="section-kicker">Selection details</span>
              <h2>Evidence panel</h2>
            </div>
            <span className="demo-pill">No analysis data</span>
          </div>

          <div className="inspector-card">
            <span>Parcel information</span>
            <strong>No parcel selected</strong>
            <p>Reference fields will load after a parcel is selected.</p>
          </div>
          <div className="inspector-card">
            <span>Building information</span>
            <strong>Awaiting selection</strong>
            <p>AI-derived observations will remain clearly labeled here.</p>
          </div>
          <div className="streetview-placeholder">
            <div className="street-lines" aria-hidden="true"><i /><i /><i /></div>
            <span>Street View context</span>
            <strong>Approved integration pending</strong>
          </div>
          <div className="evidence-list">
            <div><span>AI observations</span><strong>Not analyzed</strong></div>
            <div><span>Evidence</span><strong>Not available</strong></div>
            <div><span>Match status</span><strong>Awaiting comparison</strong></div>
          </div>
          <p className="inspector-footnote">
            This workspace displays the official study boundary only. It does not display
            official parcel/property data, AI results, or Street View imagery.
          </p>
        </aside>
      </div>
    </main>
  )
}

export default PlatformWorkspace
