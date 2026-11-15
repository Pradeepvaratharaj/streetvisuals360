import { useEffect, useRef, useState } from 'react'
import type {
  BuildingObservation,
  ClickedStreetViewResult,
  RoadFeature,
  UrbanAssetInventoryItem,
} from '../services/api'
import StreetViewDetectionOverlay from './StreetViewDetectionOverlay'
import { detectionFocusPov, detectionView, type DetectionView } from '../services/detectionProjection'
import { loadGoogleMapLibraries } from '../services/googleMaps'
import type { RoadClickLocation } from './GoogleStudyAreaMap'
import {
  buildingSightingIdentifier,
  buildingUseCode,
  buildingUseLabel,
} from '../utils/buildingSightings'

type ViewerState = 'idle' | 'loading' | 'available' | 'unavailable' | 'error'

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
  buildingObservations?: BuildingObservation[]
  selectedBuildingObservationId?: number | null
  onPositionChange?: (location: RoadClickLocation) => void
  onLocationDescriptionChange?: (
    description: string,
    location: RoadClickLocation | null,
  ) => void
  onPanoramaLoadFailure?: (panoramaId: string) => void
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
  buildingObservations = [],
  selectedBuildingObservationId,
  onPositionChange,
  onLocationDescriptionChange,
  onPanoramaLoadFailure,
}: StreetViewPanelProps) {
  const panoramaContainer = useRef<HTMLDivElement>(null)
  const panoramaRef = useRef<google.maps.StreetViewPanorama | null>(null)
  const [overlayPanorama, setOverlayPanorama] = useState<google.maps.StreetViewPanorama | null>(null)
  const [viewerState, setViewerState] = useState<ViewerState>('idle')
  const [collapsedPanoramaId, setCollapsedPanoramaId] = useState<string | null>(null)
  const collapsed = Boolean(
    result?.panorama_id && collapsedPanoramaId === result.panorama_id,
  )
  const buildingObservation = buildingObservations.find(
    (observation) => observation.observation_id === selectedBuildingObservationId,
  ) ?? null
  const overlayDetail = detection ?? buildingObservation ?? null
  const panoramaBuildingObservations = result?.panorama_id
    ? buildingObservations.filter(
      (observation) => observation.panorama?.panorama_id === result.panorama_id,
    )
    : []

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
    let positionListener: google.maps.MapsEventListener | null = null
    let panoramaListener: google.maps.MapsEventListener | null = null
    let linksListener: google.maps.MapsEventListener | null = null
    let statusListener: google.maps.MapsEventListener | null = null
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

        positionListener = panoramaRef.current.addListener('position_changed', () => {
          const position = panoramaRef.current?.getPosition()
          if (!active || !position) return
          onPositionChange?.({ lat: position.lat(), lng: position.lng() })
          emitLocationDescription()
        })
        panoramaListener = panoramaRef.current.addListener(
          'pano_changed',
          emitLocationDescription,
        )
        linksListener = panoramaRef.current.addListener(
          'links_changed',
          emitLocationDescription,
        )
        statusListener = panoramaRef.current.addListener('status_changed', () => {
          if (!active || !panoramaRef.current) return
          const status = panoramaRef.current.getStatus()
          if (status === 'OK') {
            setViewerState('available')
            emitLocationDescription()
            return
          }
          panoramaRef.current.setVisible(false)
          setViewerState(status === 'ZERO_RESULTS' ? 'unavailable' : 'error')
          if (!failureReported) {
            failureReported = true
            onPanoramaLoadFailure?.(panoramaId)
          }
        })
        setViewerState('loading')
        panoramaRef.current.setPano(panoramaId)
        panoramaRef.current.setPov({
          heading: initialHeading ?? 0,
          pitch: initialPitch ?? 0,
        })
        panoramaRef.current.setVisible(true)
        const detectionSource = visualDetection ?? (overlayDetail ? detectionView(overlayDetail) : null)
        if (detectionSource) panoramaRef.current.setZoom(Math.log2(180 / detectionSource.fov))
      } catch (error) {
        if (!active) return
        panoramaRef.current?.setVisible(false)
        const status = (error as { code?: string }).code
        setViewerState(status === 'ZERO_RESULTS' ? 'unavailable' : 'error')
      }
    }

    void openPanorama()
    return () => {
      active = false
      positionListener?.remove()
      panoramaListener?.remove()
      linksListener?.remove()
      statusListener?.remove()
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
      {(overlayDetail || visualDetection) && (
        <div className="streetview-detection-toolbar">
          <span>{visualDetection ? `${visualDetection.label} · camera sighting` : detection
            ? `${detection.asset_type.replaceAll('_', ' ')} · ${Math.round(detection.confidence * 100)}% · AI detection`
            : `${buildingSightingIdentifier(buildingObservation!.observation_id)} · ${buildingUseCode(buildingObservation!.building_use)} ${buildingUseLabel(buildingObservation!.building_use)} · ${Math.round(buildingObservation!.confidence * 100)}% · camera sighting`}
          </span>
          {(visualDetection ?? detectionView(overlayDetail)) ? <button type="button" onClick={() => {
            const view = visualDetection ?? detectionView(overlayDetail)
            if (!view || !panoramaRef.current) return
            const focus = detectionFocusPov(view)
            setCollapsedPanoramaId(null)
            panoramaRef.current.setPano(view.panoramaId)
            panoramaRef.current.setPov(focus)
            panoramaRef.current.setZoom(Math.log2(180 / view.fov))
            panoramaRef.current.setVisible(true)
          }}>Return to detection view</button> : <span>Box unavailable: incomplete saved viewpoint</span>}
        </div>
      )}
      <div className="streetview-viewport">
        <div className="streetview-panorama" ref={panoramaContainer} />
        {visualDetection
          ? <StreetViewDetectionOverlay panorama={overlayPanorama} detail={visualDetection} selected />
          : detection
          ? <StreetViewDetectionOverlay panorama={overlayPanorama} detail={detection} selected />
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
