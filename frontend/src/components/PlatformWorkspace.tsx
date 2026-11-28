import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Brand from './Brand'
import GoogleStudyAreaMap, {
  type LogicalStreetContext,
  type RoadClickLocation,
} from './GoogleStudyAreaMap'
import MapLibreStudyAreaMap from './MapLibreStudyAreaMap'
import IntelligenceWorkspace from './IntelligenceWorkspace'
import DownloadReportDialog from './DownloadReportDialog'
import StreetViewPanel, { type StreetViewDisplayResult } from './StreetViewPanel'
import { reverseGeocodeLocation } from '../services/googleMaps'
import {
  buildingAirConditionerDetectionView,
  detectionFocusPov,
  detectionView,
  type DetectionView,
} from '../services/detectionProjection'
import {
  analyzeStreetRange,
  checkClickedStreetView,
  fetchRoad,
  fetchRoadReportData,
  fetchSolarPotentialScan,
  fetchStreetViewCoverage,
  fetchUrbanAssetCounts,
  fetchUrbanVisualResults,
  fetchUrbanAssetObservation,
  fetchUrbanAssetObservations,
  fetchUrbanAssetStreetBatch,
  fetchBuildingObservations,
  fetchStudyAreaBuildingObservations,
  fetchBuildingStreetBatch,
  prepareResolvedStreet,
  resolveStreetPlace,
  retryUrbanAssetStreetBatch,
  retryBuildingStreetBatch,
  startUrbanAssetStreetBatch,
  startBuildingStreetBatch,
  BatchAnalysisApiError,
  type CurrentLocationContext,
  type BuildingObservation,
  type BuildingAreaProgress,
  type BuildingStreetBatchProgress,
  type LocationAddress,
  type PreAiObservation,
  type ResolvedStreet,
  type StreetPreparation,
  type UrbanAssetCategoryCounts,
  type UrbanAssetInventoryDetail,
  type UrbanAssetInventoryItem,
  type UrbanAssetModelProvider,
  type UrbanAssetModelView,
  type UrbanAssetBatchProgress,
  type UrbanAssetType,
  type UrbanGapAsset,
  type UrbanVisualCategory,
  type UrbanVisualMaintenanceStatus,
  type UrbanVisualResults,
  updateUrbanVisualMaintenance,
  updateRoadSelection,
  type ClickedStreetViewResult,
  type RoadFeature,
  type RoadSummary,
  type SolarPotentialMapBuilding,
  type SolarPotentialScan,
  type StudyAreaProperties,
  type StreetRangeAnalysisResult,
  type StreetRangeDomain,
  type BuildingFootprintOverlay,
  type BuildingUseFootprintOverlay,
  fetchBuildingFootprintOverlay,
  fetchBuildingUseFootprintOverlay,
  fetchRooftopBuildings,
  fetchCoarseScreening,
  type CoarseScreeningItem,
  fetchOpenSpace,
  type OpenSpaceResponse,
  fetchRooftopStatistics,
  type RooftopBuilding,
  type RooftopStatistics,
} from '../services/api'
import type { IntelligenceMapCallbacks, MapFocusTarget } from '../types/intelligence'
import {
  observeWorkspaceLanguage,
  WORKSPACE_LANGUAGE_STORAGE_KEY,
  type WorkspaceLanguage,
} from '../utils/workspaceLanguage'
import {
  buildingUsePopupSummaries,
  modeledRoofShapeFromSegments,
  type RooftopPopupSummary,
} from '../utils/buildingFootprintOverlay'
import {
  downloadStreetVisualsReport,
  type ReportSection,
} from '../services/reportPdf'
import {
  mapProviderForModule,
  observationIsVisibleForModule,
  shouldShowUrbanInventory,
  type IntelligenceMapModule,
  type SatelliteAnalysis,
} from '../utils/mapObservationVisibility'
import {
  buildingAirConditionerDetections,
  buildingPanoramaKey,
  deduplicateBuildingSightings,
  filterBuildingObservations,
  scopeBuildingObservationsToStreet,
  type BuildingFloorFilter,
} from '../utils/buildingSightings'
import {
  deduplicateUrbanAssetsBySavedImage,
  suppressLikelyDuplicateBuildings,
  suppressLikelyDuplicateUrbanAssets,
  suppressLikelyDuplicateVisualFindings,
} from '../utils/likelyDuplicateSightings'
import {
  urbanVisualMarkers,
  type UrbanVisualEntry,
  type UrbanVisualMaintenanceUpdate,
} from '../utils/urbanVisualAnalysis'

type PlatformWorkspaceProps = {
  onExit: () => void
}

type InventoryLoadState = 'idle' | 'loading' | 'ready' | 'error'
type AssetBatchLoadState = 'not_analyzed' | 'starting' | 'tracking' | 'ready' | 'error'

type InventoryStreetViewEvidence = {
  result: StreetViewDisplayResult
  location: RoadClickLocation
  heading: number | null
  pitch: number | null
}

async function fetchAllUrbanObservations(streetId: string | null): Promise<UrbanAssetInventoryItem[]> {
  const filters = { ...(streetId ? { streetId } : {}), limit: 1000, offset: 0 }
  const firstPage = await fetchUrbanAssetObservations(filters)
  const observations = [...firstPage.observations]
  const offsets: number[] = []
  for (let offset = observations.length; offset < firstPage.total; offset += 1000) {
    offsets.push(offset)
  }
  const pages = await Promise.all(offsets.map((offset) => fetchUrbanAssetObservations({
    ...(streetId ? { streetId } : {}),
    limit: 1000,
    offset,
    includeTotal: false,
  })))
  pages.forEach((page) => observations.push(...page.observations))
  return observations
}

async function fetchAllBuildingObservations(streetId: string | null): Promise<BuildingObservation[]> {
  const fetchPage = (offset: number) => streetId
    ? fetchBuildingObservations(streetId, undefined, offset)
    : fetchStudyAreaBuildingObservations(undefined, offset)
  const firstPage = await fetchPage(0)
  const observations = [...firstPage.observations]
  const offsets: number[] = []
  for (let offset = observations.length; offset < firstPage.total; offset += 1000) {
    offsets.push(offset)
  }
  const pages = await Promise.all(offsets.map(fetchPage))
  pages.forEach((page) => observations.push(...page.observations))
  return observations
}

const EMPTY_URBAN_ASSET_COUNTS: UrbanAssetCategoryCounts = {
  road_sign: 0,
  electric_pole: 0,
  street_light: 0,
  transformer: 0,
  dustbin: 0,
  street_board: 0,
  tree: 0,
  government_building: 0,
}

const EMPTY_URBAN_ASSET_COUNTS_BY_MODEL: Record<
  UrbanAssetModelProvider,
  UrbanAssetCategoryCounts
> = {
  ultralytics: EMPTY_URBAN_ASSET_COUNTS,
  'amazon-bedrock': EMPTY_URBAN_ASSET_COUNTS,
}

const HISTORIC_NOVA_DUSTBIN_RUN_ID = 486

function inventoryPointLocation(
  geometry: UrbanAssetInventoryItem['observation_location'] | null,
): RoadClickLocation | null {
  if (geometry?.type !== 'Point' || !Array.isArray(geometry.coordinates)) return null
  const [lng, lat] = geometry.coordinates
  return typeof lat === 'number' && typeof lng === 'number' ? { lat, lng } : null
}

