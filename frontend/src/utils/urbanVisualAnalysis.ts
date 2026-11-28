import type {
  StreetViewCoverageCollection,
  UrbanGapAsset,
  UrbanVisualCategory,
  UrbanVisualFinding,
  UrbanVisualMaintenanceStatus,
  UrbanVisualView,
} from '../services/api'

export type UrbanVisualEntry = { view: UrbanVisualView; finding: UrbanVisualFinding | null }
export type UrbanVisualMarker = {
  panoramaId: string
  latitude: number
  longitude: number
  color: 'green' | 'red'
  entries: UrbanVisualEntry[]
}

export type UrbanVisualMaintenanceUpdate = (
  entry: UrbanVisualEntry,
  status: UrbanVisualMaintenanceStatus,
  notes: string,
) => Promise<void>

export function urbanVisualMarkers(
  views: UrbanVisualView[], category: UrbanVisualCategory | null, gapAsset: UrbanGapAsset,
): UrbanVisualMarker[] {
  if (!category) return []
  const grouped = new Map<string, UrbanVisualMarker>()
  for (const view of views) {
    const entries: UrbanVisualEntry[] = category === 'road-condition'
      ? [
        ...(view.road.status === 'unknown' ? [] : [{ view, finding: null }]),
        ...view.findings.filter((finding) => finding.category === 'road_condition')
          .map((finding) => ({ view, finding })),
      ]
      : view.findings.filter((finding) => (
        (category === 'road' && finding.category === 'road_features')
        || (category === 'accessibility' && finding.category === 'accessibility')
        || (category === 'gap-analysis' && finding.category === 'infrastructure_gap' && finding.feature === gapAsset)
        || (category === 'infrastructure-condition' && finding.category === 'infrastructure_condition')
        || (category === 'maintenance'
          && finding.category === 'infrastructure_condition'
          && ['damaged', 'maintenance_required'].includes(finding.status))
      )).map((finding) => ({ view, finding }))
    if (!entries.length) continue
    const marker: UrbanVisualMarker = grouped.get(view.panorama_id) ?? {
      panoramaId: view.panorama_id, latitude: view.latitude, longitude: view.longitude,
      color: 'green' as const, entries: [],
    }
    marker.entries.push(...entries)
    if (entries.some(({ view: source, finding }) => (
      finding
        ? finding.category === 'infrastructure_condition'
          ? finding.maintenance_status !== 'rectified'
          : finding.status !== 'visible'
        : source.road.status === 'damaged'
    ))) marker.color = 'red'
    grouped.set(view.panorama_id, marker)
  }
  const markers = [...grouped.values()]
  if (category === 'gap-analysis') {
    for (const marker of markers) {
      if (marker.entries.some(({ finding }) => finding?.status === 'suggestion')) {
        marker.color = 'red'
      } else if (marker.entries.some(({ finding }) => finding?.status === 'visible')) {
        marker.color = 'green'
      }
    }
  }
  return markers
}

export type UrbanVisualRoadSegment = {
  marker: UrbanVisualMarker
  coordinates: [number, number][]
}

export function coverageLines(geometry: StreetViewCoverageCollection['features'][number]['geometry']): number[][][] {
  return geometry.type === 'LineString' ? [geometry.coordinates] : geometry.coordinates
}

export function urbanVisualRoadSegments(
  markers: UrbanVisualMarker[], coverage: StreetViewCoverageCollection['features'],
): UrbanVisualRoadSegment[] {
  const segments: UrbanVisualRoadSegment[] = []
  const visibleMarkers = markers.filter((marker) => (
    marker.color === 'red'
    || marker.entries.some(({ finding }) => (
      finding?.category === 'accessibility' && finding.status === 'visible'
    ))
    || marker.entries.length > 0 && marker.entries.every(
      ({ finding }) => finding?.category === 'infrastructure_condition'
        && finding.maintenance_status === 'rectified',
    )
  )).sort((a, b) => Number(a.color === 'red') - Number(b.color === 'red'))
  for (const marker of visibleMarkers) {
    const roadIds = new Set(marker.entries.map(({ view }) => view.road_id).filter((id) => id !== null))
    const latScale = 110540
    const lngScale = 111320 * Math.cos(marker.latitude * Math.PI / 180)
    let best: { coordinates: number[][]; lengths: number[]; position: number; distance: number } | null = null
    for (const feature of coverage) {
      if (feature.properties.availability !== 'available' || !roadIds.has(feature.properties.road_id)) continue
      for (const coordinates of coverageLines(feature.geometry)) {
        const lengths = [0]
        for (let i = 1; i < coordinates.length; i += 1) {
          const a = coordinates[i - 1]
          const b = coordinates[i]
          const dx = (b[0] - a[0]) * lngScale
          const dy = (b[1] - a[1]) * latScale
          const length = Math.hypot(dx, dy)
          const previous = lengths[i - 1]
          lengths.push(previous + length)
          if (!length) continue
          const x = (marker.longitude - a[0]) * lngScale
          const y = (marker.latitude - a[1]) * latScale
          const t = Math.max(0, Math.min(1, (x * dx + y * dy) / (length * length)))
          const distance = Math.hypot(x - t * dx, y - t * dy)
          if (!best || distance < best.distance) {
            best = { coordinates, lengths, position: previous + t * length, distance }
          }
        }
      }
    }
    if (!best || best.distance > 30) continue
    const total = best.lengths[best.lengths.length - 1]
    const start = Math.max(0, Math.min(best.position - 2.5, total - 5))
    const end = Math.min(total, start + 5)
    if (end <= start) continue
    const clipped: [number, number][] = []
    for (let i = 1; i < best.coordinates.length; i += 1) {
      const lo = best.lengths[i - 1]
      const hi = best.lengths[i]
      if (hi <= lo || hi < start || lo > end) continue
      const a = best.coordinates[i - 1]
      const b = best.coordinates[i]
      for (const at of [Math.max(start, lo), Math.min(end, hi)]) {
        const t = (at - lo) / (hi - lo)
        const point: [number, number] = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
        const previous = clipped[clipped.length - 1]
        if (!previous || previous[0] !== point[0] || previous[1] !== point[1]) clipped.push(point)
      }
    }
    if (clipped.length >= 2) segments.push({ marker, coordinates: clipped })
  }
  return segments
}

