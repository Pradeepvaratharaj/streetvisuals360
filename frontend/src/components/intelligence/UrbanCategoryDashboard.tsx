import { useState } from 'react'
import { updateUrbanAssetObservationReview } from '../../services/api'
import type {
  UrbanAssetBatchProgress,
  UrbanAssetInventoryDetail,
  UrbanAssetInventoryItem,
  UrbanAssetType,
  UrbanVisualFinding,
  UrbanVisualResults,
  UrbanVisualView,
} from '../../services/api'
import {
  AIPerformancePanel,
  BarChart,
  DashboardFrame,
  DashboardState,
  DashboardTabs,
  DonutChart,
  MetricCard,
  type DashboardSegment,
  type IntelligenceDashboardTab,
} from './ProfessionalDashboard'

export type UrbanDashboardAnalysis =
  | 'road'
  | 'road-condition'
  | 'trees'
  | 'accessibility'
  | 'infrastructure-condition'
  | 'gap-analysis'
  | 'maintenance'
  | 'field-verification'

type DashboardConfig = {
  title: string
  eyebrow: string
  color: string
  limitation: string
}

const ASSET_CONFIG: Partial<Record<UrbanAssetType, DashboardConfig>> = {
  road_sign: { title: 'Road Sign Intelligence', eyebrow: 'Street asset observations', color: '#2563eb', limitation: 'Sign type and OCR readability require saved attributes that are not included in the inventory list.' },
  electric_pole: { title: 'Electric Pole Distribution', eyebrow: 'Street asset observations', color: '#7c3aed', limitation: 'Pole density and spacing require measured analysed-road length and reliable asset positions.' },
  street_light: { title: 'Streetlight Intelligence', eyebrow: 'Street asset observations', color: '#d97706', limitation: 'Potential coverage gaps require sufficient observation coverage and road-distance analysis.' },
  transformer: { title: 'Transformer Analysis', eyebrow: 'Street asset observations', color: '#4f46e5', limitation: 'Capacity, electrical load, and operating condition are not inferred from imagery.' },
  dustbin: { title: 'Dustbin Distribution', eyebrow: 'Street asset observations', color: '#0d9488', limitation: 'Non-detection is not confirmed absence; distribution gaps require analysed-road coverage.' },
  street_board: { title: 'Street Name Board Intelligence', eyebrow: 'Street asset observations', color: '#0891b2', limitation: 'OCR success and street-name matching require saved OCR and reference-record fields.' },
}

const ANALYSIS_CONFIG: Record<UrbanDashboardAnalysis, DashboardConfig> = {
  road: { title: 'Road Feature Analysis', eyebrow: 'Urban visual analysis', color: '#475569', limitation: 'Findings are visible image evidence, not an engineering road inventory.' },
  'road-condition': { title: 'Road Condition Assessment', eyebrow: 'Urban visual analysis', color: '#ea580c', limitation: 'Visible estimates are not engineering-certified road assessments.' },
  trees: { title: 'Urban Tree Distribution', eyebrow: 'Urban visual analysis', color: '#059669', limitation: 'Canopy, tree health, and environmental benefit are not evaluated.' },
  accessibility: { title: 'Accessibility Analysis', eyebrow: 'Urban visual analysis', color: '#0284c7', limitation: 'Visible observations do not establish legal accessibility compliance.' },
  'infrastructure-condition': { title: 'Infrastructure Condition Assessment', eyebrow: 'Urban visual analysis', color: '#0f766e', limitation: 'Visible characteristics do not establish operational safety or structural integrity.' },
  'gap-analysis': { title: 'Infrastructure Gap Analysis', eyebrow: 'Spatial review', color: '#dc2626', limitation: 'Potential gaps are suggestions for verification, never confirmed missing infrastructure.' },
  maintenance: { title: 'Maintenance Intelligence', eyebrow: 'Inspection workflow', color: '#b45309', limitation: 'Only documented visible findings are shown; repair cost and urgency are not inferred.' },
  'field-verification': { title: 'Field Verification', eyebrow: 'Human review workflow', color: '#9333ea', limitation: 'Reference infrastructure matching is unavailable; review uses saved evidence status only.' },
}

