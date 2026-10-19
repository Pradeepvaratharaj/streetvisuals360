import { useEffect, useState } from 'react'
import {
  controlBuildingAreaAnalysis,
  fetchBuildingAreaAnalysis,
  previewBuildingAreaAnalysis,
  startBuildingAreaAnalysis,
  type AreaPlan,
  type BuildingAreaProgress,
} from '../services/api'

const RUN_STORAGE_KEY = 'sv360-building-area-run'
const ACTIVE_STATUSES = new Set(['pending', 'running'])

type BuildingAreaBatchProps = {
  onRunChange: (
    runId: number | null,
    status: BuildingAreaProgress['status'] | null,
  ) => void
}

export default function BuildingAreaBatch({ onRunChange }: BuildingAreaBatchProps) {
  const [plan, setPlan] = useState<AreaPlan | null>(null)
  const [progress, setProgress] = useState<BuildingAreaProgress | null>(null)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const runId = progress?.run_id
  const runStatus = progress?.status
  const runProgressPercent = progress?.total_viewpoints
    ? Math.round(progress.completed_viewpoints / progress.total_viewpoints * 100)
    : 0
  const rawCountEntries = Object.entries(progress?.raw_counts ?? {}).sort(
    ([first], [second]) => first.localeCompare(second),
  )
  const largestRawCount = Math.max(1, ...rawCountEntries.map(([, count]) => count))

  useEffect(() => {
    onRunChange(runId ?? null, runStatus ?? null)
  }, [onRunChange, runId, runStatus])

  useEffect(() => {
    const savedRunId = Number(window.sessionStorage.getItem(RUN_STORAGE_KEY))
    if (!Number.isSafeInteger(savedRunId) || savedRunId < 1) return
    const controller = new AbortController()
    fetchBuildingAreaAnalysis(savedRunId, controller.signal)
      .then(setProgress)
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === 'AbortError') return
        setError(cause instanceof Error ? cause.message : 'Unable to restore area run')
      })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (runId == null || !runStatus || !ACTIVE_STATUSES.has(runStatus)) return
    const controller = new AbortController()
    const timer = window.setInterval(() => {
      fetchBuildingAreaAnalysis(runId, controller.signal)
        .then(setProgress)
        .catch((cause: unknown) => {
          if (!(cause instanceof DOMException && cause.name === 'AbortError')) {
            setError(cause instanceof Error ? cause.message : 'Unable to refresh area progress')
          }
        })
    }, 5000)
    return () => {
      window.clearInterval(timer)
      controller.abort()
    }
  }, [runId, runStatus])

  async function preview() {
    setBusy(true)
    setError('')
    try {
      setPlan(await previewBuildingAreaAnalysis())
      setConfirmed(false)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to preview area imagery')
    } finally {
      setBusy(false)
    }
  }

  async function start() {
    if (!plan || !confirmed || !plan.can_schedule || !plan.live_retrieval_enabled) return
    setBusy(true)
    setError('')
    try {
      const result = await startBuildingAreaAnalysis(plan)
      window.sessionStorage.setItem(RUN_STORAGE_KEY, String(result.run_id))
      setProgress(await fetchBuildingAreaAnalysis(result.run_id))
      setPlan(null)
      setConfirmed(false)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to start area analysis')
    } finally {
      setBusy(false)
    }
  }

  async function setPaused(paused: boolean) {
    if (!progress) return
    setBusy(true)
    setError('')
    try {
      await controlBuildingAreaAnalysis(progress.run_id, paused)
      setProgress(await fetchBuildingAreaAnalysis(progress.run_id))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to update area run')
    } finally {
      setBusy(false)
    }
  }

  const activeRun = progress && ACTIVE_STATUSES.has(progress.status)
  const actionLabel = busy
    ? 'Preparing…'
    : progress?.status === 'paused'
      ? 'Resume all-streets run'
      : activeRun
        ? 'Pause all-streets run'
        : 'Do Analysis · all streets'
  const handleRunAction = () => {
    if (progress?.status === 'paused') {
      void setPaused(false)
    } else if (activeRun) {
      void setPaused(true)
    } else {
      void preview()
    }
  }

  return (
    <section aria-labelledby="building-area-batch-title" className="building-area-batch">
      <header>
        <div>
          <h3 id="building-area-batch-title">All-streets analysis</h3>
          <p>Analyze eligible saved Street View imagery throughout the study area.</p>
        </div>
        <button
          disabled={busy}
          onClick={handleRunAction}
          type="button"
        >
          {actionLabel}
        </button>
      </header>
      {error && <p className="building-area-batch__error" role="alert">{error}</p>}
      {progress && (
        <div className="building-area-batch__progress" aria-live="polite">
          <div className="building-area-batch__runline">
            <strong>Run {progress.run_id}</strong>
            <span className={`building-area-batch__status is-${progress.status.replaceAll('_', '-')}`}>
              {progress.status.replaceAll('_', ' ')}
            </span>
            <span>
              {progress.completed_viewpoints.toLocaleString()} / {progress.total_viewpoints.toLocaleString()} views
              {' · '}{progress.failed_viewpoints.toLocaleString()} failed
              {' · '}{progress.pending_viewpoints.toLocaleString()} pending
            </span>
          </div>
          <div
            className="building-area-batch__progress-track"
            role="progressbar"
            aria-label="All-streets analysis progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={runProgressPercent}
          >
            <i style={{ width: `${runProgressPercent}%` }} />
          </div>
          {activeRun && (
            <p role="status">
              Saved observations and map dots refresh as each street view finishes.
            </p>
          )}
          {rawCountEntries.length > 0 && (
            <div className="building-area-batch__counts" aria-label="Sightings by inferred building use">
              <strong>Sightings by inferred use</strong>
              {rawCountEntries.map(([buildingUse, count]) => (
                <div key={buildingUse}>
                  <span>{buildingUse.replaceAll('_', ' ')}</span>
                  <i aria-hidden="true">
                    <i style={{ width: `${count / largestRawCount * 100}%` }} />
                  </i>
                  <b>{count.toLocaleString()}</b>
                </div>
              ))}
            </div>
          )}
          {progress.failures.length > 0 && (
            <p>{progress.failures.length.toLocaleString()} view failures recorded for review.</p>
          )}
        </div>
      )}
      {plan && (
        <div className="building-area-batch__preview">
          <dl>
            <div><dt>Eligible saved panoramas</dt><dd>{plan.known_eligible_panoramas}</dd></div>
            <div><dt>Cardinal views</dt><dd>{plan.total_viewpoints}</dd></div>
            <div><dt>New image retrievals</dt><dd>{plan.new_image_requests}</dd></div>
            <div><dt>Previously scheduled views</dt><dd>{plan.reused_viewpoints}</dd></div>
            <div><dt>Authorized quota remaining</dt><dd>{plan.remaining_quota}</dd></div>
            <div><dt>Blocked retrievals</dt><dd>{plan.blocked_retrievals}</dd></div>
            <div><dt>Excluded by geographic authorization</dt><dd>{plan.excluded_by_geographic_authorization}</dd></div>
            <div><dt>Panoramas without one resolved street</dt><dd>{plan.unresolved_street_panoramas}</dd></div>
          </dl>
          <p>
            Coverage includes saved verified, road-associated panoramas inside the provided boundary;
            it is not a census of all Google Street View coverage. Preview performs no image retrieval.
          </p>
          {!plan.live_retrieval_enabled && (
            <p role="status">Live imagery retrieval is not currently enabled or configured.</p>
          )}
          <label>
            <input
              checked={confirmed}
              onChange={(event) => setConfirmed(event.currentTarget.checked)}
              type="checkbox"
            />
            I approve up to {plan.new_image_requests} new billable imagery retrievals and the
            corresponding Nova Lite analysis for this study-area run.
          </label>
          <button
            disabled={busy || !confirmed || !plan.can_schedule || !plan.live_retrieval_enabled}
            onClick={start}
            type="button"
          >
            Start study-area analysis
          </button>
          {!plan.can_schedule && (
            <p role="status">This preview cannot be scheduled: resolve retrieval conflicts or quota limits first.</p>
          )}
        </div>
      )}
    </section>
  )
}
