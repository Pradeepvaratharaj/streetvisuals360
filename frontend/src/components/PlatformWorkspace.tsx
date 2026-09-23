import { useCallback, useEffect, useMemo, useState } from 'react'
import Brand from './Brand'
import GoogleStudyAreaMap, {
  type LogicalStreetContext,
  type RoadClickLocation,
} from './GoogleStudyAreaMap'
import IntelligenceWorkspace from './IntelligenceWorkspace'
import StreetViewPanel from './StreetViewPanel'
import {
  checkClickedStreetView,
  type PreAiObservation,
  type ResolvedStreet,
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
  const [mapFocusTarget, setMapFocusTarget] = useState<MapFocusTarget | null>(null)
  const [resolvedStreet, setResolvedStreet] = useState<ResolvedStreet | null>(null)
  const [resultObservations, setResultObservations] = useState<PreAiObservation[]>([])
  const selectedRoadId = selectedRoad?.properties.id

  const handleRoadSelect = useCallback((
    road: RoadFeature | null,
    location: RoadClickLocation | null,
  ) => {
    if (!road || !location) {
      setSelectedRoad(null)
      setRoadClickLocation(null)
      setStreetViewPosition(null)
      setClickedStreetView(null)
      setStreetViewCheckPending(false)
      setStreetViewVisible(false)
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
    setSelectionNotice('')
    setStreetViewCheckNotice('')
  }, [])

  const handleSummaryLoad = useCallback((summary: RoadSummary | null) => {
    setRoadSummary(summary)
  }, [])

  const handleStreetViewPositionChange = useCallback((location: RoadClickLocation) => {
    setStreetViewPosition(location)
  }, [])

  useEffect(() => {
    if (selectedRoadId === undefined || !roadClickLocation) return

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
  }, [roadClickLocation, selectedRoadId])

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
          onResolvedStreetChange={setResolvedStreet}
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
