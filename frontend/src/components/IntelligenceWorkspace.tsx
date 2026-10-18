import { useState, type ReactNode } from 'react'
import { assetSymbolDrawing } from '../services/assetSymbols'
import SearchPanel from './SearchPanel'
import AssetIdentityReview from './AssetIdentityReview'
import PropertyMatchingPanel, { type PropertyResultFilter } from './PropertyMatchingPanel'
import PreAiWorkspace from './PreAiWorkspace'
import type {
  ClickedStreetViewResult,
  CurrentLocationContext,
  LocationAddress,
  PreAiObservation,
  ResolvedStreet,
  RoadFeature,
  StreetPreparation,
  UrbanAssetCategoryCounts,
  UrbanAssetBatchProgress,
  UrbanAssetInventoryDetail,
  UrbanAssetModelProvider,
  UrbanAssetType,
} from '../services/api'
import type {
  IntelligenceMapCallbacks,
  PropertyComparisonData,
  PropertySearchContext,
} from '../types/intelligence'
import type { LogicalStreetContext, RoadClickLocation } from './GoogleStudyAreaMap'

type PrimaryModule = 'urban' | 'property' | 'satellite'
type AssetBatchLoadState = 'not_analyzed' | 'starting' | 'tracking' | 'ready' | 'error'
type UrbanAnalysis =
  | 'road'
  | 'utility'
  | 'road-condition'
  | 'accessibility'
  | 'infrastructure-condition'
  | 'gap-analysis'
  | 'maintenance'
  | 'field-verification'

type VisualKind =
  | 'urban'
  | 'property'
  | 'traffic-signal'
  | 'electric-pole'
  | 'streetlight'
  | 'utility'
  | 'road'
  | 'dustbin'
  | 'signboard'
  | 'building-usage'
  | 'floors'
  | 'building-type'
  | 'commercial'
  | 'ocr'
  | 'confidence'
  | 'religious-place'
  | 'education'
  | 'industry'
  | 'government-building'
  | 'road-condition'
  | 'accessibility'
  | 'infrastructure-condition'
  | 'gap-analysis'
  | 'maintenance'
  | 'field-verification'
  | 'satellite'
  | 'solar'
  | 'parking'
  | 'rooftop'
  | 'open-space'

type IntelligenceWorkspaceProps = {
  analysisAddress: LocationAddress | null
  analysisPreparation: StreetPreparation | null
  analysisStreet: ResolvedStreet | null
  analysisStreetViewLocation: RoadClickLocation | null
  assetBatch: UrbanAssetBatchProgress | null
  assetBatchError: string
  assetBatchState: AssetBatchLoadState
  currentLocation: CurrentLocationContext | null
  selectedRoad: RoadFeature | null
  location: RoadClickLocation | null
  logicalStreet: LogicalStreetContext | null
  streetViewResult: ClickedStreetViewResult | null
  streetViewLoading: boolean
  selectionPending: boolean
  selectionNotice: string
  streetViewNotice: string
  onToggleRoadSelection: () => void
  mapCallbacks: IntelligenceMapCallbacks
  onAnalyzeCurrentLocation: () => Promise<void>
  onRetryAssetBatch: () => void
  onStartAssetBatch: () => void
  onReviewEvidence: (id: number) => void
  onIdentityReviewed: () => void
  onAreaInventoryScope: (scope: { streetId: string | null; label: string } | null) => void
  inventoryScopeLabel?: string
  onResolvedStreetChange: (
    street: ResolvedStreet | null,
    preparation?: StreetPreparation | null,
  ) => void
  onObservationsChange: (observations: PreAiObservation[]) => void
  inventoryCategory: UrbanAssetType | null
  inventoryModelProvider: UrbanAssetModelProvider
  inventoryCounts: UrbanAssetCategoryCounts
  inventoryDetail: UrbanAssetInventoryDetail | null
  inventoryDetailState: 'idle' | 'loading' | 'ready' | 'error'
  inventoryError: string
  inventoryEvidenceNotice: string
  inventoryObservationTotal: number
  inventoryState: 'idle' | 'loading' | 'ready' | 'error'
  onInventoryCategoryChange: (category: UrbanAssetType | null) => void
}

const assetCategories: Array<{ id: VisualKind; label: string; assetType: UrbanAssetType }> = [
  { id: 'traffic-signal', label: 'Road Signs', assetType: 'road_sign' },
  { id: 'electric-pole', label: 'Electric Pole', assetType: 'electric_pole' },
  { id: 'streetlight', label: 'Street Light', assetType: 'street_light' },
  { id: 'dustbin', label: 'Dustbin', assetType: 'dustbin' },
  { id: 'signboard', label: 'Street Boards', assetType: 'street_board' },
]

const urbanAnalysisCategories: Array<{ id: UrbanAnalysis; label: string; visual: VisualKind }> = [
  { id: 'road-condition', label: 'Road Condition', visual: 'road-condition' },
  { id: 'accessibility', label: 'Accessibility', visual: 'accessibility' },
  { id: 'infrastructure-condition', label: 'Infrastructure Condition', visual: 'infrastructure-condition' },
  { id: 'gap-analysis', label: 'Infrastructure Gap Analysis', visual: 'gap-analysis' },
  { id: 'maintenance', label: 'Maintenance', visual: 'maintenance' },
  { id: 'field-verification', label: 'Field Verification', visual: 'field-verification' },
  { id: 'road', label: 'Road Features', visual: 'road' },
  { id: 'utility', label: 'Utility Features', visual: 'utility' },
]

