import { useEffect, useMemo, useRef, useState } from 'react'
import type {
  BuildingObservation,
  ClickedStreetViewResult,
  RoadFeature,
  UrbanAssetInventoryItem,
  UrbanVisualMaintenanceStatus,
} from '../services/api'
import StreetViewDetectionOverlay from './StreetViewDetectionOverlay'
import {
  buildingAirConditionerDetectionView,
  detectionFocusPov,
  detectionView,
  type DetectionView,
} from '../services/detectionProjection'
import { buildingAirConditionerDetections } from '../utils/buildingSightings'
import { loadGoogleMapLibraries } from '../services/googleMaps'
import type { RoadClickLocation } from './GoogleStudyAreaMap'
import {
  buildingSightingIdentifier,
  buildingUseCode,
  buildingUseLabel,
} from '../utils/buildingSightings'
import type {
  UrbanVisualEntry,
  UrbanVisualMaintenanceUpdate,
} from '../utils/urbanVisualAnalysis'

type ViewerState = 'idle' | 'loading' | 'available' | 'unavailable' | 'error'

async function getPanoramaWithTimeout(
  service: google.maps.StreetViewService,
  request: google.maps.StreetViewLocationRequest | google.maps.StreetViewPanoRequest,
  timeoutMs = 6_000,
): Promise<google.maps.StreetViewResponse> {
  let timeout: ReturnType<typeof setTimeout> | null = null
  try {
    return await Promise.race([
      service.getPanorama(request),
      new Promise<never>((_resolve, reject) => {
        timeout = setTimeout(() => reject(new Error('STREET_VIEW_LOOKUP_TIMEOUT')), timeoutMs)
      }),
    ])
  } finally {
    if (timeout) clearTimeout(timeout)
  }
}

export type StreetViewDisplayResult = Pick<
  ClickedStreetViewResult,
  'availability' | 'panorama_id' | 'imagery_date'
>

type StreetViewPanelProps = {
  road: RoadFeature | null
  location: RoadClickLocation | null
  result: StreetViewDisplayResult | null
  loading: boolean
  initialHeading?: number | null
  initialPitch?: number | null
  detection?: UrbanAssetInventoryItem | null
  visualDetection?: DetectionView | null
  visualEvidence?: UrbanVisualEntry | null
  onVisualMaintenanceUpdate?: UrbanVisualMaintenanceUpdate
  buildingObservations?: BuildingObservation[]
  selectedBuildingObservationId?: number | null
  selectedBuildingAirConditionerIndex?: number | null
  onPositionChange?: (location: RoadClickLocation) => void
  onLocationDescriptionChange?: (
    description: string,
    location: RoadClickLocation | null,
  ) => void
  onPanoramaLoadFailure?: (panoramaId: string) => void
}

function UrbanVisualEvidenceHeader({
  entry,
  onMaintenanceUpdate,
}: {
  entry: UrbanVisualEntry
  onMaintenanceUpdate?: UrbanVisualMaintenanceUpdate
}) {
  const [maintenanceStatus, setMaintenanceStatus] = useState<UrbanVisualMaintenanceStatus>(
    entry.finding?.maintenance_status ?? 'open',
  )
  const [maintenanceNotes, setMaintenanceNotes] = useState(entry.finding?.maintenance_notes ?? '')
  const [maintenanceSaving, setMaintenanceSaving] = useState(false)
  const [maintenanceMessage, setMaintenanceMessage] = useState('')

  const saveMaintenance = async () => {
    if (!onMaintenanceUpdate || maintenanceSaving) return
    setMaintenanceSaving(true)
    setMaintenanceMessage('')
    try {
      await onMaintenanceUpdate(entry, maintenanceStatus, maintenanceNotes)
      setMaintenanceMessage('Maintenance update saved.')
    } catch (error) {
      setMaintenanceMessage(error instanceof Error ? error.message : 'Maintenance update could not be saved.')
    } finally {
      setMaintenanceSaving(false)
    }
  }

  return (
    <section className="streetview-visual-evidence" aria-label="Selected urban analysis evidence">
      <header>
        <div>
          <small>Urban analysis evidence</small>
          <strong>{entry.finding ? entry.finding.feature.replaceAll('_', ' ') : 'Road surface'}</strong>
        </div>
        <span>{entry.finding
          ? entry.finding.status.replaceAll('_', ' ')
          : entry.view.road.status.replaceAll('_', ' ')}</span>
      </header>
      <p>{entry.finding?.description || entry.view.road.evidence || 'No additional evidence description is available.'}</p>
      <div className="streetview-visual-evidence__facts">
        <span>Panorama <b>{entry.view.panorama_id}</b></span>
        <span>Heading <b>{Math.round(entry.view.heading)}°</b></span>
        {entry.finding && <span>Confidence <b>{Math.round(entry.finding.confidence * 100)}%</b></span>}
      </div>
      {entry.finding?.recommendation && <p><b>Suggested follow-up:</b> {entry.finding.recommendation}</p>}
      <small>Camera location and visible model evidence only. This is not a surveyed defect extent or confirmed absence.</small>
      {entry.finding?.category === 'infrastructure_condition' && onMaintenanceUpdate && (
        <div className="streetview-visual-evidence__maintenance">
          <select aria-label="Maintenance status" onChange={(event) => setMaintenanceStatus(event.currentTarget.value as UrbanVisualMaintenanceStatus)} value={maintenanceStatus}>
            <option value="open">Open</option>
            <option value="in_progress">In progress</option>
            <option value="rectified">Rectified</option>
          </select>
          <input aria-label="Maintenance notes" maxLength={1000} onChange={(event) => setMaintenanceNotes(event.currentTarget.value)} placeholder="Maintenance notes" value={maintenanceNotes} />
          <button disabled={maintenanceSaving} onClick={() => void saveMaintenance()} type="button">Save</button>
          {maintenanceMessage && <span role="status">{maintenanceMessage}</span>}
        </div>
      )}
    </section>
  )
}

