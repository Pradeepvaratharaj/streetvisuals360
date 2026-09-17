import { useEffect, useRef, useState } from 'react'
import {
  fetchRoads,
  fetchRoadSummary,
  fetchStudyArea,
  type RoadFeature,
  type RoadSummary,
  type StudyAreaProperties,
} from '../services/api'
import { loadGoogleMapLibraries } from '../services/googleMaps'

export type RoadClickLocation = {
  lat: number
  lng: number
}

type LoadState = 'loading' | 'ready' | 'empty' | 'error'

type GoogleStudyAreaMapProps = {
  onRoadSelect: (road: RoadFeature | null, location: RoadClickLocation | null) => void
  onSummaryLoad: (summary: RoadSummary | null) => void
  dataRevision: number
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

function roadStyle(feature: google.maps.Data.Feature): google.maps.Data.StyleOptions {
  const status = feature.getProperty('streetview_status')
  if (status === 'available') {
    return { strokeColor: '#4285f4', strokeOpacity: 0.95, strokeWeight: 4, zIndex: 4 }
  }
  if (status === 'partial') {
    return { strokeColor: '#7baaf7', strokeOpacity: 0.82, strokeWeight: 3, zIndex: 3 }
  }
  if (status === 'unavailable') {
    return { strokeColor: '#d93025', strokeOpacity: 0.9, strokeWeight: 3, zIndex: 3 }
  }
  return { strokeColor: '#aeb8b9', strokeOpacity: 0.48, strokeWeight: 1.25, zIndex: 1 }
}

function GoogleStudyAreaMap({
  onRoadSelect,
  onSummaryLoad,
  dataRevision,
}: GoogleStudyAreaMapProps) {
  const mapContainer = useRef<HTMLDivElement>(null)
  const roadLayerRef = useRef<google.maps.Data | null>(null)
  const reloadRoadsRef = useRef<(() => Promise<void>) | null>(null)
  const onRoadSelectRef = useRef(onRoadSelect)
  const onSummaryLoadRef = useRef(onSummaryLoad)
  const [mapState, setMapState] = useState<LoadState>('loading')
  const [roadState, setRoadState] = useState<LoadState>('loading')
  const [message, setMessage] = useState('Loading Google Maps and official study area...')
  const [metadata, setMetadata] = useState<StudyAreaProperties | null>(null)
  const [summary, setSummary] = useState<RoadSummary | null>(null)

  useEffect(() => {
    onRoadSelectRef.current = onRoadSelect
    onSummaryLoadRef.current = onSummaryLoad
  }, [onRoadSelect, onSummaryLoad])

  useEffect(() => {
    if (dataRevision > 0) void reloadRoadsRef.current?.()
  }, [dataRevision])

  useEffect(() => {
    if (!mapContainer.current) return

    const abortController = new AbortController()
    let active = true
    let map: google.maps.Map | null = null
    let selectedFeature: google.maps.Data.Feature | null = null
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
        addOsmAttribution(map)

        const boundaryLayer = new google.maps.Data({ map })
        boundaryLayer.addGeoJson(studyArea as object)
        boundaryLayer.setStyle({
          fillColor: '#2b8a70',
          fillOpacity: 0.1,
          strokeColor: '#075c50',
          strokeOpacity: 0.95,
          strokeWeight: 2.5,
          clickable: false,
          zIndex: 4,
        })

        const bounds = new google.maps.LatLngBounds()
        studyArea.features.forEach((feature) => {
          extendBounds(bounds, feature.geometry.coordinates)
        })
        map.fitBounds(bounds, 52)

        const roadLayer = new google.maps.Data({ map })
        roadLayer.setStyle(roadStyle)
        roadLayerRef.current = roadLayer

        const loadRoads = async () => {
          setRoadState('loading')
          try {
            const [roads, roadSummary] = await Promise.all([
              fetchRoads(abortController.signal),
              fetchRoadSummary(abortController.signal),
            ])
            if (!active || !roadLayerRef.current) return

            roadLayerRef.current.forEach((feature) => roadLayerRef.current?.remove(feature))
            roadLayerRef.current.addGeoJson(roads as object)
            roadsById = new globalThis.Map(
              roads.features.map((feature) => [feature.properties.id, feature]),
            )
            selectedFeature = null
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
        reloadRoadsRef.current = loadRoads

        listeners.push(
          roadLayer.addListener('click', (event: google.maps.Data.MouseEvent) => {
            if (selectedFeature) roadLayer.revertStyle(selectedFeature)
            selectedFeature = event.feature
            roadLayer.overrideStyle(event.feature, {
              strokeColor: '#334f59',
              strokeOpacity: 1,
              strokeWeight: 5,
              zIndex: 8,
            })

            const roadId = Number(event.feature.getProperty('id'))
            const road = roadsById.get(roadId) ?? null
            const clicked = event.latLng?.toJSON() ?? null
            onRoadSelectRef.current(road, clicked)
          }),
          roadLayer.addListener('mouseover', () => {
            if (map) map.setOptions({ draggableCursor: 'pointer' })
          }),
          roadLayer.addListener('mouseout', () => {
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
      roadLayerRef.current?.setMap(null)
      roadLayerRef.current = null
    }
  }, [])

  return (
    <section className="map-preview" aria-label="Google map with official study area and OSM roads">
      <div className="map-toolbar">
        <span>Study area and Street View readiness</span>
        <div className="map-toolbar__status">
          {summary && (
            <span>{summary.selected_streets} selected / {summary.total_length_km.toFixed(2)} km</span>
          )}
          <span className="demo-pill">Google basemap + OSM analysis</span>
        </div>
      </div>
      <div className="map-canvas google-map-canvas">
        <div className="google-study-area-map" ref={mapContainer} />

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
          <span><i className="legend-road" aria-hidden="true" /> Road network</span>
          <span><i className="legend-streetview" aria-hidden="true" /> Street View available</span>
          <span><i className="legend-streetview-unavailable" aria-hidden="true" /> Street View unavailable</span>
          <small>Status reflects representative API checks only.</small>
        </div>
      </div>
    </section>
  )
}

export default GoogleStudyAreaMap
