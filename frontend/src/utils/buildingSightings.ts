import type { BuildingObservation } from '../services/api'

const BUILDING_USE_STYLES: Record<string, { code: string; color: string }> = {
  residential: { code: 'RE', color: '#2563eb' },
  commercial: { code: 'CO', color: '#dc2626' },
  mixed_use: { code: 'MX', color: '#eab308' },
  industrial: { code: 'IN', color: '#b45309' },
  educational: { code: 'ED', color: '#0891b2' },
  government: { code: 'GV', color: '#475569' },
  institutional: { code: 'IT', color: '#0f766e' },
  religious: { code: 'RL', color: '#9333ea' },
  unknown: { code: '?', color: '#64748b' },
}

const MIXED_USE_MINIMUM_CONFIDENCE = 0.95

export type BuildingFloorFilter = 1 | 2 | 3 | 4 | '5+'

export function matchesBuildingFloorFilter(
  visibleFloors: number | null | undefined,
  filter: BuildingFloorFilter | null,
): boolean {
  if (filter === null) return visibleFloors != null && visibleFloors > 0
  if (filter === '5+') return visibleFloors != null && visibleFloors >= 5
  return visibleFloors === filter
}

export type BuildingAirConditionerDetection = {
  index: number
  confidence: number
  bboxPixels: { x1: number; y1: number; x2: number; y2: number }
}

export function buildingAirConditionerDetections(
  observation: BuildingObservation,
): BuildingAirConditionerDetection[] {
  const detections = observation.attributes.air_conditioners
  if (!Array.isArray(detections)) return []
  return detections.flatMap((candidate, index) => {
    if (!candidate || typeof candidate !== 'object') return []
    const record = candidate as Record<string, unknown>
    const confidence = record.confidence
    const pixels = record.bbox_pixels
    if (typeof confidence !== 'number' || !Number.isFinite(confidence)
      || confidence < 0 || confidence > 1 || !pixels || typeof pixels !== 'object') return []
    const box = pixels as Record<string, unknown>
    const values = [box.x1, box.y1, box.x2, box.y2]
    if (!values.every((value) => typeof value === 'number' && Number.isFinite(value))) return []
    const [x1, y1, x2, y2] = values as number[]
    if (x1 < 0 || y1 < 0 || x2 <= x1 || y2 <= y1) return []
    return [{ index, confidence, bboxPixels: { x1, y1, x2, y2 } }]
  })
}

export function buildingFloorMarkerColor(floors: number | null): string | null {
  if (floors === 1) return '#2563eb'
  if (floors === 2) return '#eab308'
  if (floors === 3) return '#16a34a'
  if (floors != null && floors > 3) return '#dc2626'
  return null
}

export function buildingPanoramaFloorCount(
  observations: BuildingObservation[],
): number | null {
  return [...observations]
    .filter((observation) => observation.visible_floors != null)
    .sort((first, second) => (
      (second.floor_confidence ?? -1) - (first.floor_confidence ?? -1)
      || second.confidence - first.confidence
      || first.observation_id - second.observation_id
    ))[0]?.visible_floors ?? null
}

export function buildingUseLabel(buildingUse: string): string {
  return buildingUse.replaceAll('_', ' ')
}

export function buildingUseCode(buildingUse: string): string {
  return BUILDING_USE_STYLES[buildingUse]?.code ?? BUILDING_USE_STYLES.unknown.code
}

export function buildingUseColor(buildingUse: string): string {
  return BUILDING_USE_STYLES[buildingUse]?.color ?? BUILDING_USE_STYLES.unknown.color
}

export function buildingSightingIdentifier(observationId: number): string {
  return `B-${observationId}`
}

