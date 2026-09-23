import { useMemo, useState, type FormEvent } from 'react'
import {
  fetchMockAnalytics,
  fetchResolvedStreet,
  routePreAiQuery,
  updateMockObservationReview,
  type LocationResolution,
  type MockAnalytics,
  type MockReviewStatus,
  type PreAiObservation,
  type ResolvedStreet,
  type StreetPreparation,
} from '../services/api'

type PreAiWorkspaceProps = {
  analysisStreet: ResolvedStreet | null
  onResolvedStreetChange: (
    street: ResolvedStreet | null,
    preparation?: StreetPreparation | null,
  ) => void
  onObservationsChange: (observations: PreAiObservation[]) => void
  onDomainChange: (
    domain: 'location' | 'urban_intelligence' | 'building_property' | 'satellite_intelligence'
  ) => void
}

type LoadState = 'idle' | 'loading' | 'ready' | 'error'
type DashboardFilter = 'all' | 'matched' | 'unmatched' | 'task5'

function titleCase(value: string): string {
  return value.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function PreAiWorkspace({
  analysisStreet,
  onResolvedStreetChange,
  onObservationsChange,
  onDomainChange,
}: PreAiWorkspaceProps) {
  const [query, setQuery] = useState('')
  const [loadState, setLoadState] = useState<LoadState>('idle')
  const [notice, setNotice] = useState('')
  const [resolution, setResolution] = useState<LocationResolution | null>(null)
  const [preparation, setPreparation] = useState<StreetPreparation | null>(null)
  const [analytics, setAnalytics] = useState<MockAnalytics | null>(null)
  const [activeDomain, setActiveDomain] = useState<'urban_intelligence' | 'building_property' | null>(null)
  const [observations, setObservations] = useState<PreAiObservation[]>([])
  const [selectedObservation, setSelectedObservation] = useState<PreAiObservation | null>(null)
  const [dashboardFilter, setDashboardFilter] = useState<DashboardFilter>('all')

  const runQuery = async (event: FormEvent) => {
    event.preventDefault()
    const value = query.trim()
    if (!value) return
    setLoadState('loading')
    setNotice('Analyzing your query...')
    try {
      const routed = await routePreAiQuery(value, analysisStreet?.street_id)
      onDomainChange(routed.structured_query.domain)
      if (routed.resolution) {
        setResolution(routed.resolution)
        setPreparation(routed.streetview_preparation)
      }
      setObservations(routed.observations)
      setSelectedObservation(routed.observations[0] ?? null)
      onObservationsChange(routed.observations)
      const street = routed.resolution?.street
      if (street) {
        onResolvedStreetChange(street, routed.streetview_preparation)
        if (
          routed.structured_query.domain === 'urban_intelligence'
          || routed.structured_query.domain === 'building_property'
        ) {
          setActiveDomain(routed.structured_query.domain)
          setAnalytics(await fetchMockAnalytics(street.street_id))
        } else {
          setActiveDomain(null)
          setAnalytics(null)
        }
      } else if (routed.resolution) {
        onResolvedStreetChange(null)
        setActiveDomain(null)
        setAnalytics(null)
      }
      setNotice(
        routed.status === 'success'
        && routed.structured_query.domain === 'location'
        && Boolean(street)
          ? ''
          : routed.message,
      )
      setLoadState(routed.status === 'success' || routed.status === 'no_observations' ? 'ready' : 'error')
    } catch {
      setLoadState('error')
      setNotice('The query could not be routed. Confirm that the backend is available.')
    }
  }

  const reviewObservation = async (status: MockReviewStatus) => {
    if (!selectedObservation) return
    try {
      const updated = await updateMockObservationReview(selectedObservation.observation_id, status)
      const update = (items: PreAiObservation[]) => items.map(
        (item) => item.observation_id === updated.observation_id ? updated : item,
      )
      setObservations(update)
      onObservationsChange(update(observations))
      setSelectedObservation(updated)
      if (resolution?.street) setAnalytics(await fetchMockAnalytics(resolution.street.street_id))
      setNotice(`Review status updated to ${titleCase(status)}.`)
    } catch {
      setNotice('The review status could not be updated.')
    }
  }

  const focusAnalyticsStreet = async (streetId: string) => {
    try {
      const street = await fetchResolvedStreet(streetId)
      onResolvedStreetChange(street)
      setResolution({
        status: 'resolved', query: street.display_name, cached: true,
        google_requests: 0, street, candidates: [], error_code: null,
      })
    } catch {
      setNotice('The selected street could not be focused on the map.')
    }
  }

  const filteredDashboardObservations = useMemo(() => {
    const items = analytics?.observations ?? []
    if (dashboardFilter === 'unmatched') {
      return items.filter((item) => item.attributes.match_status === 'unmatched')
    }
    if (dashboardFilter === 'matched') {
      return items.filter((item) => item.attributes.match_status === 'matched')
    }
    if (dashboardFilter === 'task5') {
      return items.filter((item) => (
        item.attributes.match_status === 'unmatched'
        && item.attributes.building_usage === 'commercial'
        && (item.attributes.visible_floors ?? 0) > 2
      ))
    }
    return items
  }, [analytics, dashboardFilter])

  const maxStreetValue = Math.max(
    1,
    ...(analytics?.by_street.map((street) => street.unmatched_building_count) ?? [1]),
  )

  const displayedStreet = resolution?.street ?? analysisStreet
  const dashboardTitle = activeDomain === 'building_property'
    ? 'Building & Property Dashboard'
    : 'Urban Intelligence Dashboard'

  return (
    <section className="pre-ai-workspace" aria-label="Street intelligence query">
      <header className="pre-ai-heading">
        <div><strong>Street Visuals 360 Intelligence</strong></div>
      </header>

      <form className="workspace-query simplified-workspace-query" onSubmit={runQuery}>
        <label htmlFor="workspace-query">Ask Street Visuals 360</label>
        <div>
          <input
            id="workspace-query"
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Ask about a street, building, property or urban asset..."
            value={query}
          />
          <button disabled={loadState === 'loading'} type="submit">Analyze</button>
        </div>
      </form>

      {notice && (
        <p className={`pre-ai-notice pre-ai-notice--${loadState}`} aria-live="polite">{notice}</p>
      )}

      {resolution?.status === 'ambiguous' && resolution.candidates.length > 0 && (
        <div className="ambiguity-list">
          {resolution.candidates.map((candidate, index) => (
            <div key={`${candidate.display_name}-${index}`}>
              <strong>{candidate.display_name}</strong>
              <small>Road IDs: {candidate.road_ids.join(', ')}</small>
            </div>
          ))}
        </div>
      )}

      {displayedStreet && (
        <div className="resolved-street-card">
          <span>Analysis street</span>
          <strong>{displayedStreet.display_name}</strong>
          <small>
            {displayedStreet.road_ids.length} connected road segment(s)
          </small>
          {preparation && (
            <dl>
              <div><dt>Street View locations</dt><dd>{preparation.unique_panorama_count}</dd></div>
              <div><dt>Coverage status</dt><dd>{titleCase(preparation.status)}</dd></div>
            </dl>
          )}
        </div>
      )}

      {analytics && (
        <section className="working-dashboard">
          <header><strong>{dashboardTitle}</strong><small>Current Analysis Street</small></header>
          <div className="working-kpis">
            <div><span>Assets</span><b>{analytics.kpis.asset_count}</b></div>
            <div><span>Buildings</span><b>{analytics.kpis.building_count}</b></div>
            <div><span>Commercial</span><b>{analytics.kpis.commercial_building_count}</b></div>
            <div><span>Matched</span><b>{analytics.kpis.matched_building_count}</b></div>
            <div><span>Unmatched</span><b>{analytics.kpis.unmatched_building_count}</b></div>
            <div><span>Priority matches</span><b>{analytics.kpis.task_five_count}</b></div>
          </div>
          <div className="dashboard-filters" aria-label="Dashboard filters">
            {(['all', 'matched', 'unmatched', 'task5'] as DashboardFilter[]).map((filter) => (
              <button
                aria-pressed={dashboardFilter === filter}
                className={dashboardFilter === filter ? 'is-active' : ''}
                key={filter}
                onClick={() => setDashboardFilter(filter)}
                type="button"
              >
                {filter === 'task5' ? 'Commercial >2 floors unmatched' : titleCase(filter)}
              </button>
            ))}
          </div>
          <p className="dashboard-filter-count">{filteredDashboardObservations.length} record(s) in filter</p>
          <div className="street-bar-chart" aria-label="Unmatched buildings by street">
            <strong>Unmatched buildings by street</strong>
            {analytics.by_street.map((street) => (
              <button key={street.street_id} onClick={() => focusAnalyticsStreet(street.street_id)} type="button">
                <span>{street.street_name}</span>
                <i style={{ width: `${Math.max(8, street.unmatched_building_count / maxStreetValue * 100)}%` }} />
                <b>{street.unmatched_building_count}</b>
              </button>
            ))}
          </div>
        </section>
      )}

      {observations.length > 0 && (
        <section className="mock-results">
          <header><strong>Query results</strong><span>{observations.length} observation(s)</span></header>
          <div>
            {observations.map((observation) => (
              <button
                className={selectedObservation?.observation_id === observation.observation_id ? 'is-active' : ''}
                key={observation.observation_id}
                onClick={() => setSelectedObservation(observation)}
                type="button"
              >
                <strong>{titleCase(observation.object_type)}</strong>
                <small>{Math.round(observation.confidence * 100)}% · {titleCase(observation.review_status)}</small>
              </button>
            ))}
          </div>
        </section>
      )}

      {selectedObservation && (
        <section className="evidence-review-panel">
          <header><strong>Evidence &amp; Human Review</strong></header>
          <dl>
            <div><dt>Object</dt><dd>{titleCase(selectedObservation.object_type)}</dd></div>
            <div><dt>Street</dt><dd>{selectedObservation.street_name}</dd></div>
            <div><dt>Road ID</dt><dd>{selectedObservation.road_id}</dd></div>
            <div><dt>Panorama</dt><dd>{selectedObservation.panorama_id ?? 'Unavailable'}</dd></div>
            <div><dt>Imagery</dt><dd>{selectedObservation.imagery_date ?? 'Unknown'}</dd></div>
            <div><dt>Confidence</dt><dd>{Math.round(selectedObservation.confidence * 100)}%</dd></div>
            <div><dt>Usage</dt><dd>{titleCase(selectedObservation.attributes.building_usage ?? 'not applicable')}</dd></div>
            <div><dt>Visible floors</dt><dd>{selectedObservation.attributes.visible_floors ?? '—'}</dd></div>
            <div><dt>OCR</dt><dd>{selectedObservation.attributes.ocr_text ?? '—'}</dd></div>
            <div><dt>Property match</dt><dd>{titleCase(selectedObservation.attributes.match_status ?? 'not applicable')}</dd></div>
            <div><dt>Review</dt><dd>{titleCase(selectedObservation.review_status)}</dd></div>
          </dl>
          <div className="review-actions">
            <button onClick={() => reviewObservation('approved')} type="button">Approve</button>
            <button onClick={() => reviewObservation('rejected')} type="button">Reject</button>
            <button onClick={() => reviewObservation('needs_review')} type="button">Needs review</button>
            <button onClick={() => reviewObservation('pending_review')} type="button">Reopen</button>
          </div>
        </section>
      )}
    </section>
  )
}

export default PreAiWorkspace