const ANALYSIS_FINDING_CATEGORY: Partial<Record<UrbanDashboardAnalysis, UrbanVisualFinding['category']>> = {
  road: 'road_features',
  'road-condition': 'road_condition',
  accessibility: 'accessibility',
  'infrastructure-condition': 'infrastructure_condition',
  'gap-analysis': 'infrastructure_gap',
}

type FindingRecord = { finding: UrbanVisualFinding; view: UrbanVisualView }

function groupRows(values: string[], color: string): DashboardSegment[] {
  const counts = new Map<string, number>()
  for (const value of values) counts.set(value, (counts.get(value) ?? 0) + 1)
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 8)
    .map(([label, value]) => ({ id: label, label: label.replaceAll('_', ' '), value, color }))
}

function pointCoordinates(item: UrbanAssetInventoryItem): string {
  const geometry = item.asset_location ?? item.observation_location
  if (geometry.type !== 'Point' || !Array.isArray(geometry.coordinates)) return 'Not available'
  const [lng, lat] = geometry.coordinates as number[]
  return Number.isFinite(lat) && Number.isFinite(lng) ? `${lat.toFixed(6)}, ${lng.toFixed(6)}` : 'Not available'
}

function streetName(value: string | null | undefined): string {
  const name = value?.trim()
  return name || 'Street name unavailable'
}

