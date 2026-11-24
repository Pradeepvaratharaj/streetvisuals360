import type {
  BuildingObservation, InventoryGeometry, UrbanAssetInventoryItem, UrbanVisualResults,
} from '../services/api'

type Box = { x1: number; y1: number; x2: number; y2: number }
type Evidence = {
  longitude: number
  latitude: number
  heading: number
  pitch: number
  fieldOfView: number
  box: Box
}
type Sighting<T> = {
  value: T
  id: number
  kind: string
  confidence: number
  evidence: Evidence | null
}

function point(geometry: InventoryGeometry | null | undefined): [number, number] | null {
  if (geometry?.type !== 'Point' || !Array.isArray(geometry.coordinates)) return null
  const [longitude, latitude] = geometry.coordinates
  if (typeof longitude !== 'number' || typeof latitude !== 'number'
      || !Number.isFinite(longitude) || !Number.isFinite(latitude)
      || Math.abs(longitude) > 180 || Math.abs(latitude) > 90) return null
  return [longitude, latitude]
}

function normalizedBox(region: Record<string, unknown> | null | undefined): Box | null {
  const pixels = region?.pixels
  const width = region?.image_width
  const height = region?.image_height
  if (!pixels || typeof pixels !== 'object' || typeof width !== 'number'
      || typeof height !== 'number' || !Number.isFinite(width)
      || !Number.isFinite(height) || width <= 0 || height <= 0) return null
  const box = pixels as Record<string, unknown>
  const values = [box.x1, box.y1, box.x2, box.y2]
  if (!values.every((value) => typeof value === 'number' && Number.isFinite(value))) return null
  const [x1, y1, x2, y2] = values as number[]
  if (x1 < 0 || y1 < 0 || x1 >= x2 || y1 >= y2 || x2 > width || y2 > height) return null
  return { x1: x1 / width, y1: y1 / height, x2: x2 / width, y2: y2 / height }
}

function evidence(
  location: [number, number] | null, heading: number | null, pitch: number | null,
  fieldOfView: number | null, box: Box | null,
): Evidence | null {
  if (!location || !location.every(Number.isFinite)
      || Math.abs(location[0]) > 180 || Math.abs(location[1]) > 90
      || heading === null || pitch === null || fieldOfView === null || !box
      || ![heading, pitch, fieldOfView].every(Number.isFinite)
      || fieldOfView <= 0 || fieldOfView > 180) return null
  return { longitude: location[0], latitude: location[1], heading, pitch, fieldOfView, box }
}

function likelyDuplicate(first: Evidence, second: Evidence): boolean {
  const lat = (first.latitude + second.latitude) * Math.PI / 360
  const dx = (first.longitude - second.longitude) * 111320 * Math.cos(lat)
  const dy = (first.latitude - second.latitude) * 110540
  const delta = ((first.heading - second.heading) % 360 + 360) % 360
  const angle = Math.min(delta, 360 - delta)
  if (Math.hypot(dx, dy) > 5 || angle > 5
      || Math.abs(first.pitch - second.pitch) > 3
      || Math.abs(first.fieldOfView - second.fieldOfView) > 3) return false
  const a = first.box
  const b = second.box
  const intersection = Math.max(0, Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1))
    * Math.max(0, Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1))
  const union = (a.x2 - a.x1) * (a.y2 - a.y1)
    + (b.x2 - b.x1) * (b.y2 - b.y1) - intersection
  return union > 0 && intersection / union >= 0.65
}

function suppressLikelyDuplicates<T>(sightings: Sighting<T>[]): T[] {
  const maxLatitude = sightings.reduce<number | null>((max, item) => item.evidence
    ? Math.max(max ?? 0, Math.abs(item.evidence.latitude)) : max, null)
  if (maxLatitude === null) return sightings.map((item) => item.value)
  const longitudeScale = 111320 * Math.cos(maxLatitude * Math.PI / 180)
  const buckets = new Map<string, Sighting<T>[]>()
  const kept: Sighting<T>[] = []
  for (const item of [...sightings].sort((a, b) => b.confidence - a.confidence || a.id - b.id)) {
    const sample = item.evidence
    if (!sample || Math.abs(longitudeScale) < 1) {
      kept.push(item)
      continue
    }
    const x = Math.floor(sample.longitude * longitudeScale / 5)
    const y = Math.floor(sample.latitude * 110540 / 5)
    let duplicate = false
    for (let dx = -1; dx <= 1 && !duplicate; dx += 1) {
      for (let dy = -1; dy <= 1 && !duplicate; dy += 1) {
        const bucket = buckets.get(`${item.kind}:${x + dx}:${y + dy}`) ?? []
        duplicate = bucket.some((prior) => prior.evidence && likelyDuplicate(sample, prior.evidence))
      }
    }
    if (duplicate) continue
    kept.push(item)
    const key = `${item.kind}:${x}:${y}`
    const bucket = buckets.get(key) ?? []
    bucket.push(item)
    buckets.set(key, bucket)
  }
  const selected = new Set(kept)
  return sightings.filter((item) => selected.has(item)).map((item) => item.value)
}

