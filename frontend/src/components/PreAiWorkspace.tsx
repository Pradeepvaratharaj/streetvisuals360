import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  type CurrentLocationContext,
  type BuildingObservation,
  fetchMockAnalytics,
  fetchResolvedStreet,
  type LocationAddress,
  routePreAiQuery,
  updateMockObservationReview,
  type LocationResolution,
  type MockAnalytics,
  type MockReviewStatus,
  type PreAiObservation,
  type ResolvedStreet,
  type StreetPreparation,
  querySavedUrbanAssets,
  querySavedSatelliteReviews,
  type UrbanAssetInventoryItem,
  type UrbanAssetModelView,
} from '../services/api'
import type { RoadClickLocation } from './GoogleStudyAreaMap'

type PreAiWorkspaceProps = {
  analysisAddress: LocationAddress | null
  analysisPreparation: StreetPreparation | null
  analysisStreet: ResolvedStreet | null
  analysisStreetViewLocation: RoadClickLocation | null
  currentLocation: CurrentLocationContext | null
  buildingAnalysisActive: boolean
  onAnalyzeCurrentLocation: () => Promise<ResolvedStreet>
  onDoAnalysisCurrentLocation: () => Promise<ResolvedStreet>
  onResolvedStreetChange: (
    street: ResolvedStreet | null,
    preparation?: StreetPreparation | null,
  ) => void
  onObservationsChange: (observations: PreAiObservation[]) => void
  onUrbanQueryResults: (observations: UrbanAssetInventoryItem[] | null) => void
  onBuildingQueryResults: (observations: BuildingObservation[] | null) => void
  onQueryGapResults: (locations: Array<{ lat: number; lng: number }> | null) => void
  onSatelliteQueryResults: (buildingIds: string[]) => void
  onReviewEvidence: (observationId: number) => void
  inventoryModelProvider: UrbanAssetModelView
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
  analysisAddress,
  analysisPreparation,
  analysisStreet,
  analysisStreetViewLocation,
  currentLocation,
  buildingAnalysisActive,
  onAnalyzeCurrentLocation,
  onDoAnalysisCurrentLocation,
  onResolvedStreetChange,
  onObservationsChange,
  onUrbanQueryResults,
  onBuildingQueryResults,
  onQueryGapResults,
  onSatelliteQueryResults,
  onReviewEvidence,
  inventoryModelProvider,
  onDomainChange,
}: PreAiWorkspaceProps) {
  const [query, setQuery] = useState('')
  const [loadState, setLoadState] = useState<LoadState>('idle')
  const [notice, setNotice] = useState('')
  const [resolution, setResolution] = useState<LocationResolution | null>(null)
  const [preparation, setPreparation] = useState<StreetPreparation | null>(null)
  const [analytics, setAnalytics] = useState<MockAnalytics | null>(null)
  const [analyticsStreetId, setAnalyticsStreetId] = useState<string | null>(null)
  const [activeDomain, setActiveDomain] = useState<'urban_intelligence' | 'building_property' | null>(null)
  const [observations, setObservations] = useState<PreAiObservation[]>([])
  const [selectedObservation, setSelectedObservation] = useState<PreAiObservation | null>(null)
  const [dashboardFilter, setDashboardFilter] = useState<DashboardFilter>('all')
  const [currentAnalysisPending, setCurrentAnalysisPending] = useState(false)
  const [urbanQuery, setUrbanQuery] = useState<Awaited<ReturnType<typeof querySavedUrbanAssets>> | null>(null)
  const [urbanQueryStreetId, setUrbanQueryStreetId] = useState<string | null>(null)
  const visibleUrbanQuery = urbanQueryStreetId === analysisStreet?.street_id ? urbanQuery : null

  useEffect(() => {
    onBuildingQueryResults(null)
    onQueryGapResults(null)
  }, [analysisStreet?.street_id, onBuildingQueryResults, onQueryGapResults])

  const runQuery = async (event: FormEvent) => {
    event.preventDefault()
    const value = query.trim()
    if (!value) return
    setLoadState('loading')
    const satelliteQuestion = /\b(rooftops?|solar|panels?)\b/i.test(value)
    if (satelliteQuestion) {
      setNotice('Searching saved human-reviewed rooftop and solar observations…')
      setUrbanQuery(null)
      onUrbanQueryResults(null)
      try {
        const result = await querySavedSatelliteReviews(value)
        onSatelliteQueryResults(result.matched_building_ids)
        onDomainChange('satellite_intelligence')
        setNotice(result.message)
        setLoadState('ready')
      } catch (error) {
        onSatelliteQueryResults([])
        setNotice(error instanceof Error ? error.message : 'Satellite review search failed.')
        setLoadState('error')
      }
      return
    }
    const hasStreetContext = Boolean(analysisStreet || currentLocation)
    setNotice(analysisStreet
      ? 'Asking Nova Lite about saved urban asset observations...'
      : currentLocation
        ? 'Resolving the selected street before asking Nova Lite...'
        : 'Analyzing your query...')
    setUrbanQuery(null)
    setUrbanQueryStreetId(null)
    onBuildingQueryResults(null)
    onQueryGapResults(null)
    onUrbanQueryResults(hasStreetContext ? [] : null)
    let queryStreet = analysisStreet
    if (!queryStreet && currentLocation) {
      try {
        queryStreet = await onAnalyzeCurrentLocation()
      } catch (error) {
        onUrbanQueryResults(null)
        setLoadState('error')
        setNotice(error instanceof Error
          ? error.message
          : 'The selected street could not be prepared for an urban asset query.')
        return
      }
    }
    if (queryStreet) {
      try {
        const routed = await querySavedUrbanAssets(
          value,
          queryStreet.street_id,
          inventoryModelProvider === 'all' ? undefined : inventoryModelProvider,
        )
        setUrbanQuery(routed)
        setUrbanQueryStreetId(queryStreet.street_id)
        onUrbanQueryResults(routed.observations)
        onBuildingQueryResults(routed.building_observations)
        onQueryGapResults(routed.gap_locations.flatMap((gap) => {
          const coordinates = gap.location.coordinates
          return gap.location.type === 'Point'
            && Array.isArray(coordinates)
            && typeof coordinates[0] === 'number'
            && typeof coordinates[1] === 'number'
            ? [{ lat: coordinates[1], lng: coordinates[0] }]
            : []
        }))
        setObservations([])
        setSelectedObservation(null)
        onObservationsChange([])
        setAnalytics(null)
        setAnalyticsStreetId(null)
        if (routed.domain === 'urban' || routed.domain === 'combined') {
          setActiveDomain('urban_intelligence')
          onDomainChange('urban_intelligence')
        } else if (routed.domain === 'building') {
          setActiveDomain('building_property')
          onDomainChange('building_property')
        }
        setNotice(routed.message)
        setLoadState(routed.status === 'success' || routed.status === 'no_observations'
          ? 'ready'
          : 'error')
      } catch (error) {
        onUrbanQueryResults(null)
        setLoadState('error')
        setNotice(error instanceof Error
          ? error.message
          : 'Nova Lite could not search saved urban asset observations.')
      }
      return
    }
    const streetIntelligenceQuestion = /\b(buildings?|commercial|residential|floors?|property|records?|street\s*lights?|electric\s*poles?|road\s*signs?|signboards?|dustbins?|assets?|confidence|review\s*queue|selected\s*streets?|detect(?:ed|ion)?)\b/i.test(value)
    const includesLocationPhrase = /\b(?:in|on|at)\s+[\p{L}\p{N}]/iu.test(value)
    if (streetIntelligenceQuestion && !includesLocationPhrase) {
      setLoadState('error')
      setNotice('Select a street on the map first, then submit this query again. The query will search saved observations for that selected street.')
      return
    }
    try {
      const routed = await routePreAiQuery(value)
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
          setAnalyticsStreetId(street.street_id)
        } else {
          setActiveDomain(null)
          setAnalytics(null)
          setAnalyticsStreetId(null)
        }
      } else if (routed.resolution) {
        onResolvedStreetChange(null)
        setActiveDomain(null)
        setAnalytics(null)
        setAnalyticsStreetId(null)
      }
      setNotice(
        routed.status === 'success'
        && routed.structured_query.domain === 'location'
        && Boolean(street)
          ? ''
          : routed.status === 'validation_error'
            && /supported asset or building target/i.test(routed.message)
              ? 'Click a road on the map to select a street, then ask Nova Lite about its saved urban asset observations.'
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
      if (resolution?.street) {
        setAnalytics(await fetchMockAnalytics(resolution.street.street_id))
        setAnalyticsStreetId(resolution.street.street_id)
      }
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

  const analyzeCurrentLocation = async () => {
    setCurrentAnalysisPending(true)
    setLoadState('loading')
    setNotice('Preparing the current street for analysis...')
    try {
      await onDoAnalysisCurrentLocation()
      setNotice(buildingAnalysisActive
        ? 'Building analysis started for this street. Saved observations will appear as views finish.'
        : '')
      setLoadState('ready')
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'The current street could not be analyzed.')
      setLoadState('error')
    } finally {
      setCurrentAnalysisPending(false)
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

  const displayedPreparation = analysisPreparation ?? preparation
  const activeAddress = analysisStreet ? analysisAddress : currentLocation?.address ?? null
  const activeObservations = analysisStreet
    ? observations.filter((observation) => observation.street_id === analysisStreet.street_id)
    : []
  const dashboardTitle = activeDomain === 'building_property'
    ? 'Building & Property Dashboard'
    : 'Urban Intelligence Dashboard'

  return (
    <section className="pre-ai-workspace" aria-label="Street intelligence query">
      <form className="workspace-query simplified-workspace-query" onSubmit={runQuery}>
        <label htmlFor="workspace-query">
          {analysisStreet || currentLocation
            ? 'Ask Nova Lite about urban assets'
            : 'Ask Street Visuals 360'}
        </label>
        <div>
          <input
            id="workspace-query"
            onChange={(event) => setQuery(event.target.value)}
            placeholder={analysisStreet || currentLocation
              ? 'Ask about road signs, poles, street lights, dustbins...'
              : 'Search a location or click a road to query its saved urban assets...'}
            value={query}
          />
          <button disabled={loadState === 'loading'} type="submit">Ask</button>
        </div>
      </form>

      {notice && (
        <p className={`pre-ai-notice pre-ai-notice--${loadState}`} aria-live="polite">{notice}</p>
      )}

      {visibleUrbanQuery && ['urban', 'combined'].includes(visibleUrbanQuery.domain) && (
        <section className="mock-results urban-query-results">
          <header>
            <strong>Saved urban asset matches</strong>
            <span>{visibleUrbanQuery.observations.length} found</span>
          </header>
          {visibleUrbanQuery.observations.length > 0 && (
            <div>
              {visibleUrbanQuery.observations.slice(0, 8).map((observation) => (
                <button
                  key={observation.observation_id}
                  onClick={() => onReviewEvidence(observation.observation_id)}
                  type="button"
                >
                  <strong>{titleCase(observation.asset_type)}</strong>
                  <small>
                    {Math.round(observation.confidence * 100)}% confidence ·{' '}
                    {observation.model.provider === 'ultralytics' ? 'YOLO' : 'Nova Lite'}
                  </small>
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {visibleUrbanQuery && visibleUrbanQuery.building_observations.length > 0 && (
        <section className="mock-results urban-query-results">
          <header>
            <strong>{visibleUrbanQuery.structured_query.operation === 'review_queue'
              ? 'Floor-count review queue'
              : 'Saved building matches'}</strong>
            <span>{visibleUrbanQuery.building_observations.length} found</span>
          </header>
          <div>
            {visibleUrbanQuery.building_observations.slice(0, 8).map((observation) => (
              <button key={observation.observation_id} type="button">
                <strong>{titleCase(observation.building_use || 'Not available')}</strong>
                <small>
                  {observation.visible_floors == null
                    ? 'Visible floors: Not available'
                    : `${observation.visible_floors} visible floor${observation.visible_floors === 1 ? '' : 's'}`}
                  {' - '}{observation.floor_confidence == null
                    ? 'confidence Not available'
                    : `${Math.round(observation.floor_confidence * 100)}% floor confidence`}
                </small>
              </button>
            ))}
          </div>
        </section>
      )}

      {visibleUrbanQuery && visibleUrbanQuery.gap_locations.length > 0 && (
        <section className="mock-results urban-query-results">
          <header>
            <strong>Saved-evidence gaps</strong>
            <span>{visibleUrbanQuery.gap_locations.length} sampled locations</span>
          </header>
          <p>No saved detection was found within the requested interval. This does not confirm that the physical asset is absent.</p>
        </section>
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

      {(analysisStreet || currentLocation) && (
        <div className="resolved-street-card">
          <span>{analysisStreet ? 'Analysis street' : 'Current location'}</span>
          <div className="resolved-street-card__title-row">
            <strong>{analysisStreet?.display_name || activeAddress?.street_name || 'Unnamed road'}</strong>
            <div className="resolved-street-card__coordinate">
              <span>{analysisStreet && analysisStreetViewLocation
                ? 'Current Street View location'
                : 'Centroid'}</span>
              <b>{analysisStreet
                ? analysisStreetViewLocation
                  ? `${analysisStreetViewLocation.lat.toFixed(6)}, ${analysisStreetViewLocation.lng.toFixed(6)}`
                  : `${analysisStreet.center.lat.toFixed(6)}, ${analysisStreet.center.lng.toFixed(6)}`
                : currentLocation
                  ? `${currentLocation.position.lat.toFixed(6)}, ${currentLocation.position.lng.toFixed(6)}`
                  : 'Unavailable'}</b>
            </div>
          </div>
          {analysisStreet && (
            <small>{analysisStreet.road_ids.length} connected road segment(s)</small>
          )}
          <dl>
            <div><dt>Village / Locality</dt><dd>{activeAddress?.locality || 'Unavailable'}</dd></div>
            <div><dt>Taluk</dt><dd>{activeAddress?.taluk || 'Unavailable'}</dd></div>
            <div><dt>District</dt><dd>{activeAddress?.district || 'Unavailable'}</dd></div>
            {analysisStreet && displayedPreparation && (
              <div>
                <dt>Street View locations</dt>
                <dd>{displayedPreparation.unique_panorama_count}</dd>
              </div>
            )}
          </dl>
          {currentLocation && (
            <button
              className="current-location-analysis-button"
              disabled={currentAnalysisPending}
              onClick={() => void analyzeCurrentLocation()}
              type="button"
            >
              {currentAnalysisPending ? 'Preparing...' : 'Do Analysis'}
            </button>
          )}
        </div>
      )}

      {analysisStreet && analytics && analyticsStreetId === analysisStreet.street_id && (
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

      {activeObservations.length > 0 && (
        <section className="mock-results">
          <header><strong>Query results</strong><span>{activeObservations.length} observation(s)</span></header>
          <div>
            {activeObservations.map((observation) => (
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

      {analysisStreet && selectedObservation?.street_id === analysisStreet.street_id && (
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
