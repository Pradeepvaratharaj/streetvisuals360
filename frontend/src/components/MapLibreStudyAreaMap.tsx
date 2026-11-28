import { useCallback, useEffect, useRef, useState } from 'react'
import {
  AttributionControl,
  LngLatBounds,
  Map as MapLibreMap,
  Marker,
  NavigationControl,
  Popup,
  setWorkerUrl,
  type GeoJSONSource,
  type GeoJSONSourceSpecification,
  type MapMouseEvent,
  type MapLayerMouseEvent,
  type StyleSpecification,
} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import 'maplibre-gl/dist/maplibre-gl.css'
import {
  fetchCorridors,
  fetchCoimbatoreCityPublicServices,
  fetchRoads,
  fetchRoadSummary,
  fetchSecondaryStudyArea,
  fetchStreetViewCoverage,
  fetchStudyArea,
  type PublicServiceFeature,
  type RoadFeature,
  type StudyAreaCollection,
} from '../services/api'
import type { GoogleStudyAreaMapProps, LogicalStreetContext, RoadClickLocation } from './GoogleStudyAreaMap'
import type { CorridorCollection, StreetViewCoverageCollection } from '../services/api'
import {
  buildingUsePolygonIsVisible,
  FOOTPRINT_USE_STYLE,
  footprintInfoContent,
} from '../utils/buildingFootprintOverlay'
import { buildingAirConditionerDetections, buildingFloorMarkerColor, buildingPanoramaFloorCount, buildingPanoramaKey, buildingUseColor, buildingUseLabel, matchesBuildingFloorFilter } from '../utils/buildingSightings'
import { primaryUrbanVisualEntry, urbanVisualRoadSegments } from '../utils/urbanVisualAnalysis'
import {
  calculateScaledSolarEstimates,
  createManualSolarCapacityRow,
} from '../utils/solarPotentialCapacityInput'
import {
  PUBLIC_SERVICE_STYLE,
  publicServicePopupContent,
} from '../utils/publicServices'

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
  layers: [{ id: 'open-street-map', type: 'raster', source: 'openStreetMap' }],
}

type LoadState = 'loading' | 'ready' | 'empty' | 'error'
type LayerVisibility = {
  studyArea: boolean
  secondaryStudyArea: boolean
  streetViewCoverage: boolean
}
type PointFeature = {
  type: 'Feature'
  geometry: { type: 'Point'; coordinates: [number, number] }
  properties: Record<string, string | number | boolean | null>
}

const EMPTY_POINTS = { type: 'FeatureCollection' as const, features: [] }

function featureCollection(features: PointFeature[]) {
  return { type: 'FeatureCollection' as const, features }
}

function pointFeature(
  location: RoadClickLocation,
  properties: PointFeature['properties'] = {},
): PointFeature {
  return {
    type: 'Feature',
    geometry: { type: 'Point', coordinates: [location.lng, location.lat] },
    properties,
  }
}

function pointLocation(geometry: { type: string; coordinates?: unknown } | null | undefined): RoadClickLocation | null {
  if (geometry?.type !== 'Point' || !Array.isArray(geometry.coordinates)) return null
  const [lng, lat] = geometry.coordinates
  return typeof lat === 'number' && typeof lng === 'number' ? { lat, lng } : null
}

function extendBounds(bounds: LngLatBounds, coordinates: unknown): void {
  if (!Array.isArray(coordinates)) return
  if (
    coordinates.length >= 2
    && typeof coordinates[0] === 'number'
    && typeof coordinates[1] === 'number'
  ) {
    bounds.extend([coordinates[0], coordinates[1]])
    return
  }
  coordinates.forEach((coordinate) => extendBounds(bounds, coordinate))
}

function corridorContext(feature: CorridorCollection['features'][number]): LogicalStreetContext {
  return {
    corridorId: feature.properties.corridor_id,
    displayName: feature.properties.display_name,
    internalLabel: feature.properties.logical_street_id,
    streetName: feature.properties.street_name,
    verifiedLengthM: feature.properties.verified_length_m,
    totalOriginalLengthM: feature.properties.total_original_length_m,
    coverageStatus: feature.properties.coverage_status,
  }
}

function formatVerifiedDistance(distanceM: number): string {
  return distanceM >= 1000 ? `${(distanceM / 1000).toFixed(2)} km` : `${Math.round(distanceM)} m`
}

