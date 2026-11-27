import { useEffect, useRef, useState } from 'react'
import {
  AttributionControl,
  LngLatBounds,
  Map,
  Marker,
  NavigationControl,
  Popup,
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
  fetchPublicServices,
  type RoadFeature,
  type RoadSummary,
  type StudyAreaProperties,
} from '../services/api'
import { PUBLIC_SERVICE_STYLE } from '../utils/publicServices'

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
      const center = feature.properties.label_position
      return [{
        type: 'Feature' as const,
        geometry: { type: 'Point' as const, coordinates: [center.lng, center.lat] },
        properties: {
          corridor_id: feature.properties.corridor_id,
          display_name: feature.properties.display_name,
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
    let publicServicePopup: Popup | null = null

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

    /* ------------------------------------------------------------------ */
    /*  Load public-service points from OSM Overpass via backend           */
    /* ------------------------------------------------------------------ */
    const loadPublicServices = async (bounds: LngLatBounds) => {
      try {
        const data = await fetchPublicServices(
          bounds.getSouth(),
          bounds.getWest(),
          bounds.getNorth(),
          bounds.getEast(),
          abortController.signal,
        )
        if (!active) return

        const source = map.getSource('public-services') as GeoJSONSource | undefined
        if (source) {
          source.setData(data)
        } else {
          map.addSource('public-services', { type: 'geojson', data })

          // Circle layer — colour-coded by service type
          map.addLayer({
            id: 'public-services-circle',
            type: 'circle',
            source: 'public-services',
            paint: {
              'circle-radius': 7,
              'circle-color': [
                'match',
                ['get', 'service_type'],
                'bus_stop', PUBLIC_SERVICE_STYLE.bus_stop.color,
                'government_building', PUBLIC_SERVICE_STYLE.government_building.color,
                'police_station', PUBLIC_SERVICE_STYLE.police_station.color,
                'fire_station', PUBLIC_SERVICE_STYLE.fire_station.color,
                'post_office', PUBLIC_SERVICE_STYLE.post_office.color,
                'healthcare', PUBLIC_SERVICE_STYLE.healthcare.color,
                'education', PUBLIC_SERVICE_STYLE.education.color,
                'library', PUBLIC_SERVICE_STYLE.library.color,
                'community_service', PUBLIC_SERVICE_STYLE.community_service.color,
                PUBLIC_SERVICE_STYLE.other.color,
              ],
              'circle-stroke-width': 2,
              'circle-stroke-color': '#ffffff',
            },
          })

          // Symbol layer — text label beside circle
          map.addLayer({
            id: 'public-services-label',
            type: 'symbol',
            source: 'public-services',
            layout: {
              'text-field': ['coalesce', ['get', 'name'], ''],
              'text-size': 11,
              'text-offset': [0, 1.4],
              'text-anchor': 'top',
              'text-optional': true,
              'text-allow-overlap': false,
            },
            paint: {
              'text-color': '#1a1a1a',
              'text-halo-color': 'rgba(255,255,255,0.92)',
              'text-halo-width': 1.2,
            },
          })
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        console.warn('Public-service layer could not be loaded:', err)
      }
    }

    /* ------------------------------------------------------------------ */
    /*  Road data                                                          */
    /* ------------------------------------------------------------------ */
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

        const verifiedCoverage = {
          ...coverage,
          features: coverage.features.filter((feature) => (
            feature.properties.availability === 'available'
          )),
        }

        roadsById = new globalThis.Map(
          roads.features.map((feature) => [feature.properties.id, feature]),
        )

        const roadsSource = map.getSource('road-network') as GeoJSONSource | undefined

        if (roadsSource) {
          roadsSource.setData(roads as GeoJSONSourceSpecification['data'])
          const verifiedSource = map.getSource('streetview-verified') as GeoJSONSource | undefined
          const corridorSource = map.getSource('logical-corridors') as GeoJSONSource | undefined
          const corridorLabelSource = map.getSource('logical-corridor-labels') as GeoJSONSource | undefined
          verifiedSource?.setData(verifiedCoverage as GeoJSONSourceSpecification['data'])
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
              'line-opacity': 0,
            },
          })
          map.addSource('streetview-verified', { type: 'geojson', data: verifiedCoverage })
          map.addLayer({
            id: 'streetview-verified',
            type: 'line',
            source: 'streetview-verified',
            paint: {
              'line-color': '#6b7280',
              'line-width': 4,
              'line-opacity': 0.95,
            },
          })
          map.addSource('logical-corridors', { type: 'geojson', data: corridors })
          map.addLayer({
            id: 'logical-corridors',
            type: 'line',
            source: 'logical-corridors',
            layout: { visibility: 'none' },
            paint: {
              'line-color': '#6d28d9',
              'line-width': 1.5,
              'line-opacity': 0.78,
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
              'visibility': 'none',
              'text-field': ['get', 'display_name'],
              'text-size': 10,
              'text-font': ['Open Sans Semibold'],
              'text-allow-overlap': false,
            },
            paint: {
              'text-color': '#4c1d95',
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

    /* ------------------------------------------------------------------ */
    /*  Main map loader (study area → roads → public services)             */
    /* ------------------------------------------------------------------ */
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

        // ---- Fetch public services within study-area bounds ----
        if (!bounds.isEmpty()) {
          void loadPublicServices(bounds)
        }

        setMetadata(studyArea.features[0].properties)
        setLoadState('ready')
      } catch (error) {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return
        setLoadState('error')
        setMessage('Could not load the official boundary. Confirm that FastAPI is running on port 8000.')
      }
    }

    /* ------------------------------------------------------------------ */
    /*  Click handlers                                                     */
    /* ------------------------------------------------------------------ */
    const selectRoadAtPoint = (event: MapMouseEvent) => {
      // --- Check public-service click first ---
      const psLayers = ['public-services-circle'].filter((id) => map.getLayer(id))
      if (psLayers.length > 0) {
        const psFeature = map.queryRenderedFeatures(event.point, { layers: psLayers })[0]
        if (psFeature) {
          const props = psFeature.properties ?? {}
          const serviceType = String(props.service_type ?? 'other') as keyof typeof PUBLIC_SERVICE_STYLE
          const serviceStyle = PUBLIC_SERVICE_STYLE[serviceType] ?? PUBLIC_SERVICE_STYLE.other
          const content = document.createElement('section')
          content.className = 'public-service-popup'
          const heading = document.createElement('strong')
          heading.textContent = String(props.name || serviceStyle.label)
          const badge = document.createElement('span')
          badge.style.background = serviceStyle.color
          badge.textContent = serviceStyle.label
          content.append(heading, badge)
          if (props.operator || props.address) {
            const details = document.createElement('dl')
            ;([['Operator', props.operator], ['Address', props.address]] as const).forEach(([label, value]) => {
              if (!value) return
              const row = document.createElement('div')
              const term = document.createElement('dt')
              const description = document.createElement('dd')
              term.textContent = label
              description.textContent = String(value)
              row.append(term, description)
              details.append(row)
            })
            content.append(details)
          }
          if (props.source_url) {
            const source = document.createElement('a')
            source.href = String(props.source_url)
            source.target = '_blank'
            source.rel = 'noreferrer'
            source.textContent = 'Open in OpenStreetMap'
            content.append(source)
          }
          const note = document.createElement('small')
          note.textContent = 'Independent OSM reference data. Verify with the responsible authority before operational use.'
          content.append(note)

          publicServicePopup?.remove()
          publicServicePopup = new Popup({ closeButton: true, maxWidth: '280px' })
            .setLngLat(event.lngLat)
            .setDOMContent(content)
            .addTo(map)
          return   // don't also trigger road selection
        }
      }

      // --- Road selection (original behaviour) ---
      const interactiveLayers = ['streetview-verified'].filter(
        (layerId) => map.getLayer(layerId),
      )
      if (interactiveLayers.length === 0) return

      const feature = map.queryRenderedFeatures(event.point, { layers: interactiveLayers })[0]
      const roadId = Number(feature?.properties?.road_id)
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
      const interactiveLayers = ['streetview-verified', 'public-services-circle'].filter(
        (layerId) => map.getLayer(layerId),
      )
      const hasHit =
        interactiveLayers.length > 0 &&
        map.queryRenderedFeatures(event.point, { layers: interactiveLayers }).length > 0
      map.getCanvas().style.cursor = hasHit ? 'pointer' : ''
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
      publicServicePopup?.remove()
      map.remove()
    }
  }, [])

  return (
    <section className="map-preview" aria-label="Street Visuals 360 study-area and road map">
      <div className="map-toolbar">
        <span>Study area and logical streets</span>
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
          <span><i className="legend-streetview-verified" aria-hidden="true" /> Street View available</span>
          <span><i className="legend-current-location" aria-hidden="true" /> Current Street View location</span>
          <span><i className="legend-govt-building" aria-hidden="true" style={{ background: '#1565c0' }} /> Govt Building</span>
          <span><i className="legend-bus-stop" aria-hidden="true" style={{ background: '#e65100' }} /> Bus Stop</span>
          <span><i className="legend-police" aria-hidden="true" style={{ background: '#2e7d32' }} /> Police Station</span>
          <span><i className="legend-post-office" aria-hidden="true" style={{ background: '#6a1b9a' }} /> Post Office</span>
        </div>
      </div>
    </section>
  )
}

export default StudyAreaMap
