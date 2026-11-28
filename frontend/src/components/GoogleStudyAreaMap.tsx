import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import {
  fetchCorridors,
  fetchCoimbatoreCityPublicServices,
  fetchRoads,
  fetchRoadSummary,
  fetchSecondaryStudyArea,
  fetchStreetViewCoverage,
  fetchStudyArea,
  type CorridorCollection,
  type BuildingObservation,
  type PreAiObservation,
  type PublicServiceFeature,
  type ResolvedStreet,
  type RoadFeature,
  type RoadSummary,
  type SolarPotentialMapBuilding,
  type OpenSpaceItem,
  type StreetViewCoverageCollection,
  type StreetRangeAnalysisResult,
  type StudyAreaProperties,
  type StudyAreaCollection,
  type UrbanAssetModelView,
  type UrbanAssetInventoryItem,
  type AssistantSpatialAnalysis,
} from '../services/api'
import { loadGoogleMapLibraries } from '../services/googleMaps'
import type {
  BuildingFootprintOverlay,
  BuildingUseClass,
  BuildingUseFootprintOverlay,
} from '../services/api'
import {
  buildingUsePolygonIsVisible,
  type BuildingUsePopupSummary,
  FOOTPRINT_USE_STYLE,
  footprintInfoContent,
  INITIAL_SATELLITE_FOOTPRINT_SOURCES,
  matchSolarPotential,
  type RooftopPopupSummary,
  satelliteFootprintIsVisible,
} from '../utils/buildingFootprintOverlay'
import type { MapFocusTarget } from '../types/intelligence'
import {
  googleMapTypeForModule,
  roadOverlaysVisibleForModule,
  type IntelligenceMapModule,
} from '../utils/mapObservationVisibility'
import { formatAcres } from '../utils/areaUnits'
import {
  calculateScaledSolarEstimates,
  createManualSolarCapacityRow,
} from '../utils/solarPotentialCapacityInput'
import {
  PUBLIC_SERVICE_STYLE,
  publicServicePopupContent,
} from '../utils/publicServices'
import {
  buildingAirConditionerDetections,
  buildingFloorMarkerColor,
  matchesBuildingFloorFilter,
  type BuildingFloorFilter,
  buildingPanoramaFloorCount,
  buildingPanoramaKey,
  buildingUseColor,
  buildingUseLabel,
} from '../utils/buildingSightings'
import {
  coverageLines,
  primaryUrbanVisualEntry,
  urbanVisualRoadSegments,
  type UrbanVisualEntry,
  type UrbanVisualMaintenanceUpdate,
  type UrbanVisualMarker,
} from '../utils/urbanVisualAnalysis'

export type RoadClickLocation = {
  lat: number
  lng: number
}

function nearestStreetViewCoveragePoint(
  point: RoadClickLocation,
  features: StreetViewCoverageCollection['features'],
): { location: RoadClickLocation; distanceMeters: number } | null {
  const metersPerDegreeLat = 110_540
  const metersPerDegreeLng = 111_320 * Math.max(
    0.01,
    Math.cos(point.lat * Math.PI / 180),
  )
  let nearest: { location: RoadClickLocation; distanceMeters: number } | null = null

  features.forEach(({ geometry }) => {
    for (const coordinates of coverageLines(geometry)) {
      for (let index = 1; index < coordinates.length; index += 1) {
        const first = coordinates[index - 1]
        const second = coordinates[index]
        if (
          !Number.isFinite(first[0])
          || !Number.isFinite(first[1])
          || !Number.isFinite(second[0])
          || !Number.isFinite(second[1])
        ) continue

        const firstX = (first[0] - point.lng) * metersPerDegreeLng
        const firstY = (first[1] - point.lat) * metersPerDegreeLat
        const deltaX = (second[0] - first[0]) * metersPerDegreeLng
        const deltaY = (second[1] - first[1]) * metersPerDegreeLat
        const lengthSquared = deltaX * deltaX + deltaY * deltaY
        const fraction = lengthSquared === 0
          ? 0
          : Math.max(0, Math.min(1, -(firstX * deltaX + firstY * deltaY) / lengthSquared))
        const x = firstX + fraction * deltaX
        const y = firstY + fraction * deltaY
        const distanceMeters = Math.hypot(x, y)
        if (nearest && distanceMeters >= nearest.distanceMeters) continue
        nearest = {
          location: {
            lat: point.lat + y / metersPerDegreeLat,
            lng: point.lng + x / metersPerDegreeLng,
          },
          distanceMeters,
        }
      }
    }
  })

  return nearest
}

export type LogicalStreetContext = {
  corridorId: string
  displayName: string
  internalLabel: string
  streetName: string | null
  verifiedLengthM: number
  totalOriginalLengthM: number
  coverageStatus: 'verified' | 'partial'
}

type LoadState = 'loading' | 'ready' | 'empty' | 'error'

export type GoogleStudyAreaMapProps = {
  activeModule: IntelligenceMapModule
  boundaryView?: 'primary' | 'secondary'
  urbanVisualActive?: boolean
  urbanVisualMarkers?: UrbanVisualMarker[]
  urbanVisualError?: string
  onUrbanVisualEvidenceOpen?: (entry: UrbanVisualEntry) => void
  onUrbanVisualMaintenanceUpdate?: UrbanVisualMaintenanceUpdate
  onRoadSelect: (road: RoadFeature | null, location: RoadClickLocation | null) => void
  onSummaryLoad: (summary: RoadSummary | null) => void
  onStudyAreaLoad?: (metadata: StudyAreaProperties | null) => void
  dataRevision: number
  focusTarget?: MapFocusTarget | null
  currentStreetViewPosition?: RoadClickLocation | null
  onLogicalStreetChange?: (street: LogicalStreetContext | null) => void
  logicalStreetSelection?: LogicalStreetContext | null
  streetViewPanel?: ReactNode
  resolvedStreet?: ResolvedStreet | null
  resultObservations?: PreAiObservation[]
  queryGapLocations?: Array<{ lat: number; lng: number }>
  spatialAnalysis?: AssistantSpatialAnalysis | null
  inventoryObservations?: UrbanAssetInventoryItem[]
  buildingObservations?: BuildingObservation[]
  inventoryModelProvider: UrbanAssetModelView
  onInventoryModelProviderChange: (provider: UrbanAssetModelView) => void
  selectedInventoryObservationId?: number | null
  onInventoryObservationSelect?: (observationId: number) => void
  selectedBuildingObservationId?: number | null
  selectedBuildingPanoramaKey?: string | null
  buildingFloorColorMode?: boolean
  buildingFloorFilter?: BuildingFloorFilter | null
  buildingObservationMode?: 'building' | 'air-conditioner'
  onBuildingObservationSelect?: (observationId: number, panoramaKey: string) => void
  onBuildingFootprintEvidenceSelect?: (observationId: number) => void
  footprintOverlay?: BuildingFootprintOverlay | null
  buildingUseFootprintOverlay?: BuildingUseFootprintOverlay | null
  buildingUseFilter?: 'residential' | 'commercial' | 'mixed_use' | null
  queryBuildingFootprintStyles?: Record<string, string>
  selectedFootprintId?: string | null
  highlightedFootprintIds?: string[]
  onFootprintSelect?: (buildingId: string) => void
  rooftopSummaries?: Record<string, RooftopPopupSummary>
  buildingUseSummaries?: Record<string, BuildingUsePopupSummary>
  screeningMarkers?: Array<{
    building_id: string
    screening_id: string
    latitude: number
    longitude: number
    footprint_area_m2: number | null
  }>
  screeningMarkerMode?: 'rooftop' | 'solar-detection'
  screenedFootprintIds?: string[]
  solarPotentialVisible?: boolean
  openSpaceAreas?: OpenSpaceItem[]
  onOpenSpaceSelect?: (openSpaceId: string) => void
  solarPotentialBuildings?: SolarPotentialMapBuilding[]
  publicServicesVisible?: boolean
  streetRangeDrawing?: boolean
  streetRangeBusy?: boolean
  onStreetRangeComplete?: (
    start: RoadClickLocation,
    end: RoadClickLocation,
  ) => Promise<StreetRangeAnalysisResult | null>
  toolbarActions?: ReactNode
}

type LayerVisibility = {
  studyArea: boolean
  secondaryStudyArea: boolean
  streetViewCoverage: boolean
}

const INITIAL_LAYERS: LayerVisibility = {
  studyArea: true,
  secondaryStudyArea: true,
  streetViewCoverage: false,
}

function extendBounds(
  bounds: google.maps.LatLngBounds,
  coordinates: unknown,
): void {
  if (!Array.isArray(coordinates)) return
  if (
    coordinates.length >= 2 &&
    typeof coordinates[0] === 'number' &&
    typeof coordinates[1] === 'number'
  ) {
    bounds.extend({ lat: coordinates[1], lng: coordinates[0] })
    return
  }
  coordinates.forEach((coordinate) => extendBounds(bounds, coordinate))
}

function addOsmAttribution(map: google.maps.Map): void {
  const attribution = document.createElement('div')
  attribution.className = 'osm-data-attribution'
  attribution.append('Road data ')
  const link = document.createElement('a')
  link.href = 'https://www.openstreetmap.org/copyright'
  link.target = '_blank'
  link.rel = 'noreferrer'
  link.textContent = '© OpenStreetMap contributors (ODbL)'
  attribution.append(link)
  map.controls[google.maps.ControlPosition.BOTTOM_LEFT].push(attribution)
}

function geometryCenter(coordinates: unknown): { lat: number; lng: number } | null {
  let north = -Infinity
  let south = Infinity
  let east = -Infinity
  let west = Infinity

  const visit = (value: unknown): void => {
    if (!Array.isArray(value)) return
    if (
      value.length >= 2
      && typeof value[0] === 'number'
      && typeof value[1] === 'number'
    ) {
      west = Math.min(west, value[0])
      east = Math.max(east, value[0])
      south = Math.min(south, value[1])
      north = Math.max(north, value[1])
      return
    }
    value.forEach(visit)
  }

  visit(coordinates)
  if (![north, south, east, west].every(Number.isFinite)) return null
  return { lat: (north + south) / 2, lng: (east + west) / 2 }
}

function formatVerifiedDistance(distanceM: number): string {
  return distanceM >= 1000
    ? `${(distanceM / 1000).toFixed(2)} km`
    : `${Math.round(distanceM)} m`
}