const characteristicCategories: Array<{ id: VisualKind; label: string }> = [
  { id: 'building-usage', label: 'Building Usage' },
  { id: 'floors', label: 'Visible Floors' },
  { id: 'commercial', label: 'Commercial Activity' },
  { id: 'education', label: 'Education' },
  { id: 'government-building', label: 'Government Building' },
  { id: 'religious-place', label: 'Religious Places' },
  { id: 'industry', label: 'Industry' },
  { id: 'ocr', label: 'Visible Signage / OCR' },
  { id: 'confidence', label: 'Review Confidence' },
]

const satelliteCategories: Array<{ id: VisualKind; label: string; description: string }> = [
  { id: 'solar', label: 'Solar Potential', description: 'Rooftop visibility and potential usable rooftop-space observations.' },
  { id: 'parking', label: 'Parking', description: 'Visible parking areas and parking-related land-use observations.' },
  { id: 'rooftop', label: 'Building & Rooftop', description: 'Top-down building footprint, density and rooftop observations.' },
  { id: 'open-space', label: 'Open Space & Land Use', description: 'Visible open areas, vegetation and broad land-use observations.' },
]

function VisualIcon({ kind }: { kind: VisualKind }) {
  const assetKinds: Partial<Record<VisualKind, UrbanAssetType>> = {
    'traffic-signal': 'road_sign', 'electric-pole': 'electric_pole',
    streetlight: 'street_light', dustbin: 'dustbin', signboard: 'street_board',
  }
  const assetType = assetKinds[kind]
  if (assetType) return <svg viewBox="0 0 48 48" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" dangerouslySetInnerHTML={{ __html: assetSymbolDrawing[assetType] }} />
  const common = {
    fill: 'none',
    stroke: 'currentColor',
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    strokeWidth: 1.8,
  }

  let drawing: ReactNode
  switch (kind) {
    case 'traffic-signal':
      drawing = <><rect x="18" y="6" width="12" height="27" rx="5" /><circle cx="24" cy="12" r="2.3" /><circle cx="24" cy="19.5" r="2.3" /><circle cx="24" cy="27" r="2.3" /><path d="M24 33v9M18 42h12" /></>
      break
    case 'electric-pole':
      drawing = <><path d="M24 5v38M12 14h24M16 19l8-5 8 5M14 27h20" /><path d="M12 14L6 21M36 14l6 7" /></>
      break
    case 'streetlight':
      drawing = <><path d="M14 43h15M21 43V13c0-5 4-8 9-8h7" /><path d="M34 5h7l-2 6h-8z" /><path d="M35 14l-2 4M40 14l2 4" /></>
      break
    case 'utility':
      drawing = <><circle cx="14" cy="14" r="5" /><circle cx="35" cy="12" r="5" /><circle cx="28" cy="35" r="6" /><path d="M18 16l12-2M16 18l9 12M34 17l-4 12M6 39h36" /></>
      break
    case 'road':
      drawing = <><path d="M17 5L7 43h34L31 5z" /><path d="M24 8v7M24 21v7M24 35v6" /><path d="M12 34h7M29 34h7" /></>
      break
    case 'dustbin':
      drawing = <><path d="M14 14h20l-2 28H16zM11 14h26M19 9h10M20 20v15M28 20v15" /></>
      break
    case 'signboard':
      drawing = <><rect x="8" y="8" width="32" height="20" rx="2" /><path d="M14 15h20M14 21h13M24 28v15M18 43h12" /></>
      break
    case 'building-usage':
      drawing = <><path d="M8 43V18l16-9 16 9v25z" /><path d="M15 23h6v6h-6zM27 23h6v6h-6zM20 35h8v8" /></>
      break
    case 'floors':
      drawing = <><path d="M11 43V7h26v36M11 18h26M11 30h26" /><path d="M17 12h5M27 12h5M17 23h5M27 23h5M17 35h5M27 35h5" /></>
      break
    case 'building-type':
      drawing = <><path d="M6 43V24l10-8 10 8v19M26 43V15l8-7 8 7v28" /><path d="M12 29h7M31 20h6M31 27h6M31 34h6" /></>
      break
    case 'commercial':
      drawing = <><path d="M8 19h32v24H8zM6 19l4-11h28l4 11" /><path d="M6 19c2 5 7 5 9 0 2 5 7 5 9 0 2 5 7 5 9 0 2 5 7 5 9 0M14 29h12v14M30 29h6v6h-6z" /></>
      break
    case 'ocr':
      drawing = <><rect x="7" y="10" width="34" height="25" rx="3" /><path d="M13 17h22M13 23h16M13 29h20M24 35v8M18 43h12" /></>
      break
    case 'confidence':
      drawing = <><path d="M24 5l15 6v11c0 10-6 17-15 21-9-4-15-11-15-21V11z" /><path d="M16 24l5 5 11-12" /></>
      break
    case 'religious-place':
      drawing = <><path d="M7 43h34M11 43V25h26v18M8 25h32L24 8z" /><path d="M19 43V32h10v11M24 8V4M20 13h8" /></>
      break
    case 'education':
      drawing = <><path d="M5 18l19-9 19 9-19 9zM12 22v11c7 5 17 5 24 0V22" /><path d="M43 18v16M39 36h8" /></>
      break
    case 'industry':
      drawing = <><path d="M6 43V23l12 7V20l12 8V12h8v31z" /><path d="M12 36h5M22 36h5M32 36h5M33 8h4" /></>
      break
    case 'government-building':
      drawing = <><path d="M5 18h38L24 7zM9 22h30M11 39h26M7 43h34" /><path d="M14 22v17M21 22v17M28 22v17M35 22v17" /></>
      break
    case 'road-condition':
      drawing = <><path d="M8 40l10-34M40 40L30 6M13 28h8M27 28h8" /><path d="M24 10v7M24 22v7M24 35v5" /></>
      break
    case 'accessibility':
      drawing = <><circle cx="24" cy="9" r="4" /><path d="M24 14v13M24 19l-9 6M24 19l9 5M24 27l-7 14M24 27l9 14" /></>
      break
    case 'infrastructure-condition':
      drawing = <><path d="M7 39h34M12 39V18h24v21M18 18V9h12v9" /><path d="M19 25h10M19 31h6M34 8l7 7M41 8l-7 7" /></>
      break
    case 'gap-analysis':
      drawing = <><path d="M6 37h10V23H6zM20 37h8V9h-8zM32 37h10V29H32z" /><path d="M9 17l7-7 7 5 10-9" /></>
      break
    case 'maintenance':
      drawing = <><path d="M10 39l15-15M29 20l9-9M7 42l6-1-5-5z" /><path d="M30 7a8 8 0 00-8 10l-11 11 9 9 11-11a8 8 0 0010-8l-7 3-5-5z" /></>
      break
    case 'field-verification':
      drawing = <><path d="M10 7h28v36H10zM17 7V4h14v3M16 18h16M16 25h10" /><path d="M27 34l4 4 8-10" /></>
      break
    case 'satellite':
      drawing = <><path d="M18 13l17 17M12 7l7 2 20 20 2 7-5 5-7-2L9 19 7 12z" /><path d="M8 40l10-10M13 45l10-10M32 8l8 8M28 12l8-8" /></>
      break
    case 'solar':
      drawing = <><circle cx="36" cy="12" r="6" /><path d="M36 2v3M36 19v3M26 12h3M43 12h3M7 24h27l5 18H12zM13 30h21M15 36h21M20 24l-2 18M29 24l3 18" /></>
      break
    case 'parking':
      drawing = <><rect x="7" y="5" width="34" height="38" rx="4" /><path d="M18 35V13h9a7 7 0 010 14h-9M18 27h9" /></>
      break
    case 'rooftop':
      drawing = <><path d="M5 24L24 8l19 16M10 21v21h28V21" /><path d="M16 28h16v9H16zM20 28v9M28 28v9" /></>
      break
    case 'open-space':
      drawing = <><path d="M5 38c8-9 13-8 19 0 6-11 12-9 19 0" /><circle cx="36" cy="10" r="5" /><path d="M12 31V18M12 18l-6 7M12 18l6 7M12 18l-4-6M12 18l4-6" /></>
      break
    case 'property':
      drawing = <><path d="M7 42V20L24 8l17 12v22M15 42V26h18v16" /><path d="M20 31h8M20 36h8M33 10l8 6" /></>
      break
    default:
      drawing = <><path d="M7 42V25l10-8 8 6 8-13 8 7v25" /><circle cx="15" cy="31" r="3" /><path d="M24 42V30h8v12" /></>
  }

  return <svg aria-hidden="true" viewBox="0 0 48 48" {...common}>{drawing}</svg>
}

