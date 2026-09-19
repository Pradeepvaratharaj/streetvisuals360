import { useEffect, useRef, useState } from 'react'
import {
  AttributionControl,
  LngLatBounds,
  Map,
  Marker,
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
  fetchCorridors,
  fetchRoads,
  fetchRoadSummary,
  fetchStreetViewCoverage,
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
  onRoadSelect: (
    road: RoadFeature | null,
    location: { lat: number; lng: number } | null,
  ) => void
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

function corridorLabelCollection(corridors: Awaited<ReturnType<typeof fetchCorridors>>) {
  return {
    type: 'FeatureCollection' as const,
    features: corridors.features.flatMap((feature) => {
      const bounds = new LngLatBounds()
      extendBounds(bounds, feature.geometry.coordinates)
      if (bounds.isEmpty()) return []
      const center = bounds.getCenter()
      return [{
        type: 'Feature' as const,
        geometry: { type: 'Point' as const, coordinates: [center.lng, center.lat] },
        properties: {
          corridor_id: feature.properties.corridor_id,
          display_name: feature.properties.street_name?.trim()
            || `Street ${String(feature.id).padStart(2, '0')}`,
        },
      }]
    }),
  }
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
    let selectedMarker: Marker | null = null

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
        const [roads, roadSummary, coverage, corridors] = await Promise.all([
          fetchRoads(abortController.signal),
          fetchRoadSummary(abortController.signal),
          fetchStreetViewCoverage(abortController.signal),
          fetchCorridors(abortController.signal),
        ])
        if (!active) return

        roadsById = new globalThis.Map(
          roads.features.map((feature) => [feature.properties.id, feature]),
        )

        const roadsSource = map.getSource('road-network') as GeoJSONSource | undefined

        if (roadsSource) {
          roadsSource.setData(roads as GeoJSONSourceSpecification['data'])
          const unavailableSource = map.getSource('streetview-unavailable') as GeoJSONSource | undefined
          const corridorSource = map.getSource('logical-corridors') as GeoJSONSource | undefined
          const corridorLabelSource = map.getSource('logical-corridor-labels') as GeoJSONSource | undefined
          unavailableSource?.setData(coverage as GeoJSONSourceSpecification['data'])
          corridorSource?.setData(corridors as GeoJSONSourceSpecification['data'])
          corridorLabelSource?.setData(corridorLabelCollection(corridors) as GeoJSONSourceSpecification['data'])
        } else {
          map.addSource('road-network', { type: 'geojson', data: roads })
          map.addLayer({
            id: 'road-network',
            type: 'line',
            source: 'road-network',
            paint: {
              'line-color': '#66767a',
              'line-width': 2.25,
              'line-opacity': 0.82,
            },
          })
          map.addSource('streetview-unavailable', {
            type: 'geojson',
            data: coverage,
          })
          map.addLayer({
            id: 'streetview-unavailable',
            type: 'line',
            source: 'streetview-unavailable',
            paint: {
              'line-color': '#d93025',
              'line-width': 4,
              'line-opacity': 0.96,
            },
            filter: ['==', ['get', 'availability'], 'unavailable'],
          })
          map.addSource('logical-corridors', { type: 'geojson', data: corridors })
          map.addLayer({
            id: 'logical-corridors',
            type: 'line',
            source: 'logical-corridors',
            paint: {
              'line-color': '#66767a',
              'line-width': 1,
              'line-opacity': 0.7,
              'line-dasharray': [2, 2.5],
            },
          })
          map.addSource('logical-corridor-labels', {
            type: 'geojson',
            data: corridorLabelCollection(corridors),
          })
          map.addLayer({
            id: 'logical-corridor-labels',
            type: 'symbol',
            source: 'logical-corridor-labels',
            layout: {
              'text-field': ['get', 'display_name'],
              'text-size': 10,
              'text-font': ['Open Sans Semibold'],
              'text-allow-overlap': false,
            },
            paint: {
              'text-color': '#304b4f',
              'text-halo-color': 'rgba(255, 255, 255, 0.94)',
              'text-halo-width': 1.5,
            },
          })
        }

        onSummaryLoadRef.current(roadSummary)
        setRoadState(roads.features.length === 0 ? 'empty' : 'ready')
      } catch (error) {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return
        setRoadState('error')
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
            'fill-color': '#60a5fa',
            'fill-opacity': 0.12,
          },
        })

        await loadRoadData()
        if (!active) return

        map.addLayer({
          id: 'official-study-area-outline',
          type: 'line',
          source: 'official-study-area',
          paint: {
            'line-color': '#2563eb',
            'line-width': 3.25,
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
      selectedMarker?.remove()
      selectedMarker = new Marker({ color: '#d93025' })
        .setLngLat(event.lngLat)
        .addTo(map)
      onRoadSelectRef.current(road, {
        lat: event.lngLat.lat,
        lng: event.lngLat.lng,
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
      selectedMarker?.remove()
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
          <span><i className="legend-road-network" aria-hidden="true" /> OSM road network</span>
          <span><i className="legend-streetview-unavailable" aria-hidden="true" /> Street View not available</span>
          <span><i className="legend-corridor" aria-hidden="true" /> Logical street boundary</span>
        </div>
      </div>
    </section>
  )
}

export default StudyAreaMap