function MapLibreStudyAreaMap(props: GoogleStudyAreaMapProps) {
  const mapContainer = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const studyAreaBoundsRef = useRef<LngLatBounds | null>(null)
  const studyAreaCollectionRef = useRef<StudyAreaCollection | null>(null)
  const secondaryStudyAreaBoundsRef = useRef<LngLatBounds | null>(null)
  const reloadRoadsRef = useRef<(() => Promise<void>) | null>(null)
  const roadsByIdRef = useRef(new Map<number, RoadFeature>())
  const coverageRef = useRef<StreetViewCoverageCollection['features']>([])
  const corridorsRef = useRef<CorridorCollection['features']>([])
  const publicServicesRef = useRef<PublicServiceFeature[]>([])
  const corridorCentersRef = useRef(new Map<string, RoadClickLocation>())
  const propsRef = useRef(props)
  const rangeRef = useRef<{
    start: RoadClickLocation | null
    end: RoadClickLocation | null
    route: RoadClickLocation[]
    startMarker: Marker | null
    endMarker: Marker | null
  }>({ start: null, end: null, route: [], startMarker: null, endMarker: null })
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [roadState, setRoadState] = useState<LoadState>('loading')
  const [message, setMessage] = useState('Loading OpenStreetMap and official study area...')
  const [layers, setLayers] = useState<LayerVisibility>({
    studyArea: true,
    secondaryStudyArea: true,
    streetViewCoverage: false,
  })
  const [selectedLogicalStreet, setSelectedLogicalStreet] = useState<LogicalStreetContext | null>(
    props.logicalStreetSelection ?? null,
  )
  const cursorCoordinateRef = useRef<HTMLElement | null>(null)
  const [rangeStartSelected, setRangeStartSelected] = useState(false)
  const [rangeEndpointNotice, setRangeEndpointNotice] = useState('')
  const [publicServiceState, setPublicServiceState] = useState<LoadState>('empty')
  const [publicServiceCount, setPublicServiceCount] = useState(0)
  const fitStudyArea = useCallback(() => {
    const map = mapRef.current
    const bounds = studyAreaBoundsRef.current
    if (!map || !bounds || bounds.isEmpty()) return
    map.fitBounds(bounds, { padding: 72, maxZoom: 14, duration: 350 })
  }, [])
  const fitSecondaryStudyArea = useCallback(() => {
    const map = mapRef.current
    const bounds = secondaryStudyAreaBoundsRef.current
    if (!map || !bounds || bounds.isEmpty()) return
    map.fitBounds(bounds, { padding: 72, maxZoom: 14, duration: 350 })
  }, [])
  const {
    onLogicalStreetChange,
    streetRangeDrawing,
    activeModule,
    footprintOverlay,
    solarPotentialVisible,
    solarPotentialBuildings,
    buildingObservations,
    selectedBuildingObservationId,
    selectedBuildingPanoramaKey,
    buildingFloorColorMode,
    buildingFloorFilter,
    buildingObservationMode,
    buildingUseFootprintOverlay,
    buildingUseFilter,
    queryBuildingFootprintStyles = {},
  } = props

  useEffect(() => {
    propsRef.current = props
  }, [props])

  useEffect(() => {
    if (loadState !== 'ready') return
    if (props.boundaryView === 'secondary') fitSecondaryStudyArea()
    else fitStudyArea()
  }, [fitSecondaryStudyArea, fitStudyArea, loadState, props.boundaryView])

  const setData = useCallback((sourceId: string, data: GeoJSONSourceSpecification['data']) => {
    const source = mapRef.current?.getSource(sourceId) as GeoJSONSource | undefined
    source?.setData(data)
  }, [])

  useEffect(() => {
    const mapContainerNode = mapContainer.current
    if (!mapContainerNode) return
    const abortController = new AbortController()
    let active = true
    let styleLoaded = false
    const mountedRange = rangeRef.current
    const map = new MapLibreMap({
      container: mapContainerNode,
      style: BASEMAP_STYLE,
      center: [76.978, 11.033],
      zoom: 12,
      attributionControl: false,
    })
    mapRef.current = map
    map.addControl(new NavigationControl({ showCompass: false }), 'top-left')
    map.addControl(new AttributionControl({ compact: true }), 'bottom-right')
    const resizeObserver = new ResizeObserver(() => map.resize())
    resizeObserver.observe(mapContainerNode)

    const addGeoJsonSource = (id: string, data: GeoJSONSourceSpecification['data']) => {
      map.addSource(id, { type: 'geojson', data })
    }
    const addLine = (
      id: string,
      source: string,
      color: string,
      width: number,
      opacity: number,
      visibility: 'visible' | 'none' = 'visible',
    ) => {
      map.addLayer({
        id,
        type: 'line',
        source,
        layout: { visibility },
        paint: { 'line-color': color, 'line-width': width, 'line-opacity': opacity },
      })
    }

    const installLayers = () => {
      addGeoJsonSource('official-study-area', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'official-study-area-fill',
        type: 'fill',
        source: 'official-study-area',
        paint: { 'fill-color': '#60a5fa', 'fill-opacity': 0.12 },
      })
      map.addLayer({
        id: 'official-study-area-outline',
        type: 'line',
        source: 'official-study-area',
        paint: { 'line-color': '#f97316', 'line-width': 3.25 },
      })
      addGeoJsonSource('secondary-study-area', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'secondary-study-area-fill',
        type: 'fill',
        source: 'secondary-study-area',
        paint: { 'fill-color': '#a78bfa', 'fill-opacity': 0.14 },
      })
      map.addLayer({
        id: 'secondary-study-area-outline',
        type: 'line',
        source: 'secondary-study-area',
        paint: { 'line-color': '#7c3aed', 'line-width': 3.25 },
      })
      addGeoJsonSource('road-network', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      addLine('road-network-hit', 'road-network', '#000000', 14, 0.01)
      addGeoJsonSource('streetview-verified', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      addLine('streetview-verified', 'streetview-verified', '#38bdf8', 4, 0.95, 'none')
      addGeoJsonSource('urban-visual-road-segments', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      addLine('urban-visual-road-segments', 'urban-visual-road-segments', '#dc2626', 7, 1)
      map.setFilter('urban-visual-road-segments', ['==', ['get', 'color'], 'red'])
      addLine('urban-visual-rectified-segments', 'urban-visual-road-segments', '#16a34a', 7, 1)
      map.setFilter('urban-visual-rectified-segments', ['==', ['get', 'color'], 'green'])
      addGeoJsonSource('logical-corridors', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      addLine('logical-corridors', 'logical-corridors', '#6d28d9', 2, 0.8, 'none')
      addGeoJsonSource('logical-corridor-labels', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'logical-corridor-labels',
        type: 'symbol',
        source: 'logical-corridor-labels',
        layout: {
          visibility: 'none',
          'text-field': ['get', 'display_name'],
          'text-size': 10,
          'text-allow-overlap': false,
        },
        paint: { 'text-color': '#4c1d95', 'text-halo-color': '#ffffff', 'text-halo-width': 1.5 },
      })
      addGeoJsonSource('resolved-street', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      addLine('resolved-street-line', 'resolved-street', '#16a34a', 6, 0.95)
      addGeoJsonSource('street-range-route', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'street-range-outline',
        type: 'line',
        source: 'street-range-route',
        paint: { 'line-color': '#ffffff', 'line-width': 10, 'line-opacity': 0.96 },
      })
      map.addLayer({
        id: 'street-range-line',
        type: 'line',
        source: 'street-range-route',
        paint: { 'line-color': '#c62828', 'line-width': 5, 'line-opacity': 0.98 },
      })
      addGeoJsonSource('selected-location', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'selected-location-marker',
        type: 'circle',
        source: 'selected-location',
        paint: {
          'circle-radius': 8,
          'circle-color': '#d93025',
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2,
        },
      })
      addGeoJsonSource('result-observations', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'result-observations',
        type: 'circle',
        source: 'result-observations',
        paint: {
          'circle-radius': 5,
          'circle-color': ['match', ['get', 'category'], 'building', '#7c3aed', '#0f766e'],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 1.5,
        },
      })
      addGeoJsonSource('assistant-spatial-analysis', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'assistant-spatial-analysis-fill', type: 'fill', source: 'assistant-spatial-analysis',
        filter: ['==', ['geometry-type'], 'Polygon'],
        paint: {
          'fill-color': [
            'match', ['get', 'style_class'],
            'potentially_unmatched', '#dc2626',
            'low_confidence', '#f97316',
            ['match', ['get', 'use_class'],
              'commercial', '#2563eb',
              'residential', '#16a34a',
              'mixed_use', '#8b5cf6',
              'other', '#8b5cf6',
              '#f59e0b'],
          ],
          'fill-opacity': ['case', ['==', ['get', 'style_class'], 'buffer'], 0.22, 0.5],
        },
      })
      map.addLayer({
        id: 'assistant-spatial-analysis-outline', type: 'line', source: 'assistant-spatial-analysis',
        filter: ['in', ['geometry-type'], ['literal', ['Polygon', 'MultiPolygon']]],
        paint: {
          'line-color': [
            'match', ['get', 'style_class'],
            'potentially_unmatched', '#dc2626',
            'low_confidence', '#f97316',
            ['match', ['get', 'use_class'],
              'commercial', '#2563eb',
              'residential', '#16a34a',
              'mixed_use', '#8b5cf6',
              'other', '#8b5cf6',
              '#f59e0b'],
          ],
          'line-width': 2,
        },
      })
      map.addLayer({
        id: 'assistant-spatial-analysis-selected', type: 'line', source: 'assistant-spatial-analysis',
        filter: ['==', ['get', 'footprint_id'], '__none__'],
        paint: { 'line-color': '#facc15', 'line-width': 5 },
      })
      map.addLayer({
        id: 'assistant-spatial-analysis-line', type: 'line', source: 'assistant-spatial-analysis',
        filter: ['in', ['geometry-type'], ['literal', ['LineString', 'MultiLineString']]],
        paint: { 'line-color': '#dc2626', 'line-width': 4, 'line-opacity': 0.95 },
      })
      map.addLayer({
        id: 'assistant-spatial-analysis-point', type: 'circle', source: 'assistant-spatial-analysis',
        filter: ['==', ['geometry-type'], 'Point'],
        paint: { 'circle-radius': 6, 'circle-color': '#f59e0b', 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.5 },
      })
      addGeoJsonSource('inventory-observations', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'inventory-observations',
        type: 'circle',
        source: 'inventory-observations',
        paint: {
          'circle-radius': ['case', ['==', ['get', 'selected'], 1], 6, 4],
          'circle-color': '#0f766e',
          'circle-stroke-color': ['case', ['==', ['get', 'selected'], 1], '#f59e0b', '#ffffff'],
          'circle-stroke-width': ['case', ['==', ['get', 'selected'], 1], 3, 1],
        },
      })
      addGeoJsonSource('public-services', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'public-services',
        type: 'circle',
        source: 'public-services',
        layout: { visibility: 'none' },
        paint: {
          'circle-radius': 10,
          'circle-color': ['get', 'marker_color'],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2,
        },
      })
      map.addLayer({
        id: 'public-services-label',
        type: 'symbol',
        source: 'public-services',
        layout: {
          visibility: 'none',
          'text-field': ['get', 'marker_label'],
          'text-size': 9,
          'text-allow-overlap': true,
        },
        paint: { 'text-color': '#ffffff' },
      })
      addGeoJsonSource('building-observations', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'building-observations',
        type: 'circle',
        source: 'building-observations',
        paint: {
          'circle-radius': ['case', ['==', ['get', 'selected'], 1], 6, 4],
          'circle-color': ['get', 'color'],
          'circle-stroke-color': ['case', ['==', ['get', 'selected'], 1], '#f59e0b', '#ffffff'],
          'circle-stroke-width': ['case', ['==', ['get', 'selected'], 1], 3, 1.5],
        },
      })
      addGeoJsonSource('footprint-overlay', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'footprint-overlay-fill',
        type: 'fill',
        source: 'footprint-overlay',
        paint: {
          'fill-color': ['get', 'display_color'],
          'fill-opacity': 0.45,
        },
      })
      map.addLayer({
        id: 'footprint-overlay-outline',
        type: 'line',
        source: 'footprint-overlay',
        paint: {
          'line-color': ['get', 'display_color'],
          'line-width': 1,
        },
      })
      addGeoJsonSource('solar-potential', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.addLayer({
        id: 'solar-potential',
        type: 'circle',
        source: 'solar-potential',
        paint: {
          'circle-radius': 5,
          'circle-color': [
            'match',
            ['get', 'analysis_status'],
            'modeled', '#0d9488',
            'unavailable', '#64748b',
            'api_error', '#f97316',
            '#64748b',
          ],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 1.5,
        },
      })
    }

    const labelsFor = (corridors: CorridorCollection) => ({
      type: 'FeatureCollection' as const,
      features: corridors.features.map((feature) => ({
        type: 'Feature' as const,
        geometry: {
          type: 'Point' as const,
          coordinates: [feature.properties.label_position.lng, feature.properties.label_position.lat],
        },
        properties: {
          corridor_id: feature.properties.corridor_id,
          display_name: feature.properties.display_name,
        },
      })),
    })

    const loadRoadData = async () => {
      setRoadState('loading')
      try {
        const [roads, summary, coverage, corridors] = await Promise.all([
          fetchRoads(abortController.signal),
          fetchRoadSummary(abortController.signal),
          fetchStreetViewCoverage(abortController.signal),
          fetchCorridors(abortController.signal),
        ])
        if (!active) return
        roadsByIdRef.current = new Map(roads.features.map((feature) => [feature.properties.id, feature]))
        corridorsRef.current = corridors.features
        corridorCentersRef.current = new Map(corridors.features.map((feature) => [
          feature.properties.corridor_id,
          feature.properties.label_position,
        ]))
        const verified = {
          ...coverage,
          features: coverage.features.filter((feature) => feature.properties.availability === 'available'),
        }
        coverageRef.current = verified.features
        setData('road-network', roads as GeoJSONSourceSpecification['data'])
        setData('streetview-verified', verified as GeoJSONSourceSpecification['data'])
        setData('logical-corridors', corridors as GeoJSONSourceSpecification['data'])
        setData('logical-corridor-labels', labelsFor(corridors) as GeoJSONSourceSpecification['data'])
        propsRef.current.onSummaryLoad(summary)
        setRoadState(roads.features.length === 0 ? 'empty' : 'ready')
      } catch (error) {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return
        setRoadState('error')
        propsRef.current.onSummaryLoad(null)
      }
    }
    reloadRoadsRef.current = loadRoadData

    const loadStudyArea = async () => {
      try {
        const [studyArea, secondaryStudyArea] = await Promise.all([
          fetchStudyArea(abortController.signal),
          fetchSecondaryStudyArea(abortController.signal).catch(() => null),
        ])
        if (!active) return
        if (studyArea.features.length === 0) {
          propsRef.current.onStudyAreaLoad?.(null)
          setLoadState('empty')
          setMessage('No official study area is available in the database.')
          return
        }
        setData('official-study-area', studyArea as GeoJSONSourceSpecification['data'])
        studyAreaCollectionRef.current = studyArea
        if (secondaryStudyArea) {
          setData('secondary-study-area', secondaryStudyArea as GeoJSONSourceSpecification['data'])
          const secondaryBounds = new LngLatBounds()
          secondaryStudyArea.features.forEach((feature) => (
            extendBounds(secondaryBounds, feature.geometry.coordinates)
          ))
          secondaryStudyAreaBoundsRef.current = secondaryBounds
        }
        const bounds = new LngLatBounds()
        studyArea.features.forEach((feature) => extendBounds(bounds, feature.geometry.coordinates))
        if (!bounds.isEmpty()) {
          studyAreaBoundsRef.current = bounds
          map.fitBounds(bounds, { padding: 72, maxZoom: 14, duration: 0 })
        }
        propsRef.current.onStudyAreaLoad?.(studyArea.features[0].properties)
        setLoadState('ready')
        void loadRoadData()
      } catch (error) {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return
        propsRef.current.onStudyAreaLoad?.(null)
        setLoadState('error')
        setMessage('Could not load the official boundary. Confirm that FastAPI is running on port 8000.')
      }
    }

    const updateRange = async (start: RoadClickLocation, end: RoadClickLocation, restore = false) => {
      const completion = propsRef.current.onStreetRangeComplete
      if (!completion) return
      let result
      try {
        result = await completion(start, end)
      } catch (error) {
        setRangeEndpointNotice(error instanceof Error ? error.message : 'The street segment could not be analyzed. Try different endpoints.')
        if (restore) {
          rangeRef.current.startMarker?.setLngLat([rangeRef.current.start?.lng ?? start.lng, rangeRef.current.start?.lat ?? start.lat])
          rangeRef.current.endMarker?.setLngLat([rangeRef.current.end?.lng ?? end.lng, rangeRef.current.end?.lat ?? end.lat])
        }
        return
      }
      if (!active) return
      if (!result) {
        setRangeEndpointNotice('The endpoints could not be connected by Street View coverage. Move them onto a covered road and try again.')
        if (restore) {
          rangeRef.current.startMarker?.setLngLat([rangeRef.current.start?.lng ?? start.lng, rangeRef.current.start?.lat ?? start.lat])
          rangeRef.current.endMarker?.setLngLat([rangeRef.current.end?.lng ?? end.lng, rangeRef.current.end?.lat ?? end.lat])
        }
        return
      }
      const route = result.route_coordinates.map(({ latitude, longitude }) => ({ lat: latitude, lng: longitude }))
      const snappedStart = { lat: result.snapped_start.latitude, lng: result.snapped_start.longitude }
      const snappedEnd = { lat: result.snapped_end.latitude, lng: result.snapped_end.longitude }
      rangeRef.current.start = snappedStart
      rangeRef.current.end = snappedEnd
      rangeRef.current.route = route
      setRangeEndpointNotice('')
      rangeRef.current.startMarker?.setLngLat([snappedStart.lng, snappedStart.lat])
      rangeRef.current.endMarker?.setLngLat([snappedEnd.lng, snappedEnd.lat])
      setData('street-range-route', {
        type: 'FeatureCollection',
        features: [{
          type: 'Feature',
          geometry: { type: 'LineString', coordinates: route.map(({ lat, lng }) => [lng, lat]) },
          properties: {},
        }],
      } as GeoJSONSourceSpecification['data'])
    }

    const addRangePoint = (location: RoadClickLocation) => {
      const range = rangeRef.current
      if (!range.start) {
        range.start = location
        setRangeEndpointNotice('')
        const startElement = document.createElement('div')
        startElement.className = 'maplibre-range-marker maplibre-range-marker--start'
        startElement.textContent = 'A'
        startElement.title = 'Drag along Street View coverage to update the route'
        range.startMarker = new Marker({ element: startElement, draggable: false })
          .setLngLat([location.lng, location.lat])
          .addTo(map)
        range.startMarker.on('dragend', () => {
          const { lng, lat } = range.startMarker!.getLngLat()
          if (range.end) void updateRange({ lat, lng }, range.end, true)
          else range.start = { lat, lng }
        })
        setRangeStartSelected(true)
        return
      }
      range.end = location
      const endElement = document.createElement('div')
      endElement.className = 'maplibre-range-marker maplibre-range-marker--end'
      endElement.textContent = 'B'
      endElement.title = 'Drag along Street View coverage to update the route'
      range.endMarker = new Marker({ element: endElement, draggable: false })
        .setLngLat([location.lng, location.lat])
        .addTo(map)
      range.endMarker.on('dragend', () => {
        const { lng, lat } = range.endMarker!.getLngLat()
        if (range.start) void updateRange(range.start, { lat, lng }, true)
      })
      map.getCanvas().style.cursor = ''
      setRangeStartSelected(false)
      void updateRange(range.start, location)
    }

    const selectMapFeature = (event: MapMouseEvent) => {
      const feature = map.queryRenderedFeatures(event.point, {
        layers: ['public-services', 'urban-visual-road-segments', 'urban-visual-rectified-segments', 'building-observations', 'inventory-observations', 'solar-potential', 'logical-corridors', 'streetview-verified', 'road-network-hit'],
      })[0]
      if (propsRef.current.streetRangeDrawing) {
        addRangePoint({ lat: event.lngLat.lat, lng: event.lngLat.lng })
        return
      }
      if (propsRef.current.activeModule === 'property') {
        const footprint = map.queryRenderedFeatures(event.point, { layers: ['footprint-overlay-fill'] })[0]
        if (footprint) {
          const evidenceField = propsRef.current.buildingFloorColorMode
            ? 'floor_evidence_observation_id'
            : 'evidence_observation_id'
          const evidenceObservationId = Number(footprint.properties?.[evidenceField])
          new Popup({ closeButton: true, maxWidth: '280px' })
            .setLngLat(event.lngLat)
            .setDOMContent(footprintInfoContent({
              ...(footprint.properties ?? {}),
              evidence_observation_id: Number.isInteger(evidenceObservationId)
                ? evidenceObservationId
                : null,
            }))
            .addTo(map)
          if (Number.isInteger(evidenceObservationId) && evidenceObservationId > 0) {
            propsRef.current.onBuildingFootprintEvidenceSelect?.(evidenceObservationId)
          }
          return
        }
      }
      if (feature?.layer.id === 'public-services') {
        const sourceId = String(feature.properties?.source_id ?? '')
        const publicService = publicServicesRef.current.find((item) => item.id === sourceId)
        if (publicService) {
          new Popup({ closeButton: true, maxWidth: '300px' })
            .setLngLat(event.lngLat)
            .setDOMContent(publicServicePopupContent(publicService))
            .addTo(map)
        }
        return
      }
      if (feature?.layer.id === 'urban-visual-road-segments'
        || feature?.layer.id === 'urban-visual-rectified-segments') {
        const panoramaId = String(feature.properties?.panorama_id ?? '')
        const marker = propsRef.current.urbanVisualMarkers?.find((item) => item.panoramaId === panoramaId)
        if (marker) {
          const entry = primaryUrbanVisualEntry(marker)
          if (entry) propsRef.current.onUrbanVisualEvidenceOpen?.(entry)
          map.easeTo({ center: event.lngLat, duration: 300 })
        }
        return
      }
      if (feature?.layer.id === 'building-observations') {
        const observationId = Number(feature.properties?.observation_id)
        const panoramaKey = String(feature.properties?.panorama_key ?? '')
        if (Number.isFinite(observationId)) propsRef.current.onBuildingObservationSelect?.(observationId, panoramaKey)
        map.easeTo({ center: event.lngLat, duration: 300 })
        return
      }
      if (feature?.layer.id === 'inventory-observations') {
        const observationId = Number(feature.properties?.observation_id)
        if (Number.isFinite(observationId)) propsRef.current.onInventoryObservationSelect?.(observationId)
        map.easeTo({ center: event.lngLat, duration: 300 })
        return
      }
      if (feature?.layer.id === 'solar-potential') {
        const properties = feature.properties
        const content = document.createElement('div')
        content.className = 'solar-potential-info-window'
        const heading = document.createElement('strong')
        heading.textContent = 'SOLAR POTENTIAL'
        content.append(heading)
        const details = document.createElement('dl')
        const rows: Array<[string, string]> = [
          ['Building type', String(properties?.building_type ?? '').replaceAll('_', ' ')],
        ]
        if (Number(properties?.roof_area_m2) > 0) {
          rows.push(['Identified roof space', `${Number(properties?.roof_area_m2).toLocaleString()} m²`])
        }
        if (properties?.estimated_capacity_kw != null) {
          rows.push(['Maximum Estimated Capacity', `${Number(properties.estimated_capacity_kw).toLocaleString()} kW`])
        }
        if (properties?.estimated_bimonthly_generation_units != null) {
          rows.push(['Estimated bi-monthly generation', `${Number(properties.estimated_bimonthly_generation_units).toLocaleString()} units/2 months`])
        }
        if (properties?.estimated_bimonthly_bill_savings_min_inr != null
          && properties?.estimated_bimonthly_bill_savings_max_inr != null) {
          rows.push(['Indicative bi-monthly bill offset',
            `₹${Number(properties.estimated_bimonthly_bill_savings_min_inr).toLocaleString()}–₹${Number(properties.estimated_bimonthly_bill_savings_max_inr).toLocaleString()}`])
        }
        if (properties?.tariff_min_inr_per_kwh != null
          && properties?.tariff_max_inr_per_kwh != null) {
          rows.push(['Tamil Nadu tariff basis',
            `₹${Number(properties.tariff_min_inr_per_kwh).toFixed(2)}–₹${Number(properties.tariff_max_inr_per_kwh).toFixed(2)}/unit`])
        }
        const valueElements = new Map<string, HTMLElement>()
        const rowElements = new Map<string, HTMLDivElement>()
        rows.forEach(([label, value]) => {
          const row = document.createElement('div')
          const term = document.createElement('dt')
          const description = document.createElement('dd')
          term.textContent = label
          description.textContent = value
          valueElements.set(label, description)
          rowElements.set(label, row)
          row.append(term, description)
          details.append(row)
        })
        const maximumCapacityRow = rowElements.get('Maximum Estimated Capacity')
        const maximumCapacityKw = Number(properties?.estimated_capacity_kw)
        if (maximumCapacityRow && Number.isFinite(maximumCapacityKw)) {
          maximumCapacityRow.after(createManualSolarCapacityRow(
            maximumCapacityKw,
            (enteredCapacityKw) => {
              const estimates = calculateScaledSolarEstimates(
                enteredCapacityKw,
                maximumCapacityKw,
                properties?.estimated_bimonthly_generation_units == null
                  ? null
                  : Number(properties.estimated_bimonthly_generation_units),
                properties?.estimated_bimonthly_bill_savings_min_inr == null
                  ? null
                  : Number(properties.estimated_bimonthly_bill_savings_min_inr),
                properties?.estimated_bimonthly_bill_savings_max_inr == null
                  ? null
                  : Number(properties.estimated_bimonthly_bill_savings_max_inr),
              )
              const generationValue = valueElements.get('Estimated bi-monthly generation')
              if (generationValue && estimates.bimonthlyGenerationUnits != null) {
                generationValue.textContent = `${estimates.bimonthlyGenerationUnits.toLocaleString(undefined, { maximumFractionDigits: 1 })} units/2 months`
              }
              const billOffsetValue = valueElements.get('Indicative bi-monthly bill offset')
              if (billOffsetValue
                && estimates.bimonthlyBillOffsetMinInr != null
                && estimates.bimonthlyBillOffsetMaxInr != null) {
                billOffsetValue.textContent = `₹${estimates.bimonthlyBillOffsetMinInr.toLocaleString(undefined, { maximumFractionDigits: 2 })}–₹${estimates.bimonthlyBillOffsetMaxInr.toLocaleString(undefined, { maximumFractionDigits: 2 })}`
              }
            },
          ))
        }
        content.append(details)
        new Popup({ closeButton: true, maxWidth: '280px' })
          .setLngLat(event.lngLat)
          .setDOMContent(content)
          .addTo(map)
        return
      }
      if (feature?.layer.id === 'logical-corridors') {
        const corridor = corridorsRef.current.find(
          (item) => item.properties.corridor_id === feature.properties?.corridor_id,
        )
        setSelectedLogicalStreet(corridor ? corridorContext(corridor) : null)
        return
      }
      const roadId = Number(feature?.properties?.road_id ?? feature?.properties?.id)
      const road = roadsByIdRef.current.get(roadId) ?? null
      setData('selected-location', featureCollection([
        pointFeature({ lat: event.lngLat.lat, lng: event.lngLat.lng }),
      ]) as GeoJSONSourceSpecification['data'])
      setSelectedLogicalStreet(null)
      propsRef.current.onRoadSelect(road, { lat: event.lngLat.lat, lng: event.lngLat.lng })
    }

    const updateCursor = (event: MapMouseEvent) => {
      if (cursorCoordinateRef.current) {
        cursorCoordinateRef.current.textContent = `${event.lngLat.lat.toFixed(6)}, ${event.lngLat.lng.toFixed(6)}`
      }
      if (propsRef.current.streetRangeDrawing) {
        map.getCanvas().style.cursor = 'crosshair'
        return
      }
      const features = map.queryRenderedFeatures(event.point, {
        layers: ['public-services', 'urban-visual-road-segments', 'urban-visual-rectified-segments', 'building-observations', 'inventory-observations', 'solar-potential', 'footprint-overlay-fill', 'logical-corridors', 'streetview-verified'],
      })
      map.getCanvas().style.cursor = features.length > 0 ? 'pointer' : ''
    }

    const handleError = () => {
      if (active && !styleLoaded) {
        setLoadState('error')
        setMessage('The basemap could not load. Check the network connection and try again.')
      }
    }

    map.on('load', () => {
      styleLoaded = true
      installLayers()
      void loadStudyArea()
    })
    map.on('click', selectMapFeature)
    map.on('mousemove', updateCursor)
    map.on('error', handleError)

    return () => {
      active = false
      abortController.abort()
      resizeObserver.disconnect()
      reloadRoadsRef.current = null
      mountedRange.startMarker?.remove()
      mountedRange.endMarker?.remove()
      map.remove()
      mapRef.current = null
      studyAreaBoundsRef.current = null
      secondaryStudyAreaBoundsRef.current = null
      studyAreaCollectionRef.current = null
    }
  }, [setData])

  useEffect(() => {
    if (props.dataRevision > 0) void reloadRoadsRef.current?.()
  }, [props.dataRevision])

  useEffect(() => {
    const map = mapRef.current
    if (!map || loadState !== 'ready' || !map.getLayer('public-services')) return
    if (!props.publicServicesVisible) {
      publicServicesRef.current = []
      setData('public-services', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      map.setLayoutProperty('public-services', 'visibility', 'none')
      map.setLayoutProperty('public-services-label', 'visibility', 'none')
      return
    }
    const abortController = new AbortController()
    queueMicrotask(() => {
      if (!abortController.signal.aborted) {
        setPublicServiceCount(0)
        setPublicServiceState('loading')
      }
    })
    void fetchCoimbatoreCityPublicServices(abortController.signal).then((collection) => {
      if (abortController.signal.aborted) return
      const visible = collection
      publicServicesRef.current = visible.features
      setPublicServiceCount(visible.features.length)
      setPublicServiceState(visible.features.length ? 'ready' : 'empty')
      setData('public-services', {
        ...visible,
        features: visible.features.map((feature) => {
          const style = PUBLIC_SERVICE_STYLE[feature.properties.service_type]
            ?? PUBLIC_SERVICE_STYLE.other
          return {
            ...feature,
            properties: {
              ...feature.properties,
              source_id: feature.id,
              marker_color: style.color,
              marker_label: style.marker,
            },
          }
        }),
      } as GeoJSONSourceSpecification['data'])
      map.setLayoutProperty('public-services', 'visibility', 'visible')
      map.setLayoutProperty('public-services-label', 'visibility', 'visible')
      if (visible.features.length) {
        const cityBounds = new LngLatBounds()
        visible.features.forEach((feature) => cityBounds.extend(feature.geometry.coordinates))
        map.fitBounds(cityBounds, { padding: 48, maxZoom: 13, duration: 500 })
      }
    }).catch((error: unknown) => {
      if (abortController.signal.aborted) return
      setPublicServiceState('error')
      console.warn('Public-service reference overlay could not be loaded:', error)
    })
    return () => abortController.abort()
  }, [loadState, props.publicServicesVisible, setData])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    mapRef.current.setLayoutProperty('official-study-area-fill', 'visibility', layers.studyArea ? 'visible' : 'none')
    mapRef.current.setLayoutProperty('official-study-area-outline', 'visibility', layers.studyArea ? 'visible' : 'none')
    mapRef.current.setLayoutProperty('secondary-study-area-fill', 'visibility', layers.secondaryStudyArea ? 'visible' : 'none')
    mapRef.current.setLayoutProperty('secondary-study-area-outline', 'visibility', layers.secondaryStudyArea ? 'visible' : 'none')
    const coverageVisible = layers.streetViewCoverage || streetRangeDrawing || props.urbanVisualActive
    mapRef.current.setLayoutProperty('streetview-verified', 'visibility', coverageVisible ? 'visible' : 'none')
    mapRef.current.setLayoutProperty('road-network-hit', 'visibility', coverageVisible ? 'visible' : 'none')
    mapRef.current.setLayoutProperty('logical-corridors', 'visibility', 'none')
    mapRef.current.setLayoutProperty('logical-corridor-labels', 'visibility', 'none')
  }, [layers, loadState, streetRangeDrawing, props.urbanVisualActive])

  useEffect(() => {
    onLogicalStreetChange?.(selectedLogicalStreet)
  }, [onLogicalStreetChange, selectedLogicalStreet])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    const position = props.currentStreetViewPosition
    setData('selected-location', position
      ? featureCollection([pointFeature(position)])
      : EMPTY_POINTS as GeoJSONSourceSpecification['data'])
  }, [loadState, props.currentStreetViewPosition, setData])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    if (!props.focusTarget) return
    const position = props.focusTarget.latitude != null && props.focusTarget.longitude != null
      ? { lat: props.focusTarget.latitude, lng: props.focusTarget.longitude }
      : props.focusTarget.streetId
        ? corridorCentersRef.current.get(props.focusTarget.streetId)
        : null
    if (position) mapRef.current.easeTo({
      center: [position.lng, position.lat],
      zoom: props.focusTarget.zoom ?? 18,
      duration: 500,
    })
  }, [loadState, props.focusTarget])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    if (!props.resolvedStreet) {
      setData('resolved-street', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      return
    }
    const street = props.resolvedStreet
    setData('resolved-street', {
      type: 'FeatureCollection',
      features: [{
        type: 'Feature',
        geometry: street.geometry,
        properties: { street_id: street.street_id, display_name: street.display_name },
      }],
    } as GeoJSONSourceSpecification['data'])
    mapRef.current.fitBounds(
      [[street.bounds.west, street.bounds.south], [street.bounds.east, street.bounds.north]],
      { padding: 76, duration: 500 },
    )
  }, [loadState, props.resolvedStreet, setData])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    const points = props.resultObservations ?? []
    setData('result-observations', featureCollection(points.map((observation) => pointFeature(
      { lat: observation.latitude, lng: observation.longitude },
      { category: observation.category, observation_id: observation.observation_id },
    ))) as GeoJSONSourceSpecification['data'])
  }, [loadState, props.resultObservations, setData])

  useEffect(() => {
    const map = mapRef.current
    if (!map || loadState !== 'ready') return
    setData('assistant-spatial-analysis', (
      props.spatialAnalysis?.geojson ?? EMPTY_POINTS
    ) as GeoJSONSourceSpecification['data'])
    map.setFilter('assistant-spatial-analysis-selected', ['==', ['get', 'footprint_id'], '__none__'])
    const features = props.spatialAnalysis?.geojson?.features ?? []
    if (features.length) {
      const bounds = new LngLatBounds()
      features.forEach((feature) => extendBounds(bounds, feature.geometry.coordinates))
      if (!bounds.isEmpty()) map.fitBounds(bounds, { padding: 76, maxZoom: 18, duration: 500 })
    }
    const handleClick = (event: MapLayerMouseEvent) => {
      const feature = event.features?.[0]
      if (!feature) return
      const properties = feature.properties ?? {}
      const footprintId = String(properties.footprint_id ?? '')
      map.setFilter('assistant-spatial-analysis-selected', ['==', ['get', 'footprint_id'], footprintId])
      const content = document.createElement('div')
      content.className = 'building-footprint-popup'
      const heading = document.createElement('strong')
      heading.textContent = `Building ${String(properties.building_id ?? (footprintId || 'Not available'))}`
      content.append(heading)
      const fields: Array<[string, unknown]> = [
        ['Use', properties.building_use], ['Visible floors', properties.visible_floors],
        ['Street', properties.street_name], ['Parcel', properties.parcel_id],
        ['Property match', properties.property_matching_status],
        ['Detection confidence', properties.building_detection_confidence],
        ['Floor confidence', properties.floor_confidence],
        ['Verification', properties.verification_status],
        ['Geometry source', properties.geometry_source],
      ]
      fields.forEach(([label, value]) => {
        const row = document.createElement('div')
        const term = document.createElement('b')
        term.textContent = `${label}: `
        row.append(term, value === null || value === undefined || value === '' ? 'Not available' : String(value))
        content.append(row)
      })
      new Popup({ closeButton: true, maxWidth: '320px' })
        .setLngLat(event.lngLat).setDOMContent(content).addTo(map)
      const evidenceId = Number(properties.evidence_observation_id)
      if (Number.isInteger(evidenceId) && evidenceId > 0) {
        propsRef.current.onBuildingFootprintEvidenceSelect?.(evidenceId)
      }
    }
    const handleEnter = () => { map.getCanvas().style.cursor = 'pointer' }
    const handleLeave = () => { map.getCanvas().style.cursor = '' }
    map.on('click', 'assistant-spatial-analysis-fill', handleClick)
    map.on('mouseenter', 'assistant-spatial-analysis-fill', handleEnter)
    map.on('mouseleave', 'assistant-spatial-analysis-fill', handleLeave)
    return () => {
      map.off('click', 'assistant-spatial-analysis-fill', handleClick)
      map.off('mouseenter', 'assistant-spatial-analysis-fill', handleEnter)
      map.off('mouseleave', 'assistant-spatial-analysis-fill', handleLeave)
    }
  }, [loadState, props.spatialAnalysis, setData])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    const segments = props.urbanVisualActive
      ? urbanVisualRoadSegments(props.urbanVisualMarkers ?? [], coverageRef.current)
      : []
    setData('urban-visual-road-segments', {
      type: 'FeatureCollection',
      features: segments.map(({ marker, coordinates }) => ({
        type: 'Feature', geometry: { type: 'LineString', coordinates },
        properties: { panorama_id: marker.panoramaId, color: marker.color },
      })),
    } as GeoJSONSourceSpecification['data'])
  }, [loadState, roadState, props.urbanVisualActive, props.urbanVisualMarkers, setData])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    const points = (props.inventoryObservations ?? [])
      .filter((observation) => props.inventoryModelProvider === 'all' || observation.model.provider === props.inventoryModelProvider)
      .flatMap((observation) => {
        const location = pointLocation(observation.asset_location) ?? pointLocation(observation.observation_location)
        return location ? [pointFeature(location, {
          observation_id: observation.observation_id,
          selected: observation.observation_id === props.selectedInventoryObservationId ? 1 : 0,
          asset_type: observation.asset_type,
        })] : []
      })
    setData('inventory-observations', featureCollection(points) as GeoJSONSourceSpecification['data'])
    const selected = points.find((feature) => feature.properties.selected === 1)
    if (selected) mapRef.current.easeTo({ center: selected.geometry.coordinates, duration: 300 })
  }, [
    loadState,
    props.inventoryObservations,
    props.inventoryModelProvider,
    props.selectedInventoryObservationId,
    setData,
  ])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    const grouped = new Map<string, typeof buildingObservations>()
    ;(buildingObservations ?? []).forEach((observation) => {
      const location = pointLocation(observation.panorama?.camera_location) ?? pointLocation(observation.observation_location)
      if (!location) return
      const key = buildingPanoramaKey(observation)
      const group = grouped.get(key)
      if (group) group.push(observation)
      else grouped.set(key, [observation])
    })
    const points: PointFeature[] = []
    grouped.forEach((observations, key) => {
      const first = observations?.[0]
      if (!first) return
      const location = pointLocation(first.panorama?.camera_location) ?? pointLocation(first.observation_location)
      if (!location) return
      const representative = observations?.find((item) => item.observation_id === selectedBuildingObservationId) ?? first
      const floors = buildingPanoramaFloorCount(observations ?? [])
      const selected = selectedBuildingPanoramaKey === key
      const airConditionerCount = (observations ?? []).reduce(
        (count, observation) => count + buildingAirConditionerDetections(observation).length,
        0,
      )
      points.push(pointFeature(location, {
        observation_id: representative.observation_id,
        panorama_key: key,
        selected: selected ? 1 : 0,
        color: buildingFloorColorMode ? (buildingFloorMarkerColor(floors) ?? '#0f766e') : '#0f766e',
        title: buildingObservationMode === 'air-conditioner'
          ? `Panorama ${first.panorama?.panorama_id ?? 'without a saved panorama ID'} — ${airConditionerCount} detected AC condensing unit${airConditionerCount === 1 ? '' : 's'}`
          : `Panorama ${first.panorama?.panorama_id ?? 'without a saved panorama ID'} — ${observations?.length ?? 0} building sightings: ${(observations ?? []).map((item) => buildingUseLabel(item.building_use)).join(', ')}`,
      }))
    })
    setData('building-observations', featureCollection(points) as GeoJSONSourceSpecification['data'])
    if (points.length > 0 && props.boundaryView !== 'secondary') {
      const bounds = new LngLatBounds()
      points.forEach((point) => bounds.extend(point.geometry.coordinates))
      mapRef.current.fitBounds(bounds, { padding: 72, maxZoom: 17, duration: 350 })
    }
  }, [
    loadState,
    buildingObservations,
    selectedBuildingObservationId,
    selectedBuildingPanoramaKey,
    buildingFloorColorMode,
    buildingObservationMode,
    props.boundaryView,
    setData,
  ])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    if (activeModule === 'satellite' && footprintOverlay) {
      setData('footprint-overlay', {
        ...footprintOverlay,
        features: footprintOverlay.features.map((feature) => ({
          ...feature,
          properties: {
            ...feature.properties,
            display_color: feature.properties.source === 'open_buildings' ? '#16a34a' : '#f97316',
          },
        })),
      } as GeoJSONSourceSpecification['data'])
      return
    }
    if (activeModule === 'property'
      && buildingUseFootprintOverlay
      && (buildingUseFilter || buildingFloorColorMode || Object.keys(queryBuildingFootprintStyles).length > 0)) {
      const queryFootprintIds = new Set(Object.keys(queryBuildingFootprintStyles))
      const features = buildingUseFootprintOverlay.features.flatMap((feature) => {
        const properties = feature.properties
        const queryStyle = queryBuildingFootprintStyles[properties.footprint_id]
        const floorColor = buildingFloorColorMode
          ? buildingFloorMarkerColor(properties.visible_floors)
          : null
        const visible = queryFootprintIds.size > 0
          ? queryFootprintIds.has(properties.footprint_id)
          : buildingFloorColorMode
            ? floorColor !== null && matchesBuildingFloorFilter(
              properties.visible_floors,
              buildingFloorFilter ?? null,
            )
            : buildingUsePolygonIsVisible(properties.use_class, buildingUseFilter ?? null)
        if (!visible) return []
        const queryColor = floorColor ?? (queryStyle === 'potentially_unmatched'
          ? '#dc2626'
          : queryStyle === 'low_confidence'
            ? '#f97316'
            : ['industrial', 'educational', 'government', 'institutional', 'religious'].includes(queryStyle)
              ? buildingUseColor(queryStyle)
            : FOOTPRINT_USE_STYLE[properties.use_class]?.color)
        return [{
          ...feature,
          properties: {
            ...properties,
            display_color: queryColor ?? FOOTPRINT_USE_STYLE[properties.use_class].color,
          },
        }]
      })
      setData('footprint-overlay', {
        type: 'FeatureCollection',
        features,
      } as GeoJSONSourceSpecification['data'])
      if (queryFootprintIds.size > 0 && features.length > 0) {
        const bounds = new LngLatBounds()
        features.forEach((feature) => extendBounds(bounds, feature.geometry.coordinates))
        if (!bounds.isEmpty()) mapRef.current.fitBounds(bounds, { padding: 76, maxZoom: 18, duration: 500 })
      }
      return
    }
    setData('footprint-overlay', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
  }, [
    activeModule,
    buildingFloorColorMode,
    buildingFloorFilter,
    buildingUseFilter,
    buildingUseFootprintOverlay,
    loadState,
    footprintOverlay,
    queryBuildingFootprintStyles,
    setData,
  ])

  useEffect(() => {
    if (!mapRef.current || loadState !== 'ready') return
    const visible = activeModule === 'satellite' && solarPotentialVisible
    const buildings = visible ? (solarPotentialBuildings ?? []) : []
    setData('solar-potential', featureCollection(buildings.map((building) => pointFeature(
      { lat: building.latitude, lng: building.longitude },
      {
        building_type: building.building_type,
        analysis_status: building.analysis_status,
        estimated_capacity_kw: building.estimated_capacity_kw,
        estimated_bimonthly_generation_units: building.estimated_bimonthly_generation_units,
        panels_count: building.panels_count,
        imagery_quality: building.imagery_quality,
        roof_area_m2: building.roof_area_m2,
        estimated_bimonthly_bill_savings_min_inr: building.estimated_bimonthly_bill_savings_min_inr,
        estimated_bimonthly_bill_savings_max_inr: building.estimated_bimonthly_bill_savings_max_inr,
        tariff_min_inr_per_kwh: building.tariff_min_inr_per_kwh,
        tariff_max_inr_per_kwh: building.tariff_max_inr_per_kwh,
        tariff_reference: building.tariff_reference,
      },
    ))) as GeoJSONSourceSpecification['data'])
  }, [activeModule, loadState, solarPotentialBuildings, solarPotentialVisible, setData])

  useEffect(() => {
    if (!mapRef.current) return
    if (streetRangeDrawing) {
      rangeRef.current.startMarker?.remove()
      rangeRef.current.endMarker?.remove()
      rangeRef.current.startMarker = null
      rangeRef.current.endMarker = null
      rangeRef.current.start = null
      rangeRef.current.end = null
      rangeRef.current.route = []
      setData('street-range-route', EMPTY_POINTS as GeoJSONSourceSpecification['data'])
      mapRef.current.getCanvas().style.cursor = 'crosshair'
    } else if (!streetRangeDrawing) {
      mapRef.current.getCanvas().style.cursor = ''
    }
  }, [setData, streetRangeDrawing])

  useEffect(() => {
    const draggable = !props.streetRangeBusy && !streetRangeDrawing
    rangeRef.current.startMarker?.setDraggable(draggable)
    rangeRef.current.endMarker?.setDraggable(draggable)
  }, [props.streetRangeBusy, streetRangeDrawing])

  const mapStateMessage = loadState === 'loading'
    ? 'Loading OpenStreetMap'
    : loadState === 'empty'
      ? 'No study area found'
      : 'Map unavailable'

  return (
    <section className="map-preview" aria-label="MapLibre map with official study area and OSM roads">
      {props.urbanVisualActive && props.urbanVisualError && <p role="alert">{props.urbanVisualError}</p>}
      <div className="map-toolbar">
        <div className="map-layer-control map-layer-control--toolbar" aria-label="Map layers">
          <strong>Layers</strong>
          <label>
            <input checked={layers.studyArea} onChange={(event) => setLayers((current) => ({ ...current, studyArea: event.target.checked }))} type="checkbox" />
            Study area
          </label>
          <label>
            <input checked={layers.secondaryStudyArea} onChange={(event) => setLayers((current) => ({ ...current, secondaryStudyArea: event.target.checked }))} type="checkbox" />
            Secondary boundary
          </label>
          <label>
            <input checked={layers.streetViewCoverage || streetRangeDrawing} disabled={streetRangeDrawing} onChange={(event) => setLayers((current) => ({ ...current, streetViewCoverage: event.target.checked }))} type="checkbox" />
            Street View coverage
          </label>
          <label className="is-disabled"><input disabled type="checkbox" /> Parcels</label>
        </div>
        <output className="map-cursor-coordinate" aria-live="off">
          <span>Centroid</span>
          <strong ref={cursorCoordinateRef}>Move cursor over map</strong>
        </output>
        <div className="map-toolbar__status">
          <button
            aria-label="Fit official study boundary in map"
            className="fit-study-area-button"
            disabled={loadState !== 'ready'}
            onClick={fitStudyArea}
            title="Fit the complete official study boundary in the map"
            type="button"
          >
            <svg aria-hidden="true" viewBox="0 0 24 24">
              <path d="M8 3H3v5M3 3l6 6m7-6h5v5m0-5-6 6M3 16v5h5m-5 0 6-6m10 1v5h-5m5 0-6-6" />
            </svg>
            <span>Fit boundary</span>
          </button>
          {props.toolbarActions}
        </div>
      </div>
      <div className="map-canvas map-canvas--live">
        <div className="study-area-map" ref={mapContainer} />
        {props.publicServicesVisible && (
          <div className={`public-service-map-status public-service-map-status--${publicServiceState}`} role="status">
            <strong>Essential public services</strong>
            <span>{publicServiceState === 'loading'
              ? 'Loading OpenStreetMap reference locations...'
              : publicServiceState === 'error'
                ? 'Public-service reference locations are temporarily unavailable.'
                : `${publicServiceCount} OSM reference location${publicServiceCount === 1 ? '' : 's'} in Coimbatore City`}</span>
            <small>Community-mapped coverage may be incomplete. © OpenStreetMap contributors, ODbL.</small>
          </div>
        )}
        {streetRangeDrawing && (
          <div className="street-range-map-notice" role="status">
            <strong>{rangeStartSelected ? 'Choose the end point' : 'Choose the start point'}</strong>
            <span>Click two points. The red route follows connected Street View coverage roads; endpoints snap within 25 m. After analysis, drag A or B along coverage to recalculate.</span>
            <small>Counts use saved detections only; no new AI analysis will run.</small>
          </div>
        )}
        {rangeEndpointNotice && !props.streetRangeBusy && (
          <div className="street-range-map-notice" role="status">
            <strong>Endpoint not moved</strong><span>{rangeEndpointNotice}</span>
          </div>
        )}
        {props.streetRangeBusy && (
          <div className="street-range-map-notice street-range-map-notice--busy" role="status">
            <span className="map-loader" aria-hidden="true" /><strong>Counting saved detections in this street segment…</strong>
          </div>
        )}
        {props.activeModule !== 'property' && (
          <div className="map-model-control" aria-label="Detection model results">
            <strong>Inventory model</strong>
            {(['all', 'ultralytics', 'amazon-bedrock'] as const).map((provider) => (
              <label key={provider}>
                <input
                  checked={props.inventoryModelProvider === provider}
                  name="urban-asset-inventory-model"
                  onChange={() => props.onInventoryModelProviderChange(provider)}
                  type="radio"
                />
                {provider === 'all' ? 'Both' : provider === 'ultralytics' ? 'YOLO' : 'Nova Lite'}
              </label>
            ))}
          </div>
        )}
        {loadState !== 'ready' && (
          <div className={`map-state map-state--${loadState}`} role="status">
            {loadState === 'loading' && <span className="map-loader" aria-hidden="true" />}
            <strong>{mapStateMessage}</strong><p>{message}</p>
          </div>
        )}
        {loadState === 'ready' && roadState === 'error' && (
          <div className="road-layer-notice" role="status">OSM analytical roads could not be loaded. The official boundary remains available.</div>
        )}
        {loadState === 'ready' && roadState === 'empty' && (
          <div className="road-layer-notice" role="status">No roads are currently available inside the study area.</div>
        )}
        {loadState === 'ready' && selectedLogicalStreet && (
          <div className="logical-street-info" aria-live="polite">
            <span>Street</span>
            <strong>{selectedLogicalStreet.displayName}</strong>
            <dl>
              <div><dt>Verified Street View</dt><dd>{formatVerifiedDistance(selectedLogicalStreet.verifiedLengthM)}</dd></div>
              <div><dt>Coverage</dt><dd>{selectedLogicalStreet.coverageStatus === 'verified' ? 'Verified' : 'Verified portions'}</dd></div>
              {selectedLogicalStreet.coverageStatus === 'partial' && (
                <div><dt>Original corridor</dt><dd>{formatVerifiedDistance(selectedLogicalStreet.totalOriginalLengthM)}</dd></div>
              )}
            </dl>
          </div>
        )}
        {props.streetViewPanel && <div className="map-streetview-window">{props.streetViewPanel}</div>}
      </div>
    </section>
  )
}

export default MapLibreStudyAreaMap
