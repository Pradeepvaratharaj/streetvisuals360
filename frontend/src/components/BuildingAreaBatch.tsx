import { useEffect, useState } from 'react'
import {
  fetchBuildingAreaAnalysis,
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
  const [progress, setProgress] = useState<BuildingAreaProgress | null>(null)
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

  const activeRun = progress && ACTIVE_STATUSES.has(progress.status)

  if (!progress && !error) return null

  return (
    <section aria-label="All-streets analysis progress" className="building-area-batch">
      {error && <p className="building-area-batch__error" role="alert">{error}</p>}
      {progress && (
        <div className="building-area-batch__progress" aria-live="polite">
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
    </section>
  )
}
