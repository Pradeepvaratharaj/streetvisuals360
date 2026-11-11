import { useEffect, useState } from 'react'
import { controlAreaAnalysis, fetchAreaAnalysis, previewAreaAnalysis, startAreaAnalysis, type AreaPlan, type AreaProgress } from '../services/api'
import AssetIdentityReview from './AssetIdentityReview'

const categories = [
  'road_sign',
  'electric_pole',
  'street_light',
  'transformer',
  'dustbin',
  'street_board',
  'tree',
  'ac_condenser',
  'government_building',
] as const
export default function AreaAssetAnalysis({ onEvidence, onReviewed, onScope }: {
  onEvidence: (id: number) => void; onReviewed: () => void
  onScope: (scope: { streetId: string | null; label: string } | null) => void
}) {
  const [plan, setPlan] = useState<AreaPlan | null>(null)
  const [approved, setApproved] = useState(false)
  const [runId, setRunId] = useState<number | null>(() => {
    const value = Number(sessionStorage.getItem('sv360-area-run'))
    return Number.isSafeInteger(value) && value > 0 ? value : null
  })
  const [progress, setProgress] = useState<AreaProgress | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    if (!runId) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const data = await fetchAreaAnalysis(runId!, controller.signal)
        if (controller.signal.aborted) return
        setProgress(data)
        if (['pending', 'running'].includes(data.status)) timer = setTimeout(() => void poll(), 4000)
      } catch (reason) {
        if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Area progress unavailable')
      }
    }
    void poll()
    return () => { controller.abort(); if (timer) clearTimeout(timer) }
  }, [runId, revision])
  async function action(kind: 'preview' | 'start' | 'pause' | 'resume') {
    setBusy(true)
    setError('')
    try {
      if (kind === 'preview') { setPlan(await previewAreaAnalysis()); setApproved(false) }
      if (kind === 'start' && plan && approved) {
        const result = await startAreaAnalysis(plan)
        sessionStorage.setItem('sv360-area-run', String(result.run_id))
        setProgress(null)
        setRunId(result.run_id)
      }
      if ((kind === 'pause' || kind === 'resume') && runId) await controlAreaAnalysis(runId, kind === 'pause')
      setRevision((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Area analysis unavailable')
    } finally { setBusy(false) }
  }
  return <section className="urban-asset-batch area-asset-analysis">
    <h3>Full study-area asset analysis</h3>
    <p>Four directions (0°, 90°, 180°, 270°) at each saved, verified panorama inside the official and authorized boundaries. Coverage tiles alone are not a complete panorama inventory.</p>
    <button type="button" disabled={busy} onClick={() => void action('preview')}>Preview coverage and request budget</button>
    {plan && <div>
      <p>{plan.known_eligible_panoramas} panoramas · {plan.total_viewpoints} views · {plan.new_image_requests} new image requests · {plan.reused_viewpoints} reused views. Each new image is analyzed by YOLO and Nova Lite, so image retrieval and Bedrock inference may incur separate charges.</p>
      <p>Remaining authorized quota: {plan.remaining_quota}. Geographic exclusions: {plan.excluded_by_geographic_authorization}. Unresolved street associations: {plan.unresolved_street_panoramas}.</p>
      <p>These are local configuration checks, not independent verification of permission.</p>
      {!plan.live_retrieval_enabled && <p>Live image retrieval is disabled or not configured.</p>}
      {!plan.can_schedule && <p>Start is blocked by coverage, quota or prior retrieval accounting.</p>}
      <label><input type="checkbox" checked={approved} onChange={(event) => setApproved(event.target.checked)} /> I approve up to {plan.new_image_requests} new image requests and the associated Nova Lite Bedrock inference charges under the documented permission.</label>
      <button type="button" disabled={busy || !approved || !plan.can_schedule || !plan.live_retrieval_enabled} onClick={() => void action('start')}>Start full-area analysis</button>
    </div>}
    {error && <p role="alert">{error}</p>}
    {runId && <div>
      <p>Area run #{runId}: {progress?.status ?? 'loading'}</p>
      <button type="button" disabled={busy} onClick={() => void action('pause')}>Pause after current image</button>
      <button type="button" disabled={busy} onClick={() => void action('resume')}>Resume pending views</button>
      <button type="button" onClick={() => { sessionStorage.removeItem('sv360-area-run'); setRunId(null); setProgress(null) }}>Hide results (does not stop analysis)</button>
    </div>}
    {progress && <>
      <p>{progress.completed_viewpoints} / {progress.total_viewpoints} views completed · {progress.failed_viewpoints} failed/skipped · {progress.pending_viewpoints} pending.</p>
      <h4>Overall detections</h4>
      <p>Counts below are separated by model; the same physical asset may be detected by both.</p>
      <div className="urban-asset-batch__counts">{categories.map((category) => <div key={category}>
        <span>{category.replaceAll('_', ' ')}</span><strong>{progress.raw_counts[category] ?? 0} raw</strong>
        {Object.entries(progress.model_raw_counts).map(([model, counts]) => <small key={model}>
          {model.includes('nova-lite') ? 'Nova Lite' : model.includes('yolo') ? 'YOLO' : model}: {counts[category] ?? 0}
        </small>)}
        <small>{progress.verified_unique_counts[category] ?? 0} reviewed unique</small>
      </div>)}</div>
      <button type="button" onClick={() => onScope({ streetId: null, label: 'Official study area — reviewed unique assets' })}>Show whole-area map inventory</button>
      <button type="button" onClick={() => onScope(null)}>Use selected Analysis Street inventory</button>
      <p>Unique totals are distinct asset IDs, not a sum of street totals. Camera positions are not verified asset coordinates.</p>
      <h4>Street-wise results</h4>
      <div className="area-asset-analysis__streets">{progress.streets.map((street) => <details key={street.key}>
        <summary>{street.street_name} {street.association !== 'resolved' ? `(${street.key}; unresolved street)` : ''} · {street.completed_viewpoints}/{street.total_viewpoints} views</summary>
        <ul>{categories.map((category) => <li key={category}>
          {category.replaceAll('_', ' ')}: {street.raw_counts[category] ?? 0} raw
          {Object.entries(street.model_raw_counts).map(([model, counts]) => ` / ${model.includes('nova-lite') ? 'Nova Lite' : model.includes('yolo') ? 'YOLO' : model} ${counts[category] ?? 0}`)}
          {' / '}{street.verified_unique_counts[category] ?? 0} reviewed unique
        </li>)}</ul>
        {street.street_id && <button type="button" onClick={() => onScope({ streetId: street.street_id, label: `${street.street_name} — reviewed unique assets` })}>Show this street's inventory</button>}
      </details>)}</div>
      {!['pending', 'running'].includes(progress.status) && <AssetIdentityReview key={runId} runId={progress.run_id} onEvidence={onEvidence} onReviewed={() => { onReviewed(); setRevision((value) => value + 1) }} />}
      {progress.failures.length > 0 && <details><summary>Viewpoint failures (up to 100)</summary><ul>{progress.failures.map((failure) => <li key={failure.job_id}>Job {failure.job_id}: {failure.reason}</li>)}</ul></details>}
    </>}
  </section>
}
