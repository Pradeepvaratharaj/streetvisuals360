import { useEffect, useRef, useState, type ReactNode } from 'react'
import { assetSymbolDrawing } from '../services/assetSymbols'
import { formatSquareMetresAndAcres } from '../utils/areaUnits'
import AssetIdentityReview from './AssetIdentityReview'
import BuildingAreaBatch from './BuildingAreaBatch'
import BuildingFootprintComparison from './BuildingFootprintComparison'
import RooftopSolarReview from './RooftopSolarReview'
import PreAiWorkspace from './PreAiWorkspace'
import {
  AIPerformancePanel,
  BarChart,
  DashboardFrame,
  DashboardState,
  DashboardTabs,
  DonutChart,
  MetricCard,
  type IntelligenceDashboardTab,
} from './intelligence/ProfessionalDashboard'
import type {
  BuildingObservation as SavedBuildingObservation,
  AssistantBuildingUseClass,
  BuildingAreaProgress,
  BuildingStreetBatchProgress,
  ClickedStreetViewResult,
  CoarseScreeningItem,
  CurrentLocationContext,
  LocationAddress,
  PreAiObservation,
  ResolvedStreet,
  RoadFeature,
  SolarPotentialScan,
  OpenSpaceResponse,
  RooftopBuilding,
  RooftopStatistics,
  StreetPreparation,
  UrbanAssetCategoryCounts,
  UrbanAssetBatchProgress,
  UrbanAssetInventoryDetail,
  UrbanAssetInventoryItem,
  UrbanAssetModelProvider,
  UrbanAssetModelView,
  UrbanAssetType,
  UrbanGapAsset,
  UrbanVisualResults,
  UrbanVisualCategory,
  StreetRangeAnalysisResult,
  StreetRangeDomain,
} from '../services/api'
import type {
  IntelligenceMapCallbacks,
} from '../types/intelligence'
import type { IntelligenceMapModule, SatelliteAnalysis } from '../utils/mapObservationVisibility'
import type { UrbanVisualEntry } from '../utils/urbanVisualAnalysis'
import {
  buildingAirConditionerDetections,
  buildingFloorMarkerColor,
  buildingUseForDisplay,
  buildingPanoramaKey,
  buildingSightingIdentifier,
  buildingUseCode,
  buildingUseColor,
  buildingUseLabel,
  matchesBuildingCharacteristic,
  type BuildingFloorFilter,
} from '../utils/buildingSightings'
import type { LogicalStreetContext, RoadClickLocation } from './GoogleStudyAreaMap'
import UrbanCategoryDashboard from './intelligence/UrbanCategoryDashboard'

type PrimaryModule = IntelligenceMapModule
type AssetBatchLoadState = 'not_analyzed' | 'starting' | 'tracking' | 'ready' | 'error'
type UrbanAnalysis =
  | 'road'
  | 'utility'
  | 'trees'
  | 'road-condition'
  | 'accessibility'
  | 'infrastructure-condition'
  | 'gap-analysis'
  | 'maintenance'
  | 'field-verification'

type DashboardUrbanAnalysis = Exclude<UrbanAnalysis, 'utility'>
type UrbanAnalysisRequest = { analysis: DashboardUrbanAnalysis; requestId: number }

function isUrbanVisualCategory(value: UrbanAnalysis | null): value is UrbanVisualCategory {
  return value === 'road' || value === 'road-condition' || value === 'accessibility'
    || value === 'gap-analysis' || value === 'infrastructure-condition'
    || value === 'maintenance'
}

function isUrbanGapAsset(value: string): value is UrbanGapAsset {
  return value === 'road_sign' || value === 'electric_pole' || value === 'street_light'
    || value === 'transformer' || value === 'dustbin' || value === 'street_board' || value === 'tree'
}

type VisualKind =
  | 'urban'
  | 'property'
  | 'traffic-signal'
  | 'electric-pole'
  | 'streetlight'
  | 'transformer'
  | 'trees'
  | 'utility'
  | 'road'
  | 'dustbin'
  | 'signboard'
  | 'building-usage'
  | 'mixed-use'
  | 'floors'
  | 'air-conditioner'
  | 'building-type'
  | 'commercial'
  | 'ocr'
  | 'confidence'
  | 'religious-place'
  | 'education'
  | 'industry'
  | 'government-building'
  | 'group-residential'
  | 'group-mixed-use'
  | 'group-commercial'
  | 'group-public'
  | 'group-industrial'
  | 'group-unclassified'
  | 'road-condition'
  | 'accessibility'
  | 'infrastructure-condition'
  | 'gap-analysis'
  | 'maintenance'
  | 'field-verification'
  | 'satellite'
  | 'solar'
  | 'solar-detection'
  | 'rooftop'
  | 'open-space'

type IntelligenceWorkspaceProps = {
  mapChatMode?: boolean
  onOpenMapChat?: () => void
  onCloseMapChat?: () => void
  accessibilityFindingCount: number | null
  onRefreshUrbanVisualResults: () => void
  analysisAddress: LocationAddress | null
  analysisPreparation: StreetPreparation | null
  analysisStreet: ResolvedStreet | null
  analysisStreetViewLocation: RoadClickLocation | null
  assetBatch: UrbanAssetBatchProgress | null
  assetBatchError: string
  assetBatchState: AssetBatchLoadState
  buildingBatch: BuildingStreetBatchProgress | null
  buildingBatchState: AssetBatchLoadState
  buildingBatchError: string
  buildingObservations: SavedBuildingObservation[]
  buildingObservationState: 'idle' | 'loading' | 'ready' | 'error'
  buildingAreaRunId: number | null
  buildingAreaObservationState: 'idle' | 'loading' | 'ready' | 'error'
  selectedBuildingObservationId: number | null
  selectedBuildingAirConditionerIndex: number | null
  selectedBuildingPanoramaKey: string | null
  selectedBuildingCharacteristic: string
  selectedBuildingFloorFilter: BuildingFloorFilter | null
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
  onAnalyzeCurrentLocation: () => Promise<ResolvedStreet>
  onStartBuildingBatch: (streetId: string) => Promise<void>
  onRetryAssetBatch: () => void
  onStartAssetBatch: () => void
  onRetryBuildingBatch: () => void
  onBuildingObservationSelect: (
    observationId: number,
    panoramaKey?: string,
    airConditionerIndex?: number,
  ) => void
  onBuildingCharacteristicChange: (characteristic: string) => void
  onBuildingFloorFilterChange: (floor: BuildingFloorFilter | null) => void
  onClearBuildingPanoramaSelection: () => void
  onBuildingAreaRunChange: (
    runId: number | null,
    status: BuildingAreaProgress['status'] | null,
  ) => void
  onReviewEvidence: (id: number) => void
  onUrbanVisualEvidenceOpen: (entry: UrbanVisualEntry) => void
  onIdentityReviewed: () => void
  onAreaInventoryScope: (scope: { streetId: string | null; label: string } | null) => void
  inventoryScopeLabel?: string
  onResolvedStreetChange: (
    street: ResolvedStreet | null,
    preparation?: StreetPreparation | null,
  ) => void
  onObservationsChange: (observations: PreAiObservation[]) => void
  onUrbanQueryResults: (observations: UrbanAssetInventoryItem[] | null) => void
  onBuildingQueryResults: (observations: SavedBuildingObservation[] | null) => void
  onBuildingUseFilterChange: (useClass: AssistantBuildingUseClass | null) => void
  onQueryGapResults: (locations: Array<{ lat: number; lng: number }> | null) => void
  onSpatialAnalysisChange: (analysis: import('../services/api').AssistantSpatialAnalysis | null) => void
  onSatelliteQueryResults: (buildingIds: string[]) => void
  onPrimaryModuleChange: (module: PrimaryModule) => void
  streetRangeDrawing: boolean
  streetRangeBusy: boolean
  streetRangeDomain: StreetRangeDomain | null
  streetRangeResult: StreetRangeAnalysisResult | null
  streetRangeError: string
  onStartStreetRange: () => void
  onCancelStreetRange: () => void
  inventoryCategory: UrbanAssetType | null
  inventoryModelProvider: UrbanAssetModelView
  inventoryIncludeArchivedYolo: boolean
  inventoryCounts: UrbanAssetCategoryCounts
  inventoryCountsByModel: Record<UrbanAssetModelProvider, UrbanAssetCategoryCounts>
  inventoryDetail: UrbanAssetInventoryDetail | null
  inventoryDetailState: 'idle' | 'loading' | 'ready' | 'error'
  inventoryError: string
  inventoryEvidenceNotice: string
  inventoryObservationTotal: number
  inventoryObservations: UrbanAssetInventoryItem[]
  inventoryState: 'idle' | 'loading' | 'ready' | 'error'
  urbanVisualResults: UrbanVisualResults | null
  onInventoryCategoryChange: (category: UrbanAssetType | null) => void
  onInventoryModelProviderChange: (provider: UrbanAssetModelView) => void
  onInventoryIncludeArchivedYoloChange: (includeArchivedYolo: boolean) => void
  satelliteAnalysis: SatelliteAnalysis
  onSatelliteAnalysisChange: (analysis: SatelliteAnalysis) => void
  solarPotentialSelected: boolean
  solarScan: SolarPotentialScan | null
  solarScanError: string
  solarScanStarting: boolean
  onSolarPotentialChange: (selected: boolean) => void
  openSpace: OpenSpaceResponse | null
  onOpenSpaceChange: (selected: boolean) => void
  selectedOpenSpaceId: string | null
  coarseScreening: CoarseScreeningItem[]
  rooftopBuildings: RooftopBuilding[]
  rooftopStatistics: RooftopStatistics | null
  rooftopReviewState: 'idle' | 'loading' | 'ready' | 'error'
  selectedRooftopBuilding: RooftopBuilding | null
  onRooftopBuildingSelect: (buildingId: string) => void
  onRooftopBuildingsHighlight: (buildingIds: string[]) => void
  onRooftopReviewSaved: (building: RooftopBuilding) => void
}

const assetCategories: Array<{ id: VisualKind; label: string; assetType: UrbanAssetType }> = [
  { id: 'traffic-signal', label: 'Road Signs', assetType: 'road_sign' },
  { id: 'electric-pole', label: 'Electric Pole', assetType: 'electric_pole' },
  { id: 'streetlight', label: 'Street Light', assetType: 'street_light' },
  { id: 'transformer', label: 'Transformer', assetType: 'transformer' },
  { id: 'dustbin', label: 'Dustbin', assetType: 'dustbin' },
  { id: 'signboard', label: 'Street & Name Board', assetType: 'street_board' },
]

function sumUrbanAssetCounts(counts: UrbanAssetCategoryCounts): number {
  return assetCategories.reduce((total, { assetType }) => total + counts[assetType], 0)
}

const streetAssetCategories: Array<{
  id: VisualKind
  label: string
  assetType: UrbanAssetType
}> = [
  { id: 'traffic-signal', label: 'Road Signs', assetType: 'road_sign' },
  { id: 'electric-pole', label: 'Electric Pole', assetType: 'electric_pole' },
  { id: 'streetlight', label: 'Street Light', assetType: 'street_light' },
  { id: 'transformer', label: 'Transformer', assetType: 'transformer' },
  { id: 'dustbin', label: 'Dustbin', assetType: 'dustbin' },
  { id: 'signboard', label: 'Street & Name Board', assetType: 'street_board' },
]

