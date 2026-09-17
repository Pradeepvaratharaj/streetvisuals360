import { useEffect, useRef, useState } from 'react'
import type { RoadFeature } from '../services/api'
import { loadGoogleMapLibraries } from '../services/googleMaps'
import type { RoadClickLocation } from './GoogleStudyAreaMap'

type ViewerState = 'idle' | 'loading' | 'available' | 'unavailable' | 'error'

type StreetViewPanelProps = {
  road: RoadFeature | null
  location: RoadClickLocation | null
}

function StreetViewPanel({ road, location }: StreetViewPanelProps) {
  const panoramaContainer = useRef<HTMLDivElement>(null)
  const panoramaRef = useRef<google.maps.StreetViewPanorama | null>(null)
  const serviceRef = useRef<google.maps.StreetViewService | null>(null)
  const [viewerState, setViewerState] = useState<ViewerState>('idle')
  const [imageryDate, setImageryDate] = useState<string | null>(null)

  useEffect(() => {
    if (!road || !location || !panoramaContainer.current) {
      panoramaRef.current?.setVisible(false)
      setViewerState('idle')
      setImageryDate(null)
      return
    }

    let active = true
    setViewerState('loading')
    setImageryDate(null)

    const openPanorama = async () => {
      try {
        const { streetView } = await loadGoogleMapLibraries()
        if (!active || !panoramaContainer.current) return

        if (!serviceRef.current) serviceRef.current = new streetView.StreetViewService()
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

        const response = await serviceRef.current.getPanorama({
          location,
          radius: 50,
          preference: streetView.StreetViewPreference.NEAREST,
          sources: [
            streetView.StreetViewSource.GOOGLE,
            streetView.StreetViewSource.OUTDOOR,
          ],
        })
        if (!active) return

        const panoramaId = response.data.location?.pano
        if (!panoramaId) {
          panoramaRef.current.setVisible(false)
          setViewerState('unavailable')
          return
        }

        panoramaRef.current.setPano(panoramaId)
        panoramaRef.current.setPov({ heading: 0, pitch: 0 })
        panoramaRef.current.setVisible(true)
        setImageryDate(response.data.imageDate ?? null)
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
    }
  }, [location, road])

  return (
    <section className="streetview-panel" aria-label="Interactive Google Street View">
      <div className="streetview-panel__heading">
        <span>Interactive Street View</span>
        <small>{imageryDate ? `Imagery ${imageryDate}` : 'Google Maps Platform'}</small>
      </div>
      <div className="streetview-panorama" ref={panoramaContainer} />
      {viewerState !== 'available' && (
        <div className={`streetview-panel__state streetview-panel__state--${viewerState}`}>
          <strong>
            {viewerState === 'idle' && 'Select a road on the map'}
            {viewerState === 'loading' && 'Finding nearby Street View...'}
            {viewerState === 'unavailable' && 'Street View unavailable here'}
            {viewerState === 'error' && 'Street View could not load'}
          </strong>
          <p>
            {viewerState === 'idle'
              ? 'A road click opens permitted interactive Street View context.'
              : viewerState === 'unavailable'
                ? 'No panorama was returned within 50 metres of the clicked location.'
                : viewerState === 'error'
                  ? 'Check the Maps JavaScript API key restrictions and network connection.'
                  : 'This request does not download or store Street View imagery.'}
          </p>
        </div>
      )}
    </section>
  )
}

export default StreetViewPanel