function corridorContext(
  feature: CorridorCollection['features'][number],
): LogicalStreetContext {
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

function roadStyle(): google.maps.Data.StyleOptions {
  return { visible: false }
}

function roadHitStyle(layers: LayerVisibility): google.maps.Data.StyleOptions {
  if (layers.streetViewCoverage) {
    return {
      strokeColor: '#000000',
      strokeOpacity: 0,
      strokeWeight: 11,
      clickable: true,
      zIndex: 5,
    }
  }
  return { visible: false }
}

function pointLocation(
  geometry: UrbanAssetInventoryItem['observation_location'] | null,
): RoadClickLocation | null {
  if (geometry?.type !== 'Point' || !Array.isArray(geometry.coordinates)) return null
  const [lng, lat] = geometry.coordinates
  return typeof lat === 'number' && typeof lng === 'number' ? { lat, lng } : null
}

function GoogleStudyAreaMap({
  boundaryView = 'primary',
  urbanVisualActive = false,
  urbanVisualMarkers = [],
  urbanVisualError = '',
  onUrbanVisualEvidenceOpen,
  onRoadSelect,
  onSummaryLoad,
  onStudyAreaLoad,
  dataRevision,
  focusTarget,
  currentStreetViewPosition,
  onLogicalStreetChange,
  logicalStreetSelection,
  streetViewPanel,
  resolvedStreet,
  resultObservations = [],
  queryGapLocations = [],
  spatialAnalysis = null,
  inventoryObservations = [],
  inventoryModelProvider,
  onInventoryModelProviderChange,
  selectedInventoryObservationId,
  onInventoryObservationSelect,
  buildingObservations = [],
  selectedBuildingObservationId,
  selectedBuildingPanoramaKey,
  buildingFloorColorMode = false,
  buildingFloorFilter = null,
  buildingObservationMode = 'building',
  onBuildingObservationSelect,
  onBuildingFootprintEvidenceSelect,
  activeModule,
  footprintOverlay = null,
  buildingUseFootprintOverlay = null,
  buildingUseFilter = null,
  queryBuildingFootprintStyles = {},
  selectedFootprintId = null,
  highlightedFootprintIds = [],
  onFootprintSelect,
  rooftopSummaries,
  buildingUseSummaries,
  screenedFootprintIds,
  screeningMarkers,
  screeningMarkerMode = 'rooftop',
  solarPotentialVisible = false,
  openSpaceAreas,
  onOpenSpaceSelect,
  solarPotentialBuildings = [],
  publicServicesVisible = false,
  streetRangeDrawing = false,
  streetRangeBusy = false,
  onStreetRangeComplete,
  toolbarActions,
}: GoogleStudyAreaMapProps) {
  const mapContainer = useRef<HTMLDivElement>(null)
  const [mapContainerNode, setMapContainerNode] = useState<HTMLDivElement | null>(null)
  const [footprintSources, setFootprintSources] = useState<{
    open_buildings: boolean
    osm: boolean
  }>({
    ...INITIAL_SATELLITE_FOOTPRINT_SOURCES,
  })
  const setMapContainerRef = useCallback((node: HTMLDivElement | null) => {
    mapContainer.current = node
    setMapContainerNode((current) => current === node ? current : node)
  }, [])
  const mapRef = useRef<google.maps.Map | null>(null)
  const studyAreaBoundsRef = useRef<google.maps.LatLngBounds | null>(null)
  const studyAreaCollectionRef = useRef<StudyAreaCollection | null>(null)
  const secondaryStudyAreaBoundsRef = useRef<google.maps.LatLngBounds | null>(null)
  const streetViewCoverageLayerRef = useRef<google.maps.StreetViewCoverageLayer | null>(null)
  const boundaryLayerRef = useRef<google.maps.Data | null>(null)
  const secondaryBoundaryLayerRef = useRef<google.maps.Data | null>(null)
  const roadLayerRef = useRef<google.maps.Data | null>(null)
  const roadHitLayerRef = useRef<google.maps.Data | null>(null)
  const verifiedCoverageLayerRef = useRef<google.maps.Data | null>(null)
  const corridorLayerRef = useRef<google.maps.Data | null>(null)
  const resolvedStreetLayerRef = useRef<google.maps.Data | null>(null)
  const resultMarkersRef = useRef<google.maps.Marker[]>([])
  const queryGapMarkersRef = useRef<google.maps.Marker[]>([])
  const spatialAnalysisLayerRef = useRef<google.maps.Data | null>(null)
  const selectedSpatialFeatureRef = useRef<google.maps.Data.Feature | null>(null)
  const inventoryMarkersRef = useRef<google.maps.Marker[]>([])
  const buildingMarkersRef = useRef<google.maps.Marker[]>([])
  const solarPotentialMarkersRef = useRef<Array<{
    marker: google.maps.Marker
    infoWindow: google.maps.InfoWindow
  }>>([])
  const publicServiceMarkersRef = useRef<Array<{
    marker: google.maps.Marker
    infoWindow: google.maps.InfoWindow
  }>>([])
  const buildingFootprintInfoWindowRef = useRef<google.maps.InfoWindow | null>(null)
  const corridorFeaturesRef = useRef<CorridorCollection['features']>([])
  const activeCorridorIdRef = useRef<string | null>(null)
  const selectedMarkerRef = useRef<google.maps.Marker | null>(null)
  const streetRangeLineRef = useRef<google.maps.Polyline | null>(null)
  const streetRangeOutlineRef = useRef<google.maps.Polyline | null>(null)
  const streetRangeStartMarkerRef = useRef<google.maps.Marker | null>(null)
  const streetRangeEndMarkerRef = useRef<google.maps.Marker | null>(null)
  const streetRangeStartRef = useRef<RoadClickLocation | null>(null)
  const streetRangeEndRef = useRef<RoadClickLocation | null>(null)
  const streetRangeRouteCoordinatesRef = useRef<google.maps.LatLngLiteral[]>([])
  const availableStreetViewCoverageRef = useRef<StreetViewCoverageCollection['features']>([])
  const streetRangeDrawingRef = useRef(streetRangeDrawing)
  const onStreetRangeCompleteRef = useRef(onStreetRangeComplete)
  const clearStreetRangeSelectionRef = useRef<() => void>(() => {})
  const corridorLabelsRef = useRef<google.maps.Marker[]>([])
  const corridorCentersRef = useRef(new globalThis.Map<string, { lat: number; lng: number }>())
  const reloadRoadsRef = useRef<(() => Promise<void>) | null>(null)
  const onRoadSelectRef = useRef(onRoadSelect)
  const onSummaryLoadRef = useRef(onSummaryLoad)
  const onStudyAreaLoadRef = useRef(onStudyAreaLoad)
  const onLogicalStreetChangeRef = useRef(onLogicalStreetChange)
  const cursorCoordinateRef = useRef<HTMLElement | null>(null)
  const [mapState, setMapState] = useState<LoadState>('loading')
  const [roadState, setRoadState] = useState<LoadState>('loading')
  const [message, setMessage] = useState('Loading Google Maps and official study area...')
  const [layers, setLayers] = useState<LayerVisibility>(INITIAL_LAYERS)
  const [corridorRevision, setCorridorRevision] = useState(0)
  const [selectedLogicalStreet, setSelectedLogicalStreet] = useState<LogicalStreetContext | null>(
    logicalStreetSelection ?? null,
  )
  const [streetRangeStartSelected, setStreetRangeStartSelected] = useState(false)
  const [streetRangeEndpointNotice, setStreetRangeEndpointNotice] = useState('')
  const [publicServiceState, setPublicServiceState] = useState<LoadState>('empty')
  const [publicServiceCount, setPublicServiceCount] = useState(0)
  const fitStudyArea = useCallback(() => {
    const map = mapRef.current
    const bounds = studyAreaBoundsRef.current
    if (!map || !bounds || bounds.isEmpty()) return
    map.fitBounds(bounds, { top: 72, right: 72, bottom: 72, left: 72 })
  }, [])

  const fitSecondaryStudyArea = useCallback(() => {
    const map = mapRef.current
    const bounds = secondaryStudyAreaBoundsRef.current
    if (!map || !bounds || bounds.isEmpty()) return
    map.fitBounds(bounds, { top: 72, right: 72, bottom: 72, left: 72 })
  }, [])

  useEffect(() => {
    if (mapState !== 'ready') return
    if (boundaryView === 'secondary') fitSecondaryStudyArea()
    else fitStudyArea()
  }, [boundaryView, fitSecondaryStudyArea, fitStudyArea, mapState])

  useEffect(() => {
    const map = mapRef.current
    if (!map || mapState !== 'ready' || !urbanVisualActive) return
    const lines = urbanVisualRoadSegments(urbanVisualMarkers, availableStreetViewCoverageRef.current)
      .map(({ marker, coordinates }) => {
        const line = new google.maps.Polyline({
          map, path: coordinates.map(([lng, lat]) => ({ lat, lng })),
          strokeColor: marker.color === 'green' ? '#16a34a' : '#dc2626',
          strokeOpacity: 1, strokeWeight: 7, zIndex: 40,
        })
        line.addListener('click', () => {
          const entry = primaryUrbanVisualEntry(marker)
          if (entry) onUrbanVisualEvidenceOpen?.(entry)
        })
        return line
      })
    return () => {
      lines.forEach((line) => {
        google.maps.event.clearInstanceListeners(line)
        line.setMap(null)
      })
    }
  }, [
    mapState,
    roadState,
    urbanVisualActive,
    urbanVisualMarkers,
    onUrbanVisualEvidenceOpen,
  ])

  useEffect(() => {
    onRoadSelectRef.current = onRoadSelect
    onSummaryLoadRef.current = onSummaryLoad
    onStudyAreaLoadRef.current = onStudyAreaLoad
    onLogicalStreetChangeRef.current = onLogicalStreetChange
    onStreetRangeCompleteRef.current = onStreetRangeComplete
  }, [onLogicalStreetChange, onRoadSelect, onStreetRangeComplete, onStudyAreaLoad, onSummaryLoad])

  useEffect(() => {
    const wasDrawing = streetRangeDrawingRef.current
    streetRangeDrawingRef.current = streetRangeDrawing
    const map = mapRef.current

    if (streetRangeDrawing && !wasDrawing) {
      clearStreetRangeSelectionRef.current()
      setStreetRangeStartSelected(false)
      setLayers((current) => ({ ...current, streetViewCoverage: true }))
    } else if (!streetRangeDrawing && wasDrawing && !streetRangeEndRef.current) {
      clearStreetRangeSelectionRef.current()
      setStreetRangeStartSelected(false)
    }
    map?.setOptions({
      draggableCursor: streetRangeDrawing ? 'crosshair' : null,
    })
    const interactiveMarkers = [
      ...resultMarkersRef.current,
      ...queryGapMarkersRef.current,
      ...inventoryMarkersRef.current,
      ...buildingMarkersRef.current,
      ...solarPotentialMarkersRef.current.map(({ marker }) => marker),
    ]
    interactiveMarkers.forEach((marker) => {
      marker.setOptions({ clickable: !streetRangeDrawing })
    })
    selectedMarkerRef.current?.setOptions({ clickable: !streetRangeDrawing })
    streetRangeStartMarkerRef.current?.setDraggable(!streetRangeDrawing && !streetRangeBusy)
    streetRangeEndMarkerRef.current?.setDraggable(!streetRangeDrawing && !streetRangeBusy)
  }, [mapState, streetRangeDrawing, streetRangeBusy])

  useEffect(() => {
    const map = mapRef.current
    if (!currentStreetViewPosition || !map) {
      selectedMarkerRef.current?.setMap(null)
      return
    }

    if (!selectedMarkerRef.current) {
      selectedMarkerRef.current = new google.maps.Marker({
        map,
        title: 'Current Street View location',
        zIndex: 10,
        icon: {
          path: 'M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5c-1.38 0-2.5-1.12-2.5-2.5s1.12-2.5 2.5-2.5 2.5 1.12 2.5 2.5-1.12 2.5-2.5 2.5z',
          fillColor: '#d93025',
          fillOpacity: 1,
          strokeColor: '#ffffff',
          strokeOpacity: 1,
          strokeWeight: 1.5,
          scale: 1.05,
          anchor: new google.maps.Point(12, 22),
        },
      })
    }
    selectedMarkerRef.current.setPosition(currentStreetViewPosition)
    selectedMarkerRef.current.setMap(map)

    const bounds = map.getBounds()
    if (bounds && !bounds.contains(currentStreetViewPosition)) map.panTo(currentStreetViewPosition)

  }, [currentStreetViewPosition])

  useEffect(() => {
    const layer = corridorLayerRef.current
    activeCorridorIdRef.current = selectedLogicalStreet?.corridorId ?? null
    layer?.setStyle((feature) => {
      const isActive = feature.getProperty('corridor_id') === activeCorridorIdRef.current
      return {
        fillColor: '#6d28d9',
        fillOpacity: 0.01,
        strokeColor: isActive ? '#4c1d95' : '#6d28d9',
        strokeOpacity: isActive ? 1 : 0.78,
        strokeWeight: isActive ? 3 : 1.5,
        clickable: true,
        zIndex: isActive ? 7 : 5,
      }
    })
    onLogicalStreetChangeRef.current?.(selectedLogicalStreet)
  }, [corridorRevision, selectedLogicalStreet])

  useEffect(() => {
    if (dataRevision > 0) void reloadRoadsRef.current?.()
  }, [dataRevision])

  useEffect(() => {
    if (!focusTarget || !mapRef.current) return
    const position = focusTarget.latitude != null && focusTarget.longitude != null
      ? { lat: focusTarget.latitude, lng: focusTarget.longitude }
      : focusTarget.streetId
        ? corridorCentersRef.current.get(focusTarget.streetId)
        : null
    if (!position) return
    mapRef.current.panTo(position)
    mapRef.current.setZoom(focusTarget.zoom ?? 18)
  }, [focusTarget])

  useEffect(() => {
    const map = mapRef.current
    const layer = resolvedStreetLayerRef.current
    if (!map || !layer) return
    layer.forEach((feature) => layer.remove(feature))
    if (!resolvedStreet) return
    layer.addGeoJson({
      type: 'Feature',
      geometry: resolvedStreet.geometry,
      properties: {
        street_id: resolvedStreet.street_id,
        display_name: resolvedStreet.display_name,
        road_ids: resolvedStreet.road_ids,
      },
    })
    layer.setMap(null)
    layer.setMap(map)
    const bounds = new google.maps.LatLngBounds(
      { lat: resolvedStreet.bounds.south, lng: resolvedStreet.bounds.west },
      { lat: resolvedStreet.bounds.north, lng: resolvedStreet.bounds.east },
    )
    map.fitBounds(bounds, 76)
  }, [resolvedStreet])

  useEffect(() => {
    const map = mapRef.current
    resultMarkersRef.current.forEach((marker) => marker.setMap(null))
    resultMarkersRef.current = []
    if (!map) return
    resultMarkersRef.current = resultObservations.map((observation) => new google.maps.Marker({
      map,
      position: { lat: observation.latitude, lng: observation.longitude },
      title: `${observation.object_type} observation`,
      zIndex: 11,
      icon: {
        path: google.maps.SymbolPath.CIRCLE,
        fillColor: observation.category === 'building' ? '#7c3aed' : '#0f766e',
        fillOpacity: 0.92,
        strokeColor: '#ffffff',
        strokeOpacity: 1,
        strokeWeight: 1.5,
        scale: 5,
      },
    }))
  }, [resultObservations])

  useEffect(() => {
    queryGapMarkersRef.current.forEach((marker) => marker.setMap(null))
    queryGapMarkersRef.current = []
    const map = mapRef.current
    if (!map) return
    queryGapMarkersRef.current = queryGapLocations.map((position) => new google.maps.Marker({
      map,
      position,
      title: 'Saved-observation evidence gap; physical absence is not confirmed',
      zIndex: 10,
      icon: {
        path: google.maps.SymbolPath.CIRCLE,
        fillColor: '#f59e0b',
        fillOpacity: 0.75,
        strokeColor: '#7c2d12',
        strokeOpacity: 1,
        strokeWeight: 1.5,
        scale: 5,
      },
    }))
  }, [queryGapLocations])

  useEffect(() => {
    spatialAnalysisLayerRef.current?.setMap(null)
    spatialAnalysisLayerRef.current = null
    const map = mapRef.current
    if (!map || !spatialAnalysis?.geojson?.features.length) return
    const layer = new google.maps.Data({ map })
    layer.addGeoJson(spatialAnalysis.geojson as object)
    layer.setStyle((feature) => {
      const useClass = String(feature.getProperty('use_class') ?? '')
      const styleClass = String(feature.getProperty('style_class') ?? useClass)
      const useColor = styleClass === 'potentially_unmatched'
        ? '#dc2626'
        : styleClass === 'low_confidence'
          ? '#f97316'
          : useClass === 'commercial'
            ? '#2563eb'
            : useClass === 'residential'
              ? '#16a34a'
              : useClass === 'mixed_use'
                ? '#8b5cf6'
            : useClass === 'other'
              ? '#8b5cf6'
              : '#94a3b8'
      const isBuildingFootprint = Boolean(useClass)
      return {
        clickable: true,
        fillColor: isBuildingFootprint ? useColor : '#f59e0b',
        fillOpacity: isBuildingFootprint ? 0.5 : 0.2,
        strokeColor: isBuildingFootprint
          ? useColor
          : feature.getProperty('classification') ? '#dc2626' : '#0f766e',
        strokeOpacity: 0.95, strokeWeight: isBuildingFootprint ? 2 : 4,
        icon: {
          path: google.maps.SymbolPath.CIRCLE, scale: 6,
          fillColor: '#f59e0b', fillOpacity: 0.9,
          strokeColor: '#ffffff', strokeWeight: 1.5,
        },
      }
    })
    const bounds = new google.maps.LatLngBounds()
    spatialAnalysis.geojson.features.forEach((feature) => extendBounds(bounds, feature.geometry.coordinates))
    if (!bounds.isEmpty()) map.fitBounds(bounds, 76)
    layer.addListener('mouseover', (event: google.maps.Data.MouseEvent) => {
      if (selectedSpatialFeatureRef.current !== event.feature) {
        layer.overrideStyle(event.feature, { fillOpacity: 0.65, strokeWeight: 3 })
      }
    })
    layer.addListener('mouseout', (event: google.maps.Data.MouseEvent) => {
      if (selectedSpatialFeatureRef.current !== event.feature) layer.revertStyle(event.feature)
    })
    layer.addListener('click', (event: google.maps.Data.MouseEvent) => {
      if (selectedSpatialFeatureRef.current) layer.revertStyle(selectedSpatialFeatureRef.current)
      selectedSpatialFeatureRef.current = event.feature
      layer.overrideStyle(event.feature, { strokeColor: '#facc15', strokeWeight: 5, fillOpacity: 0.68 })
      const content = document.createElement('div')
      content.className = 'building-footprint-popup'
      const heading = document.createElement('strong')
      heading.textContent = `Building ${String(event.feature.getProperty('building_id') ?? event.feature.getProperty('footprint_id') ?? 'Not available')}`
      content.append(heading)
      const fields: Array<[string, unknown]> = [
        ['Use', event.feature.getProperty('building_use')],
        ['Visible floors', event.feature.getProperty('visible_floors')],
        ['Street', event.feature.getProperty('street_name')],
        ['Parcel', event.feature.getProperty('parcel_id')],
        ['Property match', event.feature.getProperty('property_matching_status')],
        ['Detection confidence', event.feature.getProperty('building_detection_confidence')],
        ['Floor confidence', event.feature.getProperty('floor_confidence')],
        ['Verification', event.feature.getProperty('verification_status')],
        ['Geometry source', event.feature.getProperty('geometry_source')],
      ]
      fields.forEach(([label, value]) => {
        const row = document.createElement('div')
        const term = document.createElement('b')
        term.textContent = `${label}: `
        row.append(term, value === null || value === undefined || value === ''
          ? 'Not available'
          : String(value))
        content.append(row)
      })
      const infoWindow = buildingFootprintInfoWindowRef.current ?? new google.maps.InfoWindow()
      buildingFootprintInfoWindowRef.current = infoWindow
      infoWindow.setContent(content)
      if (event.latLng) {
        infoWindow.setPosition(event.latLng)
        map.panTo(event.latLng)
      }
      infoWindow.open(map)
      const evidenceId = Number(event.feature.getProperty('evidence_observation_id'))
      if (Number.isInteger(evidenceId) && evidenceId > 0) {
        onBuildingFootprintEvidenceSelect?.(evidenceId)
      }
    })
    spatialAnalysisLayerRef.current = layer
    return () => {
      google.maps.event.clearInstanceListeners(layer)
      selectedSpatialFeatureRef.current = null
      layer.setMap(null)
    }
  }, [onBuildingFootprintEvidenceSelect, spatialAnalysis])

  const onInventorySelectRef = useRef(onInventoryObservationSelect)
  useEffect(() => {
    onInventorySelectRef.current = onInventoryObservationSelect
  }, [onInventoryObservationSelect])
  const inventoryMarkerIndexRef = useRef(new Map<number, { marker: google.maps.Marker; position: google.maps.LatLngLiteral }>())
  const selectedInventoryRef = useRef(selectedInventoryObservationId)
  const inventoryScaleRef = useRef({ normal: 3, selected: 5 })

  const applyInventoryMarkerStyle = (marker: google.maps.Marker, selected: boolean) => {
    const { normal, selected: selectedScale } = inventoryScaleRef.current
    marker.setZIndex(selected ? 15 : 12)
    marker.setIcon({
      path: google.maps.SymbolPath.CIRCLE,
      fillColor: '#0f766e',
      fillOpacity: 0.92,
      strokeColor: selected ? '#f59e0b' : '#ffffff',
      strokeOpacity: 1,
      strokeWeight: selected ? 3 : 1,
      scale: selected ? selectedScale : normal,
    })
  }

  // Markers are rebuilt only when the data or map changes, never on selection.
  useEffect(() => {
    inventoryMarkersRef.current.forEach((marker) => {
      google.maps.event.clearInstanceListeners(marker)
      marker.setMap(null)
    })
    inventoryMarkersRef.current = []
    inventoryMarkerIndexRef.current = new Map()
    const map = mapRef.current
    if (!map || mapState !== 'ready') return
    inventoryScaleRef.current = resolvedStreet ? { normal: 4.5, selected: 6 } : { normal: 3, selected: 5 }

    inventoryObservations.forEach((observation) => {
      if (inventoryModelProvider !== 'all' && observation.model.provider !== inventoryModelProvider) return
      const assetPosition = pointLocation(observation.asset_location)
      const observationPosition = assetPosition ?? pointLocation(observation.observation_location)
      if (!observationPosition) return
      const observationMarker = new google.maps.Marker({
        map,
        position: observationPosition,
        title: `${observation.asset_type.replaceAll('_', ' ')} — ${assetPosition ? 'verified asset location' : 'camera sighting location'} — observation ${observation.observation_id}`,
        optimized: true,
      })
      applyInventoryMarkerStyle(observationMarker, observation.observation_id === selectedInventoryRef.current)
      observationMarker.addListener('click', () => {
        onInventorySelectRef.current?.(observation.observation_id)
        map.panTo(observationPosition)
      })
      inventoryMarkersRef.current.push(observationMarker)
      inventoryMarkerIndexRef.current.set(observation.observation_id, { marker: observationMarker, position: observationPosition })
    })
  }, [inventoryObservations, inventoryModelProvider, mapState, resolvedStreet])

  // Selection only restyles the previous and next marker.
  useEffect(() => {
    const previousId = selectedInventoryRef.current
    selectedInventoryRef.current = selectedInventoryObservationId
    const index = inventoryMarkerIndexRef.current
    if (previousId != null && previousId !== selectedInventoryObservationId) {
      const previous = index.get(previousId)
      if (previous) applyInventoryMarkerStyle(previous.marker, false)
    }
    if (selectedInventoryObservationId != null) {
      const current = index.get(selectedInventoryObservationId)
      if (current) {
        applyInventoryMarkerStyle(current.marker, true)
        mapRef.current?.panTo(current.position)
      }
    }
  }, [selectedInventoryObservationId])

  useEffect(() => {
    buildingMarkersRef.current.forEach((marker) => {
      google.maps.event.clearInstanceListeners(marker)
      marker.setMap(null)
    })
    buildingMarkersRef.current = []
    const map = mapRef.current
    if (!map || mapState !== 'ready') return

    const observationsByPanorama = new Map<string, {
      position: google.maps.LatLngLiteral
      panoramaId: string | null
      observations: BuildingObservation[]
    }>()
    buildingObservations.forEach((observation) => {
      const position = pointLocation(observation.panorama?.camera_location ?? null)
        ?? pointLocation(observation.observation_location)
      if (!position) return
      const key = buildingPanoramaKey(observation)
      const panoramaId = observation.panorama?.panorama_id ?? null
      const group = observationsByPanorama.get(key)
      if (group) group.observations.push(observation)
      else observationsByPanorama.set(key, { position, panoramaId, observations: [observation] })
    })

    observationsByPanorama.forEach(({ position, panoramaId, observations: panoramaObservations }) => {
      const selectedIndex = panoramaObservations.findIndex(
        (observation) => observation.observation_id === selectedBuildingObservationId,
      )
      const panoramaKey = buildingPanoramaKey(panoramaObservations[0])
      const selected = selectedBuildingPanoramaKey === panoramaKey
      const representative = selectedIndex >= 0
        ? panoramaObservations[selectedIndex]
        : panoramaObservations[0]
      const visibleFloors = buildingPanoramaFloorCount(panoramaObservations)
      const floorColor = buildingFloorMarkerColor(
        buildingFloorColorMode ? visibleFloors : null,
      )
      const floorLabel = visibleFloors == null
        ? 'floor count unavailable'
        : `${visibleFloors} visible floor${visibleFloors === 1 ? '' : 's'}`
      const useSummary = Object.entries(
        panoramaObservations.reduce<Record<string, number>>((counts, observation) => {
          counts[observation.building_use] = (counts[observation.building_use] ?? 0) + 1
          return counts
        }, {}),
      ).map(([use, count]) => `${count} ${buildingUseLabel(use)}`).join(', ')
      const airConditionerCount = panoramaObservations.reduce(
        (count, observation) => count + buildingAirConditionerDetections(observation).length,
        0,
      )
      const marker = new google.maps.Marker({
        map,
        position,
        title: buildingObservationMode === 'air-conditioner'
          ? `Panorama ${panoramaId ?? 'without a saved panorama ID'} — ${airConditionerCount} detected AC condensing unit${airConditionerCount === 1 ? '' : 's'}. Click to view the detected units.`
          : `Panorama ${panoramaId ?? 'without a saved panorama ID'} — ${panoramaObservations.length} building sightings: ${useSummary}${buildingFloorColorMode ? `. ${floorLabel}` : ''}. Click to view this panorama's inferences.`,
        zIndex: selected ? 16 : 13,
        icon: {
          path: google.maps.SymbolPath.CIRCLE,
          fillColor: floorColor ?? '#0f766e',
          fillOpacity: 0.94,
          strokeColor: selected ? (floorColor ?? '#f59e0b') : '#ffffff',
          strokeOpacity: 1,
          strokeWeight: selected ? 3 : 1.5,
          scale: selected ? 6 : 3,
        },
      })
      marker.addListener('click', () => {
        onBuildingObservationSelect?.(
          representative.observation_id,
          panoramaKey,
        )
        map.panTo(position)
      })
      buildingMarkersRef.current.push(marker)
    })
  }, [
    buildingObservations,
    mapState,
    onBuildingObservationSelect,
    selectedBuildingPanoramaKey,
    selectedBuildingObservationId,
    buildingFloorColorMode,
    buildingObservationMode,
  ])

  useEffect(() => {
    const map = mapRef.current
    if (
      !map
      || mapState !== 'ready'
      || boundaryView !== 'primary'
      || selectedBuildingObservationId != null
      || buildingMarkersRef.current.length === 0
    ) return

    const positions = buildingMarkersRef.current
      .map((marker) => marker.getPosition())
      .filter((position): position is google.maps.LatLng => position !== null)
    if (positions.length === 0) return
    if (positions.length === 1) {
      map.panTo(positions[0])
      return
    }

    const bounds = new google.maps.LatLngBounds()
    positions.forEach((position) => bounds.extend(position))
    map.fitBounds(bounds, 72)
  }, [boundaryView, buildingObservations, mapState, selectedBuildingObservationId])

  useEffect(() => {
    const clearSolarMarkers = () => {
      solarPotentialMarkersRef.current.forEach(({ marker, infoWindow }) => {
        google.maps.event.clearInstanceListeners(marker)
        infoWindow.close()
        marker.setMap(null)
      })
      solarPotentialMarkersRef.current = []
    }
    clearSolarMarkers()
    const map = mapRef.current
    if (
      !map
      || mapState !== 'ready'
      || activeModule !== 'satellite'
      || !solarPotentialVisible
    ) return clearSolarMarkers

    solarPotentialBuildings.forEach((building) => {
      const position = { lat: building.latitude, lng: building.longitude }
      const content = document.createElement('div')
      content.className = 'solar-potential-info-window'
      const heading = document.createElement('strong')
      heading.className = 'solar-potential-info-window__heading'
      heading.textContent = 'SOLAR POTENTIAL'

      const details = document.createElement('dl')
      const statusLabel = building.analysis_status === 'modeled'
        ? 'Examined — modeled potential'
        : building.analysis_status === 'unavailable'
          ? 'Examined — coverage unavailable'
          : 'Examined — API error'
      const rows: Array<[string, string]> = [
        ['Building type', building.building_type.replaceAll('_', ' ')],
      ]
      if (building.roof_area_m2 > 0) {
        rows.push(['Identified roof space', `${building.roof_area_m2.toLocaleString()} m²`])
      }
      if (building.estimated_capacity_kw != null) {
        rows.push(['Maximum Estimated Capacity', `${building.estimated_capacity_kw.toLocaleString()} kW`])
      }
      if (building.estimated_bimonthly_generation_units != null) {
        rows.push(['Estimated bi-monthly generation', `${building.estimated_bimonthly_generation_units.toLocaleString()} units/2 months`])
      }
      if (building.estimated_bimonthly_bill_savings_min_inr != null
        && building.estimated_bimonthly_bill_savings_max_inr != null) {
        rows.push(['Indicative bi-monthly bill offset',
          `₹${building.estimated_bimonthly_bill_savings_min_inr.toLocaleString()}–₹${building.estimated_bimonthly_bill_savings_max_inr.toLocaleString()}`])
      }
      if (building.tariff_min_inr_per_kwh != null && building.tariff_max_inr_per_kwh != null) {
        rows.push(['Tamil Nadu tariff basis',
          `₹${building.tariff_min_inr_per_kwh.toFixed(2)}–₹${building.tariff_max_inr_per_kwh.toFixed(2)}/unit`])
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
      if (maximumCapacityRow && building.estimated_capacity_kw != null) {
        maximumCapacityRow.after(createManualSolarCapacityRow(
          building.estimated_capacity_kw,
          (enteredCapacityKw) => {
            const estimates = calculateScaledSolarEstimates(
              enteredCapacityKw,
              building.estimated_capacity_kw!,
              building.estimated_bimonthly_generation_units,
              building.estimated_bimonthly_bill_savings_min_inr,
              building.estimated_bimonthly_bill_savings_max_inr,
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
      if (building.analysis_status !== 'modeled') {
        const unavailableNotice = document.createElement('p')
        unavailableNotice.textContent = 'This building was examined, but no usable modeled potential is available.'
        content.append(unavailableNotice)
      }

      const marker = new google.maps.Marker({
        map,
        position,
        title: `Solar potential — ${statusLabel}`,
        zIndex: 20,
        icon: {
          path: google.maps.SymbolPath.CIRCLE,
          fillColor: building.analysis_status === 'modeled'
            ? '#0d9488'
            : building.analysis_status === 'unavailable'
              ? '#64748b'
              : '#f97316',
          fillOpacity: 0.96,
          strokeColor: '#ffffff',
          strokeOpacity: 1,
          strokeWeight: 1.5,
          scale: 4,
        },
      })
      const infoWindow = new google.maps.InfoWindow({ content, headerContent: heading })
      marker.addListener('click', () => {
        infoWindow.open({ anchor: marker, map })
        map.panTo(position)
      })
      solarPotentialMarkersRef.current.push({ marker, infoWindow })
    })
    return clearSolarMarkers
  }, [
    activeModule,
    mapState,
    solarPotentialBuildings,
    solarPotentialVisible,
  ])

  useEffect(() => {
    const map = mapRef.current
    if (!map || mapState !== 'ready' || activeModule !== 'satellite' || !openSpaceAreas?.length) return
    const infoWindow = new google.maps.InfoWindow()
    let selectedPolygon: google.maps.Polygon | null = null
    const polygons = openSpaceAreas.map((item) => {
      const polygon = new google.maps.Polygon({
        map,
        paths: item.geometry.coordinates.map((ring) => ring.map(([lng, lat]) => ({ lat, lng }))),
        fillColor: '#22c55e',
        fillOpacity: 0.4,
        strokeColor: '#15803d',
        strokeWeight: 2,
        zIndex: 9,
      })
      polygon.addListener('click', (event: google.maps.PolyMouseEvent) => {
        selectedPolygon?.setOptions({
          fillColor: '#22c55e',
          fillOpacity: 0.4,
          strokeColor: '#15803d',
          strokeWeight: 2,
          zIndex: 9,
        })
        polygon.setOptions({
          fillColor: '#16a34a',
          fillOpacity: 0.62,
          strokeColor: '#14532d',
          strokeWeight: 3,
          zIndex: 10,
        })
        selectedPolygon = polygon
        onOpenSpaceSelect?.(item.id)
        const content = document.createElement('div')
        content.className = 'solar-potential-info-window building-footprint-popup'
        const title = document.createElement('strong')
        title.textContent = `Open space ${item.id}`
        const details = document.createElement('dl')
        const rows: Array<[string, string]> = [
          ['Area', `${Math.round(item.area_m2).toLocaleString()} m²`],
          ['Area in acres', formatAcres(item.area_m2)],
          ['Land cover', item.land_cover_class.replaceAll('_', ' ')],
          ['Likely use', item.likely_use],
          ['Four-direction clearance', `${item.direction_clearance_m.toFixed(1)} m each way`],
          ['Why', item.reason],
        ]
        rows.forEach(([label, value]) => {
          const row = document.createElement('div')
          const term = document.createElement('dt')
          const description = document.createElement('dd')
          term.textContent = label
          description.textContent = value
          row.append(term, description)
          details.append(row)
        })
        content.append(title, details)
        infoWindow.setContent(content)
        infoWindow.setPosition(event.latLng ?? { lat: item.latitude, lng: item.longitude })
        infoWindow.open(map)
      })
      return polygon
    })
    return () => {
      infoWindow.close()
      polygons.forEach((polygon) => {
        google.maps.event.clearInstanceListeners(polygon)
        polygon.setMap(null)
      })
    }
  }, [activeModule, mapState, onOpenSpaceSelect, openSpaceAreas])

  useEffect(() => {
    const map = mapRef.current
    if (!map || mapState !== 'ready' || activeModule !== 'satellite' || !screeningMarkers?.length) return
    const infoWindow = buildingFootprintInfoWindowRef.current
      ?? new google.maps.InfoWindow()
    buildingFootprintInfoWindowRef.current = infoWindow
    const markers = screeningMarkers.map((item) => {
      const position = { lat: item.latitude, lng: item.longitude }
      const solarDetectionMarker = screeningMarkerMode === 'solar-detection'
      const marker = new google.maps.Marker({
        map,
        position,
        title: solarDetectionMarker
          ? `${item.screening_id} — solar detection`
          : `${item.screening_id} — AI-assisted coarse screening`,
        zIndex: 20,
        icon: {
          path: google.maps.SymbolPath.CIRCLE,
          fillColor: '#0d9488',
          fillOpacity: 0.96,
          strokeColor: '#ffffff',
          strokeWeight: 1.5,
          scale: 4,
        },
      })
      marker.addListener('click', () => {
        const [source, ...rest] = item.building_id.split(':')
        infoWindow.setContent(footprintInfoContent({
          source,
          footprint_id: rest.join(':'),
          area_m2: item.footprint_area_m2,
        }, {
          rooftopEnabled: true,
          analysisMode: screeningMarkerMode,
          rooftopSummary: rooftopSummaries?.[item.building_id],
          buildingUseSummary: buildingUseSummaries?.[item.building_id],
          solarPotential: matchSolarPotential(
            solarPotentialBuildings,
            null,
            position,
            item.building_id,
          ),
          solarScanAvailable: solarPotentialBuildings.length > 0,
        }))
        infoWindow.setPosition(position)
        infoWindow.open(map)
        onFootprintSelect?.(item.building_id)
        map.panTo(position)
      })
      return marker
    })
    return () => {
      markers.forEach((marker) => {
        google.maps.event.clearInstanceListeners(marker)
        marker.setMap(null)
      })
    }
  }, [activeModule, buildingUseSummaries, mapState, onFootprintSelect, rooftopSummaries, screeningMarkerMode, screeningMarkers, solarPotentialBuildings])

  useEffect(() => {
    const map = mapRef.current
    const queryFootprintIds = new Set(Object.keys(queryBuildingFootprintStyles))
    const activeOverlay = activeModule === 'satellite'
      ? footprintOverlay
      : activeModule === 'property'
        && (buildingUseFilter || buildingFloorColorMode || queryFootprintIds.size > 0)
        ? buildingUseFootprintOverlay
        : null
    if (!map || mapState !== 'ready' || !activeOverlay) return
    const dataLayer = new google.maps.Data({ map })
    dataLayer.addGeoJson(activeOverlay)
    const highlighted = new Set(highlightedFootprintIds)
    const screened = new Set(screenedFootprintIds ?? [])
    dataLayer.setStyle((feature) => {
      if (activeModule === 'property') {
        const footprintId = String(feature.getProperty('footprint_id'))
        const queryStyle = queryBuildingFootprintStyles[footprintId]
        if (queryFootprintIds.size > 0) {
          const useClass = feature.getProperty('use_class') as BuildingUseClass
          const visibleFloors = Number(feature.getProperty('visible_floors'))
          const floorColor = buildingFloorColorMode
            ? buildingFloorMarkerColor(
              Number.isInteger(visibleFloors) && visibleFloors > 0 ? visibleFloors : null,
            )
            : null
          const color = floorColor ?? (queryStyle === 'potentially_unmatched'
            ? '#dc2626'
            : queryStyle === 'low_confidence'
              ? '#f97316'
              : ['industrial', 'educational', 'government', 'institutional', 'religious'].includes(queryStyle)
                ? buildingUseColor(queryStyle)
              : FOOTPRINT_USE_STYLE[useClass]?.color ?? FOOTPRINT_USE_STYLE.unclassified.color)
          const visible = queryFootprintIds.has(footprintId)
          return {
            fillColor: color,
            fillOpacity: 0.5,
            strokeColor: color,
            strokeWeight: 2,
            visible,
            zIndex: 8,
            clickable: visible,
          }
        }
        if (buildingFloorColorMode) {
          const visibleFloors = Number(feature.getProperty('visible_floors'))
          const normalizedFloors = Number.isInteger(visibleFloors) && visibleFloors > 0
            ? visibleFloors
            : null
          const color = buildingFloorMarkerColor(
            normalizedFloors,
          )
          const visible = color !== null && matchesBuildingFloorFilter(
            normalizedFloors,
            buildingFloorFilter,
          )
          return {
            fillColor: color ?? '#94a3b8',
            fillOpacity: 0.5,
            strokeColor: color ?? '#94a3b8',
            strokeWeight: 2,
            visible,
            zIndex: 7,
            clickable: visible,
          }
        }
        const useClass = feature.getProperty('use_class') as BuildingUseClass
        const visible = buildingUsePolygonIsVisible(useClass, buildingUseFilter)
        const color = FOOTPRINT_USE_STYLE[useClass]?.color ?? '#94a3b8'
        return {
          fillColor: color,
          fillOpacity: 0.5,
          strokeColor: color,
          strokeWeight: 2,
          visible,
          zIndex: 7,
          clickable: visible,
        }
      }
      const source = feature.getProperty('source') as 'open_buildings' | 'osm'
      const status = feature.getProperty('status') as
        | 'open_matched' | 'open_only' | 'osm_matched' | 'osm_only'
      const footprintId = String(feature.getProperty('footprint_id'))
      const buildingId = `${source}:${footprintId}`
      const color = source === 'open_buildings' ? '#16a34a' : '#f97316'
      const selected = buildingId === selectedFootprintId
      const inHighlightedSet = highlighted.has(buildingId)
      if (activeModule === 'satellite' && screened.has(buildingId)) {
        return {
          fillColor: '#16a34a',
          fillOpacity: selected ? 0.72 : 0.26,
          strokeColor: selected ? '#facc15' : '#16a34a',
          strokeWeight: selected ? 4 : 1,
          visible: true,
          zIndex: selected ? 20 : 12,
          clickable: false,
        }
      }
      return {
        fillColor: color,
        fillOpacity: selected ? 0.72 : inHighlightedSet ? 0.52 : 0.26,
        strokeColor: selected || inHighlightedSet ? '#facc15' : color,
        strokeWeight: selected ? 4 : inHighlightedSet ? 2 : 1,
        visible: satelliteFootprintIsVisible(source, status, footprintSources),
        zIndex: selected ? 15 : source === 'open_buildings' ? 6 : 5,
        clickable: activeModule !== 'satellite',
      }
    })
    if (activeModule === 'property' && queryFootprintIds.size > 0) {
      const queryBounds = new google.maps.LatLngBounds()
      activeOverlay.features.forEach((feature) => {
        if (queryFootprintIds.has(String(feature.properties.footprint_id))) {
          extendBounds(queryBounds, feature.geometry.coordinates)
        }
      })
      if (!queryBounds.isEmpty()) map.fitBounds(queryBounds, 76)
    }
    const infoWindow = buildingFootprintInfoWindowRef.current
      ?? new google.maps.InfoWindow()
    buildingFootprintInfoWindowRef.current = infoWindow
    dataLayer.addListener('click', (event: google.maps.Data.MouseEvent) => {
      if (activeModule === 'satellite') return
      infoWindow.setContent(footprintInfoContent({
        use_class: event.feature.getProperty('use_class'),
        source: event.feature.getProperty('source'),
        status: event.feature.getProperty('status'),
        footprint_id: event.feature.getProperty('footprint_id'),
        observations: event.feature.getProperty('observations'),
        evidence_observation_id: event.feature.getProperty(
          buildingFloorColorMode
            ? 'floor_evidence_observation_id'
            : 'evidence_observation_id',
        ),
        visible_floors: event.feature.getProperty('visible_floors'),
        area_m2: event.feature.getProperty('area_m2'),
      }, (() => {
        const buildingId = `${String(event.feature.getProperty('source'))}:${String(event.feature.getProperty('footprint_id'))}`
        return {
          rooftopEnabled: false,
          buildingUseSummary: buildingUseSummaries?.[buildingId],
        }
      })()))
      if (event.latLng) infoWindow.setPosition(event.latLng)
      infoWindow.setOptions({ disableAutoPan: true })
      infoWindow.open(map)
      const evidenceObservationId = Number(event.feature.getProperty(
        buildingFloorColorMode
          ? 'floor_evidence_observation_id'
          : 'evidence_observation_id',
      ))
      if (Number.isInteger(evidenceObservationId) && evidenceObservationId > 0) {
        onBuildingFootprintEvidenceSelect?.(evidenceObservationId)
      }
    })
    return () => {
      google.maps.event.clearInstanceListeners(dataLayer)
      dataLayer.setMap(null)
    }
  }, [
    activeModule,
    buildingFloorColorMode,
    buildingFloorFilter,
    buildingUseFilter,
    buildingUseFootprintOverlay,
    buildingUseSummaries,
    footprintOverlay,
    footprintSources,
    highlightedFootprintIds,
    mapState,
    onFootprintSelect,
    onBuildingFootprintEvidenceSelect,
    queryBuildingFootprintStyles,
    rooftopSummaries,
    screeningMarkerMode,
    screenedFootprintIds,
    selectedFootprintId,
    solarPotentialBuildings,
  ])

  useEffect(() => () => {
    buildingFootprintInfoWindowRef.current?.close()
    buildingFootprintInfoWindowRef.current = null
  }, [])

  useEffect(() => {
    buildingFootprintInfoWindowRef.current?.close()
  }, [activeModule, buildingUseFilter])

  useEffect(() => {
    const roadOverlaysVisible = roadOverlaysVisibleForModule(activeModule)
    boundaryLayerRef.current?.setMap(layers.studyArea ? mapRef.current : null)
    secondaryBoundaryLayerRef.current?.setMap(
      layers.secondaryStudyArea ? mapRef.current : null,
    )
    roadLayerRef.current?.revertStyle()
    roadLayerRef.current?.setStyle(roadStyle)
    roadHitLayerRef.current?.setStyle(() => (
      roadOverlaysVisible ? roadHitStyle(layers) : { visible: false }
    ))
    verifiedCoverageLayerRef.current?.setStyle({
      strokeColor: '#000000',
      strokeOpacity: 0,
      strokeWeight: 11,
      clickable: true,
      zIndex: 6,
    })
    streetViewCoverageLayerRef.current?.setMap(
      roadOverlaysVisible && (layers.streetViewCoverage || urbanVisualActive) ? mapRef.current : null,
    )
    verifiedCoverageLayerRef.current?.setMap(
      roadOverlaysVisible && (layers.streetViewCoverage || urbanVisualActive) ? mapRef.current : null,
    )
    resolvedStreetLayerRef.current?.setMap(
      roadOverlaysVisible ? mapRef.current : null,
    )
  }, [activeModule, layers, mapState, urbanVisualActive])

  useEffect(() => {
    if (mapState !== 'ready') return
    mapRef.current?.setMapTypeId(googleMapTypeForModule(activeModule))
  }, [activeModule, mapState])

  useEffect(() => {
    if (!mapContainerNode) return

    const abortController = new AbortController()
    let active = true
    let map: google.maps.Map | null = null
    const corridorCenters = corridorCentersRef.current
    let roadsById = new globalThis.Map<number, RoadFeature>()
    const listeners: google.maps.MapsEventListener[] = []

    const initialize = async () => {
      try {
        const [{ maps, streetView }, studyArea, secondaryStudyArea] = await Promise.all([
          loadGoogleMapLibraries(),
          fetchStudyArea(abortController.signal),
          fetchSecondaryStudyArea(abortController.signal).catch(() => null),
        ])

        if (!active || !mapContainer.current) return
        if (studyArea.features.length === 0) {
          onStudyAreaLoadRef.current?.(null)
          setMapState('empty')
          setMessage('No official study area is available in the database.')
          return
        }

        map = new maps.Map(mapContainer.current, {
          center: { lat: 11.033, lng: 76.978 },
          zoom: 14,
          mapTypeId: 'roadmap',
          mapTypeControl: false,
          streetViewControl: false,
          fullscreenControl: true,
          zoomControl: true,
          clickableIcons: false,
        })
        mapRef.current = map
        addOsmAttribution(map)
        listeners.push(map.addListener('mousemove', (event: google.maps.MapMouseEvent) => {
          const coordinate = event.latLng?.toJSON()
          if (!coordinate || !cursorCoordinateRef.current) return
          cursorCoordinateRef.current.textContent = `${coordinate.lat.toFixed(6)}, ${coordinate.lng.toFixed(6)}`
        }))

        const streetRangeOutline = new google.maps.Polyline({
          map: null,
          clickable: false,
          geodesic: false,
          strokeColor: '#ffffff',
          strokeOpacity: 0.96,
          strokeWeight: 10,
          zIndex: 100,
        })
        const streetRangeLine = new google.maps.Polyline({
          map: null,
          clickable: false,
          geodesic: false,
          strokeColor: '#c62828',
          strokeOpacity: 0.98,
          strokeWeight: 5,
          zIndex: 101,
        })
        const streetRangeStartMarker = new google.maps.Marker({
          map: null,
          clickable: true,
          draggable: false,
          title: 'Drag along Street View coverage to update the route',
          zIndex: 102,
          icon: {
            path: google.maps.SymbolPath.CIRCLE,
            fillColor: '#167a55',
            fillOpacity: 1,
            strokeColor: '#ffffff',
            strokeWeight: 2,
            scale: 8,
          },
          label: { text: 'A', color: '#ffffff', fontSize: '10px', fontWeight: '700' },
        })
        const streetRangeEndMarker = new google.maps.Marker({
          map: null,
          clickable: true,
          draggable: false,
          title: 'Drag along Street View coverage to update the route',
          zIndex: 102,
          icon: {
            path: google.maps.SymbolPath.CIRCLE,
            fillColor: '#c62828',
            fillOpacity: 1,
            strokeColor: '#ffffff',
            strokeWeight: 2,
            scale: 8,
          },
          label: { text: 'B', color: '#ffffff', fontSize: '10px', fontWeight: '700' },
        })
        streetRangeOutlineRef.current = streetRangeOutline
        streetRangeLineRef.current = streetRangeLine
        streetRangeStartMarkerRef.current = streetRangeStartMarker
        streetRangeEndMarkerRef.current = streetRangeEndMarker
        const clearStreetRangeSelection = () => {
          streetRangeOutline.setMap(null)
          streetRangeLine.setMap(null)
          streetRangeStartMarker.setMap(null)
          streetRangeEndMarker.setMap(null)
          streetRangeStartRef.current = null
          streetRangeEndRef.current = null
          streetRangeRouteCoordinatesRef.current = []
          setStreetRangeEndpointNotice('')
        }
        clearStreetRangeSelectionRef.current = clearStreetRangeSelection
        const updateStreetRangeRoute = async (
          start: RoadClickLocation,
          end: RoadClickLocation,
          restoreEndpointsOnFailure = false,
        ) => {
          const completion = onStreetRangeCompleteRef.current?.(start, end)
          if (!completion) return
          streetRangeStartMarker.setDraggable(false)
          streetRangeEndMarker.setDraggable(false)
          const result = await completion
          if (!result || !active) {
            if (restoreEndpointsOnFailure) {
              streetRangeStartMarker.setPosition(streetRangeStartRef.current)
              streetRangeEndMarker.setPosition(streetRangeEndRef.current)
              streetRangeOutline.setPath(streetRangeRouteCoordinatesRef.current)
              streetRangeLine.setPath(streetRangeRouteCoordinatesRef.current)
            }
            return
          }
          const route = result.route_coordinates.map(({ latitude, longitude }) => ({
            lat: latitude,
            lng: longitude,
          }))
          streetRangeStartRef.current = {
            lat: result.snapped_start.latitude,
            lng: result.snapped_start.longitude,
          }
          streetRangeEndRef.current = {
            lat: result.snapped_end.latitude,
            lng: result.snapped_end.longitude,
          }
          streetRangeRouteCoordinatesRef.current = route
          streetRangeStartMarker.setPosition(streetRangeStartRef.current)
          streetRangeEndMarker.setPosition(streetRangeEndRef.current)
          streetRangeOutline.setPath(route)
          streetRangeOutline.setMap(map)
          streetRangeLine.setPath(route)
          streetRangeLine.setMap(map)
          streetRangeStartMarker.setDraggable(true)
          streetRangeEndMarker.setDraggable(true)
        }
        const updateStreetRangeEndpointPreview = (endpoint: 'start' | 'end') => {
          const marker = endpoint === 'start' ? streetRangeStartMarker : streetRangeEndMarker
          const position = marker.getPosition()?.toJSON()
          const route = streetRangeRouteCoordinatesRef.current
          if (!position || route.length < 2) return
          const previewRoute = [...route]
          previewRoute[endpoint === 'start' ? 0 : previewRoute.length - 1] = position
          streetRangeOutline.setPath(previewRoute)
          streetRangeLine.setPath(previewRoute)
        }
        const addStreetRangePoint = (point: RoadClickLocation) => {
          if (!streetRangeStartRef.current) {
            streetRangeStartRef.current = point
            streetRangeStartMarker.setPosition(point)
            streetRangeStartMarker.setMap(map)
            setStreetRangeStartSelected(true)
            setStreetRangeEndpointNotice('')
            return
          }

          const start = streetRangeStartRef.current
          streetRangeEndRef.current = point
          streetRangeEndMarker.setPosition(point)
          streetRangeEndMarker.setMap(map)
          streetRangeDrawingRef.current = false
          void updateStreetRangeRoute(start, point)
        }
        const handleEndpointDrag = (endpoint: 'start' | 'end') => {
          const marker = endpoint === 'start' ? streetRangeStartMarker : streetRangeEndMarker
          const previous = endpoint === 'start'
            ? streetRangeStartRef.current
            : streetRangeEndRef.current
          const position = marker.getPosition()?.toJSON()
          if (!previous || !position) return
          const nearest = nearestStreetViewCoveragePoint(
            position,
            availableStreetViewCoverageRef.current,
          )
          if (!nearest || nearest.distanceMeters > 25) {
            marker.setPosition(previous)
            setStreetRangeEndpointNotice(
              'Keep endpoints within 25 m of available Street View coverage.',
            )
            return
          }
          setStreetRangeEndpointNotice('')
          marker.setPosition(nearest.location)
          updateStreetRangeEndpointPreview(endpoint)
          const start = endpoint === 'start' ? nearest.location : streetRangeStartRef.current
          const end = endpoint === 'end' ? nearest.location : streetRangeEndRef.current
          if (start && end) void updateStreetRangeRoute(start, end, true)
        }
        streetRangeStartMarker.addListener(
          'drag',
          () => updateStreetRangeEndpointPreview('start'),
        )
        streetRangeEndMarker.addListener(
          'drag',
          () => updateStreetRangeEndpointPreview('end'),
        )
        streetRangeStartMarker.addListener('dragend', () => handleEndpointDrag('start'))
        streetRangeEndMarker.addListener('dragend', () => handleEndpointDrag('end'))

        const streetViewCoverageLayer = new streetView.StreetViewCoverageLayer()
        streetViewCoverageLayer.setMap(INITIAL_LAYERS.streetViewCoverage ? map : null)
        streetViewCoverageLayerRef.current = streetViewCoverageLayer

        const boundaryLayer = new google.maps.Data({ map })
        boundaryLayerRef.current = boundaryLayer
        boundaryLayer.addGeoJson(studyArea as object)
        boundaryLayer.setStyle({
          fillColor: '#60a5fa',
          fillOpacity: 0.12,
          strokeColor: '#F97316',
          strokeOpacity: 1,
          strokeWeight: 3.25,
          clickable: false,
          zIndex: 9,
        })

        if (secondaryStudyArea) {
          const secondaryBoundaryLayer = new google.maps.Data()
          secondaryBoundaryLayer.setMap(INITIAL_LAYERS.secondaryStudyArea ? map : null)
          secondaryBoundaryLayerRef.current = secondaryBoundaryLayer
          secondaryBoundaryLayer.addGeoJson(secondaryStudyArea as object)
          secondaryBoundaryLayer.setStyle({
            fillColor: '#a78bfa',
            fillOpacity: 0.14,
            strokeColor: '#7c3aed',
            strokeOpacity: 1,
            strokeWeight: 3.25,
            clickable: false,
            zIndex: 8,
          })

          const secondaryBounds = new google.maps.LatLngBounds()
          secondaryStudyArea.features.forEach((feature) => {
            extendBounds(secondaryBounds, feature.geometry.coordinates)
          })
          secondaryStudyAreaBoundsRef.current = secondaryBounds
        }

        const bounds = new google.maps.LatLngBounds()
        studyArea.features.forEach((feature) => {
          extendBounds(bounds, feature.geometry.coordinates)
        })
        studyAreaBoundsRef.current = bounds
        studyAreaCollectionRef.current = studyArea
        map.fitBounds(bounds, { top: 72, right: 72, bottom: 72, left: 72 })

        const roadLayer = new google.maps.Data({ map })
        roadLayer.setStyle(roadStyle)
        roadLayerRef.current = roadLayer

        const roadHitLayer = new google.maps.Data({ map })
        roadHitLayer.setStyle(() => roadHitStyle(INITIAL_LAYERS))
        roadHitLayerRef.current = roadHitLayer

        const verifiedCoverageLayer = new google.maps.Data({ map })
        verifiedCoverageLayer.setStyle({
          strokeColor: '#000000',
          strokeOpacity: 0,
          strokeWeight: 11,
          clickable: true,
          zIndex: 6,
        })
        verifiedCoverageLayerRef.current = verifiedCoverageLayer

        const corridorLayer = new google.maps.Data()
        corridorLayer.setStyle((feature) => {
          const isActive = feature.getProperty('corridor_id') === activeCorridorIdRef.current
          return {
            fillColor: '#6d28d9',
            fillOpacity: 0.01,
            strokeColor: isActive ? '#4c1d95' : '#6d28d9',
            strokeOpacity: isActive ? 1 : 0.78,
            strokeWeight: isActive ? 3 : 1.5,
            clickable: true,
            zIndex: isActive ? 7 : 5,
          }
        })
        corridorLayerRef.current = corridorLayer

        const resolvedStreetLayer = new google.maps.Data({ map })
        resolvedStreetLayer.setStyle({
          strokeColor: '#16a34a',
          strokeOpacity: 1,
          strokeWeight: 6,
          clickable: false,
          zIndex: 1000,
        })
        resolvedStreetLayerRef.current = resolvedStreetLayer

        const loadRoads = async () => {
          setRoadState('loading')
          try {
            const [roads, roadSummary, coverage, corridors] = await Promise.all([
              fetchRoads(abortController.signal),
              fetchRoadSummary(abortController.signal),
              fetchStreetViewCoverage(abortController.signal),
              fetchCorridors(abortController.signal),
            ])
            if (!active || !roadLayerRef.current) return

            const verifiedCoverage = {
              ...coverage,
              features: coverage.features.filter((feature) => (
                feature.properties.availability === 'available'
              )),
            }
            availableStreetViewCoverageRef.current = verifiedCoverage.features

            roadLayerRef.current.forEach((feature) => roadLayerRef.current?.remove(feature))
            roadLayerRef.current.addGeoJson(roads as object)
            roadHitLayerRef.current?.forEach((feature) => roadHitLayerRef.current?.remove(feature))
            roadHitLayerRef.current?.addGeoJson(roads as object)
            verifiedCoverageLayerRef.current?.forEach((feature) => (
              verifiedCoverageLayerRef.current?.remove(feature)
            ))
            verifiedCoverageLayerRef.current?.addGeoJson(verifiedCoverage as object)
            corridorLayerRef.current?.forEach((feature) => corridorLayerRef.current?.remove(feature))
            corridorLayerRef.current?.addGeoJson(corridors as object)
            corridorFeaturesRef.current = corridors.features
            const selectedCorridor = corridors.features.find(
              (feature) => feature.properties.corridor_id === activeCorridorIdRef.current,
            )
            if (selectedCorridor) setSelectedLogicalStreet(corridorContext(selectedCorridor))
            setCorridorRevision((revision) => revision + 1)
            corridorLabelsRef.current.forEach((marker) => marker.setMap(null))
            corridorLabelsRef.current = []
            corridorCenters.clear()
            corridors.features.forEach((feature) => {
              const center = feature.properties.label_position
                || geometryCenter(feature.geometry.coordinates)
              if (!center || !map) return
              const displayName = feature.properties.display_name
              corridorCenters.set(feature.properties.corridor_id, center)
              corridorLabelsRef.current.push(new google.maps.Marker({
                map: null,
                position: center,
                clickable: false,
                zIndex: 6,
                icon: {
                  path: google.maps.SymbolPath.CIRCLE,
                  fillOpacity: 0,
                  strokeOpacity: 0,
                  scale: 0,
                },
                label: {
                  text: displayName,
                  className: 'logical-street-label',
                  color: '#4c1d95',
                  fontSize: '10px',
                  fontWeight: '700',
                },
              }))
            })
            roadsById = new globalThis.Map(
              roads.features.map((feature) => [feature.properties.id, feature]),
            )
            onSummaryLoadRef.current(roadSummary)
            setRoadState(roads.features.length === 0 ? 'empty' : 'ready')
          } catch (error) {
            if (!active || (error instanceof DOMException && error.name === 'AbortError')) return
            setRoadState('error')
            onSummaryLoadRef.current(null)
          }
        }
        reloadRoadsRef.current = loadRoads

        const selectRoad = (event: google.maps.Data.MouseEvent) => {
            event.domEvent.stopPropagation()
            const clicked = event.latLng?.toJSON() ?? null
            if (streetRangeDrawingRef.current) {
              if (clicked) addStreetRangePoint(clicked)
              return
            }
            const roadId = Number(
              event.feature.getProperty('road_id') ?? event.feature.getProperty('id'),
            )
            const road = roadsById.get(roadId) ?? null
            setSelectedLogicalStreet(null)
            onRoadSelectRef.current(road, clicked)
          }

          const selectCorridor = (event: google.maps.Data.MouseEvent) => {
            if (streetRangeDrawingRef.current) {
              event.domEvent.stopPropagation()
              const clicked = event.latLng?.toJSON()
              if (clicked) addStreetRangePoint(clicked)
              return
            }
            const corridorId = String(event.feature.getProperty('corridor_id'))
          const corridor = corridorFeaturesRef.current.find(
            (feature) => feature.properties.corridor_id === corridorId,
          )
          if (corridor) setSelectedLogicalStreet(corridorContext(corridor))
        }

        listeners.push(
          map.addListener('click', (event: google.maps.MapMouseEvent) => {
            if (streetRangeDrawingRef.current) {
              const clicked = event.latLng?.toJSON()
              if (clicked) addStreetRangePoint(clicked)
              return
            }
            setSelectedLogicalStreet(null)
            onRoadSelectRef.current(null, event.latLng?.toJSON() ?? null)
          }),
          roadHitLayer.addListener('click', selectRoad),
          verifiedCoverageLayer.addListener('click', selectRoad),
          corridorLayer.addListener('click', selectCorridor),
          verifiedCoverageLayer.addListener('mouseover', () => {
            if (map) map.setOptions({
              draggableCursor: streetRangeDrawingRef.current ? 'crosshair' : 'pointer',
            })
          }),
          verifiedCoverageLayer.addListener('mouseout', () => {
            if (map) map.setOptions({
              draggableCursor: streetRangeDrawingRef.current ? 'crosshair' : null,
            })
          }),
        )

        await loadRoads()
        if (!active) return
        onStudyAreaLoadRef.current?.(studyArea.features[0].properties)
        setMapState('ready')
      } catch {
        if (!active) return
        onStudyAreaLoadRef.current?.(null)
        setMapState('error')
        setMessage(
          'Google Maps could not load. Confirm the frontend API key and localhost referrer restrictions.',
        )
      }
    }

    void initialize()

    return () => {
      active = false
      abortController.abort()
      listeners.forEach((listener) => listener.remove())
      reloadRoadsRef.current = null
      clearStreetRangeSelectionRef.current()
      clearStreetRangeSelectionRef.current = () => {}
      streetRangeLineRef.current = null
      streetRangeOutlineRef.current = null
      streetRangeStartMarkerRef.current = null
      streetRangeEndMarkerRef.current = null
      availableStreetViewCoverageRef.current = []
      boundaryLayerRef.current?.setMap(null)
      boundaryLayerRef.current = null
      secondaryBoundaryLayerRef.current?.setMap(null)
      secondaryBoundaryLayerRef.current = null
      secondaryStudyAreaBoundsRef.current = null
      streetViewCoverageLayerRef.current?.setMap(null)
      streetViewCoverageLayerRef.current = null
      roadLayerRef.current?.setMap(null)
      roadLayerRef.current = null
      roadHitLayerRef.current?.setMap(null)
      roadHitLayerRef.current = null
      verifiedCoverageLayerRef.current?.setMap(null)
      verifiedCoverageLayerRef.current = null
      selectedMarkerRef.current?.setMap(null)
      selectedMarkerRef.current = null
      corridorLayerRef.current?.setMap(null)
      corridorLayerRef.current = null
      resolvedStreetLayerRef.current?.setMap(null)
      resolvedStreetLayerRef.current = null
      resultMarkersRef.current.forEach((marker) => marker.setMap(null))
      resultMarkersRef.current = []
      queryGapMarkersRef.current.forEach((marker) => marker.setMap(null))
      queryGapMarkersRef.current = []
      inventoryMarkersRef.current.forEach((marker) => {
        google.maps.event.clearInstanceListeners(marker)
        marker.setMap(null)
      })
      inventoryMarkersRef.current = []
      corridorLabelsRef.current.forEach((marker) => marker.setMap(null))
      corridorLabelsRef.current = []
      solarPotentialMarkersRef.current.forEach(({ marker, infoWindow }) => {
        google.maps.event.clearInstanceListeners(marker)
        infoWindow.close()
        marker.setMap(null)
      })
      solarPotentialMarkersRef.current = []
      publicServiceMarkersRef.current.forEach(({ marker, infoWindow }) => {
        google.maps.event.clearInstanceListeners(marker)
        infoWindow.close()
        marker.setMap(null)
      })
      publicServiceMarkersRef.current = []
      studyAreaCollectionRef.current = null
      corridorFeaturesRef.current = []
      corridorCenters.clear()
      mapRef.current = null
    }
  }, [mapContainerNode])

  useEffect(() => {
    publicServiceMarkersRef.current.forEach(({ marker, infoWindow }) => {
      google.maps.event.clearInstanceListeners(marker)
      infoWindow.close()
      marker.setMap(null)
    })
    publicServiceMarkersRef.current = []
    if (!publicServicesVisible || mapState !== 'ready') {
      return
    }
    const map = mapRef.current
    if (!map) return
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
      setPublicServiceCount(visible.features.length)
      setPublicServiceState(visible.features.length ? 'ready' : 'empty')
      publicServiceMarkersRef.current = visible.features.map((feature: PublicServiceFeature) => {
        const markerStyle = PUBLIC_SERVICE_STYLE[feature.properties.service_type]
          ?? PUBLIC_SERVICE_STYLE.other
        const marker = new google.maps.Marker({
          map,
          position: {
            lat: feature.geometry.coordinates[1],
            lng: feature.geometry.coordinates[0],
          },
          title: feature.properties.name || markerStyle.label,
          zIndex: 18,
          icon: {
            path: google.maps.SymbolPath.CIRCLE,
            fillColor: markerStyle.color,
            fillOpacity: 0.96,
            strokeColor: '#ffffff',
            strokeOpacity: 1,
            strokeWeight: 2,
            scale: 10,
          },
          label: {
            text: markerStyle.marker,
            color: '#ffffff',
            fontSize: markerStyle.marker.length > 1 ? '8px' : '10px',
            fontWeight: '800',
          },
        })
        const infoWindow = new google.maps.InfoWindow({
          content: publicServicePopupContent(feature),
          maxWidth: 300,
        })
        marker.addListener('click', () => {
          publicServiceMarkersRef.current.forEach((entry) => entry.infoWindow.close())
          infoWindow.open({ anchor: marker, map })
        })
        return { marker, infoWindow }
      })
      if (visible.features.length) {
        const cityBounds = new google.maps.LatLngBounds()
        visible.features.forEach((feature) => cityBounds.extend({
          lat: feature.geometry.coordinates[1],
          lng: feature.geometry.coordinates[0],
        }))
        map.fitBounds(cityBounds, 48)
      }
    }).catch((error: unknown) => {
      if (abortController.signal.aborted) return
      setPublicServiceState('error')
      console.warn('Public-service reference overlay could not be loaded:', error)
    })
    return () => abortController.abort()
  }, [mapState, publicServicesVisible])

  return (
    <section className="map-preview" aria-label={activeModule === 'satellite'
      ? 'Google satellite map with official study area'
      : 'Google map with official study area and OSM roads'}>
      {urbanVisualActive && urbanVisualError && <p role="alert">{urbanVisualError}</p>}
      <div className="map-toolbar">
        <div className="map-layer-control map-layer-control--toolbar" aria-label="Map layers">
          <strong>Layers</strong>
          <label>
            <input
              checked={layers.studyArea}
              onChange={(event) => setLayers((current) => ({
                ...current,
                studyArea: event.target.checked,
              }))}
              type="checkbox"
            />
            Study area
          </label>
          <label>
            <input
              checked={layers.secondaryStudyArea}
              onChange={(event) => setLayers((current) => ({
                ...current,
                secondaryStudyArea: event.target.checked,
              }))}
              type="checkbox"
            />
            Secondary boundary
          </label>
          {activeModule !== 'satellite' && (
            <>
              <label>
                <input
                  checked={layers.streetViewCoverage}
                  disabled={streetRangeDrawing}
                  onChange={(event) => setLayers((current) => ({
                    ...current,
                    streetViewCoverage: event.target.checked,
                  }))}
                  type="checkbox"
                />
                Street View coverage
              </label>
              <label className="is-disabled">
                <input disabled type="checkbox" /> Parcels
              </label>
            </>
          )}
          {activeModule === 'satellite' && (
            <>
              <label>
                <input
                  checked={footprintSources.open_buildings}
                  onChange={(event) => setFootprintSources((current) => ({
                    ...current, open_buildings: event.target.checked,
                  }))}
                  type="checkbox"
                />
                Open Buildings
              </label>
              <label>
                <input
                  checked={footprintSources.osm}
                  onChange={(event) => setFootprintSources((current) => ({
                    ...current, osm: event.target.checked,
                  }))}
                  type="checkbox"
                />
                OSM fallback gaps
              </label>
            </>
          )}
        </div>
        <output className="map-cursor-coordinate" aria-live="off">
          <span>Centroid</span>
          <strong ref={cursorCoordinateRef}>Move cursor over map</strong>
        </output>
        <div className="map-toolbar__status">
          <button
            aria-label="Fit official study boundary in map"
            className="fit-study-area-button"
            disabled={mapState !== 'ready'}
            onClick={fitStudyArea}
            title="Fit the complete official study boundary in the map"
            type="button"
          >
            <svg aria-hidden="true" viewBox="0 0 24 24">
              <path d="M8 3H3v5M3 3l6 6m7-6h5v5m0-5-6 6M3 16v5h5m-5 0 6-6m10 1v5h-5m5 0-6-6" />
            </svg>
            <span>Fit boundary</span>
          </button>
          {toolbarActions}
        </div>
      </div>
      <div className="map-canvas google-map-canvas">
        <div className="google-study-area-map" ref={setMapContainerRef} />
        {publicServicesVisible && (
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
            <strong>{streetRangeStartSelected ? 'Choose the end point' : 'Choose the start point'}</strong>
            <span>
              Click two points. The red route follows connected Street View coverage roads; endpoints snap within 25 m. After analysis, drag A or B along coverage to recalculate.
            </span>
            <small>Counts use saved detections only; no new AI analysis will run.</small>
          </div>
        )}
        {streetRangeEndpointNotice && !streetRangeBusy && (
          <div className="street-range-map-notice" role="status">
            <strong>Endpoint not moved</strong>
            <span>{streetRangeEndpointNotice}</span>
          </div>
        )}
        {streetRangeBusy && (
          <div className="street-range-map-notice street-range-map-notice--busy" role="status">
            <span className="map-loader" aria-hidden="true" />
            <strong>Counting saved detections in this street segment…</strong>
          </div>
        )}

        {activeModule === 'urban' && (
        <div className="map-model-control" aria-label="Detection model results">
          <strong>Inventory model</strong>
          <label>
            <input
              checked={inventoryModelProvider === 'all'}
              name="urban-asset-inventory-model"
              onChange={() => onInventoryModelProviderChange('all')}
              type="radio"
            />
            Both
          </label>
          <label>
            <input
              checked={inventoryModelProvider === 'ultralytics'}
              name="urban-asset-inventory-model"
              onChange={() => onInventoryModelProviderChange('ultralytics')}
              type="radio"
            />
            YOLO
          </label>
          <label>
            <input
              checked={inventoryModelProvider === 'amazon-bedrock'}
              name="urban-asset-inventory-model"
              onChange={() => onInventoryModelProviderChange('amazon-bedrock')}
              type="radio"
            />
            Nova Lite
          </label>
        </div>
        )}

        {mapState !== 'ready' && (
          <div className={`map-state map-state--${mapState}`} role="status">
            {mapState === 'loading' && <span className="map-loader" aria-hidden="true" />}
            <strong>
              {mapState === 'loading' && 'Loading Google Maps'}
              {mapState === 'empty' && 'No study area found'}
              {mapState === 'error' && 'Google Maps unavailable'}
            </strong>
            <p>{message}</p>
          </div>
        )}

        {activeModule !== 'satellite' && mapState === 'ready' && roadState === 'error' && (
          <div className="road-layer-notice" role="status">
            OSM analytical roads could not be loaded. The official boundary remains available.
          </div>
        )}

        {activeModule !== 'satellite' && mapState === 'ready' && selectedLogicalStreet && (
          <div className="logical-street-info" aria-live="polite">
            <span>Street</span>
            <strong>{selectedLogicalStreet.displayName}</strong>
            <dl>
              <div>
                <dt>Verified Street View</dt>
                <dd>{formatVerifiedDistance(selectedLogicalStreet.verifiedLengthM)}</dd>
              </div>
              <div>
                <dt>Coverage</dt>
                <dd>{selectedLogicalStreet.coverageStatus === 'verified'
                  ? 'Verified'
                  : 'Verified portions'}</dd>
              </div>
              {selectedLogicalStreet.coverageStatus === 'partial' && (
                <div>
                  <dt>Original corridor</dt>
                  <dd>{formatVerifiedDistance(selectedLogicalStreet.totalOriginalLengthM)}</dd>
                </div>
              )}
            </dl>
          </div>
        )}

        {streetViewPanel && (
          <div className="map-streetview-window">{streetViewPanel}</div>
        )}
      </div>
    </section>
  )
}

export default GoogleStudyAreaMap
