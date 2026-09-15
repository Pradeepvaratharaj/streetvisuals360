import { useEffect, useRef, useState } from 'react'
import {
  AttributionControl,
  LngLatBounds,
  Map,
  NavigationControl,
  setWorkerUrl,
  type GeoJSONSourceSpecification,
  type StyleSpecification,
} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import 'maplibre-gl/dist/maplibre-gl.css'
import {
  fetchStudyArea,
  type StudyAreaProperties,
} from '../services/api'

setWorkerUrl(workerUrl)

const BASEMAP_STYLE: StyleSpecification = {
  version: 8,
  sources: {
    openStreetMap: {
      type: 'raster',
      tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
      tileSize: 256,
      attribution: '&copy; OpenStreetMap contributors',
    },
  },
  layers: [
    {
      id: 'open-street-map',
      type: 'raster',
      source: 'openStreetMap',
    },
  ],
}

type LoadState = 'loading' | 'ready' | 'empty' | 'error'

function extendBounds(bounds: LngLatBounds, coordinates: unknown): void {
  if (!Array.isArray(coordinates)) return

  if (
    coordinates.length >= 2 &&
    typeof coordinates[0] === 'number' &&
    typeof coordinates[1] === 'number'
  ) {
    bounds.extend([coordinates[0], coordinates[1]])
    return
  }

  coordinates.forEach((coordinate) => extendBounds(bounds, coordinate))
}

function StudyAreaMap() {
  const mapContainer = useRef<HTMLDivElement>(null)
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [message, setMessage] = useState('Loading official study boundary...')
  const [metadata, setMetadata] = useState<StudyAreaProperties | null>(null)

  useEffect(() => {
    if (!mapContainer.current) return

    const abortController = new AbortController()
    let active = true
    let styleLoaded = false

    const map = new Map({
      container: mapContainer.current,
      style: BASEMAP_STYLE,
      center: [76.978, 11.033],
      zoom: 12,
      attributionControl: false,
    })

    map.addControl(new NavigationControl({ showCompass: false }), 'top-left')
    map.addControl(new AttributionControl({ compact: true }), 'bottom-right')

    const resizeObserver = new ResizeObserver(() => map.resize())
    resizeObserver.observe(mapContainer.current)

    const loadBoundary = async () => {
      try {
        const studyArea = await fetchStudyArea(abortController.signal)
        if (!active) return

        if (studyArea.features.length === 0) {
          setLoadState('empty')
          setMessage('No official study area is available in the database.')
          return
        }

        map.addSource('official-study-area', {
          type: 'geojson',
          data: studyArea as GeoJSONSourceSpecification['data'],
        })
        map.addLayer({
          id: 'official-study-area-fill',
          type: 'fill',
          source: 'official-study-area',
          paint: {
            'fill-color': '#2b8a70',
            'fill-opacity': 0.2,
          },
        })
        map.addLayer({
          id: 'official-study-area-outline',
          type: 'line',
          source: 'official-study-area',
          paint: {
            'line-color': '#075c50',
            'line-width': 3,
          },
        })

        const bounds = new LngLatBounds()
        studyArea.features.forEach((feature) => {
          extendBounds(bounds, feature.geometry.coordinates)
        })
        if (!bounds.isEmpty()) {
          map.fitBounds(bounds, { padding: 64, maxZoom: 15, duration: 0 })
        }

        setMetadata(studyArea.features[0].properties)
        setLoadState('ready')
      } catch (error) {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return
        setLoadState('error')
        setMessage('Could not load the official boundary. Confirm that FastAPI is running on port 8000.')
      }
    }

    map.once('style.load', () => {
      styleLoaded = true
      void loadBoundary()
    })
    map.on('error', () => {
      if (active && !styleLoaded) {
        setLoadState('error')
        setMessage('The basemap could not load. Check the network connection and try again.')
      }
    })

    return () => {
      active = false
      abortController.abort()
      resizeObserver.disconnect()
      map.remove()
    }
  }, [])

  return (
    <section className="map-preview" aria-label="Official FarmWiseAI study-area map">
      <div className="map-toolbar">
        <span>Official study area</span>
        <span className="demo-pill">FarmWiseAI-provided</span>
      </div>
      <div className="map-canvas map-canvas--live">
        <div className="study-area-map" ref={mapContainer} />

        {loadState !== 'ready' && (
          <div className={`map-state map-state--${loadState}`} role="status">
            {loadState === 'loading' && <span className="map-loader" aria-hidden="true" />}
            <strong>
              {loadState === 'loading' && 'Loading study area'}
              {loadState === 'empty' && 'No study area found'}
              {loadState === 'error' && 'Map unavailable'}
            </strong>
            <p>{message}</p>
          </div>
        )}

        {loadState === 'ready' && metadata && (
          <div className="study-area-summary">
            <span>Official study boundary</span>
            <strong>{metadata.townname} - Ward {metadata.ward_lgd_name}</strong>
            <p>{metadata.zone}, {metadata.state}</p>
            <small>Source: FarmwiseAI-provided study boundary</small>
          </div>
        )}

        <div className="study-area-legend">
          <i aria-hidden="true" /> Official boundary
        </div>
      </div>
    </section>
  )
}

export default StudyAreaMap