function hasShopfrontEvidence(
  observation: BuildingObservation,
  includeAnySignage = false,
): boolean {
  const activity = observation.commercial_activity?.toLowerCase()
  if (activity === 'shopfront' || activity === 'restaurant') return true
  if (
    observation.frontage_type === 'ground_floor_shop'
    || observation.frontage_type === 'mixed'
  ) return true

  const indicators = observation.attributes.visible_indicators
  if (
    Array.isArray(indicators)
    && indicators.some((indicator) => (
      typeof indicator === 'string'
      && /\b(shop|shopfront|storefront|store|retail|restaurant|cafe|market)\b/i.test(indicator)
    ))
  ) return true

  const signage = observation.attributes.signage_text
  return typeof signage === 'string'
    && Boolean(signage.trim())
    && (includeAnySignage || /\b(shop|store|retail|restaurant|cafe|market)\b/i.test(signage))
}

export function buildingUseForDisplay(observation: BuildingObservation): string {
  if (
    observation.building_use === 'residential'
    && hasShopfrontEvidence(observation)
  ) return 'mixed_use'
  return observation.building_use
}

export type BuildingReviewGroup =
  | 'residential'
  | 'mixed_use'
  | 'commercial'
  | 'public_services'
  | 'industrial'
  | 'unclassified'

export const BUILDING_REVIEW_GROUPS: Array<{
  id: BuildingReviewGroup
  label: string
  characteristic: string
}> = [
  { id: 'residential', label: 'Residential', characteristic: 'group-residential' },
  { id: 'mixed_use', label: 'Mixed use', characteristic: 'group-mixed-use' },
  { id: 'commercial', label: 'Commercial frontage', characteristic: 'group-commercial' },
  { id: 'public_services', label: 'Public & community', characteristic: 'group-public' },
  { id: 'industrial', label: 'Industrial', characteristic: 'group-industrial' },
  { id: 'unclassified', label: 'Other / verify', characteristic: 'group-unclassified' },
]

export function buildingReviewGroup(observation: BuildingObservation): BuildingReviewGroup {
  const use = buildingUseForDisplay(observation)
  if (use === 'residential') return 'residential'
  if (use === 'mixed_use') return 'mixed_use'
  if (use === 'commercial' && matchesBuildingUseFilter(observation, 'commercial')) {
    return 'commercial'
  }
  if (['educational', 'government', 'institutional', 'religious'].includes(use)) {
    return 'public_services'
  }
  if (use === 'industrial') return 'industrial'
  return 'unclassified'
}

export function matchesBuildingUseFilter(
  observation: BuildingObservation,
  filter: 'residential' | 'mixed_use' | 'commercial',
): boolean {
  const displayUse = buildingUseForDisplay(observation)
  if (filter === 'residential') return displayUse === 'residential'
  if (filter === 'mixed_use') return displayUse === 'mixed_use'
  return observation.building_use === 'commercial'
    && hasShopfrontEvidence(observation, true)
}

export function matchesBuildingCharacteristic(
  observation: BuildingObservation,
  characteristic: string,
): boolean {
  switch (characteristic) {
    case 'group-residential':
      return buildingReviewGroup(observation) === 'residential'
    case 'group-mixed-use':
      return buildingReviewGroup(observation) === 'mixed_use'
    case 'group-commercial':
      return buildingReviewGroup(observation) === 'commercial'
    case 'group-public':
      return buildingReviewGroup(observation) === 'public_services'
    case 'group-industrial':
      return buildingReviewGroup(observation) === 'industrial'
    case 'group-unclassified':
      return buildingReviewGroup(observation) === 'unclassified'
    case 'building-usage':
      return matchesBuildingUseFilter(observation, 'residential')
    case 'mixed-use':
      return matchesBuildingUseFilter(observation, 'mixed_use')
        && observation.confidence >= MIXED_USE_MINIMUM_CONFIDENCE
        && observation.confidence <= 1
    case 'floors':
      return observation.visible_floors != null && observation.visible_floors > 0
    case 'air-conditioner': {
      return buildingAirConditionerDetections(observation).length > 0
    }
    case 'commercial':
      return matchesBuildingUseFilter(observation, 'commercial')
    case 'education':
      return observation.building_use === 'educational'
    case 'government-building':
      return observation.building_use === 'government'
    case 'industry':
      return observation.building_use === 'industrial'
    case 'religious-place':
      return observation.building_use === 'religious'
    case 'ocr':
      return Boolean(observation.attributes.signage_text)
    case 'confidence':
      return observation.confidence > 0
    default:
      return true
  }
}

