import { useEffect, useState } from 'react'
import {
  fetchBuildingFootprintComparison,
  type BuildingFootprintComparison as FootprintComparison,
} from '../services/api'

type LoadState = 'loading' | 'ready' | 'error'

function percent(part: number, total: number): string {
  return total > 0 ? `${((part / total) * 100).toFixed(1)}%` : '—'
}

export default function BuildingFootprintComparison() {
  const [state, setState] = useState<LoadState>('loading')
  const [comparison, setComparison] = useState<FootprintComparison | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetchBuildingFootprintComparison(controller.signal)
      .then((result) => {
        setComparison(result)
        setState('ready')
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setState('error')
      })
    return () => controller.abort()
  }, [])

  return (
    <section className="solar-potential-dashboard footprint-comparison" aria-busy={state === 'loading'}>
      <header>
        <div>
          <strong>Building footprint comparison</strong>
          <span>Open Buildings vs OpenStreetMap · study area</span>
        </div>
      </header>
      <ul className="footprint-use-legend" aria-label="Map colours">
        {([
          ['open-buildings', 'Google Open Buildings', '#16a34a'],
          ['osm', 'OpenStreetMap buildings', '#f97316'],
          ['selected', 'Selected or filtered buildings', '#facc15'],
        ] as const).map(([key, label, color]) => (
          <li key={key}>
            <span
              aria-hidden="true"
              style={{
                display: 'inline-block', width: 12, height: 12, marginRight: 6,
                background: color, borderRadius: 2,
              }}
            />
            {label}
          </li>
        ))}
      </ul>
      {state === 'loading' &&  <p className="solar-potential-disclaimer">Loading footprint comparison…</p>}
      {state === 'error' && (
        <p className="solar-potential-disclaimer" role="alert">
          Building footprint comparison could not be loaded.
        </p>
      )}
      {state === 'ready' && comparison && (
        <>
          <div className="solar-potential-kpis">
            <div><span>Open Buildings footprints</span><strong>{comparison.open_buildings_total.toLocaleString()}</strong></div>
            <div><span>OSM footprints</span><strong>{comparison.osm_buildings_total.toLocaleString()}</strong></div>
            <div>
              <span>Open Buildings matched in OSM</span>
              <strong>
                {comparison.open_buildings_matched_to_osm.toLocaleString()}
                {' '}({percent(comparison.open_buildings_matched_to_osm, comparison.open_buildings_total)})
              </strong>
            </div>
            <div>
              <span>OSM matched in Open Buildings</span>
              <strong>
                {comparison.osm_buildings_matched_to_open_buildings.toLocaleString()}
                {' '}({percent(comparison.osm_buildings_matched_to_open_buildings, comparison.osm_buildings_total)})
              </strong>
            </div>
          </div>
          <div className="solar-potential-uses">
            <span>Only in Open Buildings <b>{comparison.open_buildings_not_in_osm.toLocaleString()}</b></span>
            <span>Only in OSM <b>{comparison.osm_buildings_not_in_open_buildings.toLocaleString()}</b></span>
            <span>
              Footprint area (OB / OSM){' '}
              <b>
                {Math.round(comparison.open_buildings_area_m2).toLocaleString()} /{' '}
                {Math.round(comparison.osm_buildings_area_m2).toLocaleString()} m²
              </b>
            </span>
          </div>
          <p className="solar-potential-disclaimer">
            {comparison.match_rule} Differences indicate footprints to verify, not confirmed missing or demolished
            buildings. This dataset contains footprints only, with no rooftop or solar-panel detections.
          </p>
          <small className="solar-potential-attribution">{comparison.attribution}</small>
        </>
      )}
    </section>
  )
}
