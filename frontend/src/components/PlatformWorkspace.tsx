import { useCallback, useEffect, useState, type FormEvent } from 'react'
import Brand from './Brand'
import SearchPanel from './SearchPanel'
import GoogleStudyAreaMap, { type RoadClickLocation } from './GoogleStudyAreaMap'
import StreetViewPanel from './StreetViewPanel'
import {
  checkRoadStreetView,
  fetchRoadStreetView,
  updateRoadSelection,
  type RoadFeature,
  type RoadSummary,
  type RoadStreetViewResult,
} from '../services/api'

type PlatformWorkspaceProps = {
  onExit: () => void
}

function PlatformWorkspace({ onExit }: PlatformWorkspaceProps) {
  const [queryNotice, setQueryNotice] = useState('')
  const [selectedRoad, setSelectedRoad] = useState<RoadFeature | null>(null)
  const [roadClickLocation, setRoadClickLocation] = useState<RoadClickLocation | null>(null)
  const [roadStreetView, setRoadStreetView] = useState<RoadStreetViewResult | null>(null)
  const [roadSummary, setRoadSummary] = useState<RoadSummary | null>(null)
  const [selectionRevision, setSelectionRevision] = useState(0)
  const [selectionNotice, setSelectionNotice] = useState('')
  const [selectionPending, setSelectionPending] = useState(false)
  const [streetViewCheckPending, setStreetViewCheckPending] = useState(false)
  const [streetViewCheckNotice, setStreetViewCheckNotice] = useState('')
  const selectedRoadId = selectedRoad?.properties.id

  const handleRoadSelect = useCallback((
    road: RoadFeature | null,
    location: RoadClickLocation | null,
  ) => {
    setSelectedRoad(road)
    setRoadClickLocation(location)
    setRoadStreetView(null)
    setSelectionNotice('')
    setStreetViewCheckNotice('')
  }, [])

  const handleSummaryLoad = useCallback((summary: RoadSummary | null) => {
    setRoadSummary(summary)
  }, [])

  useEffect(() => {
    if (selectedRoadId === undefined) return

    const abortController = new AbortController()
    fetchRoadStreetView(selectedRoadId, abortController.signal)
      .then(setRoadStreetView)
      .catch(() => setRoadStreetView(null))
    return () => abortController.abort()
  }, [selectedRoadId])

  const toggleRoadSelection = async () => {
    if (!selectedRoad || selectionPending) return

    setSelectionPending(true)
    setSelectionNotice('')
    try {
      const result = await updateRoadSelection(
        selectedRoad.properties.id,
        !selectedRoad.properties.selected_for_analysis,
      )
      setSelectedRoad(result.road)
      setRoadSummary(result.summary)
      setSelectionRevision((revision) => revision + 1)
      setSelectionNotice('Analysis-street selection updated.')
    } catch {
      setSelectionNotice('Selection could not be updated. Confirm that FastAPI is running.')
    } finally {
      setSelectionPending(false)
    }
  }

  const checkStreetViewMetadata = async () => {
    if (!selectedRoad || streetViewCheckPending) return

    setStreetViewCheckPending(true)
    setStreetViewCheckNotice('')
    try {
      const result = await checkRoadStreetView(selectedRoad.properties.id)
      setRoadStreetView(result)
      setSelectedRoad({
        ...selectedRoad,
        properties: {
          ...selectedRoad.properties,
          streetview_status: result.streetview_status,
        },
      })
      setSelectionRevision((revision) => revision + 1)
      setStreetViewCheckNotice(
        `Checked ${result.sample_count} representative samples; ${result.unique_panorama_count} unique panoramas.`,
      )
    } catch {
      setStreetViewCheckNotice('Metadata check failed. No Street View imagery was requested.')
    } finally {
      setStreetViewCheckPending(false)
    }
  }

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
            <span>Map layers</span>
            <label><input checked disabled readOnly type="checkbox" /> Study area</label>
            <label><input checked disabled readOnly type="checkbox" /> Road network</label>
            <label><input checked disabled readOnly type="checkbox" /> Street View availability</label>
            <label><input disabled type="checkbox" /> Mock parcels (outside area)</label>
          </div>
          <div className="analysis-summary" aria-live="polite">
            <span>Prototype road coverage</span>
            {roadSummary ? (
              <>
                <strong>{roadSummary.selected_streets} segments</strong>
                <p>{roadSummary.total_length_km.toFixed(2)} km selected</p>
                <small className={roadSummary.coverage_target_met ? 'is-met' : ''}>
                  {roadSummary.coverage_target_met ? '3 km target met' : 'Below 3 km target'}
                </small>
              </>
            ) : (
              <p>Waiting for road summary...</p>
            )}
          </div>
        </aside>

        <GoogleStudyAreaMap
          onRoadSelect={handleRoadSelect}
          onSummaryLoad={handleSummaryLoad}
          dataRevision={selectionRevision}
        />

        <aside className="workspace-inspector">
          <div className="inspector-heading">
            <div>
              <span className="section-kicker">Selection details</span>
              <h2>Evidence panel</h2>
            </div>
            <span className="demo-pill">{selectedRoad ? 'Road selected' : 'Select a road'}</span>
          </div>

          {selectedRoad ? (
            <div className="road-detail-card">
              <span>Street / road segment</span>
              <h3>{selectedRoad.properties.street_name || 'Unnamed road'}</h3>
              <dl>
                <div><dt>Road type</dt><dd>{selectedRoad.properties.road_type}</dd></div>
                <div><dt>Length</dt><dd>{selectedRoad.properties.length_m.toFixed(1)} m</dd></div>
                <div><dt>Area character</dt><dd>{selectedRoad.properties.area_character}</dd></div>
                <div>
                  <dt>Analysis selection</dt>
                  <dd>{selectedRoad.properties.selected_for_analysis ? 'Selected' : 'Not selected'}</dd>
                </div>
                <div><dt>Street View</dt><dd>{selectedRoad.properties.streetview_status}</dd></div>
                <div><dt>Analysis</dt><dd>{selectedRoad.properties.analysis_status}</dd></div>
                <div>
                  <dt>Coverage basis</dt>
                  <dd>{roadStreetView?.sample_count ? 'Representative samples' : 'Not checked'}</dd>
                </div>
                <div>
                  <dt>Imagery date</dt>
                  <dd>{roadStreetView?.samples.find((sample) => sample.imagery_date)?.imagery_date || 'Not available'}</dd>
                </div>
                <div>
                  <dt>Panoramas</dt>
                  <dd>{roadStreetView?.unique_panorama_count ?? 0}</dd>
                </div>
              </dl>
              <button
                className="road-selection-button"
                disabled={selectionPending}
                onClick={toggleRoadSelection}
                type="button"
              >
                {selectionPending
                  ? 'Updating...'
                  : selectedRoad.properties.selected_for_analysis
                    ? 'Remove from analysis streets'
                    : 'Select for analysis'}
              </button>
              <p className="road-selection-notice" aria-live="polite">{selectionNotice}</p>
              <button
                className="streetview-check-button"
                disabled={
                  streetViewCheckPending || !selectedRoad.properties.selected_for_analysis
                }
                onClick={checkStreetViewMetadata}
                type="button"
              >
                {streetViewCheckPending ? 'Checking metadata...' : 'Check representative Street View'}
              </button>
              <p className="road-selection-notice" aria-live="polite">
                {streetViewCheckNotice || roadStreetView?.coverage_note}
              </p>
              <small>Independent reference: OpenStreetMap / ODbL</small>
            </div>
          ) : (
            <div className="inspector-card">
              <span>Road information</span>
              <strong>No road selected</strong>
              <p>Click a road line on the map to inspect its stored attributes.</p>
            </div>
          )}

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
          <StreetViewPanel road={selectedRoad} location={roadClickLocation} />
          <div className="evidence-list">
            <div><span>AI observations</span><strong>Not analyzed</strong></div>
            <div><span>Evidence</span><strong>Not available</strong></div>
            <div><span>Match status</span><strong>Awaiting comparison</strong></div>
          </div>
          <p className="inspector-footnote">
            The map combines the official boundary, independent-reference OpenStreetMap roads,
            and permitted interactive Google Street View. Representative metadata checks do not
            claim complete Street View coverage. No imagery is downloaded or stored.
          </p>
        </aside>
      </div>
    </main>
  )
}

export default PlatformWorkspace
