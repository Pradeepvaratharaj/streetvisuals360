import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Brand from './Brand'
import GoogleStudyAreaMap, {
  type LogicalStreetContext,
  type RoadClickLocation,
} from './GoogleStudyAreaMap'
import IntelligenceWorkspace from './IntelligenceWorkspace'
import StreetViewPanel from './StreetViewPanel'
import {
  checkClickedStreetView,
  fetchRoad,
  type PreAiObservation,
  type ResolvedStreet,
  type StreetPreparation,
  updateRoadSelection,
  type ClickedStreetViewResult,
  type RoadFeature,
  type RoadSummary,
} from '../services/api'
import type { IntelligenceMapCallbacks, MapFocusTarget } from '../types/intelligence'

type PlatformWorkspaceProps = {
  onExit: () => void
}

function PlatformWorkspace({ onExit }: PlatformWorkspaceProps) {
  const [selectedRoad, setSelectedRoad] = useState<RoadFeature | null>(null)
  const [roadClickLocation, setRoadClickLocation] = useState<RoadClickLocation | null>(null)
  const [streetViewPosition, setStreetViewPosition] = useState<RoadClickLocation | null>(null)
  const [currentLogicalStreet, setCurrentLogicalStreet] = useState<LogicalStreetContext | null>(null)
  const [clickedStreetView, setClickedStreetView] = useState<ClickedStreetViewResult | null>(null)
  const [, setRoadSummary] = useState<RoadSummary | null>(null)
  const [selectionRevision, setSelectionRevision] = useState(0)
  const [selectionNotice, setSelectionNotice] = useState('')
  const [selectionPending, setSelectionPending] = useState(false)
  const [streetViewCheckPending, setStreetViewCheckPending] = useState(false)
  const [streetViewVisible, setStreetViewVisible] = useState(false)
  const [streetViewCheckNotice, setStreetViewCheckNotice] = useState('')
  const [streetViewSelectionSource, setStreetViewSelectionSource] = useState<'map' | 'analysis' | null>(null)
  const [mapFocusTarget, setMapFocusTarget] = useState<MapFocusTarget | null>(null)
  const [resolvedStreet, setResolvedStreet] = useState<ResolvedStreet | null>(null)
  const [resultObservations, setResultObservations] = useState<PreAiObservation[]>([])
  const streetViewRequestRevision = useRef(0)
  const selectedRoadId = selectedRoad?.properties.id

  const handleRoadSelect = useCallback((
    road: RoadFeature | null,
    location: RoadClickLocation | null,
  ) => {
    streetViewRequestRevision.current += 1
    if (!road || !location) {
      setSelectedRoad(null)
      setRoadClickLocation(null)
      setStreetViewPosition(null)
      setClickedStreetView(null)
      setStreetViewCheckPending(false)
      setStreetViewVisible(false)
      setStreetViewSelectionSource(null)
      setStreetViewCheckNotice('')
      return
    }
    setSelectedRoad(road)
    setRoadClickLocation(location)
    setStreetViewPosition(null)
    setCurrentLogicalStreet(null)
    setClickedStreetView(null)
    setStreetViewCheckPending(true)
    setStreetViewVisible(true)
    setStreetViewSelectionSource('map')
    setSelectionNotice('')
    setStreetViewCheckNotice('')
  }, [])

  const handleSummaryLoad = useCallback((summary: RoadSummary | null) => {
    setRoadSummary(summary)
  }, [])

  const handleStreetViewPositionChange = useCallback((location: RoadClickLocation) => {
    setStreetViewPosition(location)
  }, [])

  const handleResolvedStreetChange = useCallback(async (
    street: ResolvedStreet | null,
    preparation?: StreetPreparation | null,
  ) => {
    setResolvedStreet(street)
    if (!street || !preparation) return

    const requestRevision = ++streetViewRequestRevision.current
    const start = preparation.analysis_locations.find((location) => (
      location.validation_state === 'available'
      && Boolean(location.panorama_id)
      && Boolean(location.panorama_coordinates)
    ))

    setStreetViewSelectionSource('analysis')
    setStreetViewCheckPending(true)
    setStreetViewCheckNotice('Opening Street View at the Analysis Street...')

    if (!start?.panorama_id || !start.panorama_coordinates) {
      setSelectedRoad(null)
      setRoadClickLocation(null)
      setStreetViewPosition(null)
      setClickedStreetView(null)
      setStreetViewVisible(false)
      setStreetViewCheckPending(false)
      setStreetViewCheckNotice('No verified Street View location is available for this Analysis Street.')
      return
    }

    try {
      const road = await fetchRoad(start.road_id)
      if (requestRevision !== streetViewRequestRevision.current) return

      const checkpoint = {
        lat: start.checkpoint.latitude,
        lng: start.checkpoint.longitude,
      }
      const panoramaPosition = {
        lat: start.panorama_coordinates.latitude,
        lng: start.panorama_coordinates.longitude,
      }
      setSelectedRoad(road)
      setRoadClickLocation(checkpoint)
      setStreetViewPosition(panoramaPosition)
      setCurrentLogicalStreet(null)
      setClickedStreetView({
        road_id: start.road_id,
        clicked_latitude: checkpoint.lat,
        clicked_longitude: checkpoint.lng,
        cached: true,
        cache_distance_m: 0,
        metadata_requests: 0,
        availability: 'available',
        status_detail: 'CACHED_ANALYSIS_STREET_START',
        panorama_id: start.panorama_id,
        panorama_latitude: panoramaPosition.lat,
        panorama_longitude: panoramaPosition.lng,
        imagery_date: start.imagery_date,
        panorama_road_distance_m: start.panorama_road_distance_m,
        checked_at: null,
      })
      setStreetViewVisible(true)
      setStreetViewCheckNotice('Street View opened at the start of the Analysis Street.')
    } catch {
      if (requestRevision !== streetViewRequestRevision.current) return
      setSelectedRoad(null)
      setRoadClickLocation(null)
      setStreetViewPosition(null)
      setClickedStreetView(null)
      setStreetViewVisible(false)
      setStreetViewCheckNotice('The Analysis Street was selected, but Street View could not be opened.')
    } finally {
      if (requestRevision === streetViewRequestRevision.current) {
        setStreetViewCheckPending(false)
      }
    }
  }, [])

  useEffect(() => {
    if (
      streetViewSelectionSource !== 'map'
      || selectedRoadId === undefined
      || !roadClickLocation
    ) return

    const abortController = new AbortController()
    checkClickedStreetView(
      selectedRoadId,
      roadClickLocation.lat,
      roadClickLocation.lng,
      abortController.signal,
    )
      .then((result) => {
        if (result.availability === 'available' && result.panorama_id) {
          setClickedStreetView(result)
          setStreetViewPosition({
            lat: result.panorama_latitude ?? roadClickLocation.lat,
            lng: result.panorama_longitude ?? roadClickLocation.lng,
          })
          setStreetViewVisible(true)
          setStreetViewCheckNotice(
            result.cached
              ? 'Street View metadata loaded from the persistent cache.'
              : 'Street View metadata checked for the selected location.',
          )
        } else {
          setSelectedRoad(null)
          setRoadClickLocation(null)
          setStreetViewPosition(null)
          setClickedStreetView(null)
          setStreetViewVisible(false)
          setStreetViewCheckNotice(
            result.availability === 'unavailable'
              ? 'Street View is not available at the selected location.'
              : 'Street View metadata could not be checked for the selected location.',
          )
        }
      })
      .catch((error) => {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setSelectedRoad(null)
        setRoadClickLocation(null)
        setStreetViewPosition(null)
        setClickedStreetView(null)
        setStreetViewVisible(false)
        setStreetViewCheckNotice('Street View metadata could not be checked.')
      })
      .finally(() => {
        if (!abortController.signal.aborted) setStreetViewCheckPending(false)
      })
    return () => abortController.abort()
  }, [roadClickLocation, selectedRoadId, streetViewSelectionSource])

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

  const mapCallbacks = useMemo<IntelligenceMapCallbacks>(() => ({
    onFocusRecord: (target) => setMapFocusTarget(target),
    onFocusStreet: (streetId, domain) => setMapFocusTarget({
      domain,
      recordId: `street:${streetId}`,
      streetId,
    }),
    onClearMapResults: () => setMapFocusTarget(null),
  }), [])

  return (
    <main className="workspace">
      <header className="workspace-header">
        <div className="workspace-header__left">
          <Brand compact />
          <button className="back-button" onClick={onExit} type="button">
            <span aria-hidden="true">←</span>
            <span className="back-label-wide">Return to website</span>
            <span className="back-label-short">Home</span>
          </button>
        </div>
        <div className="workspace-state">
          <span className="status-dot" /> Live map · prototype intelligence workspace
        </div>
        <div className="workspace-header__spacer" aria-hidden="true" />
      </header>

      <div className="workspace-grid">
        <GoogleStudyAreaMap
          currentStreetViewPosition={streetViewPosition}
          dataRevision={selectionRevision}
          focusTarget={mapFocusTarget}
          onLogicalStreetChange={setCurrentLogicalStreet}
          onRoadSelect={handleRoadSelect}
          onSummaryLoad={handleSummaryLoad}
          resolvedStreet={resolvedStreet}
          resultObservations={resultObservations}
          streetViewPanel={streetViewVisible ? (
            <StreetViewPanel
              loading={streetViewCheckPending}
              location={roadClickLocation}
              onPositionChange={handleStreetViewPositionChange}
              result={clickedStreetView}
              road={selectedRoad}
            />
          ) : null}
        />

        <IntelligenceWorkspace
          analysisStreet={resolvedStreet}
          location={streetViewPosition ?? roadClickLocation}
          logicalStreet={currentLogicalStreet}
          mapCallbacks={mapCallbacks}
          onObservationsChange={setResultObservations}
          onResolvedStreetChange={handleResolvedStreetChange}
          onToggleRoadSelection={toggleRoadSelection}
          selectedRoad={selectedRoad}
          selectionNotice={selectionNotice}
          selectionPending={selectionPending}
          streetViewLoading={streetViewCheckPending}
          streetViewNotice={streetViewCheckNotice}
          streetViewResult={clickedStreetView}
        />
      </div>
    </main>
  )
}

export default PlatformWorkspace
