import { useEffect, useState } from 'react'
import { confirmAssetIdentity, fetchAssetIdentityQueue, type AssetIdentityQueue } from '../services/api'

export default function AssetIdentityReview({ runId, onEvidence, onReviewed }: {
  runId: number; onEvidence: (id: number) => void; onReviewed: () => void
}) {
  const [queue, setQueue] = useState<AssetIdentityQueue | null>(null)
  const [selected, setSelected] = useState<number[]>([])
  const [notes, setNotes] = useState('')
  const [asset, setAsset] = useState('')
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    fetchAssetIdentityQueue(runId, offset, controller.signal).then((data) => {
      if (!controller.signal.aborted) setQueue(data)
    }).catch((reason: unknown) => {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Review unavailable')
    })
    return () => controller.abort()
  }, [runId, offset, revision])
  async function confirm(returnToReview = false) {
    setBusy(true)
    setError('')
    try {
      await confirmAssetIdentity(runId, selected, notes, asset ? Number(asset) : null, returnToReview)
      setSelected([])
      setNotes('')
      setRevision((value) => value + 1)
      onReviewed()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Review failed')
    } finally {
      setBusy(false)
    }
  }
  const category = queue?.observations.find((item) => selected.includes(item.observation_id))?.asset_type
  return <details className="asset-identity-review">
    <summary>Review detections / combine repeated views</summary>
    <p>Open each detection in Street View. Select only detections you have visually confirmed are the same physical asset. Unreviewed detections are hidden from map markers and unique counts.</p>
    <p>Camera positions are not exact asset positions. Matching is human-reviewed, not automatic visual recognition.</p>
    {!!queue?.possible_duplicate_pairs.length && <p>Geometry-only suggestions on this page (not confirmed matches): {queue.possible_duplicate_pairs.map(([a, b]) => `#${a} / #${b}`).join('; ')}. Compare the evidence before selecting.</p>}
    {error && <p role="alert">{error}</p>}
    {!queue && !error && <p>Loading review queue…</p>}
    <div className="asset-identity-review__list">
      {queue?.observations.map((item) => <div key={item.observation_id}>
        <label><input type="checkbox" checked={selected.includes(item.observation_id)}
          disabled={busy || (!!category && category !== item.asset_type) || item.review_status === 'human_rejected'}
          onChange={(event) => setSelected(event.target.checked ? [...selected, item.observation_id] : selected.filter((id) => id !== item.observation_id))} />
          #{item.observation_id} {item.asset_type.replaceAll('_', ' ')} · {(item.confidence * 100).toFixed(1)}%
          {item.asset_id ? ` · Asset ${item.asset_id}` : ' · awaiting review'}
        </label>
        <button type="button" onClick={() => onEvidence(item.observation_id)}>View evidence</button>
      </div>)}
    </div>
    {queue?.observations.length === 0 && <p>No eligible detections to review.</p>}
    <button type="button" disabled={offset === 0 || busy} onClick={() => { setQueue(null); setSelected([]); setOffset(Math.max(0, offset - 200)) }}>Previous</button>
    <button type="button" disabled={!queue?.has_more || busy} onClick={() => { setQueue(null); setSelected([]); setOffset(offset + 200) }}>Next</button>
    <label>Physical asset identity<select value={asset} disabled={busy} onChange={(event) => setAsset(event.target.value)}>
      <option value="">New asset (or reuse selected detection's existing identity)</option>
      {queue?.assets.filter((item) => !category || item.asset_type === category).map((item) => <option key={item.asset_id} value={item.asset_id}>Asset {item.asset_id} · {item.asset_type}</option>)}
    </select></label>
    <label>Review evidence / reason<textarea maxLength={1000} value={notes} disabled={busy} onChange={(event) => setNotes(event.target.value)} /></label>
    <button type="button" disabled={busy || selected.length === 0 || !notes.trim()} onClick={() => void confirm()}>
      {busy ? 'Saving…' : 'Confirm selected detections are ONE physical asset'}
    </button>
    <button type="button" disabled={busy || selected.length === 0 || !notes.trim()} onClick={() => void confirm(true)}>Undo identity link / return selected to review</button>
  </details>
}