const urbanAnalysisCategories: Array<{
  id: UrbanAnalysis
  label: string
  visual: VisualKind
  meaning: string
  detectable: string[]
}> = [
  {
    id: 'road',
    label: 'Road Features',
    visual: 'road',
    meaning: 'Identify physical road characteristics.',
    detectable: ['Road markings', 'Speed breakers', 'Medians', 'Lane dividers', 'Junctions', 'Pedestrian crossings', 'Traffic islands'],
  },
  {
    id: 'road-condition',
    label: 'Road Condition',
    visual: 'road-condition',
    meaning: 'Analyze the visible condition of roads.',
    detectable: ['Potholes', 'Cracks', 'Damaged road surfaces', 'Broken pavement', 'Waterlogging', 'Visible road deterioration'],
  },
  {
    id: 'trees',
    label: 'Trees',
    visual: 'trees',
    meaning: 'Analyze roadside trees and greenery.',
    detectable: ['Roadside trees', 'Approximate tree counts', 'Visible canopy', 'Overhanging branches', 'Vegetation obstructing signs'],
  },
  {
    id: 'accessibility',
    label: 'Accessibility',
    visual: 'accessibility',
    meaning: 'Evaluate pedestrian accessibility.',
    detectable: ['Sidewalks', 'Wheelchair ramps', 'Obstructed footpaths', 'Pedestrian crossings', 'Missing curb ramps', 'Visible accessibility barriers'],
  },
  {
    id: 'infrastructure-condition',
    label: 'Infrastructure Condition',
    visual: 'infrastructure-condition',
    meaning: 'Assess the visible condition of public infrastructure.',
    detectable: ['Damaged streetlights', 'Leaning poles', 'Broken signboards', 'Damaged electrical cabinets', 'Damaged street furniture'],
  },
  {
    id: 'gap-analysis',
    label: 'Infrastructure Gap Analysis',
    visual: 'gap-analysis',
    meaning: 'Identify locations where infrastructure may be missing.',
    detectable: ['Streets without visible streetlights', 'Missing pedestrian crossings', 'Areas without visible dustbins', 'Apparent gaps in sidewalks'],
  },
  {
    id: 'maintenance',
    label: 'Maintenance',
    visual: 'maintenance',
    meaning: 'Identify infrastructure that may require maintenance.',
    detectable: ['Overgrown vegetation', 'Overflowing bins', 'Damaged signs', 'Debris', 'Blocked drains', 'Visibly deteriorated infrastructure'],
  },
  {
    id: 'field-verification',
    label: 'Field Verification',
    visual: 'field-verification',
    meaning: 'Compare AI observations with existing municipal records.',
    detectable: ['Visibly present recorded assets', 'Possible missing assets', 'Potential record mismatches'],
  },
]

const characteristicCategories: Array<{ id: VisualKind; label: string }> = [
  { id: 'building-usage', label: 'Residential' },
  { id: 'commercial', label: 'Commercial' },
  { id: 'mixed-use', label: 'Residential + Commercial' },
  { id: 'floors', label: 'Visible Floors' },
  { id: 'air-conditioner', label: 'AC Condensing Unit' },
  { id: 'education', label: 'Educational' },
  { id: 'government-building', label: 'Public Services' },
  { id: 'religious-place', label: 'Religious' },
  { id: 'industry', label: 'Industrial' },
  { id: 'ocr', label: 'Visible Signage / OCR' },
]

const satelliteCategories: Array<{ id: VisualKind; label: string; description: string }> = [
  { id: 'solar', label: 'Solar Potential', description: 'Estimate rooftop solar capacity and bi-monthly generation across the study area.' },
  { id: 'solar-detection', label: 'Solar Detection', description: 'Visible rooftop solar panels recorded through human review; AI results are labeled separately.' },
  { id: 'rooftop', label: 'Rooftop', description: 'Review rooftop areas and roof-related building context.' },
  { id: 'open-space', label: 'Open Space & Land Use', description: 'Visible open areas, vegetation and broad land-use observations.' },
]