function PlatformWorkspace({ onExit }: PlatformWorkspaceProps) {
  const [mapChatOpen, setMapChatOpen] = useState(false)
  const workspaceRootRef = useRef<HTMLElement | null>(null)
  const [workspaceLanguage, setWorkspaceLanguage] = useState<WorkspaceLanguage>(() => (
    window.localStorage.getItem(WORKSPACE_LANGUAGE_STORAGE_KEY) === 'ta' ? 'ta' : 'en'
  ))
  const [mapProvider, setMapProvider] = useState<'google' | 'maplibre'>('google')
  const [studyAreaMetadata, setStudyAreaMetadata] = useState<StudyAreaProperties | null>(null)
  const [boundaryView, setBoundaryView] = useState<'primary' | 'secondary'>('primary')
  const [selectedRoad, setSelectedRoad] = useState<RoadFeature | null>(null)
  const [roadClickLocation, setRoadClickLocation] = useState<RoadClickLocation | null>(null)
  const [streetViewPosition, setStreetViewPosition] = useState<RoadClickLocation | null>(null)
  const [currentLogicalStreet, setCurrentLogicalStreet] = useState<LogicalStreetContext | null>(null)
  const [clickedStreetView, setClickedStreetView] = useState<ClickedStreetViewResult | null>(null)
  const [, setRoadSummary] = useState<RoadSummary | null>(null)
  const [selectionRevision, setSelectionRevision] = useState(0)
  const [selectionNotice, setSelectionNotice] = useState('')
  const [selectionPending, setSelectionPending] = useState(false)
  const [streetViewCheckPending, setStreetViewCheckPending] = useState(false)
  const [streetViewVisible, setStreetViewVisible] = useState(false)
  const [streetViewCheckNotice, setStreetViewCheckNotice] = useState('')
  const [streetViewSelectionSource, setStreetViewSelectionSource] = useState<'map' | 'analysis' | 'inventory' | null>(null)
  const [mapFocusTarget, setMapFocusTarget] = useState<MapFocusTarget | null>(null)
  const [resolvedStreet, setResolvedStreet] = useState<ResolvedStreet | null>(null)
  const [analysisPreparation, setAnalysisPreparation] = useState<StreetPreparation | null>(null)
  const [analysisAddress, setAnalysisAddress] = useState<LocationAddress | null>(null)
  const [analysisStreetViewLocation, setAnalysisStreetViewLocation] = useState<RoadClickLocation | null>(null)
  const [currentLocation, setCurrentLocation] = useState<CurrentLocationContext | null>(null)
  const [interactiveStreetName, setInteractiveStreetName] = useState<string | null>(null)
  const [resultObservations, setResultObservations] = useState<PreAiObservation[]>([])
  const [inventoryCategory, setInventoryCategory] = useState<UrbanAssetType | null>(null)
  const [inventoryModelProvider, setInventoryModelProvider] = useState<UrbanAssetModelView>('all')
  const [inventoryRunId, setInventoryRunId] = useState<number | null>(null)
  const [inventoryIncludeArchivedYolo, setInventoryIncludeArchivedYolo] = useState(true)
  const [inventoryObservations, setInventoryObservations] = useState<UrbanAssetInventoryItem[]>([])
  const [urbanQueryObservations, setUrbanQueryObservations] = useState<UrbanAssetInventoryItem[] | null>(null)
  const [buildingQueryObservations, setBuildingQueryObservations] = useState<BuildingObservation[] | null>(null)
  const [queryGapLocations, setQueryGapLocations] = useState<Array<{ lat: number; lng: number }> | null>(null)
  const [assistantSpatialAnalysis, setAssistantSpatialAnalysis] = useState<import('../services/api').AssistantSpatialAnalysis | null>(null)
  const [inventoryCounts, setInventoryCounts] = useState<UrbanAssetCategoryCounts>(EMPTY_URBAN_ASSET_COUNTS)
  const [inventoryCountsByModel, setInventoryCountsByModel] = useState(EMPTY_URBAN_ASSET_COUNTS_BY_MODEL)
  const [inventoryObservationTotal, setInventoryObservationTotal] = useState(0)
  const [areaInventoryScope, setAreaInventoryScope] = useState<{ streetId: string | null; label: string } | null>(null)
  const [inventoryState, setInventoryState] = useState<InventoryLoadState>('idle')
  const [inventoryError, setInventoryError] = useState('')
  const [selectedInventoryObservationId, setSelectedInventoryObservationId] = useState<number | null>(null)
  const [inventoryDetail, setInventoryDetail] = useState<UrbanAssetInventoryDetail | null>(null)
  const [inventoryFocusItem, setInventoryFocusItem] = useState<UrbanAssetInventoryItem | null>(null)
  const inventoryItemsRef = useRef<UrbanAssetInventoryItem[]>([])
  const [inventoryDetailState, setInventoryDetailState] = useState<InventoryLoadState>('idle')
  const [inventoryEvidenceNotice, setInventoryEvidenceNotice] = useState('')
  const [inventoryStreetViewEvidence, setInventoryStreetViewEvidence] = useState<InventoryStreetViewEvidence | null>(null)
  const [visualDetection, setVisualDetection] = useState<DetectionView | null>(null)
  const [selectedUrbanVisualEvidence, setSelectedUrbanVisualEvidence] = useState<UrbanVisualEntry | null>(null)
  const [urbanVisualCategory, setUrbanVisualCategory] = useState<UrbanVisualCategory | null>(null)
  const [urbanGapAsset, setUrbanGapAsset] = useState<UrbanGapAsset>('street_light')
  const [urbanVisualResults, setUrbanVisualResults] = useState<UrbanVisualResults | null>(null)
  const [urbanVisualError, setUrbanVisualError] = useState('')
  const [urbanVisualRefreshRevision, setUrbanVisualRefreshRevision] = useState(0)
  const [assetBatch, setAssetBatch] = useState<UrbanAssetBatchProgress | null>(null)
  const [assetBatchState, setAssetBatchState] = useState<AssetBatchLoadState>('not_analyzed')
  const [assetBatchError, setAssetBatchError] = useState('')
  const [buildingBatch, setBuildingBatch] = useState<BuildingStreetBatchProgress | null>(null)
  const [buildingBatchState, setBuildingBatchState] = useState<AssetBatchLoadState>('not_analyzed')
  const [buildingBatchError, setBuildingBatchError] = useState('')
  const [buildingObservations, setBuildingObservations] = useState<BuildingObservation[]>([])
  const [buildingObservationState, setBuildingObservationState] = useState<InventoryLoadState>('idle')
  const [buildingAreaRun, setBuildingAreaRun] = useState<{
    runId: number | null
    status: BuildingAreaProgress['status'] | null
  }>({ runId: null, status: null })
  const [buildingAreaObservations, setBuildingAreaObservations] = useState<BuildingObservation[]>([])
  const [buildingAreaObservationState, setBuildingAreaObservationState] =
    useState<InventoryLoadState>('idle')
  const buildingAreaRunStatusRef = useRef<BuildingAreaProgress['status'] | null>(null)
  const [selectedBuildingObservationId, setSelectedBuildingObservationId] = useState<number | null>(null)
  const [selectedBuildingAirConditionerIndex, setSelectedBuildingAirConditionerIndex] =
    useState<number | null>(null)
  const [selectedBuildingPanoramaKey, setSelectedBuildingPanoramaKey] = useState<string | null>(null)
  const [selectedBuildingCharacteristic, setSelectedBuildingCharacteristic] = useState('')
  const [selectedBuildingFloorFilter, setSelectedBuildingFloorFilter] =
    useState<BuildingFloorFilter | null>(null)
  const [buildingRefreshRevision, setBuildingRefreshRevision] = useState(0)
  const [inventoryRefreshRevision, setInventoryRefreshRevision] = useState(0)
  const [activeIntelligenceModule, setActiveIntelligenceModule] = useState<IntelligenceMapModule>('urban')
  useEffect(() => {
    if (activeIntelligenceModule !== 'urban' || !urbanVisualCategory) return
    const controller = new AbortController()
    setUrbanVisualError('')
    fetchUrbanVisualResults(controller.signal)
      .then(setUrbanVisualResults)
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setUrbanVisualResults(null)
          setUrbanVisualError(error instanceof Error ? error.message : 'Urban analysis observations could not be loaded.')
        }
      })
    return () => controller.abort()
  }, [activeIntelligenceModule, urbanVisualCategory, urbanVisualRefreshRevision])
  const displayedVisualResults = useMemo(
    () => urbanVisualResults ? suppressLikelyDuplicateVisualFindings(urbanVisualResults) : null,
    [urbanVisualResults],
  )
  const visualMarkers = useMemo(() => urbanVisualMarkers(
    displayedVisualResults?.views ?? [], urbanVisualCategory, urbanGapAsset,
  ), [displayedVisualResults, urbanVisualCategory, urbanGapAsset])
  const displayedInventoryObservations = useMemo(
    () => suppressLikelyDuplicateUrbanAssets(inventoryObservations),
    [inventoryObservations],
  )
  const displayedUrbanQueryObservations = useMemo(
    () => urbanQueryObservations ? suppressLikelyDuplicateUrbanAssets(urbanQueryObservations) : null,
    [urbanQueryObservations],
  )
  const handleUrbanVisualMaintenanceUpdate = useCallback<UrbanVisualMaintenanceUpdate>(
    async (entry, status: UrbanVisualMaintenanceStatus, notes) => {
      const finding = entry.finding
      if (!finding?.run_id) throw new Error('This observation has no editable analysis run.')
      await updateUrbanVisualMaintenance(
        finding.run_id,
        finding.observation_id,
        status,
        notes,
      )
      setUrbanVisualResults(await fetchUrbanVisualResults())
    },
    [],
  )
  const [streetRangeDrawing, setStreetRangeDrawing] = useState(false)
  const [streetRangeBusy, setStreetRangeBusy] = useState(false)
  const [streetRangeDomain, setStreetRangeDomain] = useState<StreetRangeDomain | null>(null)
  const [streetRangeResult, setStreetRangeResult] = useState<StreetRangeAnalysisResult | null>(null)
  const [streetRangeError, setStreetRangeError] = useState('')
  const [solarPotentialSelected, setSolarPotentialSelected] = useState(false)
  const [satelliteAnalysis, setSatelliteAnalysis] = useState<SatelliteAnalysis>('')
  const [footprintOverlay, setFootprintOverlay] = useState<BuildingFootprintOverlay | null>(null)
  const [buildingUseFootprintOverlay, setBuildingUseFootprintOverlay] = useState<BuildingUseFootprintOverlay | null>(null)
  const [rooftopBuildings, setRooftopBuildings] = useState<RooftopBuilding[]>([])
  const [rooftopStatistics, setRooftopStatistics] = useState<RooftopStatistics | null>(null)
  const [rooftopReviewState, setRooftopReviewState] = useState<InventoryLoadState>('idle')
  const [selectedRooftopBuildingId, setSelectedRooftopBuildingId] = useState<string | null>(null)
  const [highlightedRooftopBuildingIds, setHighlightedRooftopBuildingIds] = useState<string[]>([])
  const [rooftopRefreshRevision, setRooftopRefreshRevision] = useState(0)
  useEffect(() => {
    if (activeIntelligenceModule !== 'satellite' || footprintOverlay) return
    const controller = new AbortController()
    fetchBuildingFootprintOverlay(controller.signal)
      .then(setFootprintOverlay)
      .catch(() => undefined)
    return () => controller.abort()
  }, [activeIntelligenceModule, footprintOverlay])
  useEffect(() => {
    if (!['property', 'satellite'].includes(activeIntelligenceModule) || buildingUseFootprintOverlay) return
    const controller = new AbortController()
    fetchBuildingUseFootprintOverlay(controller.signal)
      .then(setBuildingUseFootprintOverlay)
      .catch(() => undefined)
    return () => controller.abort()
  }, [activeIntelligenceModule, buildingUseFootprintOverlay])
  const buildingUseSummaries = useMemo(
    () => buildingUsePopupSummaries(buildingUseFootprintOverlay),
    [buildingUseFootprintOverlay],
  )
  useEffect(() => {
    if (activeIntelligenceModule !== 'satellite') return
    const controller = new AbortController()
    setRooftopReviewState('loading')
    Promise.all([
      fetchRooftopBuildings(controller.signal),
      fetchRooftopStatistics(controller.signal),
    ]).then(([buildings, statistics]) => {
      setRooftopBuildings(buildings.items)
      setRooftopStatistics(statistics)
      setRooftopReviewState('ready')
    }).catch((error: unknown) => {
      if (error instanceof DOMException && error.name === 'AbortError') return
      setRooftopReviewState('error')
    })
    return () => controller.abort()
  }, [activeIntelligenceModule, rooftopRefreshRevision])
  const [openSpace, setOpenSpace] = useState<OpenSpaceResponse | null>(null)
  const [openSpaceVisible, setOpenSpaceVisible] = useState(false)
  const [selectedOpenSpaceId, setSelectedOpenSpaceId] = useState<string | null>(null)
  useEffect(() => {
    if (activeIntelligenceModule !== 'satellite' || !openSpaceVisible) return
    const controller = new AbortController()
    fetchOpenSpace(controller.signal)
      .then(setOpenSpace)
      .catch(() => setOpenSpace(null))
    return () => controller.abort()
  }, [activeIntelligenceModule, openSpaceVisible])
  const [coarseScreening, setCoarseScreening] = useState<CoarseScreeningItem[]>([])
  useEffect(() => {
    if (activeIntelligenceModule !== 'satellite') return
    const controller = new AbortController()
    fetchCoarseScreening(controller.signal)
      .then((result) => setCoarseScreening(result.items))
      .catch(() => setCoarseScreening([]))
    return () => controller.abort()
  }, [activeIntelligenceModule])
  const screenedFootprintIds = useMemo(
    () => coarseScreening.map((item) => item.building_id),
    [coarseScreening],
  )
  const screeningMarkers = useMemo(
    () => coarseScreening.flatMap((item) => (
      item.latitude != null && item.longitude != null
        ? [{
          building_id: item.building_id,
          screening_id: item.screening_id,
          latitude: item.latitude,
          longitude: item.longitude,
          footprint_area_m2: item.footprint_area_m2,
        }]
        : []
    )),
    [coarseScreening],
  )
  const rooftopSummaries = useMemo(() => {
    const summaries: Record<string, RooftopPopupSummary> = {}
    const empty = (): RooftopPopupSummary => ({
      roofShape: null, roofMaterial: null, aiMaterialGuess: null, solarStatus: null, panelCount: null,
    })
    coarseScreening.forEach((item) => {
      const modeledRoof = modeledRoofShapeFromSegments(
        item.solar_potential.roof_segments ?? [],
      )
      summaries[item.building_id] = {
        ...empty(),
        roofShape: item.rooftop_analysis.roof_shape,
        roofMaterial: item.rooftop_analysis.roof_material,
        solarStatus: item.solar_detection.status,
        panelCount: item.solar_detection.approximate_panel_count,
        aiMaterialGuess: item.material_guess,
        modeledRoofShape: modeledRoof?.shape ?? null,
        modeledRoofPitchDegrees: modeledRoof?.weightedPitchDegrees ?? null,
        aiSuitability: item.structural_suitability,
        aiEvidence: item.evidence,
        aiScreeningStatus: item.rooftop_analysis.status,
        largeSolarStatus: item.large_solar_screening.status,
        largeSolarConfidence: item.large_solar_screening.confidence,
        largeSolarEvidence: item.large_solar_screening.evidence,
        screeningId: item.screening_id,
      }
    })
    rooftopBuildings.forEach((building) => {
      const roof = building.rooftop_observation
      const solar = building.solar_observation
      if (!roof && !solar) return
      summaries[building.building_id] = {
        ...(summaries[building.building_id] ?? empty()),
        roofShape: roof?.roof_shape ?? null,
        roofMaterial: roof?.roof_material ?? null,
        solarStatus: solar?.solar_status ?? null,
        panelCount: solar?.approximate_panel_count ?? null,
      }
    })
    return summaries
  }, [coarseScreening, rooftopBuildings])
  const selectedRooftopBuilding = rooftopBuildings.find(
    (building) => building.building_id === selectedRooftopBuildingId,
  ) ?? null
  const handleRooftopBuildingSelect = useCallback((buildingId: string) => {
    setSelectedRooftopBuildingId(buildingId)
    setHighlightedRooftopBuildingIds([buildingId])
    const building = rooftopBuildings.find((item) => item.building_id === buildingId)
    if (building) {
      setMapFocusTarget({
        domain: 'satellite',
        recordId: building.building_id,
        latitude: building.latitude,
        longitude: building.longitude,
        streetId: building.street_id ?? undefined,
        streetName: building.street_name,
        zoom: 20,
      })
    }
  }, [rooftopBuildings])
  const [solarScan, setSolarScan] = useState<SolarPotentialScan | null>(null)
  const [solarScanError] = useState('')
  const [solarScanStarting] = useState(false)
  const [reportDialogOpen, setReportDialogOpen] = useState(false)
  const [reportDownloading, setReportDownloading] = useState(false)
  const [reportError, setReportError] = useState('')
  const streetViewRequestRevision = useRef(0)
  const currentLocationLookupRevision = useRef(0)
  const attemptedPanoramaRefreshes = useRef(new Set<string>())
  const pendingBuildingEvidenceObservationId = useRef<number | null>(null)
  const pendingBuildingEvidenceFocusMap = useRef(true)
  const selectedRoadId = selectedRoad?.properties.id
  const selectedRoadStreetName = selectedRoad?.properties.street_name
  const buildingAreaRunId = buildingAreaRun.runId
  const allBuildingObservations = useMemo(() => {
    const observationsById = new Map<number, BuildingObservation>()
    for (const observation of [
      ...buildingAreaObservations,
      ...buildingObservations,
      ...(buildingQueryObservations ?? []),
    ]) {
      observationsById.set(observation.observation_id, observation)
    }
    return [...observationsById.values()]
  }, [buildingAreaObservations, buildingObservations, buildingQueryObservations])
  const displayedBuildingObservations = useMemo(
    () => suppressLikelyDuplicateBuildings(deduplicateBuildingSightings(
      scopeBuildingObservationsToStreet(
        allBuildingObservations,
        resolvedStreet?.street_id ?? null,
      ),
    )),
    [allBuildingObservations, resolvedStreet?.street_id],
  )
  const streetRangeBuildingObservations = useMemo(() => {
    if (streetRangeResult?.domain !== 'building') return displayedBuildingObservations
    const observationIds = new Set(streetRangeResult.building_observation_ids)
    return suppressLikelyDuplicateBuildings(deduplicateBuildingSightings(allBuildingObservations.filter((observation) => (
      observationIds.has(observation.observation_id)
    ))))
  }, [allBuildingObservations, displayedBuildingObservations, streetRangeResult])
  const mapBuildingObservations = useMemo(() => {
    const filtered = filterBuildingObservations(
      streetRangeBuildingObservations,
      selectedBuildingCharacteristic,
    )
    const selected = selectedBuildingObservationId == null
      ? null
      : allBuildingObservations.find(
        (observation) => observation.observation_id === selectedBuildingObservationId,
      ) ?? null
    if (selected && !filtered.some(
      (observation) => observation.observation_id === selected.observation_id,
    )) filtered.push(selected)
    return filtered
  }, [
    allBuildingObservations,
    selectedBuildingCharacteristic,
    selectedBuildingObservationId,
    streetRangeBuildingObservations,
  ])
  const selectedPolygonEvidenceObservations = useMemo(() => {
    if (selectedBuildingObservationId == null) return []
    const selected = allBuildingObservations.find(
      (observation) => observation.observation_id === selectedBuildingObservationId,
    )
    return selected ? [selected] : []
  }, [allBuildingObservations, selectedBuildingObservationId])
  const solarPotentialBuildings = useMemo<SolarPotentialMapBuilding[]>(
    () => coarseScreening.flatMap((building) => {
      const potential = building.solar_potential
      if (potential.status === 'not_analyzed'
        || building.latitude == null
        || building.longitude == null) return []
      return [{
        id: building.building_id,
        latitude: building.latitude,
        longitude: building.longitude,
        building_type: 'unknown',
        analysis_status: potential.status,
        panels_count: potential.panels_modeled ?? null,
        estimated_capacity_kw: potential.estimated_capacity_kw ?? null,
        estimated_bimonthly_generation_units:
          potential.estimated_bimonthly_generation_units ?? null,
        imagery_quality: potential.imagery_quality ?? 'unknown',
        roof_segment_count: potential.roof_segment_count ?? 0,
        roof_area_m2: potential.roof_area_m2 ?? 0,
        estimated_bimonthly_bill_savings_min_inr:
          potential.estimated_bimonthly_bill_savings_min_inr ?? null,
        estimated_bimonthly_bill_savings_max_inr:
          potential.estimated_bimonthly_bill_savings_max_inr ?? null,
        tariff_min_inr_per_kwh: potential.tariff_min_inr_per_kwh ?? null,
        tariff_max_inr_per_kwh: potential.tariff_max_inr_per_kwh ?? null,
        tariff_reference: potential.tariff_reference ?? null,
      }]
    }),
    [coarseScreening],
  )

  const handlePrimaryModuleChange = useCallback((module: IntelligenceMapModule) => {
    setActiveIntelligenceModule(module)
    setUrbanVisualCategory(null)
    if (module !== 'satellite') {
      setSatelliteAnalysis('')
      setSolarPotentialSelected(false)
      setOpenSpaceVisible(false)
      setSelectedOpenSpaceId(null)
      setSelectedRooftopBuildingId(null)
      setHighlightedRooftopBuildingIds([])
    }
  }, [])

  const handleSatelliteAnalysisChange = useCallback((analysis: SatelliteAnalysis) => {
    setSatelliteAnalysis(analysis)
    setSolarPotentialSelected(analysis === 'solar')
    setOpenSpaceVisible(analysis === 'open-space')
    setSelectedOpenSpaceId(null)
    setSelectedRooftopBuildingId(null)
    setHighlightedRooftopBuildingIds([])
  }, [])

  const handleStartStreetRange = useCallback(() => {
    if (activeIntelligenceModule === 'satellite') return
    setSelectedBuildingObservationId(null)
    setSelectedBuildingPanoramaKey(null)
    setStreetRangeDomain(activeIntelligenceModule === 'property' ? 'building' : 'urban')
    setStreetRangeResult(null)
    setStreetRangeError('')
    setStreetRangeDrawing(true)
  }, [activeIntelligenceModule])

  const handleStreetRangeComplete = useCallback(async (
    start: RoadClickLocation,
    end: RoadClickLocation,
  ): Promise<StreetRangeAnalysisResult | null> => {
    if (!streetRangeDomain) return null
    setStreetRangeDrawing(false)
    setStreetRangeBusy(true)
    setStreetRangeError('')
    try {
      const result = await analyzeStreetRange(streetRangeDomain, start, end)
      setStreetRangeResult(result)
      if (streetRangeDomain === 'building') {
        setSelectedBuildingObservationId(null)
        setSelectedBuildingPanoramaKey(null)
      }
      return result
    } catch (error) {
      setStreetRangeError(
        error instanceof Error ? error.message : 'Street range analysis failed',
      )
      return null
    } finally {
      setStreetRangeBusy(false)
    }
  }, [streetRangeDomain])

  const handleCancelStreetRange = useCallback(() => {
    setStreetRangeDrawing(false)
  }, [])

  const handleSolarPotentialChange = useCallback((selected: boolean) => {
    setSolarPotentialSelected(selected)
  }, [])

  useEffect(() => {
    const scanId = solarScan?.scan_id
    const scanStatus = solarScan?.status
    if (!scanId || !scanStatus || !['queued', 'loading_footprints', 'running'].includes(scanStatus)) {
      return
    }
    let active = true
    let timeoutId: number
    const abortController = new AbortController()
    const poll = async () => {
      try {
        const progress = await fetchSolarPotentialScan(scanId, abortController.signal)
        if (!active) return
        setSolarScan(progress)
        if (['queued', 'loading_footprints', 'running'].includes(progress.status)) {
          timeoutId = window.setTimeout(() => void poll(), 1500)
        }
      } catch (error) {
        if (!active) return
        setSolarScan((current) => current ? {
          ...current,
          status: 'failed',
          error: error instanceof Error ? error.message : 'Solar scan progress could not be loaded.',
        } : current)
      }
    }
    timeoutId = window.setTimeout(() => void poll(), 0)
    return () => {
      active = false
      window.clearTimeout(timeoutId)
      abortController.abort()
    }
  }, [solarScan?.scan_id, solarScan?.status])

  const handleBuildingAreaRunChange = useCallback((
    runId: number | null,
    status: BuildingAreaProgress['status'] | null,
  ) => {
    if (buildingAreaRun.runId !== runId) {
      setSelectedBuildingObservationId(null)
      setSelectedBuildingPanoramaKey(null)
    }
    setBuildingAreaRun((current) => (
      current.runId === runId && current.status === status
        ? current
        : { runId, status }
    ))
    if (buildingAreaRun.runId !== runId) {
      setBuildingAreaObservations([])
      setBuildingAreaObservationState('loading')
    }
  }, [buildingAreaRun.runId])

  const handleRoadSelect = useCallback((
    road: RoadFeature | null,
    location: RoadClickLocation | null,
  ) => {
    setSelectedBuildingObservationId(null)
    setSelectedBuildingPanoramaKey(null)
    setResolvedStreet(null)
    setAnalysisPreparation(null)
    setAnalysisAddress(null)
    setAnalysisStreetViewLocation(null)
    setBuildingBatch(null)
    setBuildingBatchState('not_analyzed')
    setBuildingBatchError('')
    setBuildingObservations([])
    setBuildingObservationState('idle')
    setSelectedInventoryObservationId(null)
    setInventoryDetail(null)
    setInventoryDetailState('idle')
    setInventoryEvidenceNotice('')
    setInventoryStreetViewEvidence(null)
    streetViewRequestRevision.current += 1
    currentLocationLookupRevision.current += 1
    if (!road || !location) {
      setSelectedRoad(null)
      setRoadClickLocation(null)
      setStreetViewPosition(null)
      setCurrentLocation(null)
      setClickedStreetView(null)
      setStreetViewCheckPending(false)
      setStreetViewVisible(false)
      setStreetViewSelectionSource(null)
      setStreetViewCheckNotice('')
      return
    }
    setSelectedRoad(road)
    setRoadClickLocation(location)
    setStreetViewPosition(null)
    setCurrentLocation(null)
    setCurrentLogicalStreet(null)
    setClickedStreetView(null)
    setStreetViewCheckPending(true)
    setStreetViewVisible(true)
    setStreetViewSelectionSource('map')
    setInteractiveStreetName(null)
    setSelectionNotice('')
    setStreetViewCheckNotice('')
  }, [])

  const handleBuildingObservationSelect = useCallback((
    observationId: number,
    panoramaKey?: string,
    airConditionerIndex?: number,
    focusMap = true,
  ) => {
    setSelectedUrbanVisualEvidence(null)
    const observation = streetRangeBuildingObservations.find(
      (item) => item.observation_id === observationId,
    ) ?? allBuildingObservations.find(
      (item) => item.observation_id === observationId,
    )
    pendingBuildingEvidenceObservationId.current = observation ? null : observationId
    pendingBuildingEvidenceFocusMap.current = focusMap
    const resolvedAirConditionerIndex = airConditionerIndex ?? (
      selectedBuildingCharacteristic === 'air-conditioner' && observation
        ? buildingAirConditionerDetections(observation)[0]?.index
        : undefined
    )
    setSelectedBuildingObservationId(observationId)
    setSelectedBuildingAirConditionerIndex(resolvedAirConditionerIndex ?? null)
    setSelectedBuildingPanoramaKey(
      panoramaKey ?? (observation ? buildingPanoramaKey(observation) : null),
    )
    setSelectedInventoryObservationId(null)
    setInventoryDetail(null)
    setInventoryStreetViewEvidence(null)
    if (streetViewSelectionSource === 'inventory') {
      setStreetViewVisible(false)
      setStreetViewSelectionSource(null)
    }
    const position = inventoryPointLocation(
      observation?.observation_location ?? null,
    )
    const panorama = observation?.panorama
    const detection = resolvedAirConditionerIndex == null
      ? detectionView(observation ?? null)
      : buildingAirConditionerDetectionView(observation ?? null, resolvedAirConditionerIndex)
    const focus = detection ? detectionFocusPov(detection) : null
    const evidencePosition = inventoryPointLocation(
      panorama?.camera_location ?? null,
    ) ?? position
    if (position && focusMap) {
      setMapFocusTarget({
        domain: 'property',
        recordId: String(observationId),
        latitude: position.lat,
        longitude: position.lng,
        zoom: 19,
      })
    }
    if (panorama?.panorama_id && evidencePosition) {
      setSelectedInventoryObservationId(null)
      setInventoryDetail(null)
      setInventoryStreetViewEvidence({
        result: {
          availability: 'available',
          panorama_id: panorama.panorama_id,
          imagery_date: null,
        },
        location: evidencePosition,
        heading: focus?.heading ?? panorama.heading,
        pitch: focus?.pitch ?? panorama.pitch,
      })
      setStreetViewSelectionSource('inventory')
      setStreetViewPosition(evidencePosition)
      setStreetViewCheckPending(false)
      setStreetViewVisible(true)
    }
  }, [
    selectedBuildingCharacteristic,
    allBuildingObservations,
    streetRangeBuildingObservations,
    streetViewSelectionSource,
  ])

  useEffect(() => {
    const observationId = pendingBuildingEvidenceObservationId.current
    if (observationId == null) return
    if (!allBuildingObservations.some(
      (observation) => observation.observation_id === observationId,
    )) return
    handleBuildingObservationSelect(
      observationId,
      undefined,
      undefined,
      pendingBuildingEvidenceFocusMap.current,
    )
  }, [allBuildingObservations, handleBuildingObservationSelect])

  const handleBuildingFootprintEvidenceSelect = useCallback((observationId: number) => {
    handleBuildingObservationSelect(observationId, undefined, undefined, false)
  }, [handleBuildingObservationSelect])

  const handleClearBuildingPanoramaSelection = useCallback(() => {
    setSelectedBuildingPanoramaKey(null)
    setSelectedBuildingObservationId(null)
    setSelectedBuildingAirConditionerIndex(null)
  }, [])

  const handleBuildingCharacteristicChange = useCallback((characteristic: string) => {
    setAssistantSpatialAnalysis(null)
    setSelectedBuildingCharacteristic(characteristic)
    setSelectedBuildingFloorFilter(null)
    setSelectedBuildingPanoramaKey(null)
    setSelectedBuildingObservationId(null)
    setSelectedBuildingAirConditionerIndex(null)
  }, [])

  const handleBuildingFloorFilterChange = useCallback((floor: BuildingFloorFilter | null) => {
    setAssistantSpatialAnalysis(null)
    setSelectedBuildingFloorFilter(floor)
    setSelectedBuildingCharacteristic(floor === null ? '' : 'floors')
    setSelectedBuildingPanoramaKey(null)
    setSelectedBuildingObservationId(null)
    setSelectedBuildingAirConditionerIndex(null)
  }, [])

  const handleSummaryLoad = useCallback((summary: RoadSummary | null) => {
    setRoadSummary(summary)
  }, [])

  const handleStreetViewPositionChange = useCallback((location: RoadClickLocation) => {
    setStreetViewPosition(location)
    setCurrentLocation((current) => (
      current ? {
        ...current,
        position: location,
      } : current
    ))
    setAnalysisStreetViewLocation(location)
    const lookupRevision = ++currentLocationLookupRevision.current
    void reverseGeocodeLocation(location, 'Unnamed road')
      .then((address) => {
        if (lookupRevision !== currentLocationLookupRevision.current) return
        setCurrentLocation((current) => (
          current
            && current.position.lat === location.lat
            && current.position.lng === location.lng
            ? {
              ...current,
              address: {
                ...address,
                street_name: address.street_name === 'Unnamed road'
                  ? current.address.street_name
                  : address.street_name,
              },
            }
            : current
        ))
      })
      .catch(() => undefined)
  }, [])

  const handleStreetViewLocationDescriptionChange = useCallback((
    description: string,
    location: RoadClickLocation | null,
  ) => {
    const firstAddressPart = description.split(',')[0]?.trim() ?? ''
    const streetName = firstAddressPart
      .replace(/^\d+[a-z]?(?:[-/]\d+[a-z]?)?\s+/i, '')
      .trim()
    if (!streetName) return
    setInteractiveStreetName(streetName)
    setCurrentLocation((current) => {
      if (!current) return current
      return {
        ...current,
        position: location ?? current.position,
        address: {
          ...current.address,
          street_name: streetName,
          formatted_address: current.address.formatted_address || description,
        },
      }
    })
  }, [])

  const handlePanoramaLoadFailure = useCallback(async () => {
    if (!selectedRoad || !roadClickLocation) return

    const refreshKey = [
      selectedRoad.properties.id,
      roadClickLocation.lat.toFixed(7),
      roadClickLocation.lng.toFixed(7),
    ].join(':')
    if (attemptedPanoramaRefreshes.current.has(refreshKey)) {
      setClickedStreetView((current) => current ? {
        ...current,
        availability: 'error',
        status_detail: 'PANORAMA_LOAD_FAILED_AFTER_REFRESH',
      } : current)
      setStreetViewCheckNotice('Street View is unavailable at this location.')
      return
    }
    attemptedPanoramaRefreshes.current.add(refreshKey)

    const requestRevision = streetViewRequestRevision.current
    setStreetViewCheckPending(true)
    setStreetViewCheckNotice('Refreshing this Street View location...')
    try {
      const result = await checkClickedStreetView(
        selectedRoad.properties.id,
        roadClickLocation.lat,
        roadClickLocation.lng,
        undefined,
        true,
      )
      if (requestRevision !== streetViewRequestRevision.current) return
      setClickedStreetView(result)
      if (result.availability === 'available' && result.panorama_id) {
        const panoramaPosition = {
          lat: result.panorama_latitude ?? roadClickLocation.lat,
          lng: result.panorama_longitude ?? roadClickLocation.lng,
        }
        setStreetViewPosition(panoramaPosition)
        setCurrentLocation((current) => (
          current ? { ...current, position: panoramaPosition } : current
        ))
        setAnalysisStreetViewLocation(panoramaPosition)
        setStreetViewCheckNotice('Street View metadata was refreshed for this location.')
      } else {
        setStreetViewCheckNotice(
          result.availability === 'unavailable'
            ? 'Street View is unavailable at this location.'
            : 'Street View could not be refreshed for this location.',
        )
      }
    } catch {
      if (requestRevision !== streetViewRequestRevision.current) return
      setClickedStreetView((current) => current ? {
        ...current,
        availability: 'error',
        status_detail: 'PANORAMA_REFRESH_FAILED',
      } : current)
      setStreetViewCheckNotice('Street View could not be refreshed for this location.')
    } finally {
      if (requestRevision === streetViewRequestRevision.current) {
        setStreetViewCheckPending(false)
      }
    }
  }, [roadClickLocation, selectedRoad])

  const handleResolvedStreetChange = useCallback(async (
    street: ResolvedStreet | null,
    preparation?: StreetPreparation | null,
  ) => {
    setSelectedInventoryObservationId(null)
    setInventoryDetail(null)
    setInventoryDetailState('idle')
    setInventoryEvidenceNotice('')
    setInventoryStreetViewEvidence(null)
    setAssetBatch(null)
    setAssetBatchState('not_analyzed')
    setAssetBatchError('')
    setBuildingBatch(null)
    setBuildingBatchState('not_analyzed')
    setBuildingBatchError('')
    setBuildingObservations([])
    setBuildingObservationState('idle')
    setSelectedBuildingObservationId(null)
    setSelectedBuildingPanoramaKey(null)
    setUrbanQueryObservations(null)
    setResolvedStreet(street)
    setAnalysisPreparation(preparation ?? null)
    setAnalysisStreetViewLocation(null)
    setCurrentLocation(null)
    setAnalysisAddress(street ? {
      street_name: street.display_name,
      locality: null,
      taluk: null,
      district: null,
      formatted_address: null,
    } : null)
    if (!street || !preparation) return

    const requestRevision = ++streetViewRequestRevision.current
    const start = preparation.analysis_locations.find((location) => (
      location.validation_state === 'available'
      && Boolean(location.panorama_id)
      && Boolean(location.panorama_coordinates)
    ))

    setStreetViewSelectionSource('analysis')
    setStreetViewCheckPending(true)
    setStreetViewCheckNotice('Opening Street View at the Analysis Street...')

    if (!start?.panorama_id || !start.panorama_coordinates) {
      setSelectedRoad(null)
      setRoadClickLocation(null)
      setStreetViewPosition(null)
      setClickedStreetView(null)
      setStreetViewVisible(false)
      setStreetViewCheckPending(false)
      setStreetViewCheckNotice('No verified Street View location is available for this Analysis Street.')
      return
    }

    try {
      const road = await fetchRoad(start.road_id)
      if (requestRevision !== streetViewRequestRevision.current) return

      const checkpoint = {
        lat: start.checkpoint.latitude,
        lng: start.checkpoint.longitude,
      }
      const panoramaPosition = {
        lat: start.panorama_coordinates.latitude,
        lng: start.panorama_coordinates.longitude,
      }
      setSelectedRoad(road)
      setRoadClickLocation(checkpoint)
      setStreetViewPosition(panoramaPosition)
      setCurrentLogicalStreet(null)
      setClickedStreetView({
        road_id: start.road_id,
        clicked_latitude: checkpoint.lat,
        clicked_longitude: checkpoint.lng,
        cached: true,
        cache_distance_m: 0,
        metadata_requests: 0,
        availability: 'available',
        status_detail: 'CACHED_ANALYSIS_STREET_START',
        panorama_id: start.panorama_id,
        panorama_latitude: panoramaPosition.lat,
        panorama_longitude: panoramaPosition.lng,
        imagery_date: start.imagery_date,
        panorama_road_distance_m: start.panorama_road_distance_m,
        checked_at: null,
      })
      setStreetViewVisible(true)
      setStreetViewCheckNotice('Street View opened at the start of the Analysis Street.')
      try {
        const address = await reverseGeocodeLocation(
          panoramaPosition,
          road.properties.street_name || street.display_name,
        )
        if (requestRevision === streetViewRequestRevision.current) {
          setAnalysisAddress(address)
        }
      } catch {
        // The Analysis Street and Street View remain valid if address lookup is unavailable.
      }
    } catch {
      if (requestRevision !== streetViewRequestRevision.current) return
      setSelectedRoad(null)
      setRoadClickLocation(null)
      setStreetViewPosition(null)
      setClickedStreetView(null)
      setStreetViewVisible(false)
      setStreetViewCheckNotice('The Analysis Street was selected, but Street View could not be opened.')
    } finally {
      if (requestRevision === streetViewRequestRevision.current) {
        setStreetViewCheckPending(false)
      }
    }
  }, [])

  useEffect(() => {
    const abortController = new AbortController()
    const streetId = areaInventoryScope ? areaInventoryScope.streetId ?? undefined : resolvedStreet?.street_id
    const roadIds = resolvedStreet && resolvedStreet.street_id === streetId
      ? resolvedStreet.road_ids
      : undefined
    const loadInventory = async () => {
      setInventoryState('loading')
      setInventoryError('')
      setInventoryObservations([])
      setInventoryObservationTotal(0)
      setSelectedInventoryObservationId(null)
      setInventoryDetail(null)
      setInventoryDetailState('idle')
      setInventoryEvidenceNotice('')
      setInventoryStreetViewEvidence(null)
      try {
        const [yoloCounts, novaCounts, observations] = await Promise.all([
          fetchUrbanAssetCounts({
            streetId,
            roadIds,
            modelProvider: 'ultralytics',
            includeArchivedYolo: inventoryIncludeArchivedYolo,
          }, abortController.signal),
          fetchUrbanAssetCounts({
            streetId,
            roadIds,
            ...(inventoryRunId ? { runId: inventoryRunId } : {}),
            modelProvider: 'amazon-bedrock',
            includeArchivedYolo: inventoryIncludeArchivedYolo,
          }, abortController.signal),
          inventoryRunId === HISTORIC_NOVA_DUSTBIN_RUN_ID
            && inventoryCategory === 'dustbin'
            && inventoryModelProvider === 'all'
            ? Promise.all([
                fetchUrbanAssetObservations({
                  assetType: 'dustbin',
                  modelProvider: 'ultralytics',
                  ...(inventoryIncludeArchivedYolo ? { includeArchivedYolo: true } : {}),
                  limit: 1000,
                  offset: 0,
                }, abortController.signal),
                fetchUrbanAssetObservations({
                  assetType: 'dustbin',
                  modelProvider: 'amazon-bedrock',
                  runId: HISTORIC_NOVA_DUSTBIN_RUN_ID,
                  limit: 1000,
                  offset: 0,
                }, abortController.signal),
              ]).then(([yolo, nova]) => ({
                ...nova,
                total: yolo.total + nova.total,
                observations: [...yolo.observations, ...nova.observations],
              }))
            : (streetId || inventoryCategory)
              ? fetchUrbanAssetObservations(
                {
                  ...(inventoryCategory ? { assetType: inventoryCategory } : {}),
                  ...(inventoryRunId ? { runId: inventoryRunId } : {}),
                  ...(inventoryModelProvider === 'all' ? {} : { modelProvider: inventoryModelProvider }),
                  ...(inventoryIncludeArchivedYolo ? { includeArchivedYolo: true } : {}),
                  streetId,
                  roadIds,
                  limit: 1000,
                  offset: 0,
                },
                abortController.signal,
              )
              : Promise.resolve(null),
        ])
        const allObservations = [...(observations?.observations ?? [])]
        if (observations && observations.total > allObservations.length) {
          // Fetch the remaining pages concurrently instead of one after another.
          const pageSize = 1000
          const offsets: number[] = []
          for (let offset = allObservations.length; offset < observations.total; offset += pageSize) offsets.push(offset)
          const pages = await Promise.all(offsets.map((offset) => fetchUrbanAssetObservations({
            ...(inventoryCategory ? { assetType: inventoryCategory } : {}),
            ...(inventoryRunId ? { runId: inventoryRunId } : {}),
            ...(inventoryModelProvider === 'all' ? {} : { modelProvider: inventoryModelProvider }),
            ...(inventoryIncludeArchivedYolo ? { includeArchivedYolo: true } : {}),
            streetId,
            roadIds,
            limit: pageSize,
            offset,
            includeTotal: false,
          }, abortController.signal)))
          for (const page of pages) allObservations.push(...page.observations)
        }
        if (abortController.signal.aborted) return
        const historicDustbinSelected = inventoryRunId === HISTORIC_NOVA_DUSTBIN_RUN_ID
          && inventoryCategory === 'dustbin'
        const historicNovaObservations = historicDustbinSelected
          ? allObservations.filter((item) => item.model.provider === 'amazon-bedrock')
          : []
        const historicNovaIds = new Set(
          deduplicateUrbanAssetsBySavedImage(historicNovaObservations)
            .map((item) => item.observation_id),
        )
        const visibleObservations = historicDustbinSelected
          ? allObservations.filter((item) => item.model.provider !== 'amazon-bedrock'
            || historicNovaIds.has(item.observation_id))
          : allObservations
        const visibleYoloCounts = { ...yoloCounts.counts }
        const visibleNovaCounts = { ...novaCounts.counts }
        if (historicDustbinSelected) {
          visibleYoloCounts.dustbin = visibleObservations.filter(
            (item) => item.model.provider === 'ultralytics',
          ).length
          visibleNovaCounts.dustbin = visibleObservations.filter(
            (item) => item.model.provider === 'amazon-bedrock',
          ).length
        }
        setInventoryCountsByModel({
          ultralytics: visibleYoloCounts,
          'amazon-bedrock': visibleNovaCounts,
        })
        setInventoryCounts(inventoryModelProvider === 'all'
          ? {
              road_sign: visibleYoloCounts.road_sign + visibleNovaCounts.road_sign,
              electric_pole: visibleYoloCounts.electric_pole + visibleNovaCounts.electric_pole,
              street_light: visibleYoloCounts.street_light + visibleNovaCounts.street_light,
              transformer: visibleYoloCounts.transformer + visibleNovaCounts.transformer,
              dustbin: visibleYoloCounts.dustbin + visibleNovaCounts.dustbin,
              street_board: visibleYoloCounts.street_board + visibleNovaCounts.street_board,
              tree: visibleYoloCounts.tree + visibleNovaCounts.tree,
              government_building: visibleYoloCounts.government_building + visibleNovaCounts.government_building,
            }
          : inventoryModelProvider === 'ultralytics'
            ? visibleYoloCounts
            : visibleNovaCounts)
        setInventoryObservations(visibleObservations)
        setInventoryObservationTotal(
          inventoryRunId === HISTORIC_NOVA_DUSTBIN_RUN_ID && inventoryCategory === 'dustbin'
            ? visibleObservations.length
            : observations?.total
            ?? (inventoryModelProvider === 'all'
              ? yoloCounts.total + novaCounts.total
              : inventoryModelProvider === 'ultralytics'
                ? yoloCounts.total
                : novaCounts.total),
        )
        setInventoryState('ready')
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setInventoryCounts(EMPTY_URBAN_ASSET_COUNTS)
        setInventoryCountsByModel(EMPTY_URBAN_ASSET_COUNTS_BY_MODEL)
        setInventoryObservations([])
        setInventoryObservationTotal(0)
        setInventoryError('Urban asset inventory could not be loaded.')
        setInventoryState('error')
      }
    }
    void loadInventory()
    return () => abortController.abort()
  }, [inventoryCategory, inventoryIncludeArchivedYolo, inventoryModelProvider, inventoryRefreshRevision, inventoryRunId, resolvedStreet, areaInventoryScope])

  useEffect(() => {
    const streetId = resolvedStreet?.street_id
    if (!streetId) {
      const timer = setTimeout(() => {
        setBuildingObservations([])
        setBuildingObservationState('idle')
      }, 0)
      return () => clearTimeout(timer)
    }
    const abortController = new AbortController()
    const loadBuildingObservations = async () => {
      setBuildingObservationState('loading')
      try {
        const firstPage = await fetchBuildingObservations(
          streetId,
          abortController.signal,
        )
        const observations = [...firstPage.observations]
        while (observations.length < firstPage.total) {
          if (abortController.signal.aborted) return
          const page = await fetchBuildingObservations(
            streetId,
            abortController.signal,
            observations.length,
          )
          if (page.observations.length === 0) break
          observations.push(...page.observations)
        }
        if (abortController.signal.aborted) return
        setBuildingObservations(observations)
        setBuildingObservationState('ready')
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setBuildingObservations([])
        setBuildingObservationState('error')
      }
    }
    void loadBuildingObservations()
    return () => abortController.abort()
  }, [buildingRefreshRevision, resolvedStreet])

  useEffect(() => {
    buildingAreaRunStatusRef.current = buildingAreaRun.status
  }, [buildingAreaRun.status])

  useEffect(() => {
    const abortController = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    let loading = false
    let loadedCount = 0
    const refreshAreaObservations = async () => {
      if (loading || abortController.signal.aborted) return
      loading = true
      try {
        let page = await fetchStudyAreaBuildingObservations(
          abortController.signal,
          loadedCount,
        )
        if (loadedCount === 0) setBuildingAreaObservationState('loading')
        let total = page.total
        while (page.observations.length > 0) {
          if (abortController.signal.aborted) return
          const observationsToAppend = page.observations
          setBuildingAreaObservations((current) => {
            const observationsById = new Map(
              current.map((observation) => [observation.observation_id, observation]),
            )
            observationsToAppend.forEach((observation) => {
              observationsById.set(observation.observation_id, observation)
            })
            return [...observationsById.values()]
          })
          loadedCount += observationsToAppend.length
          total = page.total
          if (loadedCount >= total) break
          page = await fetchStudyAreaBuildingObservations(
            abortController.signal,
            loadedCount,
          )
        }
        if (abortController.signal.aborted) return
        setBuildingAreaObservationState('ready')
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setBuildingAreaObservationState('error')
      } finally {
        loading = false
        if (
          !abortController.signal.aborted
          && ['pending', 'running'].includes(buildingAreaRunStatusRef.current ?? '')
        ) {
          timer = setTimeout(refreshAreaObservations, 5000)
        }
      }
    }
    timer = setTimeout(refreshAreaObservations, 0)
    return () => {
      abortController.abort()
      if (timer) clearTimeout(timer)
    }
  }, [buildingAreaRunId])

  useEffect(() => {
    if (!assetBatch || !['pending', 'running'].includes(assetBatch.status)) return
    const abortController = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined

    const poll = async () => {
      try {
        const progress = await fetchUrbanAssetStreetBatch(
          assetBatch.run_id,
          abortController.signal,
        )
        if (abortController.signal.aborted) return
        setAssetBatch(progress)
        if (progress.status === 'pending' || progress.status === 'running') {
          timer = setTimeout(poll, 2000)
        } else {
          setAssetBatchState('ready')
          setInventoryRefreshRevision((revision) => revision + 1)
        }
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setAssetBatchState('error')
        setAssetBatchError(error instanceof Error ? error.message : 'Batch progress could not be loaded.')
      }
    }

    timer = setTimeout(poll, 2000)
    return () => {
      abortController.abort()
      if (timer) clearTimeout(timer)
    }
  }, [assetBatch])

  useEffect(() => {
    if (!buildingBatch || !['pending', 'running'].includes(buildingBatch.status)) return
    const abortController = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    const poll = async () => {
      try {
        const progress = await fetchBuildingStreetBatch(
          buildingBatch.run_id,
          abortController.signal,
        )
        if (abortController.signal.aborted) return
        setBuildingBatch(progress)
        setBuildingRefreshRevision((revision) => revision + 1)
        if (progress.status === 'pending' || progress.status === 'running') {
          timer = setTimeout(poll, 2000)
        } else {
          setBuildingBatchState('ready')
          setBuildingRefreshRevision((revision) => revision + 1)
        }
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setBuildingBatchState('error')
        setBuildingBatchError(
          error instanceof Error
            ? error.message
            : 'Building batch progress could not be loaded.',
        )
      }
    }
    timer = setTimeout(poll, 2000)
    return () => {
      abortController.abort()
      if (timer) clearTimeout(timer)
    }
  }, [buildingBatch])

  const inventoryDetailDisplayItems = displayedUrbanQueryObservations ?? displayedInventoryObservations
  useEffect(() => {
    inventoryItemsRef.current = inventoryDetailDisplayItems
  }, [inventoryDetailDisplayItems])

  useEffect(() => {
    if (selectedInventoryObservationId == null) return
    const abortController = new AbortController()

    const loadObservation = async () => {
      setInventoryDetailState('loading')
      setInventoryDetail(null)
      setInventoryEvidenceNotice('')
      // Open Street View immediately from the already-loaded list item, as buildings do.
      const listItem = inventoryItemsRef.current.find(
        (item) => item.observation_id === selectedInventoryObservationId,
      ) ?? null
      const listPanorama = listItem?.panorama
      const listLocation = listItem
        ? inventoryPointLocation(listPanorama?.camera_location ?? null)
          ?? inventoryPointLocation(listItem.observation_location)
        : null
      let openedFromListItem = false
      if (listItem && listPanorama?.panorama_id && listLocation) {
        const listDetection = detectionView(listItem)
        const listFocus = listDetection ? detectionFocusPov(listDetection) : null
        setInventoryFocusItem(listItem)
        setInventoryStreetViewEvidence({
          result: {
            availability: 'available',
            panorama_id: listPanorama.panorama_id,
            imagery_date: null,
          },
          location: listLocation,
          heading: listFocus?.heading ?? listPanorama.heading,
          pitch: listFocus?.pitch ?? listPanorama.pitch,
        })
        setStreetViewSelectionSource('inventory')
        setStreetViewPosition(listLocation)
        setStreetViewCheckPending(false)
        setStreetViewVisible(true)
        openedFromListItem = true
      }
      try {
        const detail = await fetchUrbanAssetObservation(
          selectedInventoryObservationId,
          abortController.signal,
          inventoryIncludeArchivedYolo,
        )
        if (abortController.signal.aborted) return
        setInventoryDetail(detail)
        setInventoryDetailState('ready')
        if (openedFromListItem) {
          setInventoryEvidenceNotice('Saved Street View evidence opened in the interactive viewer.')
          return
        }
        const panorama = detail.panorama
        const detection = detectionView(detail)
        const focus = detection ? detectionFocusPov(detection) : null
        const location = inventoryPointLocation(panorama?.camera_location ?? null)
          ?? inventoryPointLocation(detail.observation_location)
        if (!panorama?.panorama_id || !location) {
          setInventoryStreetViewEvidence(null)
          setInventoryEvidenceNotice(
            'No saved Street View panorama evidence is available for this observation.',
          )
          return
        }
        setInventoryStreetViewEvidence({
          result: {
            availability: 'available',
            panorama_id: panorama.panorama_id,
            imagery_date: null,
          },
          location,
          heading: focus?.heading ?? panorama.heading,
          pitch: focus?.pitch ?? panorama.pitch,
        })
        setStreetViewSelectionSource('inventory')
        setStreetViewPosition(location)
        setStreetViewCheckPending(false)
        setStreetViewVisible(true)
        setInventoryEvidenceNotice('Saved Street View evidence opened in the interactive viewer.')
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setInventoryDetail(null)
        setInventoryDetailState('error')
        setInventoryEvidenceNotice('Observation details could not be loaded.')
      }
    }
    void loadObservation()
    return () => abortController.abort()
  }, [inventoryIncludeArchivedYolo, inventoryModelProvider, selectedInventoryObservationId])

  const handleInventoryCategoryChange = useCallback((category: UrbanAssetType | null) => {
    setVisualDetection(null)
    setSelectedUrbanVisualEvidence(null)
    setInventoryCategory(category)
    if (category === 'dustbin') {
      setInventoryModelProvider('all')
      setInventoryRunId(HISTORIC_NOVA_DUSTBIN_RUN_ID)
      setAreaInventoryScope({
        streetId: null,
        label: `Historic Nova Lite run ${HISTORIC_NOVA_DUSTBIN_RUN_ID} + saved YOLO dustbins`,
      })
    } else {
      setInventoryRunId(null)
      setAreaInventoryScope(null)
    }
    setUrbanQueryObservations(null)
    setResultObservations([])
    if (streetViewSelectionSource === 'inventory') {
      setStreetViewVisible(false)
      setStreetViewSelectionSource(null)
    }
  }, [streetViewSelectionSource])

  const handleInventoryModelProviderChange = useCallback((provider: UrbanAssetModelView) => {
    setInventoryModelProvider(provider)
    if (inventoryCategory === 'dustbin' && provider !== 'ultralytics') {
      setInventoryRunId(HISTORIC_NOVA_DUSTBIN_RUN_ID)
      setAreaInventoryScope({
        streetId: null,
        label: `Historic Nova Lite run ${HISTORIC_NOVA_DUSTBIN_RUN_ID} + saved YOLO dustbins`,
      })
    } else {
      setInventoryRunId(null)
      setAreaInventoryScope(null)
    }
    if (resolvedStreet) setUrbanQueryObservations(null)
    setSelectedInventoryObservationId(null)
    setInventoryDetail(null)
    setInventoryDetailState('idle')
  }, [inventoryCategory, resolvedStreet])

  const handleInventoryObservationSelect = useCallback((observationId: number) => {
    setVisualDetection(null)
    setSelectedUrbanVisualEvidence(null)
    setSelectedInventoryObservationId(observationId)
  }, [])

  const handleVisualEvidenceOpen = useCallback(({ view, finding }: UrbanVisualEntry) => {
    const box = finding?.bbox_1000
    const detection: DetectionView | null = box?.length === 4 ? {
      panoramaId: view.panorama_id, heading: view.heading, pitch: view.pitch,
      fov: view.field_of_view, width: view.image_width, height: view.image_height,
      box: box.map((value, index) => value * (index % 2 === 0 ? view.image_width : view.image_height) / 1000),
      label: finding ? finding.feature.replaceAll('_', ' ') : 'Road evidence',
    } : null
    const focus = detection ? detectionFocusPov(detection) : null
    const location = { lat: view.latitude, lng: view.longitude }
    setSelectedInventoryObservationId(null)
    setInventoryDetail(null)
    setInventoryFocusItem(null)
    setVisualDetection(detection)
    setSelectedUrbanVisualEvidence({ view, finding })
    setInventoryStreetViewEvidence({
      result: { availability: 'available', panorama_id: view.panorama_id, imagery_date: null },
      location, heading: focus?.heading ?? view.heading, pitch: focus?.pitch ?? view.pitch,
    })
    setStreetViewSelectionSource('inventory')
    setStreetViewPosition(location)
    setStreetViewCheckPending(false)
    setStreetViewVisible(true)
  }, [])

  const handleInventoryPanoramaLoadFailure = useCallback(() => {
    setInventoryEvidenceNotice('Saved Street View panorama evidence could not be opened.')
  }, [])

  useEffect(() => {
    if (
      streetViewSelectionSource !== 'map'
      || selectedRoadId === undefined
      || !roadClickLocation
    ) return

    const abortController = new AbortController()
    checkClickedStreetView(
      selectedRoadId,
      roadClickLocation.lat,
      roadClickLocation.lng,
      abortController.signal,
    )
      .then((result) => {
        if (result.availability === 'available' && result.panorama_id) {
          const panoramaPosition = {
            lat: result.panorama_latitude ?? roadClickLocation.lat,
            lng: result.panorama_longitude ?? roadClickLocation.lng,
          }
          setClickedStreetView(result)
          setStreetViewPosition(panoramaPosition)
          setStreetViewVisible(true)
          setAssetBatch(null)
          setAssetBatchState('not_analyzed')
          setAssetBatchError('')
          setBuildingBatch(null)
          setBuildingBatchState('not_analyzed')
          setBuildingBatchError('')
          setBuildingObservations([])
          setBuildingObservationState('idle')
          setSelectedBuildingObservationId(null)
          setResolvedStreet(null)
          setAnalysisPreparation(null)
          setAnalysisAddress(null)
          setAnalysisStreetViewLocation(null)
          setResultObservations([])
          const fallbackAddress: LocationAddress = {
            street_name: selectedRoadStreetName || 'Unnamed road',
            locality: null,
            taluk: null,
            district: null,
            formatted_address: null,
          }
          setCurrentLocation({
            road_id: result.road_id,
            position: panoramaPosition,
            address: fallbackAddress,
          })
          const lookupRevision = ++currentLocationLookupRevision.current
          void reverseGeocodeLocation(panoramaPosition, fallbackAddress.street_name)
            .then((address) => {
              if (
                abortController.signal.aborted
                || lookupRevision !== currentLocationLookupRevision.current
              ) return
              setCurrentLocation((current) => (
                current?.road_id === result.road_id
                  && current.position.lat === panoramaPosition.lat
                  && current.position.lng === panoramaPosition.lng
                  ? { ...current, address }
                  : current
              ))
            })
            .catch(() => undefined)
          setStreetViewCheckNotice(
            result.cached
              ? 'Street View metadata loaded from the persistent cache.'
              : 'Street View metadata checked for the selected location.',
          )
        } else {
          setSelectedRoad(null)
          setRoadClickLocation(null)
          setStreetViewPosition(null)
          setClickedStreetView(null)
          setStreetViewVisible(false)
          setStreetViewCheckNotice(
            result.availability === 'unavailable'
              ? 'Street View is not available at the selected location.'
              : 'Street View metadata could not be checked for the selected location.',
          )
        }
      })
      .catch((error) => {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setSelectedRoad(null)
        setRoadClickLocation(null)
        setStreetViewPosition(null)
        setClickedStreetView(null)
        setStreetViewVisible(false)
        setStreetViewCheckNotice('Street View metadata could not be checked.')
      })
      .finally(() => {
        if (!abortController.signal.aborted) setStreetViewCheckPending(false)
      })
    return () => abortController.abort()
  }, [roadClickLocation, selectedRoadId, selectedRoadStreetName, streetViewSelectionSource])

  const handleAnalyzeCurrentLocation = useCallback(async () => {
    const streetName = interactiveStreetName || currentLocation?.address.street_name
    if (!currentLocation || !streetName || streetName === 'Unnamed road') {
      throw new Error('A named street is required before analysis can start.')
    }
    const resolution = await resolveStreetPlace(
      streetName,
      true,
      currentLocation.road_id,
      currentLocation.position,
    )
    if (resolution.status !== 'resolved' || !resolution.street) {
      throw new Error('The current street could not be resolved for analysis.')
    }
    const preparation = await prepareResolvedStreet(resolution.street.street_id)
    setAssetBatch(null)
    setAssetBatchState('not_analyzed')
    setAssetBatchError('')
    setBuildingBatch(null)
    setBuildingBatchState('not_analyzed')
    setBuildingBatchError('')
    setBuildingObservations([])
    setBuildingObservationState('idle')
    setSelectedBuildingObservationId(null)
    setUrbanQueryObservations(null)
    setResolvedStreet(resolution.street)
    setAnalysisPreparation(preparation)
    setAnalysisAddress(currentLocation.address)
    setAnalysisStreetViewLocation(currentLocation.position)
    setAreaInventoryScope(null)
    setInventoryCategory(null)
    setInventoryModelProvider('all')
    setInventoryRunId(null)
    setSelectedInventoryObservationId(null)
    setInventoryDetail(null)
    setInventoryDetailState('idle')
    setCurrentLocation(null)
    setStreetViewSelectionSource('analysis')
    setStreetViewPosition(currentLocation.position)
    setStreetViewVisible(true)
    setResultObservations([])
    return resolution.street
  }, [currentLocation, interactiveStreetName])

  const toggleRoadSelection = async () => {
    if (!selectedRoad || selectionPending) return

    setSelectionPending(true)
    setSelectionNotice('')
    try {
      const result = await updateRoadSelection(
        selectedRoad.properties.id,
        !selectedRoad.properties.selected_for_analysis,
      )
      setSelectedRoad(result.road)
      setRoadSummary(result.summary)
      setSelectionRevision((revision) => revision + 1)
      setSelectionNotice('Analysis-street selection updated.')
    } catch {
      setSelectionNotice('Selection could not be updated. Confirm that FastAPI is running.')
    } finally {
      setSelectionPending(false)
    }
  }

  const handleStartAssetBatch = useCallback(async () => {
    if (!resolvedStreet) {
      setAssetBatchState('error')
      setAssetBatchError('Select an Analysis Street before starting asset analysis.')
      return
    }
    setAssetBatchState('starting')
    setAssetBatchError('')
    try {
      const progress = await startUrbanAssetStreetBatch(resolvedStreet.street_id)
      setAssetBatch(progress)
      setAssetBatchState(
        progress.status === 'pending' || progress.status === 'running' ? 'tracking' : 'ready',
      )
    } catch (error) {
      setAssetBatchState('error')
      setAssetBatchError(
        error instanceof BatchAnalysisApiError || error instanceof Error
          ? error.message
          : 'Asset analysis could not be started.',
      )
    }
  }, [resolvedStreet])

  const handleStartBuildingBatch = useCallback(async (streetId: string) => {
    setBuildingBatchState('starting')
    setBuildingBatchError('')
    try {
      const progress = await startBuildingStreetBatch(streetId)
      setBuildingBatch(progress)
      setBuildingBatchState(
        progress.status === 'pending' || progress.status === 'running'
          ? 'tracking'
          : 'ready',
      )
      setBuildingRefreshRevision((revision) => revision + 1)
    } catch (error) {
      setBuildingBatchState('error')
      const message = error instanceof Error
        ? error.message
        : 'Building analysis could not be started.'
      setBuildingBatchError(message)
      throw new Error(message, { cause: error })
    }
  }, [])

  const handleRetryBuildingBatch = useCallback(async () => {
    if (!buildingBatch) return
    setBuildingBatchState('starting')
    setBuildingBatchError('')
    try {
      await retryBuildingStreetBatch(
        buildingBatch.run_id,
        'Explicit retry requested from the Building Intelligence dashboard',
      )
      const progress = await fetchBuildingStreetBatch(buildingBatch.run_id)
      setBuildingBatch(progress)
      setBuildingBatchState(
        progress.status === 'pending' || progress.status === 'running'
          ? 'tracking'
          : 'ready',
      )
    } catch (error) {
      setBuildingBatchState('error')
      setBuildingBatchError(
        error instanceof Error ? error.message : 'Building analysis retry failed.',
      )
    }
  }, [buildingBatch])

  const handleRetryAssetBatch = useCallback(async () => {
    if (!assetBatch) return
    setAssetBatchState('starting')
    setAssetBatchError('')
    try {
      await retryUrbanAssetStreetBatch(
        assetBatch.run_id,
        'Explicit retry requested from the Asset Intelligence dashboard',
      )
      const progress = await fetchUrbanAssetStreetBatch(assetBatch.run_id)
      setAssetBatch(progress)
      setAssetBatchState(
        progress.status === 'pending' || progress.status === 'running' ? 'tracking' : 'ready',
      )
    } catch (error) {
      setAssetBatchState('error')
      setAssetBatchError(error instanceof Error ? error.message : 'Asset analysis retry failed.')
    }
  }, [assetBatch])

  const mapCallbacks = useMemo<IntelligenceMapCallbacks>(() => ({
    onFocusRecord: (target) => setMapFocusTarget(target),
    onFocusStreet: (streetId, domain) => setMapFocusTarget({
      domain,
      recordId: `street:${streetId}`,
      streetId,
    }),
    onClearMapResults: () => setMapFocusTarget(null),
    onUrbanVisualSelection: (category, gapAsset) => {
      setUrbanVisualCategory(category)
      setUrbanGapAsset(gapAsset)
    },
  }), [])

  const handleReportDownload = useCallback(async (sections: ReportSection[]) => {
    setReportDownloading(true)
    setReportError('')
    try {
      const selectedStreetId = areaInventoryScope
        ? areaInventoryScope.streetId
        : resolvedStreet?.street_id ?? null
      const reportStreetId = sections.includes('street') ? null : selectedStreetId
      const [rawUrbanAssetObservations, rawBuildingObservations, streetViewCoverage] = await Promise.all([
        sections.includes('urban') || sections.includes('street')
          ? fetchAllUrbanObservations(reportStreetId)
          : Promise.resolve([]),
        sections.includes('building') || sections.includes('street')
          ? fetchAllBuildingObservations(reportStreetId)
          : Promise.resolve([]),
        sections.includes('street')
          ? fetchStreetViewCoverage()
          : Promise.resolve(null),
      ])
      const urbanAssetObservations = suppressLikelyDuplicateUrbanAssets(rawUrbanAssetObservations)
      const buildingObservations = suppressLikelyDuplicateBuildings(
        deduplicateBuildingSightings(rawBuildingObservations),
      )
      const streetRoadIds = streetViewCoverage
        ? [...new Set(streetViewCoverage.features
          .filter((feature) => feature.properties.availability === 'available')
          .map((feature) => feature.properties.road_id))]
        : []
      const roadIds = sections.includes('street')
        ? [...new Set([
          ...streetRoadIds,
          ...urbanAssetObservations.map((observation) => observation.road_id),
          ...buildingObservations.map((observation) => observation.road_id),
        ].filter((roadId): roadId is number => roadId != null))]
        : []
      const roadReportData = sections.includes('street')
        ? await fetchRoadReportData(
          roadIds,
          solarScan?.status === 'completed' ? solarScan.buildings : [],
        )
        : { labels: [], solar_counts: [] }
      const reportLocation = streetViewPosition ?? roadClickLocation
      await downloadStreetVisualsReport(sections, {
        studyAreaName: 'Coimbatore - Ward 29',
        analysisStreetName: sections.includes('street')
          ? 'All streets with Street View coverage'
          : reportStreetId
            ? areaInventoryScope?.label ?? resolvedStreet?.display_name ?? null
            : null,
        currentLocationName: currentLocation?.address.street_name
          ?? selectedRoad?.properties.street_name
          ?? null,
        currentCoordinates: reportLocation
          ? { latitude: reportLocation.lat, longitude: reportLocation.lng }
          : null,
        urbanAssetObservations,
        buildingObservations,
        streetRoadIds,
        roadReportData,
        solarScan,
      })
      setReportDialogOpen(false)
    } catch (error) {
      setReportError(
        error instanceof Error
          ? `The PDF report could not be generated: ${error.message}`
          : 'The PDF report could not be generated. Please try again.',
      )
    } finally {
      setReportDownloading(false)
    }
  }, [
    areaInventoryScope,
    currentLocation,
    resolvedStreet,
    roadClickLocation,
    solarScan,
    selectedRoad,
    streetViewPosition,
  ])

  useEffect(() => {
    const root = workspaceRootRef.current
    if (!root) return
    const previousDocumentLanguage = document.documentElement.lang
    const documentLanguage = workspaceLanguage === 'ta' ? 'ta' : 'en'
    root.lang = documentLanguage
    document.documentElement.lang = documentLanguage
    window.localStorage.setItem(WORKSPACE_LANGUAGE_STORAGE_KEY, workspaceLanguage)
    const stopObserving = observeWorkspaceLanguage(root, workspaceLanguage)
    return () => {
      stopObserving()
      document.documentElement.lang = previousDocumentLanguage
    }
  }, [workspaceLanguage])

  const toggleWorkspaceLanguage = useCallback(() => {
    setWorkspaceLanguage((current) => current === 'en' ? 'ta' : 'en')
  }, [])

  const effectiveMapProvider = mapProviderForModule(activeIntelligenceModule, mapProvider)
  const ActiveStudyAreaMap = effectiveMapProvider === 'google'
    ? GoogleStudyAreaMap
    : MapLibreStudyAreaMap
  const assistantBuildingFootprintStyles = useMemo(() => {
    if (assistantSpatialAnalysis?.operation !== 'filter_classified_building_footprints') return {}
    return Object.fromEntries((assistantSpatialAnalysis.geojson?.features ?? []).flatMap((feature) => {
      const footprintId = feature.properties.footprint_id
      if (footprintId === null || footprintId === undefined || footprintId === '') return []
      const style = feature.properties.style_class ?? feature.properties.use_class ?? 'unclassified'
      return [[String(footprintId), String(style)]]
    }))
  }, [assistantSpatialAnalysis])
  const sharedAssistantBuildingOverlayActive = (
    assistantSpatialAnalysis?.operation === 'filter_classified_building_footprints'
    && buildingUseFootprintOverlay !== null
    && Object.keys(assistantBuildingFootprintStyles).length > 0
  )
  const assistantBuildingFloorColorMode = (
    assistantSpatialAnalysis?.operation === 'filter_classified_building_footprints'
    && assistantSpatialAnalysis.filters.floor_operator !== undefined
    && assistantSpatialAnalysis.filters.floor_operator !== 'any'
  )
  const assistantBuildingFootprintMode = (
    assistantSpatialAnalysis?.operation === 'filter_classified_building_footprints'
  )
  const buildingPropertyUseCaseActive = (
    selectedBuildingCharacteristic !== '' || assistantBuildingFootprintMode
  )
  const buildingPolygonOnlyMode = (
    activeIntelligenceModule === 'property'
    && (
      ['building-usage', 'commercial', 'mixed-use', 'floors'].includes(selectedBuildingCharacteristic)
      || assistantBuildingFootprintMode
    )
  )
  const suppressBuildingPointLayers = (
    activeIntelligenceModule === 'property'
    && (!buildingPropertyUseCaseActive || buildingPolygonOnlyMode)
  )

  return (
    <main className={`workspace${mapChatOpen ? ' workspace--map-chat' : ''}`} ref={workspaceRootRef}>
      <header className="workspace-header">
        <div className="workspace-header__content">
          <div className="workspace-header__left">
            <Brand compact />
            <button className="back-button" onClick={onExit} type="button">
              <span aria-hidden="true">←</span>
              <span className="back-label-wide">Return to website</span>
              <span className="back-label-short">Home</span>
            </button>
          </div>
          <div className="workspace-header__center">
            <div className="workspace-state">
              <span className="status-dot" /> LIVE MAP · PROTOTYPE INTELLIGENCE WORKSPACE
            </div>
            <div
              aria-label="Workspace language"
              className="workspace-language"
              data-no-translate="true"
              role="group"
            >
              <span className={workspaceLanguage === 'en' ? 'is-active' : ''}>EN</span>
              <button
                aria-label={workspaceLanguage === 'en'
                  ? 'Switch workspace language to Tamil'
                  : 'பணியக மொழியை ஆங்கிலத்திற்கு மாற்றவும்'}
                aria-pressed={workspaceLanguage === 'ta'}
                className={`workspace-language__switch${workspaceLanguage === 'ta' ? ' is-tamil' : ''}`}
                onClick={toggleWorkspaceLanguage}
                title={workspaceLanguage === 'en' ? 'தமிழுக்கு மாற்றவும்' : 'Switch to English'}
                type="button"
              >
                <span aria-hidden="true" />
              </button>
              <span className={workspaceLanguage === 'ta' ? 'is-active' : ''}>தமிழ்</span>
            </div>
          </div>
          <div className="workspace-study-area">
            <span>Official study area</span>
            <label>
              <span className="sr-only">Choose boundary to view</span>
              <select
                aria-label="Choose boundary to view"
                onChange={(event) => setBoundaryView(event.target.value as 'primary' | 'secondary')}
                value={boundaryView}
              >
                <option value="primary">{studyAreaMetadata
                  ? `${studyAreaMetadata.townname} · Ward ${studyAreaMetadata.ward_lgd_name} · Primary`
                  : 'Loading primary boundary…'}</option>
                <option value="secondary">Thiruparankundram · Custom secondary</option>
              </select>
            </label>
            <small>{boundaryView === 'primary'
              ? 'FarmwiseAI-provided study boundary'
              : 'Custom boundary · Ward 97 + marked extension'}</small>
          </div>
        </div>
      </header>

      <div className="workspace-grid">
        <ActiveStudyAreaMap
          activeModule={activeIntelligenceModule}
          boundaryView={boundaryView}
          urbanVisualActive={activeIntelligenceModule === 'urban' && urbanVisualCategory !== null}
          urbanVisualMarkers={activeIntelligenceModule === 'urban' ? visualMarkers : []}
          urbanVisualError={urbanVisualError || (urbanVisualResults && !urbanVisualResults.views.length
            ? 'No completed visual-analysis results are available; an empty map does not mean there are no defects.'
            : '')}
          onUrbanVisualEvidenceOpen={handleVisualEvidenceOpen}
          onUrbanVisualMaintenanceUpdate={handleUrbanVisualMaintenanceUpdate}
          streetRangeDrawing={streetRangeDrawing}
          streetRangeBusy={streetRangeBusy}
          onStreetRangeComplete={handleStreetRangeComplete}
          currentStreetViewPosition={streetViewPosition}
          logicalStreetSelection={currentLogicalStreet}
          dataRevision={selectionRevision}
          focusTarget={mapFocusTarget}
          inventoryObservations={shouldShowUrbanInventory(
            activeIntelligenceModule,
            inventoryCategory !== null,
            urbanQueryObservations !== null,
            inventoryState === 'ready',
          ) ? (displayedUrbanQueryObservations ?? displayedInventoryObservations) : []}
          queryGapLocations={suppressBuildingPointLayers ? [] : (queryGapLocations ?? [])}
          spatialAnalysis={activeIntelligenceModule === 'property' && !buildingPropertyUseCaseActive
            ? null
            : sharedAssistantBuildingOverlayActive ? null : assistantSpatialAnalysis}
          buildingObservations={activeIntelligenceModule !== 'property'
            ? []
            : !buildingPropertyUseCaseActive
              ? []
            : buildingPolygonOnlyMode
              ? selectedPolygonEvidenceObservations
              : mapBuildingObservations}
          buildingObservationMode={selectedBuildingCharacteristic === 'air-conditioner'
            ? 'air-conditioner'
            : 'building'}
          solarPotentialVisible={satelliteAnalysis === 'solar'}
          openSpaceAreas={satelliteAnalysis === 'open-space' ? openSpace?.items : undefined}
          onOpenSpaceSelect={satelliteAnalysis === 'open-space'
            ? setSelectedOpenSpaceId
            : undefined}
          footprintOverlay={activeIntelligenceModule === 'satellite'
            && ['rooftop', 'solar-detection'].includes(satelliteAnalysis)
            ? footprintOverlay
            : null}
          buildingUseFootprintOverlay={buildingUseFootprintOverlay}
          queryBuildingFootprintStyles={assistantBuildingFootprintStyles}
          buildingUseFilter={selectedBuildingCharacteristic === 'building-usage'
            ? 'residential'
            : selectedBuildingCharacteristic === 'mixed-use'
              ? 'mixed_use'
            : selectedBuildingCharacteristic === 'commercial'
              ? 'commercial'
              : null}
          selectedFootprintId={['rooftop', 'solar-detection'].includes(satelliteAnalysis)
            ? selectedRooftopBuildingId
            : null}
          highlightedFootprintIds={['rooftop', 'solar-detection'].includes(satelliteAnalysis)
            ? highlightedRooftopBuildingIds
            : []}
          onFootprintSelect={['rooftop', 'solar-detection'].includes(satelliteAnalysis)
            ? handleRooftopBuildingSelect
            : undefined}
          rooftopSummaries={['rooftop', 'solar-detection'].includes(satelliteAnalysis)
            ? rooftopSummaries
            : undefined}
          buildingUseSummaries={buildingUseSummaries}
          screeningMarkers={['rooftop', 'solar-detection'].includes(satelliteAnalysis)
            ? screeningMarkers
            : undefined}
          screeningMarkerMode={satelliteAnalysis === 'solar-detection'
            ? 'solar-detection'
            : 'rooftop'}
          screenedFootprintIds={satelliteAnalysis === 'rooftop'
            ? screenedFootprintIds
            : undefined}
          solarPotentialBuildings={satelliteAnalysis === 'solar' ? solarPotentialBuildings : []}
          publicServicesVisible={activeIntelligenceModule === 'property'
            && selectedBuildingCharacteristic === 'government-building'}
          buildingFloorColorMode={
            activeIntelligenceModule === 'property'
            && (selectedBuildingCharacteristic === 'floors' || assistantBuildingFloorColorMode)
          }
          buildingFloorFilter={selectedBuildingFloorFilter}
          inventoryModelProvider={inventoryModelProvider}
          onInventoryModelProviderChange={handleInventoryModelProviderChange}
          onInventoryObservationSelect={handleInventoryObservationSelect}
          selectedBuildingObservationId={selectedBuildingObservationId}
          selectedBuildingPanoramaKey={selectedBuildingPanoramaKey}
          onBuildingObservationSelect={handleBuildingObservationSelect}
          onBuildingFootprintEvidenceSelect={handleBuildingFootprintEvidenceSelect}
          onLogicalStreetChange={setCurrentLogicalStreet}
          onRoadSelect={handleRoadSelect}
          onSummaryLoad={handleSummaryLoad}
          onStudyAreaLoad={setStudyAreaMetadata}
          resolvedStreet={resolvedStreet}
          resultObservations={suppressBuildingPointLayers
            ? []
            : resultObservations.filter((observation) => (
              observationIsVisibleForModule(activeIntelligenceModule, observation.category)
            ))}
          selectedInventoryObservationId={selectedInventoryObservationId}
          streetViewPanel={streetViewVisible ? (
            <StreetViewPanel
              buildingObservations={mapBuildingObservations}
              detection={inventoryStreetViewEvidence
                ? (inventoryDetail
                  ?? (inventoryFocusItem?.observation_id === selectedInventoryObservationId ? inventoryFocusItem : null))
                : null}
              visualDetection={inventoryStreetViewEvidence ? visualDetection : null}
              visualEvidence={inventoryStreetViewEvidence ? selectedUrbanVisualEvidence : null}
              onVisualMaintenanceUpdate={handleUrbanVisualMaintenanceUpdate}
              initialHeading={inventoryStreetViewEvidence?.heading}
              initialPitch={inventoryStreetViewEvidence?.pitch}
              loading={streetViewCheckPending}
              location={inventoryStreetViewEvidence?.location ?? roadClickLocation}
              onLocationDescriptionChange={handleStreetViewLocationDescriptionChange}
              onPanoramaLoadFailure={inventoryStreetViewEvidence
                ? handleInventoryPanoramaLoadFailure
                : handlePanoramaLoadFailure}
              onPositionChange={handleStreetViewPositionChange}
              result={inventoryStreetViewEvidence?.result ?? clickedStreetView}
              road={selectedRoad}
              selectedBuildingAirConditionerIndex={selectedBuildingAirConditionerIndex}
              selectedBuildingObservationId={selectedBuildingObservationId}
            />
          ) : null}
          toolbarActions={(
            <>
              <label className="map-provider-selector">
                <select
                  aria-label="Map provider"
                  disabled={activeIntelligenceModule === 'satellite'}
                  onChange={(event) => setMapProvider(
                    event.target.value === 'maplibre' ? 'maplibre' : 'google',
                  )}
                  title={activeIntelligenceModule === 'satellite'
                    ? 'Satellite Intelligence uses Google satellite imagery.'
                    : 'Choose the study-area map provider.'}
                  value={effectiveMapProvider}
                >
                  <option value="google">Google Maps</option>
                  <option value="maplibre">MapLibre</option>
                </select>
              </label>
              <button
                className="download-report-trigger"
                onClick={() => {
                  setReportError('')
                  setReportDialogOpen(true)
                }}
                type="button"
              >
                <svg aria-hidden="true" viewBox="0 0 24 24">
                  <path d="M12 3v11m0 0 4-4m-4 4-4-4M5 17v3h14v-3" />
                </svg>
                Download Report
              </button>
            </>
          )}
        />

        <IntelligenceWorkspace
          mapChatMode={mapChatOpen}
          onOpenMapChat={() => setMapChatOpen(true)}
          onCloseMapChat={() => setMapChatOpen(false)}
          accessibilityFindingCount={displayedVisualResults === null ? null : displayedVisualResults.views.reduce(
            (total, view) => total + view.findings.filter((finding) => finding.category === 'accessibility').length,
            0,
          )}
          onRefreshUrbanVisualResults={() => setUrbanVisualRefreshRevision((revision) => revision + 1)}
          analysisAddress={analysisAddress}
          analysisPreparation={analysisPreparation}
          analysisStreet={resolvedStreet}
          analysisStreetViewLocation={analysisStreetViewLocation}
          assetBatch={assetBatch}
          assetBatchError={assetBatchError}
          assetBatchState={assetBatchState}
          buildingBatch={buildingBatch}
          buildingBatchState={buildingBatchState}
          buildingBatchError={buildingBatchError}
          buildingObservations={streetRangeBuildingObservations}
          buildingObservationState={buildingObservationState}
          buildingAreaRunId={buildingAreaRun.runId}
          buildingAreaObservationState={buildingAreaObservationState}
          selectedBuildingAirConditionerIndex={selectedBuildingAirConditionerIndex}
          selectedBuildingObservationId={selectedBuildingObservationId}
          selectedBuildingPanoramaKey={selectedBuildingPanoramaKey}
          selectedBuildingCharacteristic={selectedBuildingCharacteristic}
          selectedBuildingFloorFilter={selectedBuildingFloorFilter}
          currentLocation={currentLocation}
          inventoryCategory={inventoryCategory}
          inventoryModelProvider={inventoryModelProvider}
          inventoryIncludeArchivedYolo={inventoryIncludeArchivedYolo}
          onInventoryModelProviderChange={handleInventoryModelProviderChange}
          inventoryCounts={inventoryCounts}
          inventoryCountsByModel={inventoryCountsByModel}
          inventoryDetail={inventoryDetail}
          inventoryDetailState={inventoryDetailState}
          inventoryError={inventoryError}
          inventoryEvidenceNotice={inventoryEvidenceNotice}
          inventoryObservationTotal={inventoryObservationTotal}
          inventoryObservations={displayedInventoryObservations}
          inventoryState={inventoryState}
          urbanVisualResults={displayedVisualResults}
          onInventoryIncludeArchivedYoloChange={setInventoryIncludeArchivedYolo}
          location={streetViewPosition ?? roadClickLocation}
          logicalStreet={currentLogicalStreet}
          mapCallbacks={mapCallbacks}
          onObservationsChange={setResultObservations}
          onUrbanQueryResults={setUrbanQueryObservations}
          onBuildingQueryResults={setBuildingQueryObservations}
          onBuildingUseFilterChange={(useClass) => {
            setSelectedBuildingObservationId(null)
            setSelectedBuildingPanoramaKey(null)
            setSelectedBuildingAirConditionerIndex(null)
            setSelectedBuildingCharacteristic(
              useClass === 'residential'
                ? 'building-usage'
                : useClass === 'commercial'
                  ? 'commercial'
                  : useClass === 'mixed_use'
                    ? 'mixed-use'
                    : useClass === 'religious'
                      ? 'religious-place'
                      : useClass === 'industrial'
                        ? 'industry'
                        : useClass === 'educational'
                          ? 'education'
                          : useClass === 'government'
                            ? 'government-building'
                            : useClass === 'institutional'
                              ? 'group-public'
                    : '',
            )
          }}
          onQueryGapResults={setQueryGapLocations}
          onSpatialAnalysisChange={setAssistantSpatialAnalysis}
          onSatelliteQueryResults={(buildingIds) => {
            setHighlightedRooftopBuildingIds(buildingIds)
            if (buildingIds[0]) handleRooftopBuildingSelect(buildingIds[0])
          }}
          onPrimaryModuleChange={handlePrimaryModuleChange}
          streetRangeDrawing={streetRangeDrawing}
          streetRangeBusy={streetRangeBusy}
          streetRangeDomain={streetRangeDomain}
          streetRangeResult={streetRangeResult}
          streetRangeError={streetRangeError}
          onStartStreetRange={handleStartStreetRange}
          onCancelStreetRange={handleCancelStreetRange}
          solarPotentialSelected={solarPotentialSelected}
          satelliteAnalysis={satelliteAnalysis}
          onSatelliteAnalysisChange={handleSatelliteAnalysisChange}
          solarScan={solarScan}
          solarScanError={solarScanError}
          solarScanStarting={solarScanStarting}
          onSolarPotentialChange={handleSolarPotentialChange}
          openSpace={openSpace}
          onOpenSpaceChange={setOpenSpaceVisible}
          selectedOpenSpaceId={selectedOpenSpaceId}
          coarseScreening={coarseScreening}
          rooftopBuildings={rooftopBuildings}
          rooftopStatistics={rooftopStatistics}
          rooftopReviewState={rooftopReviewState}
          selectedRooftopBuilding={selectedRooftopBuilding}
          onRooftopBuildingSelect={handleRooftopBuildingSelect}
          onRooftopBuildingsHighlight={setHighlightedRooftopBuildingIds}
          onRooftopReviewSaved={(building) => {
            setRooftopBuildings((current) => current.map((item) => (
              item.building_id === building.building_id ? building : item
            )))
            setSelectedRooftopBuildingId(building.building_id)
            setRooftopRefreshRevision((revision) => revision + 1)
          }}
          onAnalyzeCurrentLocation={handleAnalyzeCurrentLocation}
          onRetryAssetBatch={handleRetryAssetBatch}
          onStartAssetBatch={handleStartAssetBatch}
          onStartBuildingBatch={handleStartBuildingBatch}
          onRetryBuildingBatch={handleRetryBuildingBatch}
          onBuildingObservationSelect={handleBuildingObservationSelect}
          onBuildingCharacteristicChange={handleBuildingCharacteristicChange}
          onBuildingFloorFilterChange={handleBuildingFloorFilterChange}
          onClearBuildingPanoramaSelection={handleClearBuildingPanoramaSelection}
          onBuildingAreaRunChange={handleBuildingAreaRunChange}
          onReviewEvidence={handleInventoryObservationSelect}
          onUrbanVisualEvidenceOpen={handleVisualEvidenceOpen}
          onAreaInventoryScope={setAreaInventoryScope}
          inventoryScopeLabel={areaInventoryScope?.label}
          onIdentityReviewed={() => {
            setInventoryRefreshRevision((revision) => revision + 1)
            if (assetBatch) void fetchUrbanAssetStreetBatch(assetBatch.run_id).then((progress) => {
              setAssetBatch((current) => current?.run_id === progress.run_id ? progress : current)
            }).catch(() => setAssetBatchError('Review saved; reload batch progress to refresh unique counts.'))
          }}
          onInventoryCategoryChange={handleInventoryCategoryChange}
          onResolvedStreetChange={handleResolvedStreetChange}
          onToggleRoadSelection={toggleRoadSelection}
          selectedRoad={selectedRoad}
          selectionNotice={selectionNotice}
          selectionPending={selectionPending}
          streetViewLoading={streetViewCheckPending}
          streetViewNotice={streetViewCheckNotice}
          streetViewResult={clickedStreetView}
        />
      </div>

      {reportDialogOpen && (
        <DownloadReportDialog
          downloading={reportDownloading}
          error={reportError}
          onClose={() => !reportDownloading && setReportDialogOpen(false)}
          onDownload={handleReportDownload}
          open
        />
      )}
    </main>
  )
}

export default PlatformWorkspace
