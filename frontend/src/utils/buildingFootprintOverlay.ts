import type { BuildingUseClass, BuildingUseFootprintOverlay, SolarPotentialMapBuilding } from '../services/api'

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
  mixed_use: { color: '#eab308', label: 'Residential + commercial' },
  other: { color: '#64748b', label: 'Other use' },
  unclassified: { color: '#94a3b8', label: 'Not classified (no Street View sighting)' },
}

export const FOOTPRINT_USE_COLOR_EXPRESSION = [
  'match',
  ['get', 'use_class'],
  'residential', FOOTPRINT_USE_STYLE.residential.color,
  'commercial', FOOTPRINT_USE_STYLE.commercial.color,
  'mixed_use', FOOTPRINT_USE_STYLE.mixed_use.color,
  'other', FOOTPRINT_USE_STYLE.other.color,
  FOOTPRINT_USE_STYLE.unclassified.color,
] as const

export function buildingUsePolygonIsVisible(
  useClass: BuildingUseClass,
  activeFilter: 'residential' | 'commercial' | 'mixed_use' | null,
): boolean {
  return activeFilter !== null && useClass === activeFilter
}

export type RooftopPopupSummary = {
  roofShape: string | null
  roofMaterial: string | null
  aiMaterialGuess: string | null
  modeledRoofShape?: 'flat' | 'sloped' | 'complex' | null
  modeledRoofPitchDegrees?: number | null
  solarStatus: 'visible' | 'not_visible' | 'uncertain' | 'not_analyzed' | 'coverage_unavailable' | null
  panelCount: number | null
  aiSuitability?: string | null
  aiEvidence?: string | null
  aiScreeningStatus?: string | null
  largeSolarStatus?: string | null
  largeSolarConfidence?: number | null
  largeSolarEvidence?: string | null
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

export function modeledRoofShapeFromSegments(
  segments: Array<{ area_m2: number; pitch_degrees?: number }>,
): { shape: 'flat' | 'sloped' | 'complex'; weightedPitchDegrees: number } | null {
  const valid = segments.filter((segment) => (
    Number.isFinite(segment.area_m2)
    && segment.area_m2 > 0
    && Number.isFinite(segment.pitch_degrees)
    && segment.pitch_degrees! >= 0
  ))
  const totalArea = valid.reduce((total, segment) => total + segment.area_m2, 0)
  if (totalArea <= 0) return null
  const flatArea = valid.reduce(
    (total, segment) => total + (segment.pitch_degrees! <= 7 ? segment.area_m2 : 0),
    0,
  )
  const slopedArea = valid.reduce(
    (total, segment) => total + (segment.pitch_degrees! >= 10 ? segment.area_m2 : 0),
    0,
  )
  const weightedPitchDegrees = valid.reduce(
    (total, segment) => total + segment.area_m2 * segment.pitch_degrees!,
    0,
  ) / totalArea
  const flatShare = flatArea / totalArea
  const slopedShare = slopedArea / totalArea
  const shape = flatShare >= 0.7
    ? 'flat'
    : slopedShare >= 0.7
      ? 'sloped'
      : flatShare >= 0.2 && slopedShare >= 0.2
        ? 'complex'
        : null
  return shape ? { shape, weightedPitchDegrees } : null
}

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

// Pilot results carry a canonical footprint id. Older results fall back to polygon/location matching.
export function matchSolarPotential(
  buildings: SolarPotentialMapBuilding[],
  ring: LatLngPoint[] | null,
  center: LatLngPoint | null,
  buildingId: string | null = null,
): SolarPotentialMapBuilding | null {
  if (!buildings.length) return null
  if (buildingId) {
    const exact = buildings.find((building) => building.id === buildingId)
    if (exact) return exact
  }
  if (ring && ring.length >= 3) {
    const inside = buildings.find((b) => pointInRing({ lat: b.latitude, lng: b.longitude }, ring))
    if (inside) return inside
  }
  if (!center) return null
  let best: SolarPotentialMapBuilding | null = null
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
  solar?: SolarPotentialMapBuilding | null,
  solarScanAvailable = false,
  includeSolarDetails = true,
): Array<[string, string]> {
  const humanType = summary?.roofShape && summary.roofShape !== 'unknown'
    ? `${summary.roofShape} (human-reviewed)`
    : null
  const modeledType = summary?.modeledRoofShape && summary.modeledRoofPitchDegrees != null
    ? `${summary.modeledRoofShape} (Google Solar API model; ${summary.modeledRoofPitchDegrees.toFixed(1)}° area-weighted pitch)`
    : null
  const material = summary?.roofMaterial && summary.roofMaterial !== 'unknown'
    ? `${summary.roofMaterial} (human-reviewed)`
    : summary?.aiMaterialGuess
      ? `${summary.aiMaterialGuess} (AI guess, Sentinel-2 ~10 m, low confidence)`
      : null
  const rows: Array<[string, string]> = [
    ['Rooftop type', humanType ?? modeledType ?? 'Not determined – needs human review (10 m imagery cannot show roof shape)'],
    ['Roof material', material ?? 'Not determined – needs human review'],
  ]
  if (summary?.aiScreeningStatus === 'extraction_failed') {
    rows.push(['Rooftop screening', 'Earth Engine crop extraction failed; not inferred'])
  } else if (summary?.aiScreeningStatus === 'inference_failed') {
    rows.push(['Rooftop screening', 'AI inference failed; no rooftop result saved'])
  }
  if (!includeSolarDetails) return rows
  rows.push(['Installed solar', summary?.solarStatus === 'visible'
    ? 'Solar is already installed (visible in reviewed imagery)'
    : summary?.solarStatus === 'not_visible'
      ? 'No solar panels visible in reviewed imagery'
      : summary?.solarStatus === 'uncertain'
        ? 'Uncertain – needs human verification'
        : summary?.solarStatus === 'coverage_unavailable'
          ? 'Coverage unavailable for installed-solar detection'
        : 'Not analyzed'])
  rows.push(['Large solar-array screen', summary?.largeSolarStatus === 'large_array_candidate'
    ? `Candidate detected${summary.largeSolarConfidence == null ? '' : ` (${Math.round(summary.largeSolarConfidence * 100)}% confidence)`} – needs verification`
    : summary?.largeSolarStatus === 'no_large_array_evidence'
      ? 'No large-array evidence at 10 m; small arrays are not observable'
      : summary?.largeSolarStatus === 'indeterminate'
        ? 'Indeterminate at 10 m'
        : 'Not analyzed'])
  if (summary?.largeSolarEvidence) rows.push(['Large-array evidence', summary.largeSolarEvidence])
  if (solar) {
    const hasModeledValues = solar.analysis_status === 'modeled'
      && solar.estimated_capacity_kw != null
      && solar.estimated_bimonthly_generation_units != null
      && solar.panels_count != null
    if (hasModeledValues) {
      rows.push(
        ['Solar potential', `${solar.estimated_capacity_kw!.toLocaleString()} kW modeled`],
        ['Est. bi-monthly generation', `${solar.estimated_bimonthly_generation_units!.toLocaleString()} units/2 months`],
        ['Panels modeled', String(solar.panels_count)],
      )
      if (solar.estimated_bimonthly_bill_savings_min_inr != null
        && solar.estimated_bimonthly_bill_savings_max_inr != null) {
        rows.push(['Indicative bi-monthly bill offset',
          `₹${solar.estimated_bimonthly_bill_savings_min_inr.toLocaleString()}–₹${solar.estimated_bimonthly_bill_savings_max_inr.toLocaleString()}`])
      }
    } else {
      rows.push(['Solar potential', solar.analysis_status === 'unavailable'
        ? 'Examined; Solar API coverage unavailable'
        : solar.analysis_status === 'api_error'
          ? 'Examined; Solar API request failed'
          : 'Examined; numeric potential values are not available'])
    }
    if (solar.roof_area_m2 > 0) {
      rows.push(['Usable roof area', `${solar.roof_area_m2.toLocaleString()} m² (${solar.roof_segment_count} segments)`])
    }
  } else {
    rows.push(['Solar potential', solarScanAvailable
      ? 'No solar potential result for this building'
      : 'Run the Solar potential scan to see modeled results'])
  }
  return rows
}

export function streetViewEvidenceLabel(observationId: unknown) {
  return typeof observationId === 'number' && Number.isInteger(observationId) && observationId > 0
    ? 'Opening saved building view'
    : 'Not available'
}

export function footprintInfoContent(properties: {
  use_class?: unknown
  source?: unknown
  status?: unknown
  footprint_id?: unknown
  observations?: unknown
  evidence_observation_id?: unknown
  visible_floors?: unknown
  area_m2?: unknown
}, popup?: {
  rooftopEnabled: boolean
  rooftopSummary?: RooftopPopupSummary
  solarPotential?: SolarPotentialMapBuilding | null
  solarScanAvailable?: boolean
  analysisMode?: 'rooftop' | 'solar-detection'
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
      ...rooftopSummaryRows(
        popup.rooftopSummary,
        popup.solarPotential,
        popup.solarScanAvailable,
        popup.analysisMode !== 'rooftop',
      ),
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
    ['Visible floors', typeof properties.visible_floors === 'number'
      ? String(properties.visible_floors)
      : 'Not available'],
    ['Street View sightings', sightings == null ? 'No matched observation' : String(sightings)],
    ['Street View evidence', streetViewEvidenceLabel(properties.evidence_observation_id)],
    ['Information source', 'Building Properties Intelligence'],
  ])

  const note = document.createElement('p')
  note.textContent = hasClassifiedUse
    ? 'Building use comes from Building Properties Intelligence and is based on saved Street View observations, not the footprint geometry.'
    : 'No Building Properties Intelligence use observation is matched to this footprint. The mapped footprint may not equal the exact rooftop boundary.'
  content.append(note)
  return content
}
