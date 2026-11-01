import { useEffect, useMemo, useState } from 'react'
import {
  fetchCoarseScreening,
  saveRooftopReview,
  saveSolarReview,
  type CoarseScreeningResponse,
  type RooftopBuilding,
  type RooftopMaterial,
  type RooftopShape,
  type RooftopStatistics,
  type SatelliteReviewStatus,
  type SolarObservationStatus,
} from '../services/api'

type Props = {
  mode: 'rooftop' | 'solar-detection'
  buildings: RooftopBuilding[]
  statistics: RooftopStatistics | null
  state: 'idle' | 'loading' | 'ready' | 'error'
  selectedBuilding: RooftopBuilding | null
  onBuildingSelect: (buildingId: string) => void
  onBuildingsHighlight: (buildingIds: string[]) => void
  onReviewSaved: (building: RooftopBuilding) => void
  onStreetSelect: (streetId: string) => void
}

const today = () => new Date().toISOString().slice(0, 10)

function percent(value: number, total: number): number {
  return total > 0 ? Math.max(2, (value / total) * 100) : 0
}

export default function RooftopSolarReview({
  mode,
  buildings,
  statistics,
  state,
  selectedBuilding,
  onBuildingSelect,
  onBuildingsHighlight,
  onReviewSaved,
  onStreetSelect,
}: Props) {
  const roof = selectedBuilding?.rooftop_observation
  const solar = selectedBuilding?.solar_observation
  const [roofShape, setRoofShape] = useState<RooftopShape>(roof?.roof_shape ?? 'unknown')
  const [roofMaterial, setRoofMaterial] = useState<RooftopMaterial>(roof?.roof_material ?? 'unknown')
  const [roofStatus, setRoofStatus] = useState<SatelliteReviewStatus>(roof?.review_status ?? 'reviewed')
  const [solarStatus, setSolarStatus] = useState<SolarObservationStatus>(solar?.solar_status ?? 'not_analyzed')
  const [panelCount, setPanelCount] = useState(solar?.approximate_panel_count?.toString() ?? '')
  const [coverage, setCoverage] = useState(solar?.approximate_coverage_percent?.toString() ?? '')
  const [reviewStatus, setReviewStatus] = useState<SatelliteReviewStatus>(solar?.review_status ?? 'reviewed')
  const [confidence, setConfidence] = useState((roof?.confidence ?? solar?.confidence)?.toString() ?? '')
  const [notes, setNotes] = useState(roof?.notes ?? solar?.notes ?? '')
  const [observationDate, setObservationDate] = useState(roof?.observation_date ?? solar?.observation_date ?? today())
  const [imageryDate, setImageryDate] = useState(solar?.imagery_acquisition_date ?? '')
  const [saving, setSaving] = useState<'roof' | 'solar' | null>(null)
  const [message, setMessage] = useState('')
  const [screening, setScreening] = useState<CoarseScreeningResponse | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetchCoarseScreening(controller.signal).then(setScreening).catch(() => setScreening(null))
    return () => controller.abort()
  }, [])

  const selectedScreening = screening?.items.find(
    (item) => item.building_id === selectedBuilding?.building_id,
  )
  const selectScreened = (buildingId: string) => {
    onBuildingsHighlight([buildingId])
    onBuildingSelect(buildingId)
  }
  const reviewedBuildings = useMemo(
    () => buildings.filter((building) => (
      mode === 'rooftop' ? building.rooftop_observation : building.solar_observation
    )),
    [buildings, mode],
  )

  const highlight = (predicate: (building: RooftopBuilding) => boolean) => {
    const matches = buildings.filter(predicate)
    onBuildingsHighlight(matches.map((building) => building.building_id))
    if (matches[0]) onBuildingSelect(matches[0].building_id)
  }

  const saveRoof = async () => {
    if (!selectedBuilding) return
    setSaving('roof')
    setMessage('')
    try {
      const result = await saveRooftopReview(selectedBuilding.building_id, {
        roof_shape: roofShape,
        roof_material: roofMaterial,
        review_status: roofStatus,
        confidence: confidence === '' ? null : Number(confidence),
        notes: notes.trim() || null,
        observation_date: observationDate,
      })
      onReviewSaved(result)
      setMessage('Rooftop review saved with human-review provenance.')
    } catch {
      setMessage('Rooftop review could not be saved.')
    } finally {
      setSaving(null)
    }
  }

  const saveSolar = async () => {
    if (!selectedBuilding) return
    setSaving('solar')
    setMessage('')
    try {
      const mayEstimate = solarStatus === 'visible' || solarStatus === 'uncertain'
      const result = await saveSolarReview(selectedBuilding.building_id, {
        solar_status: solarStatus,
        approximate_panel_count: mayEstimate && panelCount !== '' ? Number(panelCount) : null,
        approximate_coverage_percent: mayEstimate && coverage !== '' ? Number(coverage) : null,
        review_status: reviewStatus,
        confidence: confidence === '' ? null : Number(confidence),
        notes: notes.trim() || null,
        observation_date: observationDate,
        imagery_acquisition_date: imageryDate || null,
      })
      onReviewSaved(result)
      setMessage(solarStatus === 'visible'
        ? 'Solar observation saved: Solar is already installed (visible in reviewed imagery).'
        : 'Solar visibility observation saved. It is not an installed-capacity claim.')
    } catch {
      setMessage('Solar observation could not be saved.')
    } finally {
      setSaving(null)
    }
  }

  if (state === 'loading' || state === 'idle') {
    return <section className="rooftop-review"><p>Loading rooftop review records…</p></section>
  }
  if (state === 'error' || !statistics) {
    return <section className="rooftop-review"><p role="alert">Rooftop review records are unavailable.</p></section>
  }

  const roofSegments: Array<[RooftopShape, string, number]> = [
    ['flat', 'Flat', statistics.rooftop.flat],
    ['sloped', 'Sloped', statistics.rooftop.sloped],
    ['complex', 'Complex', statistics.rooftop.complex],
    ['unknown', 'Unknown', statistics.rooftop.unknown],
  ]
  const solarSegments: Array<[SolarObservationStatus, string, number]> = [
    ['visible', 'Solar already installed', statistics.solar.visible],
    ['not_visible', 'Not visible', statistics.solar.not_visible],
    ['uncertain', 'Uncertain', statistics.solar.uncertain],
    ['not_analyzed', 'Not analyzed', statistics.solar.not_analyzed],
  ]

  return (
    <section className="rooftop-review" aria-label={mode === 'rooftop' ? 'Rooftop Intelligence' : 'Solar Detection'}>
      <header className="rooftop-review__heading">
        <div>
          <strong>{mode === 'rooftop' ? 'Rooftop observations' : 'Solar detection observations'}</strong>
          <span>Only {mode === 'rooftop' ? 'rooftop' : 'installed-solar'} results are shown for this selection.</span>
        </div>
        <b>{reviewedBuildings.length.toLocaleString()} reviewed records</b>
      </header>

      {mode === 'rooftop' && <div className="rooftop-review__section">
        <h3>Rooftop Intelligence</h3>
        <div className="rooftop-review__kpis">
          <div><span>Total mapped buildings</span><strong>{statistics.rooftop.total_mapped_buildings.toLocaleString()}</strong></div>
          <div><span>Buildings reviewed</span><strong>{statistics.rooftop.buildings_reviewed.toLocaleString()}</strong></div>
          <div><span>Flat rooftops</span><strong>{statistics.rooftop.flat.toLocaleString()}</strong></div>
          <div><span>Sloped rooftops</span><strong>{statistics.rooftop.sloped.toLocaleString()}</strong></div>
          <div><span>Complex rooftops</span><strong>{statistics.rooftop.complex.toLocaleString()}</strong></div>
          <div><span>Unknown rooftop type</span><strong>{statistics.rooftop.unknown.toLocaleString()}</strong></div>
        </div>
        <div className="rooftop-review__chart" aria-label="Rooftop shape chart">
          {roofSegments.map(([key, label, count]) => (
            <button key={key} onClick={() => highlight(
              (building) => building.rooftop_observation?.roof_shape === key,
            )} type="button">
              <span>{label}</span><i><em style={{ width: `${percent(count, statistics.rooftop.buildings_reviewed)}%` }} /></i><b>{count}</b>
            </button>
          ))}
        </div>
      </div>}

      {mode === 'solar-detection' && <div className="rooftop-review__section">
        <h3>Solar Intelligence</h3>
        <div className="rooftop-review__kpis">
          <div><span>Reviewed for solar</span><strong>{statistics.solar.buildings_reviewed.toLocaleString()}</strong></div>
          <div><span>Panels visible</span><strong>{statistics.solar.visible.toLocaleString()}</strong></div>
          <div><span>No panels visible</span><strong>{statistics.solar.not_visible.toLocaleString()}</strong></div>
          <div><span>Uncertain</span><strong>{statistics.solar.uncertain.toLocaleString()}</strong></div>
          <div><span>Not analyzed</span><strong>{statistics.solar.not_analyzed.toLocaleString()}</strong></div>
        </div>
        <div className="rooftop-review__chart" aria-label="Solar observation chart">
          {solarSegments.map(([key, label, count]) => (
            <button key={key} onClick={() => highlight((building) => (
              key === 'not_analyzed'
                ? !building.solar_observation || building.solar_observation.solar_status === key
                : building.solar_observation?.solar_status === key
            ))} type="button">
              <span>{label}</span><i><em style={{ width: `${percent(count, statistics.rooftop.total_mapped_buildings)}%` }} /></i><b>{count}</b>
            </button>
          ))}
        </div>
        <p className="rooftop-review__caution">
          “Not visible” means panels were not visually observable in the reviewed imagery. It does not prove that no solar installation exists.
        </p>
      </div>}

      {mode === 'rooftop' && screening && screening.items.length > 0 && (
        <div className="rooftop-review__section rooftop-review__screening">
          <h3>AI-assisted coarse screening <small>({screening.total} buildings)</small></h3>
          <p className="rooftop-review__caution">
            {screening.label} {screening.limitations} These are not human-reviewed observations.
          </p>
          <button
            onClick={() => {
              const ids = screening.items.map((item) => item.building_id)
              onBuildingsHighlight(ids)
              onBuildingSelect(ids[0])
            }}
            type="button"
          >
            Show all {screening.total} screened buildings on map
          </button>
          <div className="rooftop-review__streets">
            {screening.items.map((item) => (
              <button
                aria-pressed={item.building_id === selectedBuilding?.building_id}
                key={item.screening_id}
                onClick={() => selectScreened(item.building_id)}
                type="button"
              >
                <span>{item.screening_id} · {item.building_id}</span>
                <small>{item.rooftop_analysis.status === 'extraction_failed'
                  ? 'Earth Engine extraction failed · not inferred'
                  : item.rooftop_analysis.status === 'inference_failed'
                    ? 'AI inference failed · no result saved'
                    : `${item.material_guess ?? 'material unknown'} · ${item.structural_suitability ?? 'unknown'} suitability`}</small>
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="rooftop-review__streets">
        <h3>Street-wise review register</h3>
        {statistics.streets.slice(0, 12).map((street) => (
          <button
            disabled={!street.street_id}
            key={`${street.street_id ?? 'unassigned'}-${street.street_name}`}
            onClick={() => street.street_id && onStreetSelect(street.street_id)}
            type="button"
          >
            <span>{street.street_name}</span>
            <small>{mode === 'rooftop'
              ? `${street.rooftops_reviewed} rooftop · ${street.total_mapped_buildings} mapped`
              : `${street.solar_visible} visible solar · ${street.total_mapped_buildings} mapped`}</small>
          </button>
        ))}
      </div>

      <div className="rooftop-review__selector">
        <label>
          Selected building
          <select value={selectedBuilding?.building_id ?? ''} onChange={(event) => {
            onBuildingsHighlight(event.target.value ? [event.target.value] : [])
            if (event.target.value) onBuildingSelect(event.target.value)
          }}>
            <option value="">Select a footprint on the map</option>
            {buildings.map((building) => (
              <option key={building.building_id} value={building.building_id}>
                {building.building_id} · {building.street_name ?? 'Street unassigned'}
              </option>
            ))}
          </select>
        </label>
      </div>

      {selectedBuilding && (
        <div className="rooftop-review__form">
          <header>
            <div><strong>{selectedBuilding.building_id}</strong><span>{selectedBuilding.source_dataset === 'osm' ? 'OpenStreetMap' : 'Google Open Buildings'}</span></div>
            <span>{selectedBuilding.reconciliation_status.replaceAll('_', ' ')}</span>
          </header>
          <dl>
            <div><dt>Approx. footprint</dt><dd>{selectedBuilding.approximate_area_m2?.toLocaleString() ?? '—'} m²</dd></div>
            <div><dt>Street</dt><dd>{selectedBuilding.street_name ?? 'Unassigned'}</dd></div>
            <div><dt>Coordinates</dt><dd>{selectedBuilding.latitude.toFixed(6)}, {selectedBuilding.longitude.toFixed(6)}</dd></div>
            <div><dt>Original source ID</dt><dd>{selectedBuilding.source_identifier}</dd></div>
          </dl>
          {mode === 'rooftop' && selectedScreening && (
            <div className="rooftop-review__ai-card" aria-label="AI-assisted coarse screening result">
              <strong>AI-assisted coarse screening · {selectedScreening.screening_id}</strong>
              <span>{selectedScreening.rooftop_analysis.status === 'coarse_screened'
                ? 'Sentinel-2 (~10 m) via Google Earth Engine, analysed by Nova Lite. Not human-reviewed; low confidence.'
                : 'No rooftop inference result is available for this registered building.'}</span>
              <dl>
                <div><dt>Material guess</dt><dd>{selectedScreening.material_guess ?? 'Undeterminable'}</dd></div>
                <div><dt>Structural suitability</dt><dd>{selectedScreening.structural_suitability ?? 'Not available'}</dd></div>
                <div><dt>Model note</dt><dd>{selectedScreening.evidence ?? '—'}</dd></div>
                <div><dt>Analysed</dt><dd>{selectedScreening.analyzed_at ? new Date(selectedScreening.analyzed_at).toLocaleString() : 'Not completed'}</dd></div>
                <div><dt>Imagery</dt><dd>{selectedScreening.imagery_scene_count} cloud-filtered scenes, median composite</dd></div>
              </dl>
            </div>
          )}
          <div className="rooftop-review__fields">
            {mode === 'rooftop' ? <>
              <label>Roof shape<select value={roofShape} onChange={(event) => setRoofShape(event.target.value as RooftopShape)}><option value="flat">Flat</option><option value="sloped">Sloped</option><option value="complex">Complex</option><option value="unknown">Unknown</option></select></label>
              <label>Roof material<select value={roofMaterial} onChange={(event) => setRoofMaterial(event.target.value as RooftopMaterial)}><option value="concrete">Concrete</option><option value="metal">Metal</option><option value="tile">Tile</option><option value="other">Other</option><option value="unknown">Unknown</option></select></label>
              <label>Roof review status<select value={roofStatus} onChange={(event) => setRoofStatus(event.target.value as SatelliteReviewStatus)}><option value="reviewed">Reviewed</option><option value="needs_review">Needs review</option><option value="draft">Draft</option></select></label>
            </> : <>
              <label>Solar panel status<select value={solarStatus} onChange={(event) => setSolarStatus(event.target.value as SolarObservationStatus)}><option value="visible">Solar is already installed</option><option value="not_visible">No panels visible in reviewed imagery</option><option value="uncertain">Uncertain</option><option value="not_analyzed">Not analyzed</option></select></label>
              <label>Approx. visible panel count<input disabled={!['visible', 'uncertain'].includes(solarStatus)} min="0" onChange={(event) => setPanelCount(event.target.value)} type="number" value={panelCount} /></label>
              <label>Approx. coverage (%)<input disabled={!['visible', 'uncertain'].includes(solarStatus)} max="100" min="0" onChange={(event) => setCoverage(event.target.value)} step="0.1" type="number" value={coverage} /></label>
              <label>Solar review status<select value={reviewStatus} onChange={(event) => setReviewStatus(event.target.value as SatelliteReviewStatus)}><option value="reviewed">Reviewed</option><option value="needs_review">Needs review</option><option value="draft">Draft</option></select></label>
            </>}
            <label>Confidence (0–1)<input max="1" min="0" onChange={(event) => setConfidence(event.target.value)} step="0.01" type="number" value={confidence} /></label>
            <label>Observation date<input onChange={(event) => setObservationDate(event.target.value)} type="date" value={observationDate} /></label>
            {mode === 'solar-detection' && <label>Imagery date (only if reliable)<input onChange={(event) => setImageryDate(event.target.value)} type="date" value={imageryDate} /></label>}
            <label className="is-wide">Notes<textarea maxLength={2000} onChange={(event) => setNotes(event.target.value)} rows={3} value={notes} /></label>
          </div>
          <div className="rooftop-review__actions">
            {mode === 'rooftop'
              ? <button disabled={saving !== null} onClick={saveRoof} type="button">{saving === 'roof' ? 'Saving…' : 'Save rooftop review'}</button>
              : <button disabled={saving !== null} onClick={saveSolar} type="button">{saving === 'solar' ? 'Saving…' : 'Save solar observation'}</button>}
          </div>
          {message && <p role="status">{message}</p>}
        </div>
      )}
    </section>
  )
}
