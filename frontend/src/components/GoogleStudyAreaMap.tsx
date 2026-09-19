import { useEffect, useRef, useState, type ReactNode } from 'react'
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
import { loadGoogleMapLibraries } from '../services/googleMaps'
import type { MapFocusTarget } from '../types/intelligence'

export type RoadClickLocation = {
  lat: number
  lng: number
}

type LoadState = 'loading' | 'ready' | 'empty' | 'error'

type GoogleStudyAreaMapProps = {
  onRoadSelect: (road: RoadFeature | null, location: RoadClickLocation | null) => void
  onSummaryLoad: (summary: RoadSummary | null) => void
  dataRevision: number
  focusTarget?: MapFocusTarget | null
  streetViewPanel?: ReactNode
}

type LayerVisibility = {
  studyArea: boolean
  roads: boolean
}

const INITIAL_LAYERS: LayerVisibility = {
  studyArea: true,
  roads: true,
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

function closestRoadAtLocation(
  location: RoadClickLocation,
  roads: globalThis.Map<number, RoadFeature>,
): RoadFeature | null {
  const longitudeScale = Math.cos(location.lat * Math.PI / 180)
  let closestRoad: RoadFeature | null = null
  let closestDistanceSquared = Infinity

  roads.forEach((road) => {
    road.geometry.coordinates.forEach((line) => {
      for (let index = 1; index < line.length; index += 1) {
        const startX = (line[index - 1][0] - location.lng) * longitudeScale
        const startY = line[index - 1][1] - location.lat
        const endX = (line[index][0] - location.lng) * longitudeScale
        const endY = line[index][1] - location.lat
        const deltaX = endX - startX
        const deltaY = endY - startY
        const segmentLengthSquared = deltaX * deltaX + deltaY * deltaY
        const fraction = segmentLengthSquared === 0
          ? 0
          : Math.max(0, Math.min(1, -(startX * deltaX + startY * deltaY) / segmentLengthSquared))
        const nearestX = startX + fraction * deltaX
        const nearestY = startY + fraction * deltaY
        const distanceSquared = nearestX * nearestX + nearestY * nearestY
        if (distanceSquared < closestDistanceSquared) {
          closestDistanceSquared = distanceSquared
          closestRoad = road
        }
      }
    })
  })

  return closestRoad
}

function roadStyle(
  _feature: google.maps.Data.Feature,
  layers: LayerVisibility,
): google.maps.Data.StyleOptions {
  if (layers.roads) {
    return {
      strokeColor: '#66767a',
      strokeOpacity: 0.82,
      strokeWeight: 3.5,
      clickable: false,
      zIndex: 3,
    }
  }
  return { visible: false }
}

function roadHitStyle(layers: LayerVisibility): google.maps.Data.StyleOptions {
  if (layers.roads) {
    return {
      strokeColor: '#000000',
      strokeOpacity: 0,
      strokeWeight: 11,
      clickable: true,
      zIndex: 7,
    }
  }
  return { visible: false }
}

function GoogleStudyAreaMap({
  onRoadSelect,
  onSummaryLoad,
  dataRevision,
  focusTarget,
  streetViewPanel,
}: GoogleStudyAreaMapProps) {
  const mapContainer = useRef<HTMLDivElement>(null)
  const mapRef = useRef<google.maps.Map | null>(null)
  const boundaryLayerRef = useRef<google.maps.Data | null>(null)
  const roadLayerRef = useRef<google.maps.Data | null>(null)
  const roadHitLayerRef = useRef<google.maps.Data | null>(null)
  const unavailableLayerRef = useRef<google.maps.Data | null>(null)
  const corridorLayerRef = useRef<google.maps.Data | null>(null)
  const corridorLabelsRef = useRef<google.maps.Marker[]>([])
  const corridorCentersRef = useRef(new globalThis.Map<string, { lat: number; lng: number }>())
  const reloadRoadsRef = useRef<(() => Promise<void>) | null>(null)
  const onRoadSelectRef = useRef(onRoadSelect)
  const onSummaryLoadRef = useRef(onSummaryLoad)
  const [mapState, setMapState] = useState<LoadState>('loading')
  const [roadState, setRoadState] = useState<LoadState>('loading')
  const [message, setMessage] = useState('Loading Google Maps and official study area...')
  const [metadata, setMetadata] = useState<StudyAreaProperties | null>(null)
  const [layers, setLayers] = useState<LayerVisibility>(INITIAL_LAYERS)

  useEffect(() => {
    onRoadSelectRef.current = onRoadSelect
    onSummaryLoadRef.current = onSummaryLoad
  }, [onRoadSelect, onSummaryLoad])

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
    boundaryLayerRef.current?.setMap(layers.studyArea ? mapRef.current : null)
    roadLayerRef.current?.revertStyle()
    roadLayerRef.current?.setStyle((feature) => roadStyle(feature, layers))
    roadHitLayerRef.current?.setStyle(() => roadHitStyle(layers))
  }, [layers])

  useEffect(() => {
    if (!mapContainer.current) return

    const abortController = new AbortController()
    let active = true
    let map: google.maps.Map | null = null
    let selectedMarker: google.maps.Marker | null = null
    const corridorCenters = corridorCentersRef.current
    let roadsById = new globalThis.Map<number, RoadFeature>()
    const listeners: google.maps.MapsEventListener[] = []

    const initialize = async () => {
      try {
        const [{ maps }, studyArea] = await Promise.all([
          loadGoogleMapLibraries(),
          fetchStudyArea(abortController.signal),
        ])
        if (!active || !mapContainer.current) return
        if (studyArea.features.length === 0) {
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

        const boundaryLayer = new google.maps.Data({ map })
        boundaryLayerRef.current = boundaryLayer
        boundaryLayer.addGeoJson(studyArea as object)
        boundaryLayer.setStyle({
          fillColor: '#60a5fa',
          fillOpacity: 0.12,
          strokeColor: '#2563eb',
          strokeOpacity: 1,
          strokeWeight: 3.25,
          clickable: false,
          zIndex: 4,
        })

        const bounds = new google.maps.LatLngBounds()
        studyArea.features.forEach((feature) => {
          extendBounds(bounds, feature.geometry.coordinates)
        })
        map.fitBounds(bounds, 52)

        const roadLayer = new google.maps.Data({ map })
        roadLayer.setStyle((feature) => roadStyle(feature, INITIAL_LAYERS))
        roadLayerRef.current = roadLayer

        const roadHitLayer = new google.maps.Data({ map })
        roadHitLayer.setStyle(() => roadHitStyle(INITIAL_LAYERS))
        roadHitLayerRef.current = roadHitLayer

        const unavailableLayer = new google.maps.Data({ map })
        unavailableLayer.setStyle((feature) => (
          feature.getProperty('availability') === 'unavailable'
            ? {
                strokeColor: '#d93025',
                strokeOpacity: 0.96,
                strokeWeight: 4,
                clickable: false,
                zIndex: 4,
              }
            : { visible: false }
        ))
        unavailableLayerRef.current = unavailableLayer

        const corridorLayer = new google.maps.Data({ map })
        corridorLayer.setStyle({
          fillOpacity: 0,
          strokeColor: '#66767a',
          strokeOpacity: 0.7,
          strokeWeight: 1,
          clickable: false,
          zIndex: 5,
        })
        corridorLayerRef.current = corridorLayer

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

            roadLayerRef.current.forEach((feature) => roadLayerRef.current?.remove(feature))
            roadLayerRef.current.addGeoJson(roads as object)
            roadHitLayerRef.current?.forEach((feature) => roadHitLayerRef.current?.remove(feature))
            roadHitLayerRef.current?.addGeoJson(roads as object)
            unavailableLayerRef.current?.forEach((feature) => (
              unavailableLayerRef.current?.remove(feature)
            ))
            unavailableLayerRef.current?.addGeoJson(coverage as object)
            corridorLayerRef.current?.forEach((feature) => corridorLayerRef.current?.remove(feature))
            corridorLayerRef.current?.addGeoJson(corridors as object)
            corridorLabelsRef.current.forEach((marker) => marker.setMap(null))
            corridorLabelsRef.current = []
            corridorCenters.clear()
            corridors.features.forEach((feature) => {
              const center = geometryCenter(feature.geometry.coordinates)
              if (!center || !map) return
              const displayName = feature.properties.street_name?.trim()
                || `Street ${String(feature.id).padStart(2, '0')}`
              corridorCenters.set(feature.properties.corridor_id, center)
              corridorLabelsRef.current.push(new google.maps.Marker({
                map,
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
                  color: '#304b4f',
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
            const roadId = Number(event.feature.getProperty('id'))
            const clicked = event.latLng?.toJSON() ?? null
            const road = clicked
              ? closestRoadAtLocation(clicked, roadsById)
              : roadsById.get(roadId) ?? null
            selectedMarker?.setMap(null)
            if (clicked && map) {
              selectedMarker = new google.maps.Marker({
                map,
                position: clicked,
                title: 'Selected location',
                zIndex: 10,
                icon: {
                  path: google.maps.SymbolPath.CIRCLE,
                  fillColor: '#d93025',
                  fillOpacity: 1,
                  strokeColor: '#ffffff',
                  strokeOpacity: 1,
                  strokeWeight: 2,
                  scale: 7,
                },
              })
            }
            onRoadSelectRef.current(road, clicked)
          }

        listeners.push(
          roadHitLayer.addListener('click', selectRoad),
          roadHitLayer.addListener('mouseover', () => {
            if (map) map.setOptions({ draggableCursor: 'pointer' })
          }),
          roadHitLayer.addListener('mouseout', () => {
            if (map) map.setOptions({ draggableCursor: null })
          }),
        )

        await loadRoads()
        if (!active) return
        setMetadata(studyArea.features[0].properties)
        setMapState('ready')
      } catch {
        if (!active) return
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
      boundaryLayerRef.current?.setMap(null)
      boundaryLayerRef.current = null
      roadLayerRef.current?.setMap(null)
      roadLayerRef.current = null
      roadHitLayerRef.current?.setMap(null)
      roadHitLayerRef.current = null
      unavailableLayerRef.current?.setMap(null)
      unavailableLayerRef.current = null
      selectedMarker?.setMap(null)
      corridorLayerRef.current?.setMap(null)
      corridorLayerRef.current = null
      corridorLabelsRef.current.forEach((marker) => marker.setMap(null))
      corridorLabelsRef.current = []
      corridorCenters.clear()
      mapRef.current = null
    }
  }, [])

  return (
    <section className="map-preview" aria-label="Google map with official study area and OSM roads">
      <div className="map-toolbar">
        <span>Study area and Street View coverage</span>
        <div className="map-toolbar__status">
          <span className="demo-pill">Google basemap</span>
        </div>
      </div>
      <div className="map-canvas google-map-canvas">
        <div className="google-study-area-map" ref={mapContainer} />

        <div className="map-layer-control" aria-label="Map layers">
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
              checked={layers.roads}
              onChange={(event) => setLayers((current) => ({
                ...current,
                roads: event.target.checked,
              }))}
              type="checkbox"
            />
            Road network
          </label>
          <label className="is-disabled">
            <input disabled type="checkbox" /> Parcels
          </label>
        </div>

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

        {mapState === 'ready' && roadState === 'error' && (
          <div className="road-layer-notice" role="status">
            OSM analytical roads could not be loaded. The official boundary remains available.
          </div>
        )}

        {mapState === 'ready' && metadata && (
          <div className="study-area-summary">
            <span>Official study boundary</span>
            <strong>{metadata.townname} - Ward {metadata.ward_lgd_name}</strong>
            <p>{metadata.zone}, {metadata.state}</p>
            <small>Source: FarmwiseAI-provided study boundary</small>
          </div>
        )}

        <div className="study-area-legend" aria-label="Map legend">
          <span><i className="legend-boundary" aria-hidden="true" /> Official study area</span>
          <span><i className="legend-road-network" aria-hidden="true" /> OSM road network</span>
          <span><i className="legend-streetview-unavailable" aria-hidden="true" /> Street View not available</span>
          <span><i className="legend-corridor" aria-hidden="true" /> Logical street boundary</span>
        </div>

        {streetViewPanel && (
          <div className="map-streetview-window">{streetViewPanel}</div>
        )}
      </div>
    </section>
  )
}

export default GoogleStudyAreaMap