export function filterBuildingObservations(
  observations: BuildingObservation[],
  characteristic: string,
): BuildingObservation[] {
  return observations.filter((observation) => (
    matchesBuildingCharacteristic(observation, characteristic)
  ))
}

export function buildingPanoramaKey(observation: BuildingObservation): string {
  return observation.panorama?.panorama_id
    ? `panorama:${observation.panorama.panorama_id}`
    : `observation:${observation.observation_id}`
}

export function scopeBuildingObservationsToStreet(
  observations: BuildingObservation[],
  streetId: string | null,
): BuildingObservation[] {
  return streetId == null
    ? observations
    : observations.filter((observation) => observation.street_id === streetId)
}

type ImageBox = {
  x1: number
  y1: number
  x2: number
  y2: number
  width: number
  height: number
}

function imageBox(observation: BuildingObservation): ImageBox | null {
  const region = observation.panorama?.bounding_region
  const pixels = region?.pixels
  const width = region?.image_width
  const height = region?.image_height
  if (
    !pixels || typeof pixels !== 'object'
    || typeof width !== 'number' || typeof height !== 'number'
    || width <= 0 || height <= 0
  ) return null
  const values = pixels as Record<string, unknown>
  const [x1, y1, x2, y2] = ['x1', 'y1', 'x2', 'y2'].map((key) => values[key])
  if (
    [x1, y1, x2, y2].some((value) => typeof value !== 'number')
    || !((x1 as number) < (x2 as number))
    || !((y1 as number) < (y2 as number))
  ) return null
  return {
    x1: x1 as number,
    y1: y1 as number,
    x2: x2 as number,
    y2: y2 as number,
    width,
    height,
  }
}

function overlap(firstStart: number, firstEnd: number, secondStart: number, secondEnd: number) {
  return Math.max(0, Math.min(firstEnd, secondEnd) - Math.max(firstStart, secondStart))
}

function boxArea(box: ImageBox) {
  return (box.x2 - box.x1) * (box.y2 - box.y1)
}

function sameViewFacade(first: ImageBox, second: ImageBox) {
  const intersection = overlap(first.x1, first.x2, second.x1, second.x2)
    * overlap(first.y1, first.y2, second.y1, second.y2)
  const union = boxArea(first) + boxArea(second) - intersection
  if (union > 0 && intersection / union >= 0.5) return true

  const horizontalOverlap = overlap(first.x1, first.x2, second.x1, second.x2)
  const narrowerWidth = Math.min(first.x2 - first.x1, second.x2 - second.x1)
  const verticalGap = Math.max(0, first.y1 - second.y2, second.y1 - first.y2)
  return narrowerWidth > 0
    && horizontalOverlap / narrowerWidth >= 0.7
    && verticalGap / Math.max(first.height, second.height) <= 0.01
}

function angularInterval(observation: BuildingObservation, box: ImageBox) {
  const heading = observation.panorama?.heading
  const fieldOfView = observation.panorama?.field_of_view
  if (typeof heading !== 'number' || typeof fieldOfView !== 'number') return null
  return {
    start: heading + ((box.x1 / box.width) - 0.5) * fieldOfView,
    end: heading + ((box.x2 / box.width) - 0.5) * fieldOfView,
  }
}

