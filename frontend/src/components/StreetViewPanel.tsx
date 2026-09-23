import { useEffect, useRef, useState } from 'react'
import type { ClickedStreetViewResult, RoadFeature } from '../services/api'
import { loadGoogleMapLibraries } from '../services/googleMaps'
import type { RoadClickLocation } from './GoogleStudyAreaMap'

type ViewerState = 'idle' | 'loading' | 'available' | 'unavailable' | 'error'

type StreetViewPanelProps = {
  road: RoadFeature | null
  location: RoadClickLocation | null
  result: ClickedStreetViewResult | null
  loading: boolean
  onPositionChange?: (location: RoadClickLocation) => void
}

function StreetViewPanel({
  road,
  location,
  result,
  loading,
  onPositionChange,
}: StreetViewPanelProps) {
  const panoramaContainer = useRef<HTMLDivElement>(null)
  const panoramaRef = useRef<google.maps.StreetViewPanorama | null>(null)
  const [viewerState, setViewerState] = useState<ViewerState>('idle')
  const [collapsedPanoramaId, setCollapsedPanoramaId] = useState<string | null>(null)
  const collapsed = Boolean(
    result?.panorama_id && collapsedPanoramaId === result.panorama_id,
  )

  useEffect(() => {
    if (!road || !location || !panoramaContainer.current) {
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
        }

        positionListener = panoramaRef.current.addListener('position_changed', () => {
          const position = panoramaRef.current?.getPosition()
          if (!active || !position) return
          onPositionChange?.({ lat: position.lat(), lng: position.lng() })
        })
        panoramaRef.current.setPano(panoramaId)
        panoramaRef.current.setPov({ heading: 0, pitch: 0 })
        panoramaRef.current.setVisible(true)
        setViewerState('available')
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
    }
  }, [loading, location, onPositionChange, result, road])

  const displayState: ViewerState = !road || !location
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
          {road && location && (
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
      <div className="streetview-panorama" ref={panoramaContainer} />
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