function EmptyState({ title, text }: { title: string; text: string }) {
  return (
    <div className="intelligence-empty compact-empty">
      <span aria-hidden="true">◇</span>
      <strong>{title}</strong>
      <p>{text}</p>
    </div>
  )
}

function inventoryCoordinates(geometry: UrbanAssetInventoryDetail['observation_location'] | null) {
  if (geometry?.type !== 'Point' || !Array.isArray(geometry.coordinates)) return 'Unavailable'
  const [longitude, latitude] = geometry.coordinates
  if (typeof latitude !== 'number' || typeof longitude !== 'number') return 'Unavailable'
  return `${latitude.toFixed(6)}, ${longitude.toFixed(6)}`
}

function UrbanAssetBatchPanel({
  analysisStreet,
  batch,
  error,
  onRetry,
  onStart,
  state,
}: {
  analysisStreet: ResolvedStreet | null
  batch: UrbanAssetBatchProgress | null
  error: string
  onRetry: () => void
  onStart: () => void
  state: AssetBatchLoadState
}) {
  const [approvedStreetId, setApprovedStreetId] = useState<string | null>(null)
  const billableInferenceApproved = Boolean(
    analysisStreet && approvedStreetId === analysisStreet.street_id,
  )

  const statusLabel = batch?.status === 'partial'
    ? 'Partially completed'
    : batch?.status
      ? batch.status.replaceAll('_', ' ')
      : 'Not analyzed'
  const isActive = batch?.status === 'pending' || batch?.status === 'running'
  const isCompletedWithoutDetections = batch?.status === 'completed'
    && batch.raw_detection_count === 0

  return (
    <section className="urban-asset-batch" aria-live="polite">
      <header>
        <div>
          <span>Street Asset Analysis</span>
          <small>{analysisStreet
            ? `${analysisStreet.display_name} · stable street ID retained`
            : 'Select an Analysis Street to define the processing scope.'}</small>
        </div>
        <b className={`batch-status batch-status--${batch?.status ?? 'not-analyzed'}`}>
          {statusLabel}
        </b>
      </header>

      {!batch && (
        <p className="urban-asset-batch__message">
          {analysisStreet
            ? 'This street has not been analyzed by the batch asset pipeline.'
            : 'No street-level asset analysis is selected.'}
        </p>
      )}
      {!batch && <>
        <p>Four directions per eligible panorama. Each retrieved image is analyzed by both YOLO and Nova Lite; image retrieval and Bedrock inference may incur separate charges. Review repeated detections before counting unique assets.</p>
        <label>
          <input
            checked={billableInferenceApproved}
            onChange={(event) => setApprovedStreetId(
              event.target.checked ? analysisStreet?.street_id ?? null : null,
            )}
            type="checkbox"
          />
          I approve the billable image-retrieval and Nova Lite inference requests for this street.
        </label>
      </>}

      {batch && (
        <>
          <div className="urban-asset-batch__progress">
            <div><span>Completed viewpoints</span><strong>{batch.completed_viewpoints} / {batch.total_viewpoints}</strong></div>
            <div><span>Failures</span><strong>{batch.failed_viewpoints + batch.skipped_viewpoints}</strong></div>
            <div><span>Raw detections</span><strong>{batch.raw_detection_count}</strong></div>
            <div><span>Verified unique assets</span><strong>{batch.verified_unique_asset_count}</strong></div>
          </div>
          <p className="urban-asset-batch__explanation">
            Raw detections are model results from individual views, with YOLO and Nova Lite counted separately below. Verified unique assets count only human-verified canonical physical assets; separate views are not assumed to be separate assets.
          </p>
          <ul aria-label="Detections by model">
            {Object.entries(batch.raw_detection_counts_by_model).map(([model, counts]) => (
              <li key={model}>
                {model.includes('nova-lite') ? 'Nova Lite' : model.includes('yolo') ? 'YOLO' : model}: {Object.values(counts).reduce((sum, count) => sum + count, 0)} detections
              </li>
            ))}
          </ul>
          <div className="urban-asset-batch__counts" aria-label="Batch detection counts by asset class">
            {assetCategories.map((item) => (
              <div key={item.assetType}>
                <span>{item.label}</span>
                <strong>{batch.raw_detection_counts_by_class[item.assetType] ?? 0} raw</strong>
                <small>{batch.verified_unique_asset_counts_by_class[item.assetType] ?? 0} verified unique</small>
              </div>
            ))}
          </div>
          {isCompletedWithoutDetections && (
            <p className="urban-asset-batch__message">Analysis completed successfully with zero detections.</p>
          )}
          {batch.status === 'partial' && (
            <p className="urban-asset-batch__message">Some viewpoints completed, but one or more viewpoints failed or were skipped.</p>
          )}
          {batch.failures.length > 0 && (
            <div className="urban-asset-batch__failures">
              <strong>Viewpoint issues</strong>
              <ul>
                {batch.failures.map((failure) => (
                  <li key={failure.job_id}>
                    {failure.panorama_id} · {failure.view_identifier}: {failure.reason_code.replaceAll('_', ' ')}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}

      {error && <p className="urban-asset-batch__error">{error}</p>}
      <div className="urban-asset-batch__actions">
        {!batch && (
          <button disabled={!analysisStreet || !billableInferenceApproved || state === 'starting'} onClick={onStart} type="button">
            {state === 'starting' ? 'Starting…' : 'Start Asset Analysis'}
          </button>
        )}
        {batch && batch.failures.length > 0 && !isActive && (
          <button onClick={onRetry} type="button">Retry failed viewpoints</button>
        )}
        {isActive && <span>Progress updates automatically.</span>}
      </div>
    </section>
  )
}

function UrbanAssetInventoryPanel({
  analysisStreet,
  category,
  counts,
  detail,
  detailState,
  error,
  evidenceNotice,
  modelProvider,
  state,
  total,
  scopeLabel,
}: {
  analysisStreet: ResolvedStreet | null
  category: UrbanAssetType | null
  counts: UrbanAssetCategoryCounts
  detail: UrbanAssetInventoryDetail | null
  detailState: 'idle' | 'loading' | 'ready' | 'error'
  error: string
  evidenceNotice: string
  modelProvider: UrbanAssetModelProvider
  state: 'idle' | 'loading' | 'ready' | 'error'
  total: number
  scopeLabel?: string
}) {
  const selectedLabel = assetCategories.find((item) => item.assetType === category)?.label
  return (
    <section className="urban-asset-inventory" aria-live="polite">
      <header>
        <div>
          <span>Saved {modelProvider === 'amazon-bedrock' ? 'Nova Lite' : 'YOLO'} Inventory</span>
          <small>{scopeLabel ?? (analysisStreet
            ? `Analysis Street: ${analysisStreet.display_name}`
            : 'Official study area')}</small>
        </div>
        <b>{category ? `${counts[category]} ${selectedLabel ?? 'assets'}` : `${Object.values(counts).reduce((sum, count) => sum + count, 0)} total`}</b>
      </header>
      <div className="urban-asset-counts" aria-label="Saved urban asset counts">
        {assetCategories.map((item) => (
          <div className={item.assetType === category ? 'is-active' : ''} key={item.assetType}>
            <span>{item.label}</span>
            <strong>{counts[item.assetType]}</strong>
          </div>
        ))}
      </div>
      <p>Saved detections may include repeated sightings. Symbols use verified asset positions when available; otherwise they show camera sighting locations.</p>

      {state === 'loading' && (
        <EmptyState title="Loading saved urban asset observations..." text="The inventory is being read without running model inference." />
      )}
      {state === 'error' && (
        <EmptyState title="Urban asset inventory unavailable" text={error} />
      )}
      {state === 'ready' && (!category || total === 0) && (
        <EmptyState
          title={category ? 'No saved detections are available for this selection.' : 'Select an asset category to show its symbols on the map.'}
          text={category
            ? 'Only saved detection results are displayed.'
            : 'Click a symbol to inspect its saved evidence.'}
        />
      )}
      {state === 'ready' && category && total > 0 && detailState === 'idle' && (
        <EmptyState
          title={`${total} saved ${selectedLabel ?? 'asset'} observation${total === 1 ? '' : 's'} available.`}
          text="Select an inventory marker on the map to view its saved evidence."
        />
      )}
      {detailState === 'loading' && (
        <EmptyState title="Loading observation details..." text="Retrieving the saved Step-13 observation and evidence references." />
      )}
      {detailState === 'error' && (
        <EmptyState title="Observation details unavailable" text={evidenceNotice} />
      )}
      {detailState === 'ready' && detail && (
        <div className="urban-asset-detail">
          <div className="urban-asset-detail__heading">
            <div>
              <span>Selected observation</span>
              <strong>{selectedLabel ?? detail.asset_type.replaceAll('_', ' ')}</strong>
            </div>
            <b>{Math.round(detail.confidence * 1000) / 10}% confidence</b>
          </div>
          <dl>
            <div><dt>Observation ID</dt><dd>{detail.observation_id}</dd></div>
            <div><dt>Review status</dt><dd>{detail.review_status.replaceAll('_', ' ')}</dd></div>
            <div><dt>Street ID</dt><dd>{detail.street_id ?? 'Unavailable'}</dd></div>
            <div><dt>Road ID</dt><dd>{detail.road_id ?? 'Unavailable'}</dd></div>
            <div>
              <dt>{detail.location_role === 'camera_observation'
                ? 'Camera observation location'
                : 'Observation location'}</dt>
              <dd>{inventoryCoordinates(detail.observation_location)}</dd>
            </div>
            <div>
              <dt>Verified physical asset location</dt>
              <dd>{detail.asset_location
                ? inventoryCoordinates(detail.asset_location)
                : 'Not verified'}</dd>
            </div>
            <div><dt>Model</dt><dd>{detail.model.model_name}</dd></div>
            <div><dt>Model version</dt><dd>{detail.model.model_version}</dd></div>
            <div><dt>Analysis timestamp</dt><dd>{new Date(detail.analysis_timestamp).toLocaleString()}</dd></div>
            <div><dt>Evidence records</dt><dd>{detail.evidence.length}</dd></div>
          </dl>
          <div className="urban-asset-evidence-list">
            {detail.evidence.map((evidence) => (
              <div key={evidence.evidence_id}>
                <strong>{evidence.source_type.replaceAll('_', ' ')}</strong>
                <span>{evidence.panorama_id
                  ? `Panorama ${evidence.panorama_id}`
                  : `Evidence ${evidence.evidence_id}`}</span>
                {(evidence.heading != null || evidence.pitch != null) && (
                  <small>
                    Heading {evidence.heading ?? 'Unavailable'} · Pitch {evidence.pitch ?? 'Unavailable'}
                  </small>
                )}
                {evidence.bounding_region && <small>Detection bounding region recorded</small>}
              </div>
            ))}
          </div>
          {evidenceNotice && <p className="urban-asset-evidence-notice">{evidenceNotice}</p>}
        </div>
      )}
    </section>
  )
}

function KpiGrid({ labels }: { labels: string[] }) {
  return (
    <div className="kpi-grid embedded-kpis">
      {labels.map((label) => <div key={label}><span>{label}</span><strong>—</strong></div>)}
    </div>
  )
}

function ChartGrid({
  labels,
  onStreetSelection,
}: {
  labels: string[]
  onStreetSelection: IntelligenceMapCallbacks['onFocusStreet']
}) {
  const [selectedChart, setSelectedChart] = useState('')
  return (
    <div className="chart-grid embedded-charts">
      {labels.map((label) => (
        <button
          aria-pressed={selectedChart === label}
          className={selectedChart === label ? 'is-active' : ''}
          data-street-focus-ready={Boolean(onStreetSelection)}
          key={label}
          onClick={() => setSelectedChart((current) => current === label ? '' : label)}
          type="button"
        >
          <strong>{label}</strong>
          <span>Analysis data will populate this visualization.</span>
          <i aria-hidden="true" />
        </button>
      ))}
    </div>
  )
}

function DashboardSection({
  domain,
  mapCallbacks,
}: {
  domain: PrimaryModule
  mapCallbacks: IntelligenceMapCallbacks
}) {
  const urban = domain === 'urban'
  const satellite = domain === 'satellite'
  const title = urban
    ? 'Urban Intelligence Dashboard'
    : satellite
      ? 'Satellite Intelligence Dashboard'
      : 'Building & Property Dashboard'
  const description = urban
    ? 'Visualize detected assets and street-level observations.'
    : satellite
      ? 'Visualize future satellite-based land and infrastructure observations.'
      : 'Visualize building characteristics and property-record comparison.'
  const kpis = urban
    ? ['Detected Assets', 'Streetlights', 'Electric Poles', 'Road Signs', 'Issues / Review']
    : satellite
      ? ['Solar Observations', 'Parking Areas', 'Buildings / Rooftops', 'Open-Space Observations']
      : ['Buildings', 'Commercial', 'Residential', 'Matched', 'Unmatched', 'Review Needed']
  const charts = urban
    ? ['Assets by Type', 'Assets by Street', 'Street Infrastructure', 'Road / Infrastructure Issues']
    : satellite
      ? ['Solar Potential by Area', 'Parking Facilities by Area', 'Building / Rooftop Observations', 'Land-Use / Open-Space Observations']
      : ['Buildings by Usage', 'Buildings by Visible Floors', 'Matched vs Unmatched', 'Unmatched Buildings by Street']
  return (
    <section className="embedded-dashboard">
      <header>
        <span>{title}</span>
        <p>{description}</p>
      </header>
      <KpiGrid labels={kpis} />
      <ChartGrid
        labels={charts}
        onStreetSelection={mapCallbacks.onFocusStreet}
      />
      {domain === 'property' && (
        <p className="dashboard-interaction-note">
          Future street selection will focus the logical street, highlight unmatched buildings,
          and open building evidence and property comparison.
        </p>
      )}
    </section>
  )
}

function SelectedRoadCard({
  road,
  location,
  logicalStreet,
  result,
  loading,
  selectionPending,
  notice,
  onToggle,
}: {
  road: RoadFeature | null
  location: RoadClickLocation | null
  logicalStreet: LogicalStreetContext | null
  result: ClickedStreetViewResult | null
  loading: boolean
  selectionPending: boolean
  notice: string
  onToggle: () => void
}) {
  if (!road) return <EmptyState title="Select a road on the map" text="Road and Street View context will appear here." />

  return (
    <div className="road-detail-card compact-road-card">
      <span>Selected map context</span>
      <h3>{road.properties.street_name || 'Unnamed road'}</h3>
      <dl>
        <div>
          <dt>Logical Street</dt>
          <dd>{logicalStreet?.displayName ?? '—'}</dd>
        </div>
        {logicalStreet?.streetName && (
          <div><dt>Project ID</dt><dd>{logicalStreet.internalLabel}</dd></div>
        )}
        <div><dt>Latitude</dt><dd>{location?.lat.toFixed(7) ?? '—'}</dd></div>
        <div><dt>Longitude</dt><dd>{location?.lng.toFixed(7) ?? '—'}</dd></div>
        <div><dt>Road type</dt><dd>{road.properties.road_type}</dd></div>
        <div>
          <dt>Street View</dt>
          <dd>{loading
            ? 'Checking…'
            : result?.availability === 'available'
              ? 'Available'
              : result?.availability === 'unavailable'
                ? 'Not available'
                : 'Check unavailable'}</dd>
        </div>
      </dl>
      <button className="road-selection-button" disabled={selectionPending} onClick={onToggle} type="button">
        {selectionPending
          ? 'Updating…'
          : road.properties.selected_for_analysis
            ? 'Remove from analysis streets'
            : 'Select for analysis'}
      </button>
      <p className="road-selection-notice" aria-live="polite">{notice}</p>
    </div>
  )
}

function UrbanModule({
  analysisStreet,
  assetBatch,
  assetBatchError,
  assetBatchState,
  inventoryCategory,
  inventoryModelProvider,
  inventoryCounts,
  inventoryDetail,
  inventoryDetailState,
  inventoryError,
  inventoryEvidenceNotice,
  inventoryObservationTotal,
  inventoryState,
  mapCallbacks,
  selectedRoad,
  location,
  logicalStreet,
  streetViewResult,
  streetViewLoading,
  selectionPending,
  selectionNotice,
  streetViewNotice,
  onInventoryCategoryChange,
  onRetryAssetBatch,
  onStartAssetBatch,
  onReviewEvidence,
  onIdentityReviewed,
  inventoryScopeLabel,
  onToggleRoadSelection,
}: Omit<
  IntelligenceWorkspaceProps,
  | 'analysisAddress'
  | 'analysisPreparation'
  | 'analysisStreetViewLocation'
  | 'currentLocation'
  | 'onAnalyzeCurrentLocation'
  | 'onResolvedStreetChange'
  | 'onObservationsChange'
>) {
  const [selectedAnalysis, setSelectedAnalysis] = useState<UrbanAnalysis | null>(null)

  const selectAsset = (assetType: UrbanAssetType) => {
    onInventoryCategoryChange(inventoryCategory === assetType ? null : assetType)
    setSelectedAnalysis(null)
    mapCallbacks.onClearMapResults('urban')
  }

  const selectAnalysis = (analysisId: UrbanAnalysis) => {
    setSelectedAnalysis((current) => current === analysisId ? null : analysisId)
    onInventoryCategoryChange(null)
    mapCallbacks.onClearMapResults('urban')
  }

  const emptyLabel = selectedAnalysis
    ? `No ${urbanAnalysisCategories.find((item) => item.id === selectedAnalysis)?.label.toLowerCase()} analysis available yet.`
    : 'No urban analysis available yet.'

  return (
    <>
      <UrbanAssetBatchPanel
        analysisStreet={analysisStreet}
        batch={assetBatch}
        error={assetBatchError}
        onRetry={onRetryAssetBatch}
        onStart={onStartAssetBatch}
        state={assetBatchState}
      />

      <section className="visual-analysis-section">
        {assetBatch && !['pending', 'running'].includes(assetBatch.status) && <AssetIdentityReview key={assetBatch.run_id} runId={assetBatch.run_id} onEvidence={onReviewEvidence} onReviewed={onIdentityReviewed} />}
        <h2>Street assets</h2>
        <div className="visual-card-grid compact-five-grid">
          {assetCategories.map((category) => (
            <button
              aria-label={category.label}
              aria-pressed={inventoryCategory === category.assetType}
              className={inventoryCategory === category.assetType ? 'is-active' : ''}
              key={category.id}
              onClick={() => selectAsset(category.assetType)}
              title={category.label}
              type="button"
            >
              <span><VisualIcon kind={category.id} /></span>
              <strong>{category.label}</strong>
            </button>
          ))}
        </div>
      </section>

      <UrbanAssetInventoryPanel
        scopeLabel={inventoryScopeLabel}
        analysisStreet={analysisStreet}
        category={inventoryCategory}
        modelProvider={inventoryModelProvider}
        counts={inventoryCounts}
        detail={inventoryDetail}
        detailState={inventoryDetailState}
        error={inventoryError}
        evidenceNotice={inventoryEvidenceNotice}
        state={inventoryState}
        total={inventoryObservationTotal}
      />

      <section className="visual-analysis-section urban-analysis-section">
        <h2>Urban Analysis</h2>
        <div className="visual-card-grid compact-five-grid">
          {urbanAnalysisCategories.map((category) => (
            <button
              aria-label={category.label}
              aria-pressed={selectedAnalysis === category.id}
              className={selectedAnalysis === category.id ? 'is-active' : ''}
              key={category.id}
              onClick={() => selectAnalysis(category.id)}
              title={category.label}
              type="button"
            >
              <span><VisualIcon kind={category.visual} /></span>
              <strong>{category.label}</strong>
            </button>
          ))}
        </div>
      </section>

      {selectedAnalysis && (
        <EmptyState title={emptyLabel} text="Future results will filter the map and update the dashboard below." />
      )}
      <DashboardSection domain="urban" mapCallbacks={mapCallbacks} />

      <section className="selected-map-context simplified-map-context">
        <h2>Selected Map Context</h2>
        <SelectedRoadCard
          loading={streetViewLoading}
          location={location}
          logicalStreet={logicalStreet}
          notice={selectionNotice || streetViewNotice}
          onToggle={onToggleRoadSelection}
          result={streetViewResult}
          road={selectedRoad}
          selectionPending={selectionPending}
        />
      </section>
    </>
  )
}

function PropertyModule({ mapCallbacks }: { mapCallbacks: IntelligenceMapCallbacks }) {
  const [selectedCharacteristic, setSelectedCharacteristic] = useState('')
  const [searchContext, setSearchContext] = useState<PropertySearchContext | null>(null)
  const [propertyResults] = useState<PropertyComparisonData[]>([])
  const [selectedComparison, setSelectedComparison] = useState<PropertyComparisonData | null>(null)
  const [matchFilter, setMatchFilter] = useState<PropertyResultFilter>('all')
  const [taskFilterSelected, setTaskFilterSelected] = useState(false)

  const selectCharacteristic = (id: VisualKind) => {
    setSelectedCharacteristic((current) => current === id ? '' : id)
    mapCallbacks.onClearMapResults('property')
  }

  const selectPropertyResult = (result: PropertyComparisonData) => {
    setSelectedComparison(result)
    if (result.latitude != null && result.longitude != null) {
      mapCallbacks.onFocusRecord({
        domain: 'property',
        recordId: result.propertyId || result.buildingId || 'property-result',
        latitude: result.latitude,
        longitude: result.longitude,
        zoom: 19,
      })
    }
  }

  return (
    <>
      <div className="property-search simplified-property-search">
        <SearchPanel
          compact
          onSearch={(context) => {
            setSearchContext(context)
            setSelectedComparison(null)
            mapCallbacks.onClearMapResults('property')
          }}
        />
      </div>

      <section className="visual-analysis-section building-characteristics">
        <h2>Building Characteristics</h2>
        <div className="visual-card-grid characteristic-grid compact-five-grid">
          {characteristicCategories.map((category) => (
            <button
              aria-label={category.label}
              aria-pressed={selectedCharacteristic === category.id}
              className={selectedCharacteristic === category.id ? 'is-active' : ''}
              key={category.id}
              onClick={() => selectCharacteristic(category.id)}
              title={category.label}
              type="button"
            >
              <span><VisualIcon kind={category.id} /></span>
              <strong>{category.label}</strong>
            </button>
          ))}
        </div>
        <EmptyState
          title={selectedCharacteristic
            ? `No ${characteristicCategories.find((item) => item.id === selectedCharacteristic)?.label.toLowerCase()} analysis available yet.`
            : 'No building analysis available yet.'}
          text="Residential, commercial, mixed-use and visible-floor observations will appear here after analysis."
        />
      </section>

      <PropertyMatchingPanel
        activeFilter={matchFilter}
        comparison={selectedComparison}
        context={searchContext}
        onFilterChange={(filter) => {
          setMatchFilter(filter)
          setTaskFilterSelected(false)
          mapCallbacks.onClearMapResults('property')
        }}
        onSelectResult={selectPropertyResult}
        results={propertyResults}
      />

      <section className="task-five-section">
        <span>Property Review</span>
        <button
          aria-pressed={taskFilterSelected}
          className={`task-five-card${taskFilterSelected ? ' is-active' : ''}`}
          onClick={() => {
            setTaskFilterSelected((current) => !current)
            mapCallbacks.onClearMapResults('property')
          }}
          type="button"
        >
          <span><VisualIcon kind="commercial" /></span>
          <div><strong>Unmatched Commercial &gt;2 Floors</strong><small>Commercial buildings with more than two visible floors without a matching property record.</small></div>
          <b aria-hidden="true">→</b>
        </button>
      </section>

      <DashboardSection domain="property" mapCallbacks={mapCallbacks} />
    </>
  )
}

function SatelliteModule({ mapCallbacks }: { mapCallbacks: IntelligenceMapCallbacks }) {
  const [selectedAnalysis, setSelectedAnalysis] = useState('')
  const selectedLabel = satelliteCategories.find((item) => item.id === selectedAnalysis)?.label

  return (
    <>
      <section className="visual-analysis-section satellite-analysis-section">
        <h2>Satellite Analysis</h2>
        <div className="visual-card-grid satellite-card-grid">
          {satelliteCategories.map((category) => (
            <button
              aria-label={category.label}
              aria-pressed={selectedAnalysis === category.id}
              className={selectedAnalysis === category.id ? 'is-active' : ''}
              key={category.id}
              onClick={() => {
                setSelectedAnalysis((current) => current === category.id ? '' : category.id)
                mapCallbacks.onClearMapResults('satellite')
              }}
              title={category.description}
              type="button"
            >
              <span><VisualIcon kind={category.id} /></span>
              <strong>{category.label}</strong>
            </button>
          ))}
        </div>
        <p className="satellite-observation-note">
          Satellite results will be observation-based. No imagery source or analytical processing is connected yet.
        </p>
      </section>
      <EmptyState
        title={selectedLabel ? `No ${selectedLabel.toLowerCase()} analysis available yet.` : 'No satellite analysis available yet.'}
        text="Future results can focus a map location or polygon and open evidence details without replacing the Google basemap."
      />
      <DashboardSection domain="satellite" mapCallbacks={mapCallbacks} />
    </>
  )
}

function IntelligenceWorkspace({
  analysisAddress,
  analysisPreparation,
  analysisStreet,
  analysisStreetViewLocation,
  assetBatch,
  assetBatchError,
  assetBatchState,
  currentLocation,
  selectedRoad,
  location,
  logicalStreet,
  streetViewResult,
  streetViewLoading,
  selectionPending,
  selectionNotice,
  streetViewNotice,
  onToggleRoadSelection,
  mapCallbacks,
  onAnalyzeCurrentLocation,
  onRetryAssetBatch,
  onStartAssetBatch,
  onReviewEvidence,
  onIdentityReviewed,
  onAreaInventoryScope,
  inventoryScopeLabel,
  onResolvedStreetChange,
  onObservationsChange,
  inventoryCategory,
  inventoryModelProvider,
  inventoryCounts,
  inventoryDetail,
  inventoryDetailState,
  inventoryError,
  inventoryEvidenceNotice,
  inventoryObservationTotal,
  inventoryState,
  onInventoryCategoryChange,
}: IntelligenceWorkspaceProps) {
  const [primaryModule, setPrimaryModule] = useState<PrimaryModule>('urban')

  const selectModule = (module: PrimaryModule) => {
    setPrimaryModule(module)
    mapCallbacks.onClearMapResults(module)
  }

  return (
    <aside className="workspace-intelligence intelligence-workspace simplified-intelligence-workspace">
      <PreAiWorkspace
        analysisAddress={analysisAddress}
        analysisPreparation={analysisPreparation}
        analysisStreet={analysisStreet}
        analysisStreetViewLocation={analysisStreetViewLocation}
        currentLocation={currentLocation}
        onDomainChange={(domain) => {
          if (domain === 'location') return
          const module = domain === 'building_property'
            ? 'property'
            : domain === 'satellite_intelligence'
              ? 'satellite'
              : 'urban'
          setPrimaryModule(module)
          mapCallbacks.onClearMapResults(module)
        }}
        onObservationsChange={onObservationsChange}
        onAnalyzeCurrentLocation={onAnalyzeCurrentLocation}
        onResolvedStreetChange={onResolvedStreetChange}
      />

      <div className="intelligence-capabilities-heading">
        <span>Street Visuals 360 Intelligence</span>
      </div>
      <div className="primary-module-grid" aria-label="Primary intelligence module">
        <button
          aria-pressed={primaryModule === 'urban'}
          className={primaryModule === 'urban' ? 'is-active' : ''}
          onClick={() => selectModule('urban')}
          type="button"
        >
          <span><VisualIcon kind="urban" /></span>
          <div><strong>Urban Intelligence</strong><small>Street assets and infrastructure analysis</small></div>
        </button>
        <button
          aria-pressed={primaryModule === 'property'}
          className={primaryModule === 'property' ? 'is-active' : ''}
          onClick={() => selectModule('property')}
          type="button"
        >
          <span><VisualIcon kind="property" /></span>
          <div><strong>Building &amp; Property</strong><small>Building characteristics and property intelligence</small></div>
        </button>
        <button
          aria-pressed={primaryModule === 'satellite'}
          className={primaryModule === 'satellite' ? 'is-active' : ''}
          onClick={() => selectModule('satellite')}
          type="button"
        >
          <span><VisualIcon kind="satellite" /></span>
          <div><strong>Satellite Intelligence</strong><small>Satellite-based land and infrastructure analysis</small></div>
        </button>
      </div>

      <div className="intelligence-workspace__scroll simplified-workspace-scroll">
        {primaryModule === 'urban' ? (
          <UrbanModule
            analysisStreet={analysisStreet}
            assetBatch={assetBatch}
            assetBatchError={assetBatchError}
            assetBatchState={assetBatchState}
            inventoryCategory={inventoryCategory}
            inventoryModelProvider={inventoryModelProvider}
            inventoryCounts={inventoryCounts}
            inventoryDetail={inventoryDetail}
            inventoryDetailState={inventoryDetailState}
            inventoryError={inventoryError}
            inventoryEvidenceNotice={inventoryEvidenceNotice}
            inventoryObservationTotal={inventoryObservationTotal}
            inventoryState={inventoryState}
            location={location}
            logicalStreet={logicalStreet}
            mapCallbacks={mapCallbacks}
            onToggleRoadSelection={onToggleRoadSelection}
            onInventoryCategoryChange={onInventoryCategoryChange}
            onRetryAssetBatch={onRetryAssetBatch}
            onStartAssetBatch={onStartAssetBatch}
            onReviewEvidence={onReviewEvidence}
            onIdentityReviewed={onIdentityReviewed}
            onAreaInventoryScope={onAreaInventoryScope}
            inventoryScopeLabel={inventoryScopeLabel}
            selectedRoad={selectedRoad}
            selectionNotice={selectionNotice}
            selectionPending={selectionPending}
            streetViewLoading={streetViewLoading}
            streetViewNotice={streetViewNotice}
            streetViewResult={streetViewResult}
          />
        ) : primaryModule === 'property'
          ? <PropertyModule mapCallbacks={mapCallbacks} />
          : <SatelliteModule mapCallbacks={mapCallbacks} />}
        <p className="inspector-footnote">Inventory views use saved observations only and never trigger model inference. No detections or property records are fabricated.</p>
      </div>
    </aside>
  )
}

export default IntelligenceWorkspace
