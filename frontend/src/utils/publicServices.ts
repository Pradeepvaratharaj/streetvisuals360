import type {
  PublicServiceCollection,
  PublicServiceFeature,
  PublicServiceType,
  StudyAreaCollection,
} from '../services/api'

export const PUBLIC_SERVICE_STYLE: Record<PublicServiceType, {
  color: string
  label: string
  marker: string
}> = {
  government_building: { color: '#1d4ed8', label: 'Government building', marker: 'G' },
  bus_stop: { color: '#ea580c', label: 'Bus stop / station', marker: 'B' },
  police_station: { color: '#166534', label: 'Police station', marker: 'P' },
  fire_station: { color: '#dc2626', label: 'Fire station', marker: 'F' },
  post_office: { color: '#7e22ce', label: 'Post office', marker: 'PO' },
  healthcare: { color: '#be123c', label: 'Hospital', marker: 'H' },
  education: { color: '#0369a1', label: 'Education facility', marker: 'E' },
  library: { color: '#6d28d9', label: 'Library', marker: 'L' },
  community_service: { color: '#0f766e', label: 'Community service', marker: 'C' },
  other: { color: '#475569', label: 'Public service', marker: 'S' },
}

function pointInRing(point: [number, number], ring: number[][]): boolean {
  let inside = false
  for (let current = 0, previous = ring.length - 1; current < ring.length; previous = current++) {
    const [currentX, currentY] = ring[current] ?? []
    const [previousX, previousY] = ring[previous] ?? []
    if (![currentX, currentY, previousX, previousY].every(Number.isFinite)) continue
    const intersects = (currentY > point[1]) !== (previousY > point[1])
      && point[0] < (previousX - currentX) * (point[1] - currentY)
        / (previousY - currentY) + currentX
    if (intersects) inside = !inside
  }
  return inside
}

function pointInMultiPolygon(point: [number, number], coordinates: number[][][][]): boolean {
  return coordinates.some((polygon) => {
    const [outer, ...holes] = polygon
    return Boolean(outer && pointInRing(point, outer) && !holes.some((ring) => pointInRing(point, ring)))
  })
}

export function publicServicesWithinStudyArea(
  collection: PublicServiceCollection,
  studyArea: StudyAreaCollection | null,
): PublicServiceCollection {
  if (!studyArea) return { ...collection, features: [] }
  return {
    ...collection,
    features: collection.features.filter((feature) => studyArea.features.some((area) => (
      pointInMultiPolygon(feature.geometry.coordinates, area.geometry.coordinates)
    ))),
  }
}

export function publicServicePopupContent(feature: PublicServiceFeature): HTMLElement {
  const { properties } = feature
  const style = PUBLIC_SERVICE_STYLE[properties.service_type] ?? PUBLIC_SERVICE_STYLE.other
  const root = document.createElement('section')
  root.className = 'public-service-popup'
  const heading = document.createElement('strong')
  heading.textContent = properties.name || style.label
  const badge = document.createElement('span')
  badge.style.background = style.color
  badge.textContent = style.label
  root.append(heading, badge)

  const rows: Array<[string, string | null]> = [
    ['Operator', properties.operator],
    ['Operator type', properties.operator_type],
    ['Ownership', properties.ownership],
    ['Government function', properties.government],
    ['Address', properties.address],
    ['Routes', properties.route_ref],
    ['Opening hours', properties.opening_hours],
    ['Wheelchair access', properties.wheelchair],
  ]
  const details = document.createElement('dl')
  rows.forEach(([label, value]) => {
    if (!value) return
    const row = document.createElement('div')
    const term = document.createElement('dt')
    const description = document.createElement('dd')
    term.textContent = label
    description.textContent = value
    row.append(term, description)
    details.append(row)
  })
  if (details.children.length) root.append(details)

  const source = document.createElement('a')
  source.href = properties.source_url
  source.target = '_blank'
  source.rel = 'noreferrer'
  source.textContent = 'Open in OpenStreetMap'
  const note = document.createElement('small')
  note.textContent = 'Independent OSM reference data. Verify with the responsible authority before operational use.'
  root.append(source, note)
  return root
}
