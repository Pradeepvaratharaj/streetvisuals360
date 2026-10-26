import type { BuildingUseClass } from '../services/api'

export const FOOTPRINT_USE_STYLE: Record<BuildingUseClass, { color: string; label: string }> = {
  residential: { color: '#2563eb', label: 'Residential' },
  commercial: { color: '#f97316', label: 'Commercial' },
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

export function footprintInfoContent(properties: {
  use_class?: unknown
  footprint_id?: unknown
  observations?: unknown
  area_m2?: unknown
}): HTMLElement {
  const style = FOOTPRINT_USE_STYLE[properties.use_class as BuildingUseClass]
  const content = document.createElement('div')
  content.className = 'solar-potential-info-window'
  const heading = document.createElement('strong')
  heading.textContent = 'Building footprint'
  const details = document.createElement('dl')
  const rows: Array<[string, string]> = [
    ['Building use', style?.label ?? 'Unknown'],
    ['Street View sightings', String(properties.observations ?? 0)],
    ['Footprint area', typeof properties.area_m2 === 'number'
      ? `${properties.area_m2.toLocaleString()} m²`
      : 'Not available'],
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
  const note = document.createElement('p')
  note.textContent = 'Use is inferred from Street View AI sightings; footprints carry no use data.'
  content.append(heading, details, note)
  return content
}