function panoramaEvidence(item: BuildingObservation | UrbanAssetInventoryItem): Evidence | null {
  const panorama = item.panorama
  if (!panorama) return null
  return evidence(point(panorama.camera_location), panorama.heading, panorama.pitch,
    panorama.field_of_view, normalizedBox(panorama.bounding_region))
}

export function suppressLikelyDuplicateBuildings(items: BuildingObservation[]): BuildingObservation[] {
  return suppressLikelyDuplicates(items.map((item) => ({
    value: item, id: item.observation_id,
    kind: JSON.stringify([item.road_id, item.building_use, item.review_status, item.visible_floors,
      item.commercial_activity, item.building_condition, item.frontage_type, item.attributes]),
    confidence: item.confidence,
    evidence: item.review_status === 'human_verified' || item.review_status === 'human_rejected'
      ? null : panoramaEvidence(item),
  })))
}

export function suppressLikelyDuplicateUrbanAssets(items: UrbanAssetInventoryItem[]): UrbanAssetInventoryItem[] {
  return suppressLikelyDuplicates(items.map((item) => ({
    value: item, id: item.observation_id,
    kind: JSON.stringify([item.road_id, item.asset_type, item.review_status]),
    confidence: item.confidence,
    evidence: item.review_status === 'human_verified' || item.review_status === 'human_rejected'
      ? null : panoramaEvidence(item),
  })))
}

export function deduplicateUrbanAssetsBySavedImage(
  items: UrbanAssetInventoryItem[],
): UrbanAssetInventoryItem[] {
  const selected = new Map<string, UrbanAssetInventoryItem>()
  const ungrouped = new Set<number>()
  const reviewRank = (status: UrbanAssetInventoryItem['review_status']) => (
    status === 'human_verified' || status === 'human_rejected' ? 1 : 0
  )
  for (const item of items) {
    const panorama = item.panorama
    const values = [panorama?.heading, panorama?.pitch, panorama?.field_of_view]
    if (!panorama?.panorama_id || !values.every(
      (value) => typeof value === 'number' && Number.isFinite(value),
    )) {
      ungrouped.add(item.observation_id)
      continue
    }
    const key = JSON.stringify([
      panorama.panorama_id,
      panorama.heading,
      panorama.pitch,
      panorama.field_of_view,
    ])
    const current = selected.get(key)
    if (!current
      || reviewRank(item.review_status) > reviewRank(current.review_status)
      || (reviewRank(item.review_status) === reviewRank(current.review_status)
        && (item.confidence > current.confidence
          || (item.confidence === current.confidence
            && item.observation_id < current.observation_id)))) {
      selected.set(key, item)
    }
  }
  const kept = new Set([
    ...ungrouped,
    ...[...selected.values()].map((item) => item.observation_id),
  ])
  return items.filter((item) => kept.has(item.observation_id))
}

export function suppressLikelyDuplicateVisualFindings(results: UrbanVisualResults): UrbanVisualResults {
  const sightings = results.views.flatMap((view) => view.findings.map((finding) => {
    const [x1, y1, x2, y2] = finding.bbox_1000
    const box = finding.bbox_1000.length === 4
      ? normalizedBox({ pixels: { x1, y1, x2, y2 }, image_width: 1000, image_height: 1000 })
      : null
    return {
      value: finding, id: finding.observation_id,
      kind: JSON.stringify([view.road_id, finding.category, finding.feature, finding.status,
        finding.maintenance_status, finding.maintenance_notes, finding.recommendation,
        finding.status === 'visible' ? null : finding.description]),
      confidence: finding.confidence,
      evidence: evidence([view.longitude, view.latitude], view.heading, view.pitch, view.field_of_view, box),
    }
  }))
  const visible = new Set(suppressLikelyDuplicates(sightings).map((item) => item.observation_id))
  return {
    ...results,
    views: results.views.map((view) => ({
      ...view, findings: view.findings.filter((finding) => visible.has(finding.observation_id)),
    })),
  }
}
