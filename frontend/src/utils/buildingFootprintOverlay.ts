import type { BuildingUseClass, BuildingUseFootprintOverlay, SolarPotentialBuilding } from '../services/api'

export const INITIAL_SATELLITE_FOOTPRINT_SOURCES = {
  open_buildings: true,
  osm: true,
} as const

export function satelliteFootprintIsVisible(
  source: 'open_buildings' | 'osm',
  status: 'open_matched' | 'open_only' | 'osm_matched' | 'osm_only',
  enabled: { open_buildings: boolean; osm: boolean },
): boolean {
  if (source === 'open_buildings') return enabled.open_buildings
  return enabled.osm && status === 'osm_only'
}

export const FOOTPRINT_USE_STYLE: Record<BuildingUseClass, { color: string; label: string }> = {
  residential: { color: '#2563eb', label: 'Residential' },
  commercial: { color: '#dc2626', label: 'Commercial' },
  other: { color: '#8b5cf6', label: 'Other use' },
  unclassified: { color: '#94a3b8', label: 'Not classified (no Street View sighting)' },
}

export const FOOTPRINT_USE_COLOR_EXPRESSION = [
  'match',
  ['get', 'use_class'],
  'residential', FOOTPRINT_USE_STYLE.residential.color,
  'commercial', FOOTPRINT_USE_STYLE.commercial.color,
  'other', FOOTPRINT_USE_STYLE.other.color,
  FOOTPRINT_USE_STYLE.unclassified.color,
] as const

export function buildingUsePolygonIsVisible(
  useClass: BuildingUseClass,
  activeFilter: 'residential' | 'commercial' | null,
): boolean {
  return activeFilter !== null && useClass === activeFilter
}

export type RooftopPopupSummary = {
  roofShape: string | null
  roofMaterial: string | null
  aiMaterialGuess: string | null
  solarStatus: 'visible' | 'not_visible' | 'uncertain' | 'not_analyzed' | null
  panelCount: number | null
  aiSuitability?: string | null
  aiEvidence?: string | null
  screeningId?: string | null
}

export type BuildingUsePopupSummary = {
  useClass: BuildingUseClass
  observations: number
}

export function buildingUsePopupSummaries(
  overlay: BuildingUseFootprintOverlay | null,
): Record<string, BuildingUsePopupSummary> {
  if (!overlay) return {}
  return Object.fromEntries(overlay.features.map((feature) => [
    `${feature.properties.source}:${feature.properties.footprint_id}`,
    {
      useClass: feature.properties.use_class,
      observations: feature.properties.observations,
    },
  ]))
}

type LatLngPoint = { lat: number; lng: number }

function pointInRing(point: LatLngPoint, ring: LatLngPoint[]): boolean {
  let inside = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const a = ring[i]
    const b = ring[j]
    if ((a.lat > point.lat) !== (b.lat > point.lat)
      && point.lng < ((b.lng - a.lng) * (point.lat - a.lat)) / (b.lat - a.lat) + a.lng) {
      inside = !inside
    }
  }
  return inside
}

// Solar API results carry no footprint id, so match by location: inside the polygon, else nearest within 20 m.
export function matchSolarPotential(
  buildings: SolarPotentialBuilding[],
  ring: LatLngPoint[] | null,
  center: LatLngPoint | null,
): SolarPotentialBuilding | null {
  if (!buildings.length) return null
  if (ring && ring.length >= 3) {
    const inside = buildings.find((b) => pointInRing({ lat: b.latitude, lng: b.longitude }, ring))
    if (inside) return inside
  }
  if (!center) return null
  let best: SolarPotentialBuilding | null = null
  let bestMeters = 20
  buildings.forEach((b) => {
    const dLat = (b.latitude - center.lat) * 111_320
    const dLng = (b.longitude - center.lng) * 111_320 * Math.cos((center.lat * Math.PI) / 180)
    const meters = Math.hypot(dLat, dLng)
    if (meters < bestMeters) {
      best = b
      bestMeters = meters
    }
  })
  return best
}

export function rooftopSummaryRows(
  summary: RooftopPopupSummary | undefined,
  solar?: SolarPotentialBuilding | null,
  solarScanAvailable = false,
): Array<[string, string]> {
  const humanType = summary?.roofShape && summary.roofShape !== 'unknown'
    ? `${summary.roofShape} (human-reviewed)`
    : null
  const material = summary?.roofMaterial && summary.roofMaterial !== 'unknown'
    ? `${summary.roofMaterial} (human-reviewed)`
    : summary?.aiMaterialGuess
      ? `${summary.aiMaterialGuess} (AI guess, Sentinel-2 ~10 m, low confidence)`
      : null
  const rows: Array<[string, string]> = [
    ['Rooftop type', humanType ?? 'Not determined – needs human review (10 m imagery cannot show roof shape)'],
    ['Roof material', material ?? 'Not determined – needs human review'],
  ]
  if (solar) {
    rows.push(
      ['Solar potential', `${solar.estimated_capacity_kw.toLocaleString()} kW modeled`],
      ['Est. monthly generation', `${solar.estimated_monthly_generation_kwh.toLocaleString()} kWh/month`],
      ['Panels modeled', String(solar.panels_count)],
      ['Usable roof area', `${solar.roof_area_m2.toLocaleString()} m² (${solar.roof_segment_count} segments)`],
    )
  } else {
    rows.push(['Solar potential', solarScanAvailable
      ? 'No solar potential result for this building'
      : 'Run the Solar potential scan to see modeled results'])
  }
  return rows
}