function VisualIcon({ kind }: { kind: VisualKind }) {
  const assetKinds: Partial<Record<VisualKind, UrbanAssetType>> = {
    'traffic-signal': 'road_sign', 'electric-pole': 'electric_pole',
    streetlight: 'street_light', dustbin: 'dustbin', signboard: 'street_board',
    trees: 'tree',
    'government-building': 'government_building',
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
    case 'transformer':
      drawing = <><rect x="12" y="13" width="24" height="25" rx="3" /><path d="M18 13V8h12v5M18 20h12M18 26h12M19 38v5M29 38v5M8 43h32" /><circle cx="18" cy="32" r="2" /><circle cx="30" cy="32" r="2" /></>
      break
    case 'trees':
      drawing = <><path d="M24 43V29M17 43h14" /><path d="M24 7c-7 0-11 5-10 11-5 2-6 9-2 13 3 3 8 3 12 0 4 3 9 3 12 0 4-4 3-11-2-13 1-6-3-11-10-11z" /></>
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
    case 'mixed-use':
      drawing = <><path d="M7 43V20l13-8 13 8v23z" /><path d="M13 25h5v5h-5zM23 25h5v5h-5zM18 35h7v8M33 23h9v20h-9z" /><path d="M32 23l5-6 5 6M35 29h5M35 34h5" /></>
      break
    case 'floors':
      drawing = <><path d="M11 43V7h26v36M11 18h26M11 30h26" /><path d="M17 12h5M27 12h5M17 23h5M27 23h5M17 35h5M27 35h5" /></>
      break
    case 'air-conditioner':
      drawing = <><rect x="8" y="13" width="32" height="24" rx="4" /><circle cx="24" cy="25" r="7" /><path d="M24 18v14M17 25h14M19 20l10 10M29 20L19 30M13 42h22M16 37v5M32 37v5" /></>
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
    case 'solar-detection':
      drawing = <><path d="M5 22h26l4 16H9zM11 28h21M13 34h21M18 22l-2 16M26 22l2 16" /><circle cx="35" cy="14" r="7" /><path d="M40 19l5 5M32 14l2 2 4-4" /></>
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

function BuildingUseBadge({ buildingUse }: { buildingUse: string }) {
  const visualKind: VisualKind | null = buildingUse === 'residential'
    ? 'building-usage'
    : buildingUse === 'commercial'
      ? 'commercial'
      : buildingUse === 'mixed_use'
        ? 'mixed-use'
        : null
  return (
    <b
      className={visualKind ? 'has-visual-icon' : undefined}
      style={{ backgroundColor: buildingUseColor(buildingUse) }}
    >
      {visualKind
        ? <VisualIcon kind={visualKind} />
        : buildingUseCode(buildingUse)}
    </b>
  )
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

function UrbanAssetInventoryPanel({
  analysisStreet,
  category,
  counts,
  detail,
  detailState,
  error,
  evidenceNotice,
  modelProvider,
  modelCounts,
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
  modelProvider: UrbanAssetModelView
  modelCounts: Record<UrbanAssetModelProvider, UrbanAssetCategoryCounts>
  state: 'idle' | 'loading' | 'ready' | 'error'
  total: number
  scopeLabel?: string
}) {
  const selectedLabel = assetCategories.find((item) => item.assetType === category)?.label
  const modelLabel = modelProvider === 'all'
    ? 'Both models'
    : modelProvider === 'amazon-bedrock'
      ? 'Nova Lite'
      : 'YOLO'
  const modelRows: Array<{ provider: UrbanAssetModelProvider; label: string }> =
    modelProvider === 'all'
      ? [
          { provider: 'ultralytics', label: 'YOLO' },
          { provider: 'amazon-bedrock', label: 'Nova Lite' },
        ]
      : [{
          provider: modelProvider,
          label: modelProvider === 'ultralytics' ? 'YOLO' : 'Nova Lite',
        }]
  return (
    <section className="urban-asset-inventory" aria-live="polite">
      <header>
        <div>
          <span>{category === 'tree' ? 'Saved Tree Observations · Urban Analysis' : 'Saved Urban Asset Observations'}</span>
          <small>{scopeLabel ?? (analysisStreet
            ? `Analysis Street: ${analysisStreet.display_name}`
            : 'Official study area')}</small>
        </div>
        <b>{category
          ? `${counts[category]} ${selectedLabel ?? 'assets'} · ${modelLabel}`
          : `${modelLabel}: ${sumUrbanAssetCounts(counts)} total`}</b>
      </header>
      <div className="urban-asset-model-counts-wrap">
        <table className="urban-asset-model-counts" aria-label="Observation counts by model and asset type">
          <thead>
            <tr>
              <th scope="col">Asset type</th>
              {modelRows.map(({ provider, label }) => (
                <th key={provider} scope="col">{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {assetCategories.map((item) => (
              <tr className={item.assetType === category ? 'is-active' : ''} key={item.assetType}>
                <th scope="row">{item.label}</th>
                {modelRows.map(({ provider }) => (
                  <td key={provider}>{modelCounts[provider][item.assetType]}</td>
                ))}
              </tr>
            ))}
            <tr className="urban-asset-model-counts__total">
              <th scope="row">Total</th>
              {modelRows.map(({ provider }) => (
                <td key={provider}>
                  {sumUrbanAssetCounts(modelCounts[provider])}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>

      {state === 'loading' && (
        <EmptyState title="Loading saved urban asset observations..." text="The inventory is being read without running model inference." />
      )}
      {state === 'error' && (
        <EmptyState title="Urban asset inventory unavailable" text={error} />
      )}
      {state === 'ready' && total === 0 && (
        <EmptyState
          title="No saved detections are available for this selection."
          text="Only saved detection results are displayed."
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

type DashboardModelFilter = 'all' | UrbanAssetModelProvider

function UrbanObservationDashboard({
  address,
  analysisStreet,
  batch,
  category,
  detail,
  countsByModel,
  includeArchivedYolo,
  inventoryState,
  observations,
  selectedAnalysis,
  modelFilter,
  onModelFilterChange,
  onIncludeArchivedYoloChange,
  onCategoryChange,
  onAnalysisClear,
  onFocusFinding,
  onOpenObservation,
  onReviewSaved,
  scopeLabel,
  visualResults,
}: {
  address: LocationAddress | null
  analysisStreet: ResolvedStreet | null
  batch: UrbanAssetBatchProgress | null
  category: UrbanAssetType | null
  detail: UrbanAssetInventoryDetail | null
  countsByModel: Record<UrbanAssetModelProvider, UrbanAssetCategoryCounts>
  includeArchivedYolo: boolean
  inventoryState: IntelligenceWorkspaceProps['inventoryState']
  observations: UrbanAssetInventoryItem[]
  selectedAnalysis: UrbanAnalysis | null
  modelFilter: DashboardModelFilter
  onModelFilterChange: (provider: UrbanAssetModelView) => void
  onIncludeArchivedYoloChange: (includeArchivedYolo: boolean) => void
  onCategoryChange: (category: UrbanAssetType | null) => void
  onAnalysisClear: () => void
  onFocusFinding: (record: { finding: import('../services/api').UrbanVisualFinding; view: import('../services/api').UrbanVisualView }) => void
  onOpenObservation: (observationId: number) => void
  onReviewSaved: () => void
  scopeLabel?: string
  visualResults: UrbanVisualResults | null
}) {
  const [dashboardTab, setDashboardTab] = useState<IntelligenceDashboardTab>('overview')
  const yoloTotal = sumUrbanAssetCounts(countsByModel.ultralytics)
  const novaTotal = sumUrbanAssetCounts(countsByModel['amazon-bedrock'])
  const total = modelFilter === 'ultralytics'
    ? yoloTotal
    : modelFilter === 'amazon-bedrock'
      ? novaTotal
      : yoloTotal + novaTotal
  const chartRows = assetCategories.map((item) => {
    const yolo = countsByModel.ultralytics[item.assetType]
    const nova = countsByModel['amazon-bedrock'][item.assetType]
    return {
      ...item,
      yolo,
      nova,
      value: modelFilter === 'ultralytics' ? yolo : modelFilter === 'amazon-bedrock' ? nova : yolo + nova,
    }
  })
  const maxValue = Math.max(1, ...chartRows.map((row) => row.value))
  const comparisonMax = Math.max(1, ...chartRows.flatMap((item) => [item.yolo, item.nova]))
  const combinedTotal = yoloTotal + novaTotal
  const yoloShare = combinedTotal > 0 ? Math.round((yoloTotal / combinedTotal) * 100) : 0
  const surveyProgress = batch?.total_viewpoints
    ? Math.round((batch.processed_viewpoints / batch.total_viewpoints) * 100)
    : null
  const varianceRows = [...chartRows]
    .map((row) => ({ ...row, difference: Math.abs(row.yolo - row.nova) }))
    .sort((a, b) => b.difference - a.difference)
  const categoriesNeedingComparison = varianceRows.filter((row) => row.difference > 0).length
  const streetLabel = analysisStreet?.display_name || address?.street_name || 'Official study area'
  const administrativePath = [
    { level: 'District', value: address?.district },
    { level: 'Taluk', value: address?.taluk },
    { level: 'Village / locality', value: address?.locality },
    { level: 'Street', value: streetLabel, active: Boolean(analysisStreet || address?.street_name) },
  ]

  const selectCategory = (assetType: UrbanAssetType) => {
    onCategoryChange(category === assetType ? null : assetType)
  }

  const dashboardStatus = inventoryState === 'loading'
    ? 'loading'
    : inventoryState === 'error'
      ? 'error'
      : total === 0
        ? 'empty'
        : 'ready'
  const selectedAssetLabel = category
    ? assetCategories.find((item) => item.assetType === category)?.label
    : null

  if (category || selectedAnalysis) {
    return (
      <UrbanCategoryDashboard
        analysis={selectedAnalysis === 'utility' ? null : selectedAnalysis}
        assetCategory={category}
        batch={batch}
        detail={detail}
        inventoryState={inventoryState}
        observations={observations}
        onClear={() => {
          onCategoryChange(null)
          onAnalysisClear()
        }}
        onFocusFinding={onFocusFinding}
        onOpenObservation={onOpenObservation}
        onReviewSaved={onReviewSaved}
        scope={scopeLabel ?? 'Official study area'}
        total={category ? chartRows.find((row) => row.assetType === category)?.value ?? observations.length : observations.length}
        visualResults={visualResults}
      />
    )
  }

  return (
    <DashboardFrame
      eyebrow="Municipal operations · observation register"
      filters={[modelFilter === 'all' ? 'Combined models' : modelFilter === 'ultralytics' ? 'YOLO' : 'Nova Lite', ...(selectedAssetLabel ? [selectedAssetLabel] : [])]}
      onReset={category || modelFilter !== 'all' ? () => { onCategoryChange(null); onModelFilterChange('all') } : undefined}
      scope={scopeLabel ?? 'Official study area'}
      status={dashboardStatus}
      title={selectedAssetLabel ? `${selectedAssetLabel} Intelligence` : 'Urban Intelligence Overview'}
    >
      <DashboardTabs
        active={dashboardTab}
        counts={{ records: total, review: categoriesNeedingComparison }}
        onChange={setDashboardTab}
      />

      {dashboardTab === 'records' && (
        <section className="pro-dashboard-records">
          <header><strong>Saved observation register</strong><span>Select a category to update the map</span></header>
          {chartRows.map((row) => (
            <button className={category === row.assetType ? 'is-active' : ''} key={row.assetType} onClick={() => selectCategory(row.assetType)} type="button">
              <span><strong>{row.label}</strong><small>{modelFilter === 'all' ? `YOLO ${row.yolo} · Nova Lite ${row.nova}` : `${row.value} saved observations`}</small></span>
              <b>{row.value.toLocaleString()}</b>
            </button>
          ))}
        </section>
      )}

      {dashboardTab === 'evidence' && (
        selectedAssetLabel
          ? <DashboardState kind="empty" title={`${selectedAssetLabel} evidence is selected`} text="Touch a matching map marker or an item in the observation inventory above to open its saved panorama and evidence details." />
          : <DashboardState kind="empty" title="Select an asset category" text="Choose a category in Records or Overview, then touch a matching map marker to inspect its saved evidence." />
      )}

      {dashboardTab === 'review' && (
        <section className="pro-dashboard-review-list">
          <header><strong>Model comparison review queue</strong><span>Count variance is not proof of an error</span></header>
          {varianceRows.map((row) => (
            <button className={category === row.assetType ? 'is-active' : ''} key={row.assetType} onClick={() => selectCategory(row.assetType)} type="button">
              <span><strong>{row.label}</strong><small>YOLO {row.yolo} · Nova Lite {row.nova}</small></span>
              <b>{row.difference === 0 ? 'Aligned' : `Δ ${row.difference}`}</b>
            </button>
          ))}
        </section>
      )}

      {dashboardTab === 'overview' && <>

      <div className="officer-briefing-banner">
        <div><span>Purpose</span><strong>Review inventory coverage and decide where field verification is required.</strong></div>
        <p>Counts are saved model sightings and may include duplicates. Map sightings hide likely duplicates; the heuristic can hide distinct assets and does not establish identity.</p>
      </div>

      <section className="administrative-scope-panel">
        <header>
          <div><strong>Administrative drill-down</strong><span>District → Taluk → Village → Street</span></div>
          <b>{analysisStreet ? 'Street data active' : 'Study-area overview'}</b>
        </header>
        <div className="administrative-scope-path" aria-label="Selected administrative area">
          {administrativePath.map((item) => (
            <button
              aria-current={item.active ? 'location' : undefined}
              disabled={!item.active}
              key={item.level}
              title={item.active ? `Viewing ${item.value}` : `${item.level} aggregate counts are not connected`}
              type="button"
            >
              <span>{item.level}</span>
              <strong>{item.value || 'Unavailable'}</strong>
              <small>{item.active ? 'Current count scope' : 'Aggregate not connected'}</small>
            </button>
          ))}
        </div>
      </section>

      <div className="urban-dashboard-kpis" aria-label="Operational summary">
        <div><span>Survey completion</span><strong>{surveyProgress == null ? '—' : `${surveyProgress}%`}</strong><small>{batch ? `${batch.processed_viewpoints} of ${batch.total_viewpoints} viewpoints processed` : 'No street batch selected'}</small></div>
        <div>
          <span>Observation records</span>
          <strong>{total.toLocaleString()}</strong>
          <small>
            {modelFilter === 'all'
              ? includeArchivedYolo
                ? 'Old YOLO + new Nova Lite records'
                : 'Current YOLO + Nova Lite records'
              : modelFilter === 'ultralytics'
                ? `YOLO records${includeArchivedYolo ? ' · old observations included' : ''}`
                : 'New/current Nova Lite records'}
          </small>
        </div>
        <div><span>Verified unique assets</span><strong>{batch?.verified_unique_asset_count ?? '—'}</strong><small>{batch ? 'human-verified physical assets' : 'available after identity review'}</small></div>
        {modelFilter === 'all' && (
          <div><span>Comparison required</span><strong>{categoriesNeedingComparison}<i>/ {assetCategories.length}</i></strong><small>asset types with model count variance</small></div>
        )}
      </div>

      <section className="survey-progress-panel">
        <header>
          <div><strong>Survey processing status</strong><span>{batch ? batch.status.replaceAll('_', ' ') : 'No active survey record'}</span></div>
          <b>{surveyProgress == null ? 'Not available' : `${surveyProgress}% complete`}</b>
        </header>
        <div className="survey-progress-track"><i style={{ width: `${surveyProgress ?? 0}%` }} /></div>
        <div className="survey-progress-breakdown">
          <span><i className="is-complete" />Processed <b>{batch?.processed_viewpoints ?? '—'}</b></span>
          <span><i className="is-pending" />Pending <b>{batch?.pending_viewpoints ?? '—'}</b></span>
          <span><i className="is-failed" />Failed / skipped <b>{batch ? batch.failed_viewpoints + batch.skipped_viewpoints : '—'}</b></span>
        </div>
      </section>

      <div className="urban-dashboard-toolbar">
        <div><strong>Asset observation register</strong><span>Choose a model view. Select an asset type to show its saved map records.</span></div>
        <div className="urban-dashboard-model-filter" aria-label="Filter charts by observation model">
          {([
            ['all', 'Combined'],
            ['ultralytics', 'YOLO'],
            ['amazon-bedrock', 'Nova Lite'],
          ] as Array<[DashboardModelFilter, string]>).map(([value, label]) => (
            <button aria-pressed={modelFilter === value} className={modelFilter === value ? 'is-active' : ''} key={value} onClick={() => onModelFilterChange(value)} type="button">
              {label}
            </button>
          ))}
        </div>
        <label className="urban-dashboard-archive-filter">
          <input
            checked={includeArchivedYolo}
            onChange={(event) => onIncludeArchivedYoloChange(event.currentTarget.checked)}
            type="checkbox"
          />
          Include old YOLO observations
        </label>
      </div>

      <div className="urban-dashboard-charts officer-dashboard-charts">
        <section className="urban-chart-card urban-chart-card--inventory">
          <header><div><strong>Observed inventory by asset type</strong><span>Observation volume in the selected model view</span></div><b>{total}</b></header>
          <div className="urban-horizontal-chart">
            {chartRows.map((row) => (
              <button
                aria-label={`${row.label}: ${row.value} observations`}
                aria-pressed={category === row.assetType}
                className={category === row.assetType ? 'is-active' : ''}
                key={row.assetType}
                onClick={() => selectCategory(row.assetType)}
                type="button"
              >
                <span>{row.label}</span>
                <i><em style={{ width: `${(row.value / maxValue) * 100}%` }} /></i>
                <b>{row.value}</b>
              </button>
            ))}
          </div>
        </section>

        {modelFilter === 'all' && (
        <section className="urban-chart-card verification-priority-card">
          <header><div><strong>Verification priority</strong><span>Largest differences between model counts</span></div><b>{categoriesNeedingComparison}</b></header>
          <div className="verification-priority-list">
            {varianceRows.map((row, index) => (
              <button className={category === row.assetType ? 'is-active' : ''} key={row.assetType} onClick={() => selectCategory(row.assetType)} type="button">
                <span className="priority-rank">{index + 1}</span>
                <span><strong>{row.label}</strong><small>YOLO {row.yolo} · Nova {row.nova}</small></span>
                <b>{row.difference === 0 ? 'Aligned' : `Δ ${row.difference}`}</b>
              </button>
            ))}
          </div>
          <p>Model variance is a quality-control signal. Review evidence before treating any count as an official asset total.</p>
        </section>
        )}

        {modelFilter === 'all' && (
        <section className="urban-chart-card urban-chart-card--source">
          <header><div><strong>Evidence contribution</strong><span>Saved records by model</span></div></header>
          <div className="urban-donut-layout officer-donut-layout">
            <div aria-label={`YOLO ${yoloTotal}, Nova Lite ${novaTotal}`} className="urban-donut" role="img" style={{ background: combinedTotal === 0 ? '#e5ebe8' : `conic-gradient(#16836f 0 ${yoloShare}%, #7c62c7 ${yoloShare}% 100%)` }}>
              <div><strong>{combinedTotal}</strong><span>records</span></div>
            </div>
            <div className="urban-donut-legend">
              <button onClick={() => onModelFilterChange('ultralytics')} type="button"><i className="is-yolo" /><span>YOLO observations</span><b>{yoloTotal}</b></button>
              <button onClick={() => onModelFilterChange('amazon-bedrock')} type="button"><i className="is-nova" /><span>Nova Lite observations</span><b>{novaTotal}</b></button>
            </div>
          </div>
        </section>
        )}

        {modelFilter === 'all' && (
        <section className="urban-chart-card urban-chart-card--comparison">
          <header><div><strong>Category-level evidence comparison</strong><span>Use differences to plan desk review or field checks</span></div></header>
          <div className="urban-column-chart" aria-label="YOLO and Nova Lite observation comparison">
            {chartRows.map((row) => (
              <button key={row.assetType} onClick={() => selectCategory(row.assetType)} title={row.label} type="button">
                <span className="urban-column-pair">
                  <i className="is-yolo" style={{ height: `${Math.max(3, (row.yolo / comparisonMax) * 100)}%` }}><b>{row.yolo}</b></i>
                  <i className="is-nova" style={{ height: `${Math.max(3, (row.nova / comparisonMax) * 100)}%` }}><b>{row.nova}</b></i>
                </span>
                <small>{row.label}</small>
              </button>
            ))}
          </div>
        </section>
        )}
      </div>

      <section className="street-asset-register">
        <header>
          <div><small>{analysisStreet ? 'Street-wise asset register' : 'Study-area asset overview'}</small><strong>{streetLabel}</strong></div>
          <span>{total} saved {modelFilter === 'all' ? 'observations' : modelFilter === 'ultralytics' ? 'YOLO observations' : 'Nova Lite observations'}</span>
        </header>
        <div className="street-asset-register__table-wrap">
          <table>
            <thead>
              <tr>
                <th>Asset category</th>
                {modelFilter === 'all' ? (
                  <>
                    <th>YOLO</th>
                    <th>Nova Lite</th>
                    <th>Variance</th>
                  </>
                ) : (
                  <th>{modelFilter === 'ultralytics' ? 'YOLO' : 'Nova Lite'}</th>
                )}
                <th>Map</th>
              </tr>
            </thead>
            <tbody>
              {varianceRows.map((row) => (
                <tr className={category === row.assetType ? 'is-active' : ''} key={row.assetType}>
                  <th scope="row">{row.label}</th>
                  {modelFilter === 'all' ? (
                    <>
                      <td>{row.yolo}</td>
                      <td>{row.nova}</td>
                      <td>{row.difference === 0 ? 'Aligned' : `Δ ${row.difference}`}</td>
                    </>
                  ) : (
                    <td>{modelFilter === 'ultralytics' ? row.yolo : row.nova}</td>
                  )}
                  <td><button onClick={() => selectCategory(row.assetType)} type="button">View</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>{modelFilter === 'all'
          ? 'Use model comparison to identify categories that need evidence review. A difference does not by itself prove a missing or damaged asset.'
          : `Showing saved ${modelFilter === 'ultralytics' ? 'YOLO' : 'Nova Lite'} observations only.`}</p>
      </section>

      <section className="complaint-register-panel">
        <header>
          <div><small>Citizen service monitoring</small><strong>Public complaints &amp; reported issues</strong></div>
          <span className="complaint-connection-status">Register not connected</span>
        </header>
        <div className="complaint-register-columns" aria-hidden="true">
          <span>Complaint</span><span>Location</span><span>Asset</span><span>Issue</span><span>Status</span>
        </div>
        <div className="complaint-register-empty">
          <span aria-hidden="true">!</span>
          <div><strong>No complaint records are available in this workspace.</strong><p>Connect a grievance or citizen-service register to show who reported an issue, the affected street and asset, complaint details, received date, and resolution status.</p></div>
        </div>
      </section>

      <AIPerformancePanel
        failed={batch ? batch.failed_viewpoints + batch.skipped_viewpoints : null}
        modelLabel={modelFilter === 'all' ? 'Combined' : modelFilter === 'ultralytics' ? 'YOLO' : 'Nova Lite'}
        processed={batch?.processed_viewpoints ?? null}
        total={batch?.total_viewpoints ?? null}
      />
      </>}

      {category && (
        <button className="urban-dashboard-clear" onClick={() => onCategoryChange(null)} type="button">
          Clear map filter · showing saved {assetCategories.find((item) => item.assetType === category)?.label} observations
        </button>
      )}
    </DashboardFrame>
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
  onRefreshUrbanVisualResults,
  analysisAddress,
  analysisStreet,
  assetBatch,
  inventoryCategory,
  inventoryModelProvider,
  inventoryIncludeArchivedYolo,
  inventoryCounts,
  inventoryCountsByModel,
  inventoryDetail,
  inventoryDetailState,
  inventoryError,
  inventoryEvidenceNotice,
  inventoryObservationTotal,
  inventoryObservations,
  inventoryState,
  urbanVisualResults,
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
  onInventoryModelProviderChange,
  onInventoryIncludeArchivedYoloChange,
  onReviewEvidence,
  onUrbanVisualEvidenceOpen,
  onIdentityReviewed,
  inventoryScopeLabel,
  onToggleRoadSelection,
  requestedAnalysis,
}: Omit<
  IntelligenceWorkspaceProps,
  | 'analysisPreparation'
  | 'accessibilityFindingCount'
  | 'analysisStreetViewLocation'
  | 'currentLocation'
  | 'onAnalyzeCurrentLocation'
  | 'onStartBuildingBatch'
  | 'onResolvedStreetChange'
  | 'onObservationsChange'
  | 'onUrbanQueryResults'
  | 'onBuildingQueryResults'
  | 'onBuildingUseFilterChange'
  | 'onQueryGapResults'
  | 'onSpatialAnalysisChange'
  | 'onSatelliteQueryResults'
  | 'onPrimaryModuleChange'
  | 'streetRangeDrawing'
  | 'streetRangeBusy'
  | 'streetRangeDomain'
  | 'streetRangeResult'
  | 'streetRangeError'
  | 'onStartStreetRange'
  | 'onCancelStreetRange'
  | 'satelliteAnalysis'
  | 'onSatelliteAnalysisChange'
  | 'solarPotentialSelected'
  | 'solarScan'
  | 'solarScanError'
  | 'solarScanStarting'
  | 'onSolarPotentialChange'
  | 'openSpace'
  | 'onOpenSpaceChange'
  | 'selectedOpenSpaceId'
  | 'coarseScreening'
  | 'rooftopBuildings'
  | 'rooftopStatistics'
  | 'rooftopReviewState'
  | 'selectedRooftopBuilding'
  | 'onRooftopBuildingSelect'
  | 'onRooftopBuildingsHighlight'
  | 'onRooftopReviewSaved'
  | 'buildingBatch'
  | 'buildingBatchState'
  | 'buildingBatchError'
  | 'buildingObservations'
  | 'buildingObservationState'
  | 'buildingAreaRunId'
  | 'buildingAreaObservationState'
  | 'selectedBuildingAirConditionerIndex'
  | 'selectedBuildingObservationId'
  | 'selectedBuildingPanoramaKey'
  | 'selectedBuildingCharacteristic'
  | 'selectedBuildingFloorFilter'
  | 'onRetryBuildingBatch'
  | 'onBuildingObservationSelect'
  | 'onBuildingCharacteristicChange'
  | 'onBuildingFloorFilterChange'
  | 'onClearBuildingPanoramaSelection'
  | 'onBuildingAreaRunChange'
> & { requestedAnalysis: UrbanAnalysisRequest | null }) {
  const [selectedAnalysis, setSelectedAnalysis] = useState<UrbanAnalysis | null>(null)
  const [gapAsset, setGapAsset] = useState<UrbanGapAsset>('street_light')
  const handledAnalysisRequest = useRef<number | null>(null)

  useEffect(() => {
    if (!requestedAnalysis || handledAnalysisRequest.current === requestedAnalysis.requestId) return
    handledAnalysisRequest.current = requestedAnalysis.requestId
    setSelectedAnalysis(requestedAnalysis.analysis)
    mapCallbacks.onUrbanVisualSelection(
      isUrbanVisualCategory(requestedAnalysis.analysis) ? requestedAnalysis.analysis : null,
      gapAsset,
    )
    onInventoryCategoryChange(requestedAnalysis.analysis === 'trees' ? 'tree' : null)
    mapCallbacks.onClearMapResults('urban')
  }, [gapAsset, mapCallbacks, onInventoryCategoryChange, requestedAnalysis])

  const selectAsset = (assetType: UrbanAssetType) => {
    onInventoryCategoryChange(inventoryCategory === assetType ? null : assetType)
    setSelectedAnalysis(null)
    mapCallbacks.onUrbanVisualSelection(null, gapAsset)
    mapCallbacks.onClearMapResults('urban')
  }

  const selectAnalysis = (analysisId: UrbanAnalysis) => {
    const next = selectedAnalysis === analysisId && (analysisId !== 'trees' || inventoryCategory === 'tree')
      ? null
      : analysisId
    setSelectedAnalysis(next)
    mapCallbacks.onUrbanVisualSelection(
      isUrbanVisualCategory(next) ? next : null,
      gapAsset,
    )
    onInventoryCategoryChange(next === 'trees' ? 'tree' : null)
    mapCallbacks.onClearMapResults('urban')
  }

  const selectedAnalysisDefinition = urbanAnalysisCategories.find(
    (item) => item.id === selectedAnalysis && (item.id !== 'trees' || inventoryCategory === 'tree'),
  )

  return (
    <>
      <section className="visual-analysis-section">
        {assetBatch && !['pending', 'running'].includes(assetBatch.status) && <AssetIdentityReview key={assetBatch.run_id} runId={assetBatch.run_id} onEvidence={onReviewEvidence} onReviewed={onIdentityReviewed} />}
        <div className="street-assets-heading">
          <div>
            <h2>Street asset observations</h2>
            <p>{analysisStreet ? `Showing saved observations for ${analysisStreet.display_name} only.` : 'Showing study-area totals. Choose an asset to display its markers, or analyze a street for street-only results.'}</p>
          </div>
          <span>{streetAssetCategories.length} asset types</span>
        </div>
        <div className="visual-card-grid compact-five-grid">
          {streetAssetCategories.map((category) => {
            const active = inventoryCategory === category.assetType
            return (
            <button
              aria-label={category.label}
              aria-pressed={active}
              className={active ? 'is-active' : ''}
              key={category.id}
              onClick={() => selectAsset(category.assetType)}
              title={category.label}
              type="button"
            >
              <span><VisualIcon kind={category.id} /></span>
              <strong>{category.label}</strong>
            </button>
          )})}
        </div>
      </section>

      <section className="visual-analysis-section urban-analysis-section">
        <h2>Urban Analysis</h2>
        <div className="visual-card-grid compact-five-grid">
          {urbanAnalysisCategories.map((category) => (
            <button
              aria-label={category.label}
              aria-pressed={selectedAnalysisDefinition?.id === category.id}
              className={selectedAnalysisDefinition?.id === category.id ? 'is-active' : ''}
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

      {selectedAnalysisDefinition && (
        <section className="urban-analysis-detail" aria-live="polite">
          <header>
            <span><VisualIcon kind={selectedAnalysisDefinition.visual} /></span>
            <div>
              <small>Urban analysis capability</small>
              <strong>{selectedAnalysisDefinition.label}</strong>
            </div>
          </header>
          <div className="urban-analysis-detail__meaning">
            <span>What it means</span>
            <p>{selectedAnalysisDefinition.meaning}</p>
          </div>
          <div className="urban-analysis-detail__indicators">
            <span>Visible indicators from Street View</span>
            <ul>
              {selectedAnalysisDefinition.detectable.map((indicator) => (
                <li key={indicator}>{indicator}</li>
              ))}
            </ul>
          </div>
          {selectedAnalysis === 'gap-analysis' && (
            <label>
              Asset to inspect
              <select value={gapAsset} onChange={(event) => {
                const asset = event.target.value
                if (!isUrbanGapAsset(asset)) return
                setGapAsset(asset)
                mapCallbacks.onUrbanVisualSelection('gap-analysis', asset)
              }}>
                <option value="street_light">Street light</option>
                <option value="electric_pole">Electric pole</option>
                <option value="transformer">Transformer</option>
                <option value="road_sign">Road sign</option>
                <option value="street_board">Street board</option>
                <option value="dustbin">Dustbin</option>
                <option value="tree">Tree</option>
              </select>
            </label>
          )}
          {selectedAnalysis === 'accessibility' && isUrbanVisualCategory(selectedAnalysis) && (
            <button type="button" onClick={onRefreshUrbanVisualResults}>Refresh accessibility results</button>
          )}
        </section>
      )}
      {inventoryCategory && (
        <UrbanAssetInventoryPanel
          scopeLabel={inventoryScopeLabel}
          analysisStreet={analysisStreet}
          category={inventoryCategory}
          modelProvider={inventoryModelProvider}
          modelCounts={inventoryCountsByModel}
          counts={inventoryCounts}
          detail={inventoryDetail}
          detailState={inventoryDetailState}
          error={inventoryError}
          evidenceNotice={inventoryEvidenceNotice}
          state={inventoryState}
          total={inventoryObservationTotal}
        />
      )}
      <UrbanObservationDashboard
        address={analysisAddress}
        analysisStreet={analysisStreet}
        batch={assetBatch}
        category={inventoryCategory}
        detail={inventoryDetail}
        countsByModel={inventoryCountsByModel}
        includeArchivedYolo={inventoryIncludeArchivedYolo}
        inventoryState={inventoryState}
        observations={inventoryObservations}
        modelFilter={inventoryModelProvider}
        selectedAnalysis={selectedAnalysis}
        onModelFilterChange={onInventoryModelProviderChange}
        onIncludeArchivedYoloChange={onInventoryIncludeArchivedYoloChange}
        onCategoryChange={onInventoryCategoryChange}
        onAnalysisClear={() => {
          setSelectedAnalysis(null)
          mapCallbacks.onUrbanVisualSelection(null, gapAsset)
        }}
        onFocusFinding={(entry) => {
          mapCallbacks.onFocusRecord({
            domain: 'urban',
            recordId: `urban-visual-${entry.finding.observation_id}`,
            latitude: entry.view.latitude,
            longitude: entry.view.longitude,
            zoom: 19,
          })
          onUrbanVisualEvidenceOpen(entry)
        }}
        onOpenObservation={onReviewEvidence}
        onReviewSaved={onIdentityReviewed}
        scopeLabel={inventoryScopeLabel ?? (analysisStreet ? `Analysis Street: ${analysisStreet.display_name}` : undefined)}
        visualResults={urbanVisualResults}
      />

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

function PropertyModule({
  batch,
  batchError,
  batchState,
  observations,
  observationState,
  areaObservationState,
  streetRangeFiltered,
  streetRangeBusy,
  selectedObservationId,
  selectedAirConditionerIndex,
  selectedPanoramaKey,
  selectedCharacteristic,
  selectedFloorFilter,
  scopeLabel,
  onCharacteristicChange,
  onFloorFilterChange,
  onAreaRunChange,
  onClearPanoramaSelection,
  onRetryBatch,
  onSelectObservation,
}: {
  batch: BuildingStreetBatchProgress | null
  batchError: string
  batchState: AssetBatchLoadState
  observations: SavedBuildingObservation[]
  observationState: IntelligenceWorkspaceProps['buildingObservationState']
  areaObservationState: IntelligenceWorkspaceProps['buildingAreaObservationState']
  streetRangeFiltered: boolean
  streetRangeBusy: boolean
  selectedObservationId: number | null
  selectedAirConditionerIndex: number | null
  selectedPanoramaKey: string | null
  selectedCharacteristic: string
  selectedFloorFilter: BuildingFloorFilter | null
  scopeLabel?: string
  onCharacteristicChange: IntelligenceWorkspaceProps['onBuildingCharacteristicChange']
  onFloorFilterChange: IntelligenceWorkspaceProps['onBuildingFloorFilterChange']
  onAreaRunChange: IntelligenceWorkspaceProps['onBuildingAreaRunChange']
  onClearPanoramaSelection: IntelligenceWorkspaceProps['onClearBuildingPanoramaSelection']
  onRetryBatch: () => void
  onSelectObservation: IntelligenceWorkspaceProps['onBuildingObservationSelect']
}) {
  const [dashboardTab, setDashboardTab] = useState<IntelligenceDashboardTab>('overview')
  const [observationPageState, setObservationPageState] = useState<{
    panoramaKey: string | null
    page: number
  }>({ panoramaKey: null, page: 0 })
  const observationsPerPage = 50
  const activePanoramaKey = streetRangeFiltered ? null : selectedPanoramaKey
  const streetRangeRecalculating = streetRangeFiltered && streetRangeBusy

  const selectCharacteristic = (id: string) => {
    onCharacteristicChange(selectedCharacteristic === id ? '' : id)
    setObservationPageState({ panoramaKey: activePanoramaKey, page: 0 })
  }

  const selectFloor = (id: string) => {
    const floor: BuildingFloorFilter = id === '5+' ? '5+' : Number(id) as BuildingFloorFilter
    onFloorFilterChange(selectedFloorFilter === floor ? null : floor)
    setObservationPageState({ panoramaKey: activePanoramaKey, page: 0 })
  }

  const characteristicObservations = observations.filter(
    (observation) => matchesBuildingCharacteristic(observation, selectedCharacteristic),
  )
  const filteredObservations = activePanoramaKey
    ? characteristicObservations.filter(
        (observation) => buildingPanoramaKey(observation) === activePanoramaKey,
      )
    : characteristicObservations
  const selectedPanoramaObservation = activePanoramaKey
    ? observations.find((observation) => buildingPanoramaKey(observation) === activePanoramaKey)
    : null
  const propertyCounts = characteristicCategories.map((category) => ({
    ...category,
    count: category.id === 'air-conditioner'
      ? observations.reduce((total, observation) => {
          return total + buildingAirConditionerDetections(observation).length
        }, 0)
      : observations.filter((observation) => (
          matchesBuildingCharacteristic(observation, category.id)
        )).length,
  }))
  const visiblePropertyCounts = propertyCounts.filter(({ id }) => id !== 'floors')
  const categoriesWithObservations = visiblePropertyCounts.filter(({ count }) => count > 0).length
  const selectedCategory = characteristicCategories.find(
    (category) => category.id === selectedCharacteristic,
  )
  const airConditionerRows = selectedCharacteristic === 'air-conditioner'
    ? filteredObservations.flatMap((observation) => (
        buildingAirConditionerDetections(observation).map((detection) => ({
          observation,
          detection,
        }))
      ))
    : []
  const displayedResultCount = selectedCharacteristic === 'air-conditioner'
    ? airConditionerRows.length
    : filteredObservations.length
  const observationPageCount = Math.ceil(displayedResultCount / observationsPerPage)
  const observationPage = observationPageState.panoramaKey === activePanoramaKey
    ? observationPageState.page
    : 0
  const currentObservationPage = Math.min(observationPage, Math.max(0, observationPageCount - 1))
  const visibleObservations = filteredObservations.slice(
    currentObservationPage * observationsPerPage,
    (currentObservationPage + 1) * observationsPerPage,
  )
  const visibleAirConditionerRows = airConditionerRows.slice(
    currentObservationPage * observationsPerPage,
    (currentObservationPage + 1) * observationsPerPage,
  )
  const batchProgress = batch?.total_viewpoints
    ? Math.round((batch.processed_viewpoints / batch.total_viewpoints) * 100)
    : 0
  const streetCount = new Set(observations.map((observation) => observation.street_id).filter(Boolean)).size
  const averageConfidence = observations.length
    ? Math.round(observations.reduce((sum, observation) => sum + observation.confidence, 0) / observations.length * 100)
    : null
  const reviewObservations = observations.filter((observation) => (
    observation.confidence < 0.6
    || !['auto_verified', 'human_verified'].includes(observation.review_status)
  ))
  const selectedObservation = selectedObservationId == null
    ? null
    : observations.find((observation) => observation.observation_id === selectedObservationId) ?? null
  const useSegments = [
    { id: 'building-usage', label: 'Residential', value: observations.filter((item) => buildingUseForDisplay(item) === 'residential').length, color: '#2563eb' },
    { id: 'commercial', label: 'Commercial', value: observations.filter((item) => buildingUseForDisplay(item) === 'commercial').length, color: '#dc2626' },
    { id: 'mixed-use', label: 'Mixed use', value: observations.filter((item) => buildingUseForDisplay(item) === 'mixed_use').length, color: '#eab308' },
    { id: 'unclassified', label: 'Unclassified', value: observations.filter((item) => !['residential', 'commercial', 'mixed_use'].includes(buildingUseForDisplay(item))).length, color: '#64748b' },
  ]
  const floorRows = [1, 2, 3, 4].map((floor) => ({
    id: String(floor),
    label: `${floor} floor${floor === 1 ? '' : 's'}`,
    value: observations.filter((item) => item.visible_floors === floor).length,
    color: buildingFloorMarkerColor(floor) ?? '#94a3b8',
  })).concat({
    id: '5+',
    label: '5+ floors',
    value: observations.filter((item) => (item.visible_floors ?? 0) >= 5).length,
    color: buildingFloorMarkerColor(5) ?? '#94a3b8',
  })
  const confidenceRows = [
    { id: 'high', label: 'High (80%+)', value: observations.filter((item) => item.confidence >= 0.8).length, color: '#059669' },
    { id: 'medium', label: 'Medium (60–79%)', value: observations.filter((item) => item.confidence >= 0.6 && item.confidence < 0.8).length, color: '#d97706' },
    { id: 'low', label: 'Low (<60%)', value: observations.filter((item) => item.confidence < 0.6).length, color: '#dc2626' },
  ]
  const dashboardStatus = observationState === 'loading' || areaObservationState === 'loading'
    ? 'loading'
    : observationState === 'error' || areaObservationState === 'error'
      ? 'error'
      : observations.length === 0
        ? 'empty'
        : 'ready'

  const selectObservation = (
    observation: SavedBuildingObservation,
    airConditionerIndex?: number,
  ) => {
    onSelectObservation(observation.observation_id, undefined, airConditionerIndex)
  }

  return (
    <>
      <section className="visual-analysis-section building-characteristics">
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
        {selectedCharacteristic === 'government-building' && (
          <p className="public-service-reference-note">
            The map is showing only OpenStreetMap bus stops and stations, post offices, hospitals, fire stations, and police stations within the Coimbatore city extent. Touch a marker for its available details and source record. Community-mapped coverage may be incomplete; verify with the responsible authority before operational use.
          </p>
        )}
        <DashboardFrame
          eyebrow="Building intelligence · saved observation register"
          filters={[
            ...(selectedCategory ? [selectedCategory.label] : []),
            ...(selectedFloorFilter ? [selectedFloorFilter === '5+'
              ? '5+ floors'
              : `${selectedFloorFilter} floor${selectedFloorFilter === 1 ? '' : 's'}`] : []),
            ...(activePanoramaKey ? ['Selected panorama'] : []),
            ...(streetRangeFiltered ? ['Edited A–B route'] : []),
          ]}
          onReset={selectedCharacteristic ? () => selectCharacteristic(selectedCharacteristic) : undefined}
          scope={scopeLabel ?? 'Official study area'}
          status={dashboardStatus}
          title={selectedCategory ? `${selectedCategory.label} Intelligence` : 'Building Intelligence Overview'}
        >
          <DashboardTabs
            active={dashboardTab}
            counts={{ records: displayedResultCount, evidence: selectedObservation ? 1 : 0, review: reviewObservations.length }}
            onChange={setDashboardTab}
          />

          {dashboardTab === 'overview' && <>
            {dashboardStatus === 'loading' && <DashboardState kind="loading" title="Loading building intelligence" text="Saved observations and study-area results are being assembled." />}
            {dashboardStatus === 'error' && <DashboardState kind="error" title="Building intelligence is unavailable" text="The saved observation register could not be loaded. Existing map data has not been changed." />}
            {dashboardStatus === 'empty' && <DashboardState kind="empty" title="No saved building sightings" text="Run analysis for the selected scope to populate the dashboard with measured observations." />}

            <div className="pro-kpi-grid" aria-label="Building intelligence summary">
              <MetricCard context="Saved camera sightings" icon="buildings" label="Buildings observed" tone="emerald" value={observations.length.toLocaleString()} />
              <MetricCard context={streetCount ? 'Streets represented in saved records' : 'Street identifiers not available'} icon="streets" label="Streets covered" tone="blue" value={streetCount || 'Not available'} />
              <MetricCard context={averageConfidence == null ? 'No observations' : 'Mean model confidence'} icon="confidence" label="Average confidence" progress={averageConfidence} tone="violet" value={averageConfidence == null ? 'Not available' : `${averageConfidence}%`} />
              <MetricCard context="Low-confidence or unverified sightings" icon="review" label="Needs review" onClick={() => setDashboardTab('review')} tone="amber" value={reviewObservations.length.toLocaleString()} />
            </div>

            <div className="pro-dashboard__chart-grid">
              <DonutChart
                onSelect={(id) => id !== 'unclassified' && selectCharacteristic(id)}
                segments={useSegments}
                selected={selectedCharacteristic}
                subtitle="Saved sightings, not verified unique buildings"
                title="Building use distribution"
              />
              <BarChart
                onSelect={selectFloor}
                rows={floorRows}
                selected={selectedFloorFilter === null ? null : String(selectedFloorFilter)}
                subtitle="Select a floor count to show its matched polygons"
                title="Floor distribution"
              />
              <BarChart rows={confidenceRows} subtitle="Model confidence bands" title="Confidence distribution" />
              <BarChart
                onSelect={selectCharacteristic}
                rows={visiblePropertyCounts.slice(0, 7).map((property, index) => ({ id: property.id, label: property.label, value: property.count, color: ['#0d9488', '#2563eb', '#7c3aed', '#ea580c', '#0891b2', '#dc2626', '#64748b'][index] }))}
                selected={selectedCharacteristic}
                subtitle={`${categoriesWithObservations} of ${visiblePropertyCounts.length} categories contain observations`}
                title="Visible property features"
              />
            </div>

            <BuildingAreaBatch onRunChange={onAreaRunChange} />
            {batchError && <p className="building-analysis-error" role="alert">{batchError}</p>}
            {batch && (
              <div className="building-batch-summary" aria-live="polite">
                <div><span>Batch status</span><strong>{batch.status.replaceAll('_', ' ')}</strong></div>
                <div><span>Viewpoints processed</span><strong>{batch.processed_viewpoints} / {batch.total_viewpoints}</strong></div>
                <div><span>Building observations</span><strong>{batch.building_observation_count.toLocaleString()}</strong></div>
                <div className="building-batch-progress"><i style={{ width: `${batchProgress}%` }} /></div>
                {batch.status === 'pending' && <div className="building-worker-command"><span>Run the queued, billable analysis from the backend folder:</span><code>python run_asset_worker.py --run-id {batch.run_id} --intelligence-type building --max-jobs {batch.total_viewpoints} --execute</code></div>}
                {batch.failed_viewpoints > 0 && batchState !== 'starting' && <button className="building-batch-retry" onClick={onRetryBatch} type="button">Retry failed viewpoints</button>}
              </div>
            )}
            <AIPerformancePanel
              failed={batch ? batch.failed_viewpoints + batch.skipped_viewpoints : null}
              modelLabel="Saved building model output"
              processed={batch?.processed_viewpoints ?? null}
              total={batch?.total_viewpoints ?? null}
            />
          </>}

          {dashboardTab === 'evidence' && (
            selectedObservation
              ? <section className="pro-evidence-card"><header><BuildingUseBadge buildingUse={buildingUseForDisplay(selectedObservation)} /><div><small>{buildingSightingIdentifier(selectedObservation.observation_id)}</small><strong>{buildingUseLabel(buildingUseForDisplay(selectedObservation))}</strong></div><b>{Math.round(selectedObservation.confidence * 100)}%</b></header><dl><div><dt>Visible floors</dt><dd>{selectedObservation.visible_floors ?? 'Not available'}</dd></div><div><dt>Commercial activity</dt><dd>{selectedObservation.commercial_activity?.replaceAll('_', ' ') ?? 'Not available'}</dd></div><div><dt>Panorama</dt><dd>{selectedObservation.panorama?.panorama_id ?? 'Not available'}</dd></div><div><dt>Review status</dt><dd>{selectedObservation.review_status.replaceAll('_', ' ')}</dd></div></dl><button onClick={() => selectObservation(selectedObservation)} type="button">Open saved evidence in Street View</button></section>
              : <DashboardState kind="empty" title="No building evidence selected" text="Open Records and touch a building sighting or map polygon to view its linked Street View evidence." />
          )}

          {dashboardTab === 'review' && (
            <section className="pro-dashboard-review-list">
              <header><strong>Evidence review queue</strong><span>Low confidence and non-verified sightings</span></header>
              {reviewObservations.length === 0 && <DashboardState kind="empty" title="No review candidates in this scope" text="The current rule found no low-confidence or non-verified sightings." />}
              {reviewObservations.slice(0, 100).map((observation) => <button key={observation.observation_id} onClick={() => { selectObservation(observation); setDashboardTab('evidence') }} type="button"><span><strong>{buildingSightingIdentifier(observation.observation_id)} · {buildingUseLabel(buildingUseForDisplay(observation))}</strong><small>{observation.review_status.replaceAll('_', ' ')}</small></span><b>{Math.round(observation.confidence * 100)}%</b></button>)}
            </section>
          )}
        </DashboardFrame>
        {dashboardTab === 'records' && <section
          className="building-observation-list"
          aria-busy={streetRangeRecalculating || observationState === 'loading' || areaObservationState === 'loading'}
        >
          <header>
            <strong>{selectedCharacteristic === 'air-conditioner'
              ? 'Detected AC condensing units'
              : activePanoramaKey ? 'Panorama inferences' : 'Saved building sightings'}</strong>
            <span>
              {streetRangeRecalculating
                ? 'Updating for edited points A–B…'
                : observationState === 'loading'
                ? 'Loading…'
                : `${displayedResultCount.toLocaleString()} ${selectedCharacteristic === 'air-conditioner' ? 'detected units' : 'sightings'}${streetRangeFiltered ? ' on the analyzed route' : ''}`}
            </span>
          </header>
          {streetRangeRecalculating ? (
            <p className="building-area-observation-status" role="status">
              Recalculating saved sightings for the edited street segment…
            </p>
          ) : (
          <>
          {activePanoramaKey && (
            <div className="building-panorama-selection">
              <span>
                Showing inferences from panorama{' '}
                {selectedPanoramaObservation?.panorama?.panorama_id ?? 'without a saved ID'}
              </span>
              <button onClick={onClearPanoramaSelection} type="button">
                Show all panoramas
              </button>
            </div>
          )}
          {areaObservationState !== 'ready' && (
            <p className="building-area-observation-status" role={areaObservationState === 'error' ? 'alert' : 'status'}>
              {areaObservationState === 'loading'
                ? 'Loading saved study-area building sightings…'
                : 'Study-area building sightings could not be loaded.'}
            </p>
          )}
          {observationState === 'error' && (
            <p role="alert">Building observations could not be loaded.</p>
          )}
          {(observationState === 'ready' || observationState === 'idle')
            && areaObservationState === 'ready'
            && displayedResultCount === 0 && (
              <p>
                {streetRangeFiltered
                  ? selectedCharacteristic === 'air-conditioner'
                    ? 'No AC condensing units were detected along this route.'
                    : 'No saved building sightings were observed along this route.'
                  : observations.length > 0
                  ? selectedCharacteristic === 'air-conditioner'
                    ? 'No AC condensing units were detected in the selected scope.'
                    : 'No saved building sightings match this filter.'
                  : batch && batch.failed_viewpoints > 0
                    ? `No building sightings were saved for this street yet. ${batch.failed_viewpoints.toLocaleString()} viewpoints failed; retry failed viewpoints after checking the batch status.`
                    : 'No saved building sightings are available for this street yet.'}
              </p>
          )}
          {observationPageCount > 1 && (
            <nav className="building-observation-pagination" aria-label="Building sightings pages">
              <button
                disabled={currentObservationPage === 0}
                onClick={() => setObservationPageState({
                  panoramaKey: activePanoramaKey,
                  page: Math.max(0, currentObservationPage - 1),
                })}
                type="button"
              >
                Previous
              </button>
              <span>Page {currentObservationPage + 1} of {observationPageCount}</span>
              <button
                disabled={currentObservationPage >= observationPageCount - 1}
                onClick={() => setObservationPageState({
                  panoramaKey: activePanoramaKey,
                  page: Math.min(observationPageCount - 1, currentObservationPage + 1),
                })}
                type="button"
              >
                Next
              </button>
            </nav>
          )}
          {selectedCharacteristic === 'air-conditioner' && visibleAirConditionerRows.map(({
            observation, detection,
          }) => {
            const selected = selectedObservationId === observation.observation_id
              && selectedAirConditionerIndex === detection.index
            return (
            <button
              aria-label={`Open detected AC condensing unit ${detection.index + 1} in Street View`}
              aria-pressed={selected}
              className={`building-observation-card${selected ? ' is-selected' : ''}`}
              key={`${observation.observation_id}:ac:${detection.index}`}
              onClick={() => selectObservation(observation, detection.index)}
              type="button"
            >
              <span className="building-observation-card__heading">
                <span className="building-observation-card__identity">
                  <b style={{ backgroundColor: '#0e7490' }}>AC</b>
                  <span>
                    <small>AC-{observation.observation_id}-{detection.index + 1}</small>
                    <strong>AC Condensing Unit</strong>
                  </span>
                </span>
                <small>{Math.round(detection.confidence * 100)}% confidence</small>
              </span>
              <span>AC condenser unit detected in Street View</span>
              <span className="building-observation-card__review">
                {observation.panorama?.panorama_id
                  ? `Street View evidence · heading ${Math.round(observation.panorama.heading ?? 0)}°`
                  : 'No Street View panorama reference'}
                <b className={`building-review-status is-${observation.review_status.replaceAll('_', '-')}`}>
                  {observation.review_status.replaceAll('_', ' ')}
                </b>
              </span>
              <span className="building-observation-card__open">
                Open detected AC unit in Street View →
              </span>
            </button>
            )
          })}
          {selectedCharacteristic !== 'air-conditioner' && visibleObservations.map((observation) => (
            <button
              aria-label={`Open ${buildingSightingIdentifier(observation.observation_id)} ${buildingUseLabel(observation.building_use)} sighting in Street View`}
              aria-pressed={selectedObservationId === observation.observation_id}
              className={`building-observation-card${selectedObservationId === observation.observation_id ? ' is-selected' : ''}`}
              key={observation.observation_id}
              onClick={() => selectObservation(observation)}
              type="button"
            >
              <span className="building-observation-card__heading">
                <span className="building-observation-card__identity">
                  <BuildingUseBadge buildingUse={buildingUseForDisplay(observation)} />
                  <span>
                    <small>{buildingSightingIdentifier(observation.observation_id)}</small>
                    <strong>{buildingUseLabel(buildingUseForDisplay(observation))}</strong>
                  </span>
                </span>
                <small>{Math.round(observation.confidence * 100)}% confidence</small>
              </span>
              <span>
                {observation.visible_floors == null
                  ? 'Visible floors unknown'
                  : `${observation.visible_floors} visible floor${observation.visible_floors === 1 ? '' : 's'}`}
                {' · '}{observation.commercial_activity?.replaceAll('_', ' ') ?? 'activity unknown'}
              </span>
              <span className="building-observation-card__review">
                {observation.panorama?.panorama_id
                  ? `Street View evidence · heading ${Math.round(observation.panorama.heading ?? 0)}°`
                  : 'No Street View panorama reference'}
                <b className={`building-review-status is-${observation.review_status.replaceAll('_', '-')}`}>
                  {observation.review_status.replaceAll('_', ' ')}
                </b>
              </span>
              <span className="building-observation-card__open">
                Open saved detection position in Street View →
              </span>
              {selectedObservationId === observation.observation_id && (
                <span className="building-observation-evidence">
                  {typeof observation.attributes.signage_text === 'string'
                    && observation.attributes.signage_text
                    ? `Visible sign: ${observation.attributes.signage_text}`
                    : 'No legible signage recorded'}
                  {Array.isArray(observation.attributes.visible_indicators)
                    && observation.attributes.visible_indicators.length > 0
                    ? ` · ${observation.attributes.visible_indicators.join(', ')}`
                    : ''}
                </span>
              )}
            </button>
          ))}
          </>
          )}
        </section>}
        <p className="building-property-data-note">
          Official property records are not connected. No ownership, parcel, or matched-property
          conclusions are displayed.
        </p>
      </section>
    </>
  )
}

function SatelliteModule({
  mapCallbacks,
  satelliteAnalysis,
  onSatelliteAnalysisChange,
  onSolarPotentialChange,
  openSpace,
  onOpenSpaceChange,
  selectedOpenSpaceId,
  coarseScreening,
  rooftopBuildings,
  rooftopStatistics,
  rooftopReviewState,
  selectedRooftopBuilding,
  onRooftopBuildingSelect,
  onRooftopBuildingsHighlight,
  onRooftopReviewSaved,
}: Pick<
  IntelligenceWorkspaceProps,
  | 'mapCallbacks'
  | 'satelliteAnalysis'
  | 'onSatelliteAnalysisChange'
  | 'solarPotentialSelected'
  | 'onSolarPotentialChange'
  | 'openSpace'
  | 'onOpenSpaceChange'
  | 'selectedOpenSpaceId'
  | 'coarseScreening'
  | 'rooftopBuildings'
  | 'rooftopStatistics'
  | 'rooftopReviewState'
  | 'selectedRooftopBuilding'
  | 'onRooftopBuildingSelect'
  | 'onRooftopBuildingsHighlight'
  | 'onRooftopReviewSaved'
>) {
  const activeAnalysis = satelliteAnalysis
  const selectedLabel = satelliteCategories.find((item) => item.id === activeAnalysis)?.label
  const pilotDetectionCompleted = coarseScreening.filter(
    (building) => building.solar_detection.status !== 'not_analyzed',
  ).length
  const pilotInstalled = coarseScreening.filter(
    (building) => building.solar_detection.status === 'visible',
  ).length
  const largeSolarScreened = coarseScreening.filter(
    (building) => building.large_solar_screening.status !== 'not_analyzed',
  ).length
  const largeSolarCandidates = coarseScreening.filter(
    (building) => building.large_solar_screening.status === 'large_array_candidate',
  ).length
  const pilotBuildingIds = new Set(coarseScreening.map((building) => building.building_id))
  const pilotRooftopBuildings = rooftopBuildings.filter(
    (building) => pilotBuildingIds.has(building.building_id),
  )
  const roofObservations = pilotRooftopBuildings.flatMap(
    (building) => building.rooftop_observation ? [building.rooftop_observation] : [],
  )
  const solarObservations = pilotRooftopBuildings.flatMap(
    (building) => building.solar_observation ? [building.solar_observation] : [],
  )
  const pilotStatistics: RooftopStatistics | null = rooftopStatistics ? {
    rooftop: {
      total_mapped_buildings: coarseScreening.length,
      buildings_reviewed: roofObservations.length,
      flat: roofObservations.filter((observation) => observation.roof_shape === 'flat').length,
      sloped: roofObservations.filter((observation) => observation.roof_shape === 'sloped').length,
      complex: roofObservations.filter((observation) => observation.roof_shape === 'complex').length,
      unknown: roofObservations.filter((observation) => observation.roof_shape === 'unknown').length,
    },
    solar: {
      buildings_reviewed: solarObservations.length,
      visible: solarObservations.filter((observation) => observation.solar_status === 'visible').length,
      not_visible: solarObservations.filter((observation) => observation.solar_status === 'not_visible').length,
      uncertain: solarObservations.filter((observation) => observation.solar_status === 'uncertain').length,
      not_analyzed: coarseScreening.length - solarObservations.length,
    },
    streets: [],
    observation_label: 'Human-reviewed visual observations',
  } : null
  const selectedPilotBuilding = selectedRooftopBuilding
    && pilotBuildingIds.has(selectedRooftopBuilding.building_id)
    ? selectedRooftopBuilding
    : null
  const selectedOpenSpace = openSpace?.items.find(
    (item) => item.id === selectedOpenSpaceId,
  ) ?? null
  return (
    <>
      <section className="visual-analysis-section satellite-analysis-section">
        <h2>Satellite Analysis</h2>
        <div className="visual-card-grid satellite-card-grid">
          {satelliteCategories.map((category) => (
            <button
              aria-label={category.label}
              aria-pressed={activeAnalysis === category.id}
              className={activeAnalysis === category.id ? 'is-active' : ''}
              key={category.id}
              onClick={() => {
                const nextAnalysis = activeAnalysis === category.id ? '' : category.id
                onSatelliteAnalysisChange(nextAnalysis as SatelliteAnalysis)
                onSolarPotentialChange(nextAnalysis === 'solar')
                onOpenSpaceChange(nextAnalysis === 'open-space')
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
      </section>
      {['rooftop', 'solar-detection'].includes(activeAnalysis) && (
        <RooftopSolarReview
          buildings={pilotRooftopBuildings}
          key={`${activeAnalysis}-${selectedPilotBuilding?.building_id ?? 'no-rooftop-selection'}`}
          mode={activeAnalysis as 'rooftop' | 'solar-detection'}
          onBuildingSelect={onRooftopBuildingSelect}
          onBuildingsHighlight={onRooftopBuildingsHighlight}
          onReviewSaved={onRooftopReviewSaved}
          onStreetSelect={(streetId) => mapCallbacks.onFocusStreet(streetId, 'satellite')}
          selectedBuilding={selectedPilotBuilding}
          screeningItems={coarseScreening}
          state={rooftopReviewState}
          statistics={pilotStatistics}
        />
      )}
      {activeAnalysis === 'solar-detection' && (
        <section className="solar-potential-dashboard satellite-pilot-dashboard">
          <header>
            <div>
              <strong>{coarseScreening.length}-building {selectedLabel} register</strong>
              <span>Results for {selectedLabel} only</span>
            </div>
            <b>{coarseScreening.length.toLocaleString()} buildings</b>
          </header>
          <div className="solar-potential-kpis">
            <div><span>Installed-solar status checked</span><strong>{pilotDetectionCompleted}/{coarseScreening.length}</strong></div>
            <div><span>Solar already installed</span><strong>{pilotInstalled}</strong></div>
            <div><span>Large-array screen</span><strong>{largeSolarScreened}/{coarseScreening.length}</strong></div>
            <div><span>Large-array candidates</span><strong>{largeSolarCandidates}</strong></div>
          </div>
          <p className="solar-potential-disclaimer">
            Sentinel-2 at approximately 10 m supports coarse rooftop screening, but cannot verify individual solar panels. “Solar is already installed” appears only after panels are visibly verified and saved.
          </p>
          <div className="rooftop-review__streets satellite-pilot-dashboard__buildings">
            {coarseScreening.map((building) => {
              const detail = building.large_solar_screening.status === 'large_array_candidate'
                ? `Large solar-array candidate · ${Math.round((building.large_solar_screening.confidence ?? 0) * 100)}% · needs verification`
                : building.large_solar_screening.status === 'no_large_array_evidence'
                  ? 'No large-array evidence at 10 m · small arrays not observable'
                  : building.large_solar_screening.status === 'indeterminate'
                    ? 'Large-array screening indeterminate at 10 m'
                    : building.solar_detection.message
              return (
                <button
                  key={`${activeAnalysis}-${building.screening_id}`}
                  onClick={() => onRooftopBuildingSelect(building.building_id)}
                  type="button"
                >
                  <span>{building.screening_id} · {building.building_id}</span>
                  <small>{detail}</small>
                </button>
              )
            })}
          </div>
        </section>
      )}
      {activeAnalysis === 'open-space' ? (
        <section className="solar-potential-dashboard">
          <header>
            <div>
              <strong>Open space</strong>
              <span>Select a highlighted open space on the map</span>
            </div>
          </header>
          {!openSpace && <EmptyState title="Loading open space..." text="Fetching detected open-space areas." />}
          {openSpace && openSpace.total === 0 && (
            <EmptyState title="No open space found" text="No area passed the satellite or conservative mapped-clearance checks." />
          )}
          {openSpace && openSpace.total > 0 && !selectedOpenSpace && (
            <EmptyState title="Select an open space" text="Touch or click a green open-space area on the map to view its information." />
          )}
          {selectedOpenSpace && (
            <article className="rooftop-review__ai-card" key={selectedOpenSpace.id}>
              <strong>{`${selectedOpenSpace.id} · ${selectedOpenSpace.likely_use}`}</strong>
              <p>{`${formatSquareMetresAndAcres(selectedOpenSpace.area_m2)} · ${selectedOpenSpace.land_cover_class.replaceAll('_', ' ')}`}</p>
              <p>{selectedOpenSpace.reason}</p>
            </article>
          )}
        </section>
      ) : ['rooftop', 'solar'].includes(activeAnalysis) ? null : (
        <EmptyState
          title={selectedLabel ? `${selectedLabel} is not connected yet.` : 'Select a satellite analysis layer.'}
          text="Solar Potential results appear as teal map markers when selected."
        />
      )}
      {!['solar', 'open-space'].includes(activeAnalysis) && <BuildingFootprintComparison />}
    </>
  )
}

function IntelligenceWorkspace({
  mapChatMode = false,
  onOpenMapChat,
  onCloseMapChat,
  onRefreshUrbanVisualResults,
  analysisAddress,
  analysisPreparation,
  analysisStreet,
  analysisStreetViewLocation,
  assetBatch,
  assetBatchError,
  assetBatchState,
  buildingBatch,
  buildingBatchState,
  buildingBatchError,
  buildingObservations,
  buildingObservationState,
  buildingAreaObservationState,
  selectedBuildingObservationId,
  selectedBuildingAirConditionerIndex,
  selectedBuildingPanoramaKey,
  selectedBuildingCharacteristic,
  selectedBuildingFloorFilter,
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
  onStartBuildingBatch,
  onRetryAssetBatch,
  onStartAssetBatch,
  onRetryBuildingBatch,
  onBuildingObservationSelect,
  onBuildingCharacteristicChange,
  onBuildingFloorFilterChange,
  onClearBuildingPanoramaSelection,
  onBuildingAreaRunChange,
  onReviewEvidence,
  onUrbanVisualEvidenceOpen,
  onIdentityReviewed,
  onAreaInventoryScope,
  inventoryScopeLabel,
  onResolvedStreetChange,
  onObservationsChange,
  onUrbanQueryResults,
  onBuildingQueryResults,
  onBuildingUseFilterChange,
  onQueryGapResults,
  onSpatialAnalysisChange,
  onSatelliteQueryResults,
  onPrimaryModuleChange,
  streetRangeDrawing,
  streetRangeBusy,
  streetRangeDomain,
  streetRangeResult,
  streetRangeError,
  onStartStreetRange,
  onCancelStreetRange,
  solarPotentialSelected,
  satelliteAnalysis,
  onSatelliteAnalysisChange,
  onSolarPotentialChange,
  openSpace,
  onOpenSpaceChange,
  selectedOpenSpaceId,
  coarseScreening,
  rooftopBuildings,
  rooftopStatistics,
  rooftopReviewState,
  selectedRooftopBuilding,
  onRooftopBuildingSelect,
  onRooftopBuildingsHighlight,
  onRooftopReviewSaved,
  inventoryCategory,
  inventoryModelProvider,
  inventoryIncludeArchivedYolo,
  inventoryCounts,
  inventoryCountsByModel,
  inventoryDetail,
  inventoryDetailState,
  inventoryError,
  inventoryEvidenceNotice,
  inventoryObservationTotal,
  inventoryObservations,
  inventoryState,
  urbanVisualResults,
  onInventoryCategoryChange,
  onInventoryModelProviderChange,
  onInventoryIncludeArchivedYoloChange,
}: IntelligenceWorkspaceProps) {
  const [primaryModule, setPrimaryModule] = useState<PrimaryModule>('urban')
  const [requestedUrbanAnalysis, setRequestedUrbanAnalysis] = useState<UrbanAnalysisRequest | null>(null)
  const currentRangeDomain: StreetRangeDomain | null = primaryModule === 'property'
    ? 'building'
    : primaryModule === 'urban'
      ? 'urban'
      : null
  const routeBuildingUseCounts = buildingObservations.reduce<Record<string, number>>(
    (counts, observation) => {
      const buildingUse = buildingUseForDisplay(observation) || 'unknown'
      counts[buildingUse] = (counts[buildingUse] ?? 0) + 1
      return counts
    },
    {},
  )
  const streetRangeAssetCounts = streetRangeResult?.domain === 'building'
    ? routeBuildingUseCounts
    : streetRangeResult?.asset_counts ?? {}
  const streetRangeTotalAssets = streetRangeResult?.domain === 'building'
    ? buildingObservations.length
    : streetRangeResult?.total_assets ?? 0

  const selectModule = (module: PrimaryModule) => {
    if (streetRangeDrawing || streetRangeBusy) return
    setPrimaryModule(module)
    onPrimaryModuleChange(module)
    mapCallbacks.onClearMapResults(module)
  }

  return (
    <aside className={`workspace-intelligence intelligence-workspace simplified-intelligence-workspace${mapChatMode ? ' intelligence-workspace--map-chat' : ''}`}>
      <PreAiWorkspace
        analysisAddress={analysisAddress}
        analysisPreparation={analysisPreparation}
        analysisStreet={analysisStreet}
        analysisStreetViewLocation={analysisStreetViewLocation}
        currentLocation={currentLocation}
        buildingAnalysisActive={primaryModule === 'property'}
        onDomainChange={(domain) => {
          if (domain === 'location' || streetRangeDrawing || streetRangeBusy) return
          const module = domain === 'building_property'
            ? 'property'
            : domain === 'satellite_intelligence'
              ? 'satellite'
              : 'urban'
          setPrimaryModule(module)
          onPrimaryModuleChange(module)
          mapCallbacks.onClearMapResults(module)
        }}
        onObservationsChange={onObservationsChange}
        onUrbanQueryResults={onUrbanQueryResults}
        onBuildingQueryResults={onBuildingQueryResults}
        onBuildingUseFilterChange={onBuildingUseFilterChange}
        onQueryGapResults={onQueryGapResults}
        onSpatialAnalysisChange={onSpatialAnalysisChange}
        onUrbanAnalysisChange={(analysis) => {
          setRequestedUrbanAnalysis({ analysis, requestId: Date.now() })
          setPrimaryModule('urban')
          onPrimaryModuleChange('urban')
        }}
        onSatelliteQueryResults={onSatelliteQueryResults}
        onSatelliteAnalysisChange={onSatelliteAnalysisChange}
        onReviewEvidence={onReviewEvidence}
        inventoryModelProvider={inventoryModelProvider}
        onInventoryCategoryChange={onInventoryCategoryChange}
        onDoAnalysisCurrentLocation={async () => {
          const street = await onAnalyzeCurrentLocation()
          if (primaryModule === 'property') {
            await onStartBuildingBatch(street.street_id)
          }
          return street
        }}
        onAnalyzeCurrentLocation={async () => {
          const street = await onAnalyzeCurrentLocation()
          setPrimaryModule('urban')
          onPrimaryModuleChange('urban')
          return street
        }}
        onResolvedStreetChange={onResolvedStreetChange}
        mapChatMode={mapChatMode}
        onOpenMapChat={onOpenMapChat}
        onCloseMapChat={onCloseMapChat}
      />

      {!mapChatMode && <>
      <div className="intelligence-capabilities-heading">
        <span>Street Visuals 360 Intelligence</span>
        <button
          className={`street-range-action${streetRangeDrawing ? ' is-drawing' : ''}`}
          disabled={streetRangeBusy || primaryModule === 'satellite'}
          onClick={streetRangeDrawing ? onCancelStreetRange : onStartStreetRange}
          title={primaryModule === 'satellite'
            ? 'Street segment counts are available in Urban or Building & Property'
            : undefined}
          type="button"
        >
          {streetRangeDrawing ? 'Cancel selection' : 'Analyze street'}
        </button>
      </div>
      <div className="primary-module-grid" aria-label="Primary intelligence module">
        <button
          aria-pressed={primaryModule === 'property'}
          className={primaryModule === 'property' ? 'is-active' : ''}
          onClick={() => selectModule('property')}
          disabled={streetRangeDrawing || streetRangeBusy}
          type="button"
        >
          <span><VisualIcon kind="property" /></span>
          <div><strong>Building &amp; Property</strong><small>Building characteristics and property intelligence</small></div>
        </button>
        <button
          aria-pressed={primaryModule === 'urban'}
          className={primaryModule === 'urban' ? 'is-active' : ''}
          onClick={() => selectModule('urban')}
          disabled={streetRangeDrawing || streetRangeBusy}
          type="button"
        >
          <span><VisualIcon kind="urban" /></span>
          <div><strong>Urban Intelligence</strong><small>Street assets and infrastructure analysis</small></div>
        </button>
        <button
          aria-pressed={primaryModule === 'satellite'}
          className={primaryModule === 'satellite' ? 'is-active' : ''}
          onClick={() => selectModule('satellite')}
          disabled={streetRangeDrawing || streetRangeBusy}
          type="button"
        >
          <span><VisualIcon kind="satellite" /></span>
          <div><strong>Satellite Intelligence</strong><small>Satellite-based land and infrastructure analysis</small></div>
        </button>
      </div>

      <div className={`intelligence-workspace__scroll simplified-workspace-scroll${primaryModule === 'property' ? ' property-workspace-scroll' : ''}`}>
        {streetRangeDomain === currentRangeDomain && (streetRangeResult || streetRangeError) && (
          <section className="street-range-dashboard" aria-live="polite" aria-busy={streetRangeBusy}>
            {streetRangeBusy ? (
              <p role="status">
                Recalculating saved observations for the edited street segment between points A and B…
              </p>
            ) : streetRangeError ? (
              <div className="street-range-dashboard__error" role="alert">
                <strong>Street segment could not be analyzed</strong>
                <span>{streetRangeError}</span>
              </div>
            ) : streetRangeResult ? (
              <>
                <header>
                  <div>
                    <strong>{currentRangeDomain === 'building' ? 'Building & Property' : 'Urban'} observed counts</strong>
                    <span>
                      {streetRangeResult.street_names.length > 0
                        ? streetRangeResult.street_names.join(' · ')
                        : `${streetRangeResult.road_ids.length} covered road segment${streetRangeResult.road_ids.length === 1 ? '' : 's'}`}
                    </span>
                  </div>
                  <div className="street-range-dashboard__total">
                    <small>Observed total</small>
                    <b>{streetRangeTotalAssets.toLocaleString()}</b>
                  </div>
                </header>
                <p>
                  Saved {currentRangeDomain === 'building' ? 'building observations' : 'urban asset observations'} within {streetRangeResult.asset_corridor_m} m of the covered road route ({streetRangeResult.route_length_m < 1000
                    ? `${Math.round(streetRangeResult.route_length_m)} m`
                    : `${(streetRangeResult.route_length_m / 1000).toFixed(1)} km`}) · {streetRangeResult.road_ids.length} covered road segment{streetRangeResult.road_ids.length === 1 ? '' : 's'}.
                </p>
                <div className="street-range-dashboard__counts">
                  {Object.entries(streetRangeAssetCounts).map(([category, count]) => (
                    <span key={category}>
                      <b>{count.toLocaleString()}</b>
                      {currentRangeDomain === 'building'
                        ? buildingUseLabel(category)
                        : category.replaceAll('_', ' ')}
                    </span>
                  ))}
                  {streetRangeTotalAssets === 0 && (
                    <span className="street-range-dashboard__empty">
                      No saved observations were found in this covered segment.
                    </span>
                  )}
                </div>
                {streetRangeResult.route_source === 'road_network_fallback' && (
                  <p className="street-range-dashboard__fallback" role="status">
                    No continuous Street View coverage route connected the endpoints. The route follows the road network and its turns to the endpoint; counts include saved observations only where Street View coverage is available.
                  </p>
                )}
                <small>
                  No new inference was started. Counts use saved observations only.
                  {currentRangeDomain === 'building'
                    ? ' Building totals hide likely duplicate sightings heuristically; they are not verified unique buildings.'
                    : ''}
                </small>
              </>
            ) : null}
          </section>
        )}
        {primaryModule === 'urban' ? (
          <UrbanModule
            requestedAnalysis={requestedUrbanAnalysis}
            onRefreshUrbanVisualResults={onRefreshUrbanVisualResults}
            analysisAddress={analysisAddress}
            analysisStreet={analysisStreet}
            assetBatch={assetBatch}
            assetBatchError={assetBatchError}
            assetBatchState={assetBatchState}
            inventoryCategory={inventoryCategory}
            inventoryModelProvider={inventoryModelProvider}
            inventoryCounts={inventoryCounts}
            inventoryCountsByModel={inventoryCountsByModel}
            inventoryDetail={inventoryDetail}
            inventoryDetailState={inventoryDetailState}
            inventoryError={inventoryError}
            inventoryEvidenceNotice={inventoryEvidenceNotice}
            inventoryObservationTotal={inventoryObservationTotal}
            inventoryObservations={inventoryObservations}
            inventoryState={inventoryState}
            urbanVisualResults={urbanVisualResults}
            inventoryIncludeArchivedYolo={inventoryIncludeArchivedYolo}
            onInventoryModelProviderChange={onInventoryModelProviderChange}
            onInventoryIncludeArchivedYoloChange={onInventoryIncludeArchivedYoloChange}
            location={location}
            logicalStreet={logicalStreet}
            mapCallbacks={mapCallbacks}
            onToggleRoadSelection={onToggleRoadSelection}
            onInventoryCategoryChange={onInventoryCategoryChange}
            onRetryAssetBatch={onRetryAssetBatch}
            onStartAssetBatch={onStartAssetBatch}
            onReviewEvidence={onReviewEvidence}
            onUrbanVisualEvidenceOpen={onUrbanVisualEvidenceOpen}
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
          ? (
            <PropertyModule
              batch={buildingBatch}
              batchError={buildingBatchError}
              batchState={buildingBatchState}
              observations={buildingObservations}
              observationState={buildingObservationState}
              areaObservationState={buildingAreaObservationState}
              streetRangeFiltered={streetRangeResult?.domain === 'building'}
              streetRangeBusy={streetRangeBusy && streetRangeDomain === 'building'}
              selectedObservationId={selectedBuildingObservationId}
              selectedAirConditionerIndex={selectedBuildingAirConditionerIndex}
              selectedPanoramaKey={selectedBuildingPanoramaKey}
              selectedCharacteristic={selectedBuildingCharacteristic}
              selectedFloorFilter={selectedBuildingFloorFilter}
              scopeLabel={inventoryScopeLabel ?? (analysisStreet ? `Analysis Street: ${analysisStreet.display_name}` : undefined)}
              onCharacteristicChange={onBuildingCharacteristicChange}
              onFloorFilterChange={onBuildingFloorFilterChange}
              onAreaRunChange={onBuildingAreaRunChange}
              onClearPanoramaSelection={onClearBuildingPanoramaSelection}
              onRetryBatch={onRetryBuildingBatch}
              onSelectObservation={onBuildingObservationSelect}
            />
          )
          : (
            <SatelliteModule
              mapCallbacks={mapCallbacks}
              satelliteAnalysis={satelliteAnalysis}
              onSatelliteAnalysisChange={onSatelliteAnalysisChange}
              solarPotentialSelected={solarPotentialSelected}
              onSolarPotentialChange={onSolarPotentialChange}
              openSpace={openSpace}
              onOpenSpaceChange={onOpenSpaceChange}
              selectedOpenSpaceId={selectedOpenSpaceId}
              coarseScreening={coarseScreening}
              rooftopBuildings={rooftopBuildings}
              rooftopStatistics={rooftopStatistics}
              rooftopReviewState={rooftopReviewState}
              selectedRooftopBuilding={selectedRooftopBuilding}
              onRooftopBuildingSelect={onRooftopBuildingSelect}
              onRooftopBuildingsHighlight={onRooftopBuildingsHighlight}
              onRooftopReviewSaved={onRooftopReviewSaved}
            />
          )}
        <p className="inspector-footnote">Inventory views use saved observations only and never trigger model inference. No detections or property records are fabricated.</p>
      </div>
      </>}
    </aside>
  )
}

export default IntelligenceWorkspace
