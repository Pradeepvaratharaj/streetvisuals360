import { useEffect, useRef, useState } from 'react'
import { detectionView, projectDetection } from '../services/detectionProjection'
import type { UrbanAssetInventoryDetail } from '../services/api'

export default function StreetViewDetectionOverlay({ panorama, detail }: {
  panorama: google.maps.StreetViewPanorama | null
  detail: UrbanAssetInventoryDetail
}) {
  const host = useRef<HTMLDivElement>(null)
  const [projection, setProjection] = useState<{ points: number[][]; width: number; height: number } | null>(null)
  const view = detectionView(detail)
  useEffect(() => {
    if (!panorama || !host.current) return
    const element = host.current
    let frame = 0
    const update = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const v = detectionView(detail), pov = panorama.getPov()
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
  return <div className="streetview-detection-overlay" ref={host}>
    {view && projection && projection.points.length >= 3 && (
      <svg width="100%" height="100%" viewBox={`0 0 ${projection.width} ${projection.height}`} aria-label={`Detected ${view.label}`}>
        <polygon points={projection.points.map(p=>p.join(',')).join(' ')} />
        <text x={Math.max(6, Math.min(...projection.points.map(p=>p[0])))}
          y={Math.max(18, Math.min(...projection.points.map(p=>p[1]))-6)}>{view.label}</text>
      </svg>
    )}
  </div>
}