export default function UrbanCategoryDashboard({
  analysis,
  assetCategory,
  batch,
  detail,
  inventoryState,
  observations,
  onClear,
  onFocusFinding,
  onOpenObservation,
  onReviewSaved,
  scope,
  total,
  visualResults,
}: {
  analysis: UrbanDashboardAnalysis | null
  assetCategory: UrbanAssetType | null
  batch: UrbanAssetBatchProgress | null
  detail: UrbanAssetInventoryDetail | null
  inventoryState: 'idle' | 'loading' | 'ready' | 'error'
  observations: UrbanAssetInventoryItem[]
  onClear: () => void
  onFocusFinding: (record: FindingRecord) => void
  onOpenObservation: (observationId: number) => void
  onReviewSaved: () => void
  scope: string
  total: number
  visualResults: UrbanVisualResults | null
}) {
  const [tab, setTab] = useState<IntelligenceDashboardTab>('overview')
  const [selectedFinding, setSelectedFinding] = useState<FindingRecord | null>(null)
  const [selectedReviewId, setSelectedReviewId] = useState<number | null>(null)
  const [reviewNotes, setReviewNotes] = useState('')
  const [reviewSaving, setReviewSaving] = useState(false)
  const [reviewMessage, setReviewMessage] = useState('')
  const config = analysis ? ANALYSIS_CONFIG[analysis] : assetCategory ? ASSET_CONFIG[assetCategory] : null
  if (!config) return null

  const allFindings: FindingRecord[] = (visualResults?.views ?? []).flatMap((view) => (
    view.findings.map((finding) => ({ finding, view }))
  ))
  const findingCategory = analysis ? ANALYSIS_FINDING_CATEGORY[analysis] : undefined
  const findings = analysis === 'maintenance'
    ? allFindings.filter(({ finding }) => finding.status === 'damaged' || finding.status === 'maintenance_required' || finding.maintenance_status === 'open' || finding.maintenance_status === 'in_progress')
    : analysis === 'field-verification'
      ? allFindings.filter(({ finding }) => finding.confidence < 0.6 || finding.status !== 'visible')
      : findingCategory
        ? allFindings.filter(({ finding }) => finding.category === findingCategory)
        : []
  const treeMode = analysis === 'trees'
  const assetRecords = assetCategory && (!analysis || treeMode) ? observations : []
  const lowConfidenceAssets = assetRecords.filter((item) => item.confidence < 0.6)
  const reviewAssets = assetRecords.filter((item) => item.confidence < 0.6 || !['auto_verified', 'human_verified'].includes(item.review_status))
  const verifiedAssets = assetRecords.filter((item) => item.review_status === 'human_verified')
  const evidenceAssets = assetRecords.filter((item) => item.panorama?.panorama_id)
  const representedStreets = new Set(assetRecords.map((item) => item.street_name).filter(Boolean)).size
  const representedRoads = new Set(findings.map(({ view }) => view.street_name).filter(Boolean)).size
  const findingLowConfidence = findings.filter(({ finding }) => finding.confidence < 0.6)
  const reviewCount = assetRecords.length ? reviewAssets.length : findingLowConfidence.length
  const recordCount = assetRecords.length ? assetRecords.length : findings.length
  const status = inventoryState === 'error' && assetRecords.length === 0
    ? 'error'
    : inventoryState === 'loading' && assetCategory != null
      ? 'loading'
      : recordCount === 0
        ? 'empty'
        : 'ready'
  const confidenceRows: DashboardSegment[] = [
    { id: 'high', label: 'High (80%+)', value: assetRecords.filter((item) => item.confidence >= 0.8).length + findings.filter(({ finding }) => finding.confidence >= 0.8).length, color: '#10b981' },
    { id: 'medium', label: 'Medium (60–79%)', value: assetRecords.filter((item) => item.confidence >= 0.6 && item.confidence < 0.8).length + findings.filter(({ finding }) => finding.confidence >= 0.6 && finding.confidence < 0.8).length, color: '#d97706' },
    { id: 'low', label: 'Low (<60%)', value: lowConfidenceAssets.length + findingLowConfidence.length, color: '#dc2626' },
  ]
  const distributionRows = assetRecords.length
    ? groupRows(assetRecords.map((item) => streetName(item.street_name)), config.color)
    : groupRows(findings.map(({ view }) => streetName(view.street_name)), config.color)
  const reviewSegments: DashboardSegment[] = assetRecords.length
    ? groupRows(assetRecords.map((item) => item.review_status), config.color)
    : groupRows(findings.map(({ finding }) => finding.maintenance_status ?? finding.status), config.color)
  const topDistribution = distributionRows[0]

  const selectFinding = (record: FindingRecord) => {
    setSelectedFinding(record)
    onFocusFinding(record)
    setTab('evidence')
  }

  const saveReview = async (status: 'human_verified' | 'human_rejected' | 'needs_review') => {
    if (selectedReviewId == null || reviewSaving) return
    setReviewSaving(true)
    setReviewMessage('')
    try {
      await updateUrbanAssetObservationReview(selectedReviewId, status, reviewNotes)
      setReviewMessage(`Observation ${selectedReviewId} saved as ${status.replaceAll('_', ' ')}.`)
      onReviewSaved()
    } catch (error) {
      setReviewMessage(error instanceof Error ? error.message : 'Review could not be saved.')
    } finally {
      setReviewSaving(false)
    }
  }

  return (
    <DashboardFrame
      eyebrow={config.eyebrow}
      filters={[assetCategory?.replaceAll('_', ' ') ?? analysis?.replaceAll('-', ' ') ?? 'Urban intelligence']}
      onReset={onClear}
      scope={scope}
      status={status}
      title={config.title}
    >
      <div className="urban-category-accent" style={{ background: config.color }} />
      <DashboardTabs active={tab} counts={{ records: recordCount, evidence: detail || selectedFinding ? 1 : 0, review: reviewCount }} onChange={setTab} />

      {tab === 'overview' && <>
        {status === 'loading' && <DashboardState kind="loading" title="Loading saved intelligence" text="The selected category records are being assembled." />}
        {status === 'error' && <DashboardState kind="error" title="Saved intelligence is unavailable" text="Previously loaded map information has not been changed." />}
        {status === 'empty' && <DashboardState kind="empty" title="Analysis required or no saved observations" text="Zero is not interpreted as absence unless sufficient observation coverage exists." />}
        <div className="pro-kpi-grid">
          <MetricCard context={assetRecords.length ? 'Saved camera sightings' : 'Evidence-supported findings'} icon="assets" label={treeMode ? 'Tree sightings' : assetRecords.length ? 'Saved observations' : 'Visible findings'} tone="emerald" value={assetRecords.length ? total.toLocaleString() : findings.length.toLocaleString()} />
          <MetricCard context="Mapped street names represented" icon="streets" label="Streets represented" tone="blue" value={(assetRecords.length ? representedStreets : representedRoads) || 'Not available'} />
          <MetricCard context="Confidence below 60%" icon="confidence" label="Low confidence" onClick={() => setTab('review')} tone="coral" value={(lowConfidenceAssets.length + findingLowConfidence.length).toLocaleString()} />
          <MetricCard context={assetRecords.length ? 'Human-verified saved observations' : 'Requires field confirmation'} icon="review" label={assetRecords.length ? 'Human verified' : 'Review candidates'} onClick={() => setTab('review')} tone="violet" value={assetRecords.length ? verifiedAssets.length.toLocaleString() : reviewCount.toLocaleString()} />
          <MetricCard context={assetRecords.length ? 'Linked saved panorama references' : 'Saved panorama views assessed'} icon="observations" label="Evidence available" tone="cyan" value={assetRecords.length ? evidenceAssets.length.toLocaleString() : new Set(findings.map(({ view }) => view.panorama_id)).size.toLocaleString()} />
          <MetricCard context="No validated reference dataset is connected" icon="processing" label="Record matching" tone="slate" value="Not evaluated" />
        </div>
        <div className="pro-dashboard__chart-grid">
          <BarChart rows={distributionRows} subtitle="Saved records grouped by mapped street name" title="Street-wise distribution" />
          <BarChart rows={confidenceRows} subtitle="Saved model confidence, not validated accuracy" title="Confidence distribution" />
          <DonutChart segments={reviewSegments} subtitle={assetRecords.length ? 'Saved observation review status' : 'Visible finding or maintenance status'} title="Review status" />
        </div>
        <section className="urban-analysis-insights">
          <header><strong>Analysis insights</strong><span>Derived from the current saved scope</span></header>
          <ul>
            <li>{recordCount.toLocaleString()} saved {assetRecords.length ? 'observations' : 'findings'} are represented in this dashboard.</li>
            {topDistribution && <li>{topDistribution.label} has the largest displayed group with {topDistribution.value.toLocaleString()} records.</li>}
            {reviewCount > 0 && <li>{reviewCount.toLocaleString()} records meet the displayed review rule and require evidence inspection.</li>}
          </ul>
        </section>
        <p className="urban-capability-limit"><strong>Evidence boundary:</strong> {config.limitation}</p>
        <AIPerformancePanel failed={batch ? batch.failed_viewpoints + batch.skipped_viewpoints : null} modelLabel={assetRecords.length ? 'Saved asset observation models' : 'Saved urban visual analysis'} processed={batch?.processed_viewpoints ?? null} total={batch?.total_viewpoints ?? null} />
      </>}

      {tab === 'records' && <section className="pro-dashboard-records urban-dashboard-record-list">
        <header><strong>{assetRecords.length ? 'Observation records' : 'Evidence-supported findings'}</strong><span>{recordCount.toLocaleString()} displayed</span></header>
        {assetRecords.slice(0, 100).map((item) => <button key={item.observation_id} onClick={() => { onOpenObservation(item.observation_id); setTab('evidence') }} type="button"><span><strong>Observation {item.observation_id} · {item.asset_type.replaceAll('_', ' ')}</strong><small>{streetName(item.street_name)} · {pointCoordinates(item)} · {item.review_status.replaceAll('_', ' ')}</small></span><b>{Math.round(item.confidence * 100)}%</b></button>)}
        {findings.slice(0, 100).map((record) => <button key={`${record.view.panorama_id}:${record.finding.observation_id}`} onClick={() => selectFinding(record)} type="button"><span><strong>{record.finding.feature.replaceAll('_', ' ')}</strong><small>{streetName(record.view.street_name)} · {record.finding.status.replaceAll('_', ' ')} · panorama {record.view.panorama_id}</small></span><b>{Math.round(record.finding.confidence * 100)}%</b></button>)}
        {recordCount > 100 && <p>Showing the first 100 records. Narrow the street or category scope for detailed inspection.</p>}
      </section>}

      {tab === 'evidence' && (detail ? <section className="pro-evidence-card"><header><div><small>Observation {detail.observation_id}</small><strong>{detail.asset_type.replaceAll('_', ' ')}</strong></div><b>{Math.round(detail.confidence * 100)}%</b></header><dl><div><dt>Street</dt><dd>{streetName(detail.street_name)}</dd></div><div><dt>Road ID</dt><dd>{detail.road_id ?? 'Not available'}</dd></div><div><dt>Panorama</dt><dd>{detail.panorama?.panorama_id ?? 'Not available'}</dd></div><div><dt>Heading</dt><dd>{detail.panorama?.heading == null ? 'Not available' : `${Math.round(detail.panorama.heading)}°`}</dd></div><div><dt>Subtype</dt><dd>{detail.asset_subtype ?? 'Not available'}</dd></div><div><dt>Visible condition</dt><dd>{detail.condition ?? 'Not evaluated'}</dd></div><div><dt>Model</dt><dd>{detail.model.model_name}</dd></div><div><dt>Review status</dt><dd>{detail.review_status.replaceAll('_', ' ')}</dd></div></dl></section> : selectedFinding ? <section className="pro-evidence-card"><header><div><small>Finding {selectedFinding.finding.observation_id}</small><strong>{selectedFinding.finding.feature.replaceAll('_', ' ')}</strong></div><b>{Math.round(selectedFinding.finding.confidence * 100)}%</b></header><dl><div><dt>Street</dt><dd>{streetName(selectedFinding.view.street_name)}</dd></div><div><dt>Road ID</dt><dd>{selectedFinding.view.road_id ?? 'Not available'}</dd></div><div><dt>Panorama</dt><dd>{selectedFinding.view.panorama_id}</dd></div><div><dt>Heading</dt><dd>{Math.round(selectedFinding.view.heading)}°</dd></div><div><dt>Status</dt><dd>{selectedFinding.finding.status.replaceAll('_', ' ')}</dd></div><div><dt>Description</dt><dd>{selectedFinding.finding.description || 'Not available'}</dd></div><div><dt>Recommendation</dt><dd>{selectedFinding.finding.recommendation || 'Not available'}</dd></div></dl></section> : <DashboardState kind="empty" title="Select a record or map item" text="Open a saved record to inspect its associated panorama context and evidence." />)}

      {tab === 'review' && <section className="pro-dashboard-review-list"><header><strong>Evidence review queue</strong><span>Low-confidence or non-verified records</span></header>{reviewAssets.slice(0, 100).map((item) => <button className={selectedReviewId === item.observation_id ? 'is-active' : ''} key={item.observation_id} onClick={() => { setSelectedReviewId(item.observation_id); onOpenObservation(item.observation_id); setReviewMessage('') }} type="button"><span><strong>Observation {item.observation_id}</strong><small>{item.review_status.replaceAll('_', ' ')} · {streetName(item.street_name)}</small></span><b>{Math.round(item.confidence * 100)}%</b></button>)}{selectedReviewId != null && <div className="urban-review-editor"><label>Reviewer notes<textarea maxLength={1000} onChange={(event) => setReviewNotes(event.currentTarget.value)} placeholder="Evidence-based review note" value={reviewNotes} /></label><div><button disabled={reviewSaving} onClick={() => void saveReview('human_verified')} type="button">Approve</button><button disabled={reviewSaving} onClick={() => void saveReview('human_rejected')} type="button">Reject</button><button disabled={reviewSaving} onClick={() => void saveReview('needs_review')} type="button">Field inspection</button></div>{reviewMessage && <p role="status">{reviewMessage}</p>}</div>}{!assetRecords.length && findings.slice(0, 100).map((record) => <button key={`${record.view.panorama_id}:${record.finding.observation_id}`} onClick={() => selectFinding(record)} type="button"><span><strong>{record.finding.feature.replaceAll('_', ' ')}</strong><small>{streetName(record.view.street_name)} · {record.finding.status.replaceAll('_', ' ')} · field confirmation required</small></span><b>{Math.round(record.finding.confidence * 100)}%</b></button>)}{reviewCount === 0 && <DashboardState kind="empty" title="No review candidates in this scope" text="The current evidence rule did not identify a review candidate." />}</section>}
    </DashboardFrame>
  )
}