export function urbanVisualPopup(
  marker: UrbanVisualMarker, onOpen: (entry: UrbanVisualEntry) => void,
  onMaintenanceUpdate?: UrbanVisualMaintenanceUpdate,
): HTMLElement {
  const container = document.createElement('div')
  const heading = document.createElement('strong')
  heading.textContent = 'Camera-based visual evidence'
  container.appendChild(heading)
  const note = document.createElement('p')
  note.textContent = 'Location is the camera, not a surveyed asset or defect. Highlighted coverage sections are approximate and up to five metres long, not measured issue extents. Results require review. The current panorama may differ from the analyzed image.'
  container.appendChild(note)
  for (const entry of marker.entries) {
    const line = document.createElement('p')
    const finding = entry.finding
    const label = finding
      ? `${finding.feature.replaceAll('_', ' ')}: ${finding.status === 'not_visible' ? 'not visible in this image (not confirmed absent)' : finding.status}`
      : `Road surface: ${entry.view.road.status}; material: ${entry.view.road.material.replaceAll('_', ' ')}`
    line.textContent = `${label}. ${finding?.description ?? entry.view.road.evidence}`
    if (finding?.recommendation) line.textContent += ` Suggestion: ${finding.recommendation}`
    if (finding?.category === 'infrastructure_condition') {
      line.textContent += ` Maintenance status: ${(finding.maintenance_status ?? 'open').replaceAll('_', ' ')}.`
      if (finding.maintenance_notes) line.textContent += ` Notes: ${finding.maintenance_notes}`
    }
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = 'Open Street View evidence'
    button.addEventListener('click', () => onOpen(entry))
    line.appendChild(document.createElement('br'))
    line.appendChild(button)
    container.appendChild(line)
    if (finding?.category === 'infrastructure_condition' && onMaintenanceUpdate) {
      const controls = document.createElement('div')
      const status = document.createElement('select')
      status.setAttribute('aria-label', 'Maintenance status')
      for (const [value, label] of [
        ['open', 'Open'],
        ['in_progress', 'In progress'],
        ['rectified', 'Rectified'],
      ] as const) {
        const option = document.createElement('option')
        option.value = value
        option.textContent = label
        option.selected = (finding.maintenance_status ?? 'open') === value
        status.appendChild(option)
      }
      const notes = document.createElement('textarea')
      notes.setAttribute('aria-label', 'Maintenance notes')
      notes.maxLength = 1000
      notes.value = finding.maintenance_notes ?? ''
      notes.placeholder = 'Optional rectification or follow-up notes'
      const save = document.createElement('button')
      save.type = 'button'
      save.textContent = 'Save maintenance update'
      const feedback = document.createElement('span')
      feedback.setAttribute('role', 'status')
      save.addEventListener('click', () => {
        const selectedStatus = status.value
        if (
          selectedStatus !== 'open'
          && selectedStatus !== 'in_progress'
          && selectedStatus !== 'rectified'
        ) {
          feedback.textContent = 'Select a valid maintenance status.'
          return
        }
        save.disabled = true
        feedback.textContent = 'Saving…'
        void onMaintenanceUpdate(entry, selectedStatus, notes.value).then(() => {
          feedback.textContent = 'Maintenance update saved.'
          save.disabled = false
        }).catch((error: unknown) => {
          save.disabled = false
          feedback.textContent = error instanceof Error
            ? error.message
            : 'Maintenance update could not be saved.'
        })
      })
      controls.append(status, notes, save, feedback)
      container.appendChild(controls)
    }
  }
  return container
}

export function primaryUrbanVisualEntry(marker: UrbanVisualMarker): UrbanVisualEntry | null {
  return [...marker.entries].sort((first, second) => {
    const firstPriority = first.finding && first.finding.status !== 'visible' ? 1 : 0
    const secondPriority = second.finding && second.finding.status !== 'visible' ? 1 : 0
    return secondPriority - firstPriority
      || (second.finding?.confidence ?? 0) - (first.finding?.confidence ?? 0)
  })[0] ?? null
}
