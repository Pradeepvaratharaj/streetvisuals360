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
  const [, setRoadSummary] = useState<RoadSummary | null>(null)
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
        `${result.metadata_requests ?? 0} new metadata request(s), ${result.cached_sample_count} cached; ${result.unique_panorama_count} unique panoramas.`,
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
          <span className="status-dot" /> Live map · prototype intelligence workspace
        </div>
        <button className="back-button" onClick={onExit} type="button">
          <span aria-hidden="true">←</span>
          <span className="back-label-wide">Return to website</span>
          <span className="back-label-short">Home</span>
        </button>
      </header>

      <div className="workspace-grid">
        <GoogleStudyAreaMap
          onRoadSelect={handleRoadSelect}
          onSummaryLoad={handleSummaryLoad}
          dataRevision={selectionRevision}
          streetViewPanel={(
            <StreetViewPanel road={selectedRoad} location={roadClickLocation} />
          )}
        />

        <aside className="workspace-intelligence">
          <div className="intelligence-heading">
            <div>
              <span className="section-kicker">Map services</span>
              <h1>Urban Intelligence</h1>
            </div>
            <span className="demo-pill">Prototype</span>
          </div>

          <section className="intelligence-section">
            <div className="intelligence-section__heading">
              <span>01</span>
              <div><strong>Property / area search</strong><small>Reference lookup preview</small></div>
            </div>
            <SearchPanel compact />
          </section>

          <section className="intelligence-section">
            <div className="intelligence-section__heading">
              <span>02</span>
              <div><strong>AI analysis</strong><small>Query interface · not connected yet</small></div>
            </div>
            <form className="query-box" onSubmit={submitQuery}>
              <label className="sr-only" htmlFor="workspace-query">Ask about an area</label>
              <textarea
                id="workspace-query"
                placeholder="Example: Show observations that require review…"
                rows={3}
              />
              <button type="submit">Run query <span aria-hidden="true">→</span></button>
              <p aria-live="polite">{queryNotice || 'No AI inference is performed in this preview.'}</p>
            </form>
          </section>

          <section className="intelligence-section intelligence-section--details">
            <div className="intelligence-section__heading">
              <span>03</span>
              <div><strong>Selected feature</strong><small>Road, reference, and evidence details</small></div>
            </div>

            {selectedRoad ? (
              <div className="road-detail-card">
                <span>Street / road segment</span>
                <h3>{selectedRoad.properties.street_name || 'Unnamed road'}</h3>
                <dl>
                  <div><dt>OSM ID</dt><dd>{selectedRoad.properties.source_id}</dd></div>
                  <div><dt>Road type</dt><dd>{selectedRoad.properties.road_type}</dd></div>
                  <div><dt>Length</dt><dd>{selectedRoad.properties.length_m.toFixed(1)} m</dd></div>
                  <div>
                    <dt>Analysis street</dt>
                    <dd>{selectedRoad.properties.selected_for_analysis ? 'Member' : 'Not selected'}</dd>
                  </div>
                  <div><dt>Street View</dt><dd>{selectedRoad.properties.streetview_status}</dd></div>
                  <div>
                    <dt>Samples</dt>
                    <dd>{roadStreetView?.sample_count ?? 0} representative</dd>
                  </div>
                  <div>
                    <dt>Available samples</dt>
                    <dd>{roadStreetView?.available_sample_count ?? 0}</dd>
                  </div>
                  <div>
                    <dt>Unavailable samples</dt>
                    <dd>{roadStreetView?.unavailable_sample_count ?? 0}</dd>
                  </div>
                  <div><dt>Sample errors</dt><dd>{roadStreetView?.error_sample_count ?? 0}</dd></div>
                  <div>
                    <dt>Last metadata check</dt>
                    <dd>
                      {roadStreetView?.checked_at
                        ? new Date(roadStreetView.checked_at).toLocaleString()
                        : 'Not checked'}
                    </dd>
                  </div>
                  <div><dt>Unique panoramas</dt><dd>{roadStreetView?.unique_panorama_count ?? 0}</dd></div>
                </dl>
                <div className="road-detail-actions">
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
                  <button
                    className="streetview-check-button"
                    disabled={streetViewCheckPending}
                    onClick={checkStreetViewMetadata}
                    type="button"
                  >
                    {streetViewCheckPending ? 'Checking metadata...' : 'Check Street View'}
                  </button>
                </div>
                <p className="road-selection-notice" aria-live="polite">
                  {selectionNotice || streetViewCheckNotice || roadStreetView?.coverage_note}
                </p>
                <small>Independent reference: OpenStreetMap / ODbL</small>
              </div>
            ) : (
              <div className="selected-feature-empty">
                <strong>Select a road on the map</strong>
                <p>Road attributes and representative Street View status will appear here.</p>
              </div>
            )}

            <div className="reference-status-list">
              <div><span>Parcel reference</span><strong>No parcel selected</strong></div>
              <div><span>Building information</span><strong>Awaiting selection</strong></div>
            </div>
            <div className="evidence-list">
              <div><span>AI observations</span><strong>Not analyzed</strong></div>
              <div><span>Evidence</span><strong>Not available</strong></div>
              <div><span>Match status</span><strong>Awaiting comparison</strong></div>
            </div>
          </section>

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