function StreetViewPanel({
  road,
  location,
  result,
  loading,
  initialHeading,
  initialPitch,
  detection,
  visualDetection,
  visualEvidence,
  onVisualMaintenanceUpdate,
  buildingObservations = [],
  selectedBuildingObservationId,
  selectedBuildingAirConditionerIndex,
  onPositionChange,
  onLocationDescriptionChange,
  onPanoramaLoadFailure,
}: StreetViewPanelProps) {
  const panoramaContainer = useRef<HTMLDivElement>(null)
  const panoramaRef = useRef<google.maps.StreetViewPanorama | null>(null)
  const resolvedPanoramaIdsRef = useRef(new Map<string, string>())
  const [overlayPanorama, setOverlayPanorama] = useState<google.maps.StreetViewPanorama | null>(null)
  const [viewerState, setViewerState] = useState<ViewerState>('idle')
  const [replacementPanoramaId, setReplacementPanoramaId] = useState<string | null>(null)
  const [collapsedPanoramaId, setCollapsedPanoramaId] = useState<string | null>(null)
  const collapsed = Boolean(
    result?.panorama_id && collapsedPanoramaId === result.panorama_id,
  )
  const buildingObservation = buildingObservations.find(
    (observation) => observation.observation_id === selectedBuildingObservationId,
  ) ?? null
  const selectedAirConditionerView = useMemo(
    () => buildingAirConditionerDetectionView(
      buildingObservation,
      selectedBuildingAirConditionerIndex ?? null,
    ),
    [buildingObservation, selectedBuildingAirConditionerIndex],
  )
  const overlayDetail = detection ?? buildingObservation ?? null
  const panoramaBuildingObservations = result?.panorama_id
    ? buildingObservations.filter(
      (observation) => observation.panorama?.panorama_id === result.panorama_id,
    )
    : []
  const panoramaAirConditionerViews = panoramaBuildingObservations.flatMap((observation) => (
    buildingAirConditionerDetections(observation).flatMap((airConditioner) => {
      const view = buildingAirConditionerDetectionView(observation, airConditioner.index)
      return view ? [{
        key: `${observation.observation_id}:ac:${airConditioner.index}`,
        observationId: observation.observation_id,
        detectionIndex: airConditioner.index,
        view,
      }] : []
    })
  ))


  useEffect(() => {
    if (!location || !panoramaContainer.current) {
      panoramaRef.current?.setVisible(false)
      return
    }

    if (loading) {
      panoramaRef.current?.setVisible(false)
      return
    }

    if (!result) {
      panoramaRef.current?.setVisible(false)
      return
    }
    if (result.availability === 'unavailable' || !result.panorama_id) {
      panoramaRef.current?.setVisible(false)
      return
    }

    let active = true
    const panoramaId = result.panorama_id
    let resolvedPanoramaId = panoramaId
    let positionListener: google.maps.MapsEventListener | null = null
    let panoramaListener: google.maps.MapsEventListener | null = null
    let linksListener: google.maps.MapsEventListener | null = null
    let statusListener: google.maps.MapsEventListener | null = null
    let loadTimeout: ReturnType<typeof setTimeout> | null = null
    let failureReported = false

    const openPanorama = async () => {
      try {
        const { streetView } = await loadGoogleMapLibraries()
        if (!active || !panoramaContainer.current) return

        if (!panoramaRef.current) {
          panoramaRef.current = new streetView.StreetViewPanorama(
            panoramaContainer.current,
            {
              visible: false,
              addressControl: true,
              linksControl: true,
              panControl: true,
              zoomControl: true,
              fullscreenControl: false,
              motionTracking: false,
            },
          )
          setOverlayPanorama(panoramaRef.current)
        }

        const emitLocationDescription = () => {
          const panoramaLocation = panoramaRef.current?.getLocation()
          const description = (
            panoramaLocation?.shortDescription || panoramaLocation?.description
          )?.trim()
          const position = panoramaLocation?.latLng
          if (active && description) {
            onLocationDescriptionChange?.(
              description,
              position ? { lat: position.lat(), lng: position.lng() } : null,
            )
          }
        }

        const markSavedPanoramaAvailable = () => {
          if (!active || !panoramaRef.current
            || panoramaRef.current.getPano() !== resolvedPanoramaId) return
          if (loadTimeout) {
            clearTimeout(loadTimeout)
            loadTimeout = null
          }
          setViewerState('available')
          emitLocationDescription()
        }

        positionListener = panoramaRef.current.addListener('position_changed', () => {
          const position = panoramaRef.current?.getPosition()
          if (!active || !position) return
          markSavedPanoramaAvailable()
          onPositionChange?.({ lat: position.lat(), lng: position.lng() })
          emitLocationDescription()
        })
        panoramaListener = panoramaRef.current.addListener(
          'pano_changed',
          markSavedPanoramaAvailable,
        )
        linksListener = panoramaRef.current.addListener(
          'links_changed',
          markSavedPanoramaAvailable,
        )
        statusListener = panoramaRef.current.addListener('status_changed', () => {
          if (!active || !panoramaRef.current) return
          const status = panoramaRef.current.getStatus()
          if (status === 'OK') {
            markSavedPanoramaAvailable()
            return
          }
          if (status !== 'ZERO_RESULTS') return
          panoramaRef.current.setVisible(false)
          setViewerState('unavailable')
          if (!failureReported) {
            failureReported = true
            onPanoramaLoadFailure?.(panoramaId)
          }
        })
        setViewerState('loading')
        setReplacementPanoramaId(null)
        const cachedPanoramaId = resolvedPanoramaIdsRef.current.get(panoramaId)
        if (cachedPanoramaId) {
          resolvedPanoramaId = cachedPanoramaId
        } else {
          const service = new streetView.StreetViewService()
          try {
            const response = await getPanoramaWithTimeout(service, { pano: panoramaId })
            resolvedPanoramaId = response.data.location?.pano ?? panoramaId
          } catch {
            const response = await getPanoramaWithTimeout(service, {
              location,
              radius: 50,
              preference: streetView.StreetViewPreference.NEAREST,
              source: streetView.StreetViewSource.OUTDOOR,
            })
            const replacementId = response.data.location?.pano
            if (!replacementId) throw new Error('ZERO_RESULTS')
            resolvedPanoramaId = replacementId
          }
          if (!active || !panoramaContainer.current) return
          resolvedPanoramaIdsRef.current.set(panoramaId, resolvedPanoramaId)
        }
        setReplacementPanoramaId(
          resolvedPanoramaId === panoramaId ? null : resolvedPanoramaId,
        )
        loadTimeout = setTimeout(() => {
          if (!active) return
          panoramaRef.current?.setVisible(false)
          setViewerState('error')
          if (!failureReported) {
            failureReported = true
            onPanoramaLoadFailure?.(panoramaId)
          }
        }, 12_000)
        panoramaRef.current.setPano(resolvedPanoramaId)
        panoramaRef.current.setPov({
          heading: initialHeading ?? 0,
          pitch: initialPitch ?? 0,
        })
        panoramaRef.current.setVisible(true)
        markSavedPanoramaAvailable()
        const detectionSource = visualDetection ?? selectedAirConditionerView
          ?? (overlayDetail ? detectionView(overlayDetail) : null)
        if (detectionSource) panoramaRef.current.setZoom(Math.log2(180 / detectionSource.fov))
      } catch (error) {
        if (!active) return
        panoramaRef.current?.setVisible(false)
        const status = (error as { code?: string; status?: string }).code
          ?? (error as { status?: string }).status
        const unavailable = status === 'ZERO_RESULTS'
          || String(error).includes('ZERO_RESULTS')
        setViewerState(unavailable ? 'unavailable' : 'error')
        if (!failureReported) {
          failureReported = true
          onPanoramaLoadFailure?.(panoramaId)
        }
      }
    }

    void openPanorama()
    return () => {
      active = false
      positionListener?.remove()
      panoramaListener?.remove()
      linksListener?.remove()
      statusListener?.remove()
      if (loadTimeout) clearTimeout(loadTimeout)
    }
  }, [
    loading,
    initialHeading,
    initialPitch,
    location,
    onLocationDescriptionChange,
    onPanoramaLoadFailure,
    onPositionChange,
    result,
    overlayDetail,
    selectedAirConditionerView,
    visualDetection,
  ])

  const displayState: ViewerState = !location
    ? 'idle'
    : loading
      ? 'loading'
      : !result
        ? 'error'
        : result.availability === 'unavailable'
          ? 'unavailable'
          : result.availability === 'error' || !result.panorama_id
            ? 'error'
            : viewerState === 'available'
              ? 'available'
              : viewerState === 'error'
                ? 'error'
                : 'loading'

  return (
    <section
      className={`streetview-panel streetview-panel--${displayState}${collapsed ? ' is-collapsed' : ''}`}
      aria-label="Interactive Google Street View"
    >
      <div className="streetview-panel__heading">
        <span>Interactive Street View</span>
        <div>
          <small>
            {displayState === 'available' && result?.imagery_date
              ? `Imagery ${result.imagery_date}`
              : 'Google Maps Platform'}
          </small>
          {(road || result?.panorama_id) && location && (
            <button
              aria-expanded={!collapsed}
              onClick={() => setCollapsedPanoramaId((current) => (
                current === result?.panorama_id ? null : result?.panorama_id ?? null
              ))}
              type="button"
            >
              {collapsed ? 'Expand' : 'Collapse'}
            </button>
          )}
        </div>
      </div>
      {visualEvidence && (
        <UrbanVisualEvidenceHeader
          entry={visualEvidence}
          key={`${visualEvidence.view.panorama_id}:${visualEvidence.finding?.observation_id ?? 'road'}`}
          onMaintenanceUpdate={onVisualMaintenanceUpdate}
        />
      )}
      {(overlayDetail || visualDetection || selectedAirConditionerView) && (
        <div className="streetview-detection-toolbar">
          <span>{visualDetection ? `${visualDetection.label} · camera sighting` : detection
            ? `${detection.asset_type.replaceAll('_', ' ')} · ${Math.round(detection.confidence * 100)}% · AI detection`
            : selectedAirConditionerView
              ? `${selectedAirConditionerView.label} · AI detection`
            : `${buildingSightingIdentifier(buildingObservation!.observation_id)} · ${buildingUseCode(buildingObservation!.building_use)} ${buildingUseLabel(buildingObservation!.building_use)} · ${Math.round(buildingObservation!.confidence * 100)}% · camera sighting`}
          </span>
          {!replacementPanoramaId
            && (visualDetection ?? selectedAirConditionerView ?? detectionView(overlayDetail)) ? <button type="button" onClick={() => {
            const view = visualDetection ?? selectedAirConditionerView ?? detectionView(overlayDetail)
            if (!view || !panoramaRef.current) return
            const focus = detectionFocusPov(view)
            setCollapsedPanoramaId(null)
            panoramaRef.current.setPano(view.panoramaId)
            panoramaRef.current.setPov(focus)
            panoramaRef.current.setZoom(Math.log2(180 / view.fov))
            panoramaRef.current.setVisible(true)
          }}>Return to detection view</button> : <span>{replacementPanoramaId
            ? 'Nearest current panorama · saved box not overlaid'
            : 'Box unavailable: incomplete saved viewpoint'}</span>}
        </div>
      )}
      <div className="streetview-viewport">
        <div className="streetview-panorama" ref={panoramaContainer} />
        {visualDetection
          ? <StreetViewDetectionOverlay panorama={overlayPanorama} detail={visualDetection} selected />
          : detection
          ? <StreetViewDetectionOverlay panorama={overlayPanorama} detail={detection} selected />
          : selectedBuildingAirConditionerIndex != null
          ? panoramaAirConditionerViews.map((item) => (
            <StreetViewDetectionOverlay
              detail={item.view}
              key={item.key}
              panorama={overlayPanorama}
              selected={item.observationId === selectedBuildingObservationId
                && item.detectionIndex === selectedBuildingAirConditionerIndex}
            />
          ))
          : panoramaBuildingObservations.map((observation) => (
            <StreetViewDetectionOverlay
              detail={observation}
              key={observation.observation_id}
              panorama={overlayPanorama}
              selected={observation.observation_id === selectedBuildingObservationId}
            />
          ))}
      </div>
      {displayState !== 'available' && (
        <div className={`streetview-panel__state streetview-panel__state--${displayState}`}>
          <strong>
            {displayState === 'idle' && 'Select a road on the map'}
            {displayState === 'loading' && 'Checking Street View at this location...'}
            {displayState === 'unavailable' && 'No Street View available at this location'}
            {displayState === 'error' && 'Street View could not load'}
          </strong>
          <p>
            {displayState === 'idle'
              ? 'A road click opens permitted interactive Street View context.'
              : displayState === 'unavailable'
                ? 'No associated Street View panorama is available at this location.'
                : displayState === 'error'
                  ? 'Check the Maps JavaScript API key restrictions and network connection.'
                  : 'This request does not download or store Street View imagery.'}
          </p>
        </div>
      )}
    </section>
  )
}

export default StreetViewPanel
