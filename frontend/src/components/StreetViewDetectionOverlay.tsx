import { useEffect, useRef, useState } from 'react'
import { detectionView, projectDetection, type DetectionView } from '../services/detectionProjection'
import type { BuildingObservation, UrbanAssetInventoryItem } from '../services/api'
import {
  buildingSightingIdentifier,
  buildingUseCode,
  buildingUseColor,
} from '../utils/buildingSightings'

export default function StreetViewDetectionOverlay({ panorama, detail, selected = false }: {
  panorama: google.maps.StreetViewPanorama | null
  detail: UrbanAssetInventoryItem | BuildingObservation | DetectionView
  selected?: boolean
}) {
  const host = useRef<HTMLDivElement>(null)
  const [projection, setProjection] = useState<{ points: number[][]; width: number; height: number } | null>(null)
  const view = 'panoramaId' in detail ? detail : detectionView(detail)
  useEffect(() => {
    if (!panorama || !host.current) return
    const element = host.current
    let frame = 0
    const update = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const v = 'panoramaId' in detail ? detail : detectionView(detail), pov = panorama.getPov()
        const { width, height } = element.getBoundingClientRect()
        const points = v && panorama.getPano() === v.panoramaId && panorama.getVisible() && panorama.getStatus() === 'OK'
          ? projectDetection(v, pov.heading, pov.pitch, panorama.getZoom(), width, height) : []
        setProjection({ points, width, height })
      })
    }
    const listeners = ['pov_changed','zoom_changed','pano_changed','visible_changed','status_changed'].map(event=>panorama.addListener(event,update))
    const observer = new ResizeObserver(() => {
      google.maps.event.trigger(panorama, 'resize')
      update()
    })
    observer.observe(element)
    update()
    return () => { cancelAnimationFrame(frame); observer.disconnect(); listeners.forEach(listener=>listener.remove()) }
  }, [panorama, detail])
  const building = 'building_use' in detail ? detail : null
  const projectedX = projection?.points.map((point) => point[0]) ?? []
  const projectedY = projection?.points.map((point) => point[1]) ?? []
  const markerX = projectedX.length > 0
    ? (Math.min(...projectedX) + Math.max(...projectedX)) / 2
    : 0
  const markerY = projectedY.length > 0 ? Math.max(...projectedY) : 0
  return <div className="streetview-detection-overlay" ref={host}>
    {view && projection && projection.points.length >= 3 && (
      <svg
        width="100%"
        height="100%"
        viewBox={`0 0 ${projection.width} ${projection.height}`}
        aria-label={`Detected ${view.label}`}
      >
        <polygon
          className={building ? 'streetview-building-region' : undefined}
          points={projection.points.map(p=>p.join(',')).join(' ')}
        />
        {building ? (
          <g
            className={`streetview-building-pin${selected ? ' is-selected' : ''}`}
            transform={`translate(${markerX} ${markerY})`}
          >
            <title>{view.label}</title>
            <path
              d="M0 0C-4-8-15-17-15-29A15 15 0 1 1 15-29C15-17 4-8 0 0Z"
              fill={buildingUseColor(building.building_use)}
            />
            <circle cx="0" cy="-29" r="6" />
            <text x="0" y="-26" textAnchor="middle">
              {buildingUseCode(building.building_use)}
            </text>
            <text className="streetview-building-pin__identifier" x="0" y="-50" textAnchor="middle">
              {buildingSightingIdentifier(building.observation_id)}
            </text>
          </g>
        ) : (
          <text x={Math.max(6, Math.min(...projection.points.map(p=>p[0])))}
            y={Math.max(18, Math.min(...projection.points.map(p=>p[1]))-6)}>{view.label}</text>
        )}
      </svg>
    )}
  </div>
}