export function footprintInfoContent(properties: {
  use_class?: unknown
  source?: unknown
  status?: unknown
  footprint_id?: unknown
  observations?: unknown
  area_m2?: unknown
}, popup?: {
  rooftopEnabled: boolean
  rooftopSummary?: RooftopPopupSummary
  solarPotential?: SolarPotentialBuilding | null
  solarScanAvailable?: boolean
  buildingUseSummary?: BuildingUsePopupSummary
}): HTMLElement {
  const content = document.createElement('div')
  content.className = 'solar-potential-info-window building-footprint-popup'
  const header = document.createElement('header')
  const headingGroup = document.createElement('div')
  const heading = document.createElement('strong')
  const subtitle = document.createElement('span')
  heading.textContent = popup?.rooftopEnabled ? 'Building Information' : 'Building footprint'
  subtitle.textContent = 'Mapped building information'
  headingGroup.append(heading)
  if (!popup?.rooftopEnabled) headingGroup.append(subtitle)
  header.append(headingGroup)
  const source = properties.source === 'osm' ? 'OpenStreetMap' : 'Google Open Buildings'
  const status = String(properties.status ?? '')
  const reconciliation = status.endsWith('_matched') ? 'Matched across sources' : 'Source only'
  const addSection = (title: string, rows: Array<[string, string]>) => {
    const section = document.createElement('section')
    const sectionHeading = document.createElement('h4')
    const details = document.createElement('dl')
    sectionHeading.textContent = title
    if (!title) sectionHeading.hidden = true
    rows.forEach(([label, value]) => {
      const row = document.createElement('div')
      const term = document.createElement('dt')
      const description = document.createElement('dd')
      term.textContent = label
      description.textContent = value
      row.append(term, description)
      details.append(row)
    })
    section.append(sectionHeading, details)
    content.append(section)
  }
  content.append(header)
  if (popup?.rooftopEnabled) {
    const useSummary = popup.buildingUseSummary
    const useClass = useSummary?.useClass ?? (properties.use_class as BuildingUseClass | undefined)
    addSection('', [
      ['Building ID', String(properties.footprint_id ?? 'Unknown')],
      ['Source', properties.source ? source : 'Not available'],
      ['Footprint area', typeof properties.area_m2 === 'number'
        ? `${properties.area_m2.toLocaleString()} m²`
        : 'Not available'],
      ['Building use', useClass && useClass !== 'unclassified'
        ? FOOTPRINT_USE_STYLE[useClass]?.label ?? 'Not available'
        : 'Not available'],
      ...rooftopSummaryRows(popup.rooftopSummary, popup.solarPotential, popup.solarScanAvailable),
    ])
    return content
  }
  addSection('Building information', [
    ['Building ID', String(properties.footprint_id ?? 'Unknown')],
    ['Dataset', properties.source ? source : 'Not available'],
    ['Footprint area', typeof properties.area_m2 === 'number'
      ? `${properties.area_m2.toLocaleString()} m²`
      : 'Not available'],
    ['Source match', properties.status ? reconciliation : 'Not evaluated'],
  ])

  const useSummary = popup?.buildingUseSummary
  const fallbackUseClass = properties.use_class as BuildingUseClass | undefined
  const useClass = useSummary?.useClass ?? fallbackUseClass
  const hasClassifiedUse = useClass != null && useClass !== 'unclassified'
  const sightings = useSummary?.observations ?? (
    typeof properties.observations === 'number' ? properties.observations : null
  )
  addSection('Building Properties Intelligence', [
    ['Building use', useClass ? FOOTPRINT_USE_STYLE[useClass]?.label ?? 'Unknown' : 'Not available'],
    ['Street View sightings', sightings == null ? 'No matched observation' : String(sightings)],
    ['Information source', 'Building Properties Intelligence'],
  ])

  const note = document.createElement('p')
  note.textContent = hasClassifiedUse
    ? 'Building use comes from Building Properties Intelligence and is based on saved Street View observations, not the footprint geometry.'
    : 'No Building Properties Intelligence use observation is matched to this footprint. The mapped footprint may not equal the exact rooftop boundary.'
  content.append(note)
  return content
}
