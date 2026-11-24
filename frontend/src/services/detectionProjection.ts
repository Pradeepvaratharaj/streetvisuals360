import type { BuildingObservation, UrbanAssetInventoryItem } from './api'
import {
  buildingAirConditionerDetections,
} from '../utils/buildingSightings'

export type DetectionView = {
  panoramaId: string; heading: number; pitch: number; fov: number
  width: number; height: number; box: number[]; label: string
}

export type DetectionFocusPov = { heading: number; pitch: number }

export function detectionView(
  detail: UrbanAssetInventoryItem | BuildingObservation | null,
): DetectionView | null {
  const p = detail?.panorama
  const b = p?.bounding_region
  if (!detail || !p || !b || b.coordinate_space !== 'image') return null
  const width = b.image_width, height = b.image_height
  const pixels = b.pixels as Record<string, unknown> | undefined
  const box = Array.isArray(pixels) ? pixels : pixels ? [pixels.x1, pixels.y1, pixels.x2, pixels.y2] : []
  const values = [width, height, p.heading, p.pitch, p.field_of_view, ...box]
  if (box.length !== 4 || values.some(v => typeof v !== 'number' || !Number.isFinite(v))) return null
  const w = width as number, h = height as number, coords = box as number[]
  if (w <= 0 || h <= 0 || p.field_of_view! <= 0 || p.field_of_view! >= 180
    || Math.abs(p.pitch!) > 90 || coords[0] < 0 || coords[1] < 0
    || coords[2] > w || coords[3] > h || coords[2] <= coords[0] || coords[3] <= coords[1]) return null
  const label = 'asset_type' in detail
    ? detail.asset_type.replaceAll('_', ' ')
    : `B-${detail.observation_id} · ${detail.building_use.replaceAll('_', ' ')}`
  return { panoramaId: p.panorama_id, heading: p.heading!, pitch: p.pitch!, fov: p.field_of_view!,
    width: w, height: h, box: coords,
    label: `${label} · ${Math.round(detail.confidence * 100)}%` }
}

export function buildingAirConditionerDetectionView(
  observation: BuildingObservation | null,
  detectionIndex: number | null,
): DetectionView | null {
  if (!observation || detectionIndex == null) return null
  const detection = buildingAirConditionerDetections(observation).find(
    (item) => item.index === detectionIndex,
  )
  const panorama = observation.panorama
  const width = observation.attributes.image_width
  const height = observation.attributes.image_height
  if (!detection || !panorama || typeof width !== 'number' || typeof height !== 'number'
    || !Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0
    || panorama.heading == null || panorama.pitch == null || panorama.field_of_view == null
    || ![panorama.heading, panorama.pitch, panorama.field_of_view].every(Number.isFinite)
    || panorama.field_of_view <= 0 || panorama.field_of_view >= 180) return null
  const { x1, y1, x2, y2 } = detection.bboxPixels
  if (x2 > width || y2 > height) return null
  return {
    panoramaId: panorama.panorama_id,
    heading: panorama.heading,
    pitch: panorama.pitch,
    fov: panorama.field_of_view,
    width,
    height,
    box: [x1, y1, x2, y2],
    label: `AC condensing unit · ${Math.round(detection.confidence * 100)}%`,
  }
}

export function detectionFocusPov(view: DetectionView): DetectionFocusPov {
  const [x1, y1, x2, y2] = view.box
  const centerX = (x1 + x2) / 2
  const centerY = (y1 + y2) / 2
  const focal = view.width / (2 * Math.tan(radians(view.fov / 2)))
  const headingOffset = Math.atan((centerX - view.width / 2) / focal) * 180 / Math.PI
  const pitchOffset = Math.atan((view.height / 2 - centerY) / focal) * 180 / Math.PI
  return {
    heading: (view.heading + headingOffset + 360) % 360,
    pitch: Math.max(-90, Math.min(90, view.pitch + pitchOffset)),
  }
}

const radians = (angle: number) => angle * Math.PI / 180
function basis(heading: number, pitch: number) {
  const h = radians(heading), p = radians(pitch)
  return [[Math.sin(h) * Math.cos(p), Math.sin(p), Math.cos(h) * Math.cos(p)],
    [Math.cos(h), 0, -Math.sin(h)],
    [-Math.sin(h) * Math.sin(p), Math.cos(p), -Math.cos(h) * Math.sin(p)]]
}
const dot = (a: number[], b: number[]) => a.reduce((sum, v, i) => sum + v * b[i], 0)

// Reproject source-image rays into the current perspective camera. Clip before
// division so boxes crossing the viewer's near plane cannot cover the screen.
export function projectDetection(view: DetectionView, heading: number, pitch: number,
  zoom: number, width: number, height: number): number[][] {
  if (![heading, pitch, zoom, width, height].every(Number.isFinite) || width <= 0 || height <= 0) return []
  const source = basis(view.heading, view.pitch), target = basis(heading, pitch)
  const focal = view.width / (2 * Math.tan(radians(view.fov / 2)))
  const [x1, y1, x2, y2] = view.box
  let polygon = [[x1,y1],[x2,y1],[x2,y2],[x1,y2]].map(([x,y]) => {
    const ray = source[0].map((v,i) => v + source[1][i] * (x-view.width/2)/focal + source[2][i] * (view.height/2-y)/focal)
    return [dot(ray,target[1]),dot(ray,target[2]),dot(ray,target[0])]
  })
  const halfFov = radians(Math.min(179, 180 / 2 ** zoom) / 2)
  const tx = Math.tan(halfFov), ty = tx * height / width
  for (const plane of [(v:number[])=>v[2]-0.0001, (v:number[])=>v[2]*tx+v[0],
    (v:number[])=>v[2]*tx-v[0], (v:number[])=>v[2]*ty+v[1], (v:number[])=>v[2]*ty-v[1]]) {
    const input = polygon; polygon = []
    input.forEach((a,i) => {
      const b = input[(i+1)%input.length], da = plane(a), db = plane(b)
      if (da >= 0) polygon.push(a)
      if ((da >= 0) !== (db >= 0)) polygon.push(a.map((v,j)=>v+(b[j]-v)*da/(da-db)))
    })
  }
  return polygon.map(([x,y,z])=>[width/2+x/z*width/(2*tx),height/2-y/z*width/(2*tx)])
}
