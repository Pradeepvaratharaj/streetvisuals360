import { useEffect, useRef, useState } from 'react'
import {
  AttributionControl,
  LngLatBounds,
  Map,
  NavigationControl,
  setWorkerUrl,
  type GeoJSONSource,
  type GeoJSONSourceSpecification,
  type MapMouseEvent,
  type StyleSpecification,
} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import 'maplibre-gl/dist/maplibre-gl.css'
import {
  fetchRoads,
  fetchRoadSummary,
  fetchStudyArea,
  type RoadFeature,
  type RoadSummary,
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
      attribution:
        '<a href="https://www.openstreetmap.org/copyright" target="_blank">&copy; OpenStreetMap contributors</a>',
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

type StudyAreaMapProps = {
  onRoadSelect: (road: RoadFeature | null) => void
  onSummaryLoad: (summary: RoadSummary | null) => void
  selectionRevision: number
}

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

function StudyAreaMap({
  onRoadSelect,
  onSummaryLoad,
  selectionRevision,
}: StudyAreaMapProps) {
  const mapContainer = useRef<HTMLDivElement>(null)
  const reloadRoadLayers = useRef<(() => Promise<void>) | null>(null)
  const onRoadSelectRef = useRef(onRoadSelect)
  const onSummaryLoadRef = useRef(onSummaryLoad)
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [roadState, setRoadState] = useState<LoadState>('loading')
  const [message, setMessage] = useState('Loading official study boundary...')
  const [metadata, setMetadata] = useState<StudyAreaProperties | null>(null)
  const [summary, setSummary] = useState<RoadSummary | null>(null)

  useEffect(() => {
    onRoadSelectRef.current = onRoadSelect
    onSummaryLoadRef.current = onSummaryLoad
  }, [onRoadSelect, onSummaryLoad])

  useEffect(() => {
    if (selectionRevision > 0) void reloadRoadLayers.current?.()
  }, [selectionRevision])

  useEffect(() => {
    if (!mapContainer.current) return

    const abortController = new AbortController()
    let active = true
    let styleLoaded = false
    let roadsById = new globalThis.Map<number, RoadFeature>()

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

    const loadRoadData = async () => {
      setRoadState('loading')
      try {
        const [roads, roadSummary] = await Promise.all([
          fetchRoads(abortController.signal),
          fetchRoadSummary(abortController.signal),
        ])
        if (!active) return

        roadsById = new globalThis.Map(
          roads.features.map((feature) => [feature.properties.id, feature]),
        )

        const roadsSource = map.getSource('road-network') as GeoJSONSource | undefined

        if (roadsSource) {
          roadsSource.setData(roads as GeoJSONSourceSpecification['data'])
        } else {
          map.addSource('road-network', { type: 'geojson', data: roads })
          map.addLayer({
            id: 'selected-analysis-corridors',
            type: 'line',
            source: 'road-network',
            filter: ['==', ['get', 'selected_for_analysis'], true],
            paint: {
              'line-color': '#d5a21a',
              'line-width': 2,
              'line-opacity': 0.86,
              'line-dasharray': [2, 2.5],
            },
          })
          map.addLayer({
            id: 'road-network',
            type: 'line',
            source: 'road-network',
            paint: {
              'line-color': [
                'match',
                ['get', 'streetview_status'],
                'available', '#0b8ef3',
                'unavailable', '#d93025',
                '#000000',
              ],
              'line-width': [
                'match',
                ['get', 'streetview_status'],
                'available', 4,
                'unavailable', 3.5,
                10,
              ],
              'line-opacity': [
                'match',
                ['get', 'streetview_status'],
                'available', 0.95,
                'unavailable', 0.94,
                0,
              ],
            },
          })
          map.moveLayer('selected-analysis-corridors')
          map.addSource('road-selection-highlight', {
            type: 'geojson',
            data: { type: 'FeatureCollection', features: [] },
          })
          map.addLayer({
            id: 'road-selection-highlight',
            type: 'line',
            source: 'road-selection-highlight',
            paint: {
              'line-color': '#b9402c',
              'line-width': ['interpolate', ['linear'], ['zoom'], 12, 5, 16, 8],
            },
          })
        }

        setSummary(roadSummary)
        onSummaryLoadRef.current(roadSummary)
        setRoadState(roads.features.length === 0 ? 'empty' : 'ready')
      } catch (error) {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return
        setRoadState('error')
        setSummary(null)
        onSummaryLoadRef.current(null)
      }
    }

    reloadRoadLayers.current = loadRoadData

    const loadMapData = async () => {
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
            'fill-opacity': 0.14,
          },
        })

        await loadRoadData()
        if (!active) return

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

    const selectRoadAtPoint = (event: MapMouseEvent) => {
      const interactiveLayers = ['road-network'].filter(
        (layerId) => map.getLayer(layerId),
      )
      if (interactiveLayers.length === 0) return

      const feature = map.queryRenderedFeatures(event.point, { layers: interactiveLayers })[0]
      const roadId = Number(feature?.properties?.id)
      const road = roadsById.get(roadId) ?? null
      onRoadSelectRef.current(road)

      const highlight = map.getSource('road-selection-highlight') as GeoJSONSource | undefined
      highlight?.setData({
        type: 'FeatureCollection',
        features: road ? [road] : [],
      })
    }

    const updateCursor = (event: MapMouseEvent) => {
      const interactiveLayers = ['road-network'].filter(
        (layerId) => map.getLayer(layerId),
      )
      const hasRoad =
        interactiveLayers.length > 0 &&
        map.queryRenderedFeatures(event.point, { layers: interactiveLayers }).length > 0
      map.getCanvas().style.cursor = hasRoad ? 'pointer' : ''
    }

    map.on('click', selectRoadAtPoint)
    map.on('mousemove', updateCursor)
    map.once('style.load', () => {
      styleLoaded = true
      void loadMapData()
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
      reloadRoadLayers.current = null
      map.remove()
    }
  }, [])

  return (
    <section className="map-preview" aria-label="Street Visuals 360 study-area and road map">
      <div className="map-toolbar">
        <span>Study area and Street View coverage</span>
        <div className="map-toolbar__status">
          <span className="demo-pill">OpenStreetMap basemap</span>
        </div>
      </div>
      {summary && (
        <div className="coverage-metrics" aria-label="Whole study-area road coverage">
          <div>
            <span>Total road length</span>
            <strong>{summary.total_road_length_km.toFixed(2)} km</strong>
            <small>{summary.total_road_count} OSM segments</small>
          </div>
          <div>
            <span>Street View available</span>
            <strong>{summary.streetview_available_length_km.toFixed(2)} km</strong>
            <small>{summary.streetview_available_percentage.toFixed(1)}% verified</small>
          </div>
          <div>
            <span>Street View not available</span>
            <strong>{summary.streetview_unavailable_length_km.toFixed(2)} km</strong>
            <small>{summary.streetview_unavailable_percentage.toFixed(1)}% confirmed</small>
          </div>
        </div>
      )}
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

        {loadState === 'ready' && roadState === 'error' && (
          <div className="road-layer-notice" role="status">
            Road data could not be loaded. The official boundary remains available.
          </div>
        )}
        {loadState === 'ready' && roadState === 'empty' && (
          <div className="road-layer-notice" role="status">
            No roads are currently available inside the study area.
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

        <div className="study-area-legend" aria-label="Map legend">
          <span><i className="legend-boundary" aria-hidden="true" /> Official boundary</span>
          <span><i className="legend-streetview" aria-hidden="true" /> Street View available</span>
          <span><i className="legend-streetview-unavailable" aria-hidden="true" /> Street View not available</span>
          <small>Our overlay uses authorized representative metadata checks.</small>
        </div>
      </div>
    </section>
  )
}

export default StudyAreaMap