function adjacentViewFacade(
  firstObservation: BuildingObservation,
  first: ImageBox,
  secondObservation: BuildingObservation,
  second: ImageBox,
) {
  const firstInterval = angularInterval(firstObservation, first)
  const secondInterval = angularInterval(secondObservation, second)
  if (!firstInterval || !secondInterval) return false
  const firstVerticalStart = first.y1 / first.height
  const firstVerticalEnd = first.y2 / first.height
  const secondVerticalStart = second.y1 / second.height
  const secondVerticalEnd = second.y2 / second.height
  const verticalOverlap = overlap(
    firstVerticalStart, firstVerticalEnd, secondVerticalStart, secondVerticalEnd,
  )
  const shorterHeight = Math.min(
    firstVerticalEnd - firstVerticalStart,
    secondVerticalEnd - secondVerticalStart,
  )
  if (shorterHeight <= 0 || verticalOverlap / shorterHeight < 0.3) return false
  return [-360, 0, 360].some((shift) => {
    const shiftedStart = secondInterval.start + shift
    const shiftedEnd = secondInterval.end + shift
    const gap = Math.max(
      0,
      firstInterval.start - shiftedEnd,
      shiftedStart - firstInterval.end,
    )
    return gap <= 1.5
  })
}

function normalizedSignageText(observation: BuildingObservation): string {
  const signage = observation.attributes.signage_text
  if (typeof signage !== 'string') return ''
  return signage
    .normalize('NFKC')
    .toLocaleLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
}

function sameVisibleSign(first: BuildingObservation, second: BuildingObservation): boolean {
  if (first.building_use === 'religious' || second.building_use === 'religious') return false
  const firstSign = normalizedSignageText(first)
  return firstSign.length >= 4 && firstSign === normalizedSignageText(second)
}

function likelySameFacade(first: BuildingObservation, second: BuildingObservation) {
  if (
    !first.panorama?.panorama_id
    || first.panorama.panorama_id !== second.panorama?.panorama_id
  ) return false
  const firstBox = imageBox(first)
  const secondBox = imageBox(second)
  if (!firstBox || !secondBox) return false
  if (first.panorama.heading === second.panorama.heading) {
    return sameViewFacade(firstBox, secondBox)
  }
  return adjacentViewFacade(first, firstBox, second, secondBox)
}

function representativeScore(observation: BuildingObservation) {
  const box = imageBox(observation)
  return [
    normalizedSignageText(observation).length >= 4 ? 1 : 0,
    observation.building_use === 'unknown' ? 0 : 1,
    observation.confidence,
    box ? boxArea(box) / (box.width * box.height) : 0,
    -observation.observation_id,
  ]
}

function compareScores(first: number[], second: number[]) {
  for (let index = 0; index < first.length; index += 1) {
    if (first[index] !== second[index]) return first[index] - second[index]
  }
  return 0
}

export function deduplicateBuildingSightings(
  observations: BuildingObservation[],
): BuildingObservation[] {
  const parents = observations.map((_, index) => index)
  const find = (index: number): number => {
    if (parents[index] !== index) parents[index] = find(parents[index])
    return parents[index]
  }
  const join = (first: number, second: number) => {
    const firstRoot = find(first)
    const secondRoot = find(second)
    if (firstRoot !== secondRoot) parents[secondRoot] = firstRoot
  }
  const indicesByPanorama = new Map<string, number[]>()
  observations.forEach((observation, index) => {
    const panoramaId = observation.panorama?.panorama_id
    if (!panoramaId) return
    const indices = indicesByPanorama.get(panoramaId)
    if (indices) indices.push(index)
    else indicesByPanorama.set(panoramaId, [index])
  })
  for (const indices of indicesByPanorama.values()) {
    for (let first = 0; first < indices.length; first += 1) {
      for (let second = first + 1; second < indices.length; second += 1) {
        const firstIndex = indices[first]
        const secondIndex = indices[second]
        if (
          sameVisibleSign(observations[firstIndex], observations[secondIndex])
          || likelySameFacade(observations[firstIndex], observations[secondIndex])
        ) {
          join(firstIndex, secondIndex)
        }
      }
    }
  }
  const groups = new Map<number, BuildingObservation[]>()
  observations.forEach((observation, index) => {
    const root = find(index)
    groups.set(root, [...(groups.get(root) ?? []), observation])
  })
  return [...groups.values()].map((group) => group.reduce((best, observation) => (
    compareScores(representativeScore(observation), representativeScore(best)) > 0
      ? observation
      : best
  ))).sort((first, second) => first.observation_id - second.observation_id)
}
