import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Brand from './Brand'
import GoogleStudyAreaMap, {
  type LogicalStreetContext,
  type RoadClickLocation,
} from './GoogleStudyAreaMap'
import IntelligenceWorkspace from './IntelligenceWorkspace'
import DownloadReportDialog from './DownloadReportDialog'
import StreetViewPanel, { type StreetViewDisplayResult } from './StreetViewPanel'
import { reverseGeocodeLocation } from '../services/googleMaps'
import {
  checkClickedStreetView,
  fetchRoad,
  fetchUrbanAssetCounts,
  fetchUrbanAssetObservation,
  fetchUrbanAssetObservations,
  fetchUrbanAssetStreetBatch,
  prepareResolvedStreet,
  resolveStreetPlace,
  retryUrbanAssetStreetBatch,
  startUrbanAssetStreetBatch,
  BatchAnalysisApiError,
  type CurrentLocationContext,
  type LocationAddress,
  type PreAiObservation,
  type ResolvedStreet,
  type StreetPreparation,
  type UrbanAssetCategoryCounts,
  type UrbanAssetInventoryDetail,
  type UrbanAssetInventoryItem,
  type UrbanAssetModelProvider,
  type UrbanAssetBatchProgress,
  type UrbanAssetType,
  updateRoadSelection,
  type ClickedStreetViewResult,
  type RoadFeature,
  type RoadSummary,
} from '../services/api'
import type { IntelligenceMapCallbacks, MapFocusTarget } from '../types/intelligence'
import {
  downloadStreetVisualsReport,
  type ReportSection,
} from '../services/reportPdf'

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

const EMPTY_URBAN_ASSET_COUNTS: UrbanAssetCategoryCounts = {
  road_sign: 0,
  electric_pole: 0,
  street_light: 0,
  dustbin: 0,
  street_board: 0,
}

function inventoryPointLocation(
  geometry: UrbanAssetInventoryItem['observation_location'] | null,
): RoadClickLocation | null {
  if (geometry?.type !== 'Point' || !Array.isArray(geometry.coordinates)) return null
  const [lng, lat] = geometry.coordinates
  return typeof lat === 'number' && typeof lng === 'number' ? { lat, lng } : null
}

function PlatformWorkspace({ onExit }: PlatformWorkspaceProps) {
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
  const [inventoryModelProvider, setInventoryModelProvider] = useState<UrbanAssetModelProvider>('ultralytics')
  const [inventoryObservations, setInventoryObservations] = useState<UrbanAssetInventoryItem[]>([])
  const [inventoryCounts, setInventoryCounts] = useState<UrbanAssetCategoryCounts>(EMPTY_URBAN_ASSET_COUNTS)
  const [inventoryObservationTotal, setInventoryObservationTotal] = useState(0)
  const [areaInventoryScope, setAreaInventoryScope] = useState<{ streetId: string | null; label: string } | null>(null)
  const [inventoryState, setInventoryState] = useState<InventoryLoadState>('idle')
  const [inventoryError, setInventoryError] = useState('')
  const [selectedInventoryObservationId, setSelectedInventoryObservationId] = useState<number | null>(null)
  const [inventoryDetail, setInventoryDetail] = useState<UrbanAssetInventoryDetail | null>(null)
  const [inventoryDetailState, setInventoryDetailState] = useState<InventoryLoadState>('idle')
  const [inventoryEvidenceNotice, setInventoryEvidenceNotice] = useState('')
  const [inventoryStreetViewEvidence, setInventoryStreetViewEvidence] = useState<InventoryStreetViewEvidence | null>(null)
  const [assetBatch, setAssetBatch] = useState<UrbanAssetBatchProgress | null>(null)
  const [assetBatchState, setAssetBatchState] = useState<AssetBatchLoadState>('not_analyzed')
  const [assetBatchError, setAssetBatchError] = useState('')
  const [inventoryRefreshRevision, setInventoryRefreshRevision] = useState(0)
  const [reportDialogOpen, setReportDialogOpen] = useState(false)
  const [reportDownloading, setReportDownloading] = useState(false)
  const [reportError, setReportError] = useState('')
  const streetViewRequestRevision = useRef(0)
  const currentLocationLookupRevision = useRef(0)
  const attemptedPanoramaRefreshes = useRef(new Set<string>())
  const selectedRoadId = selectedRoad?.properties.id
  const selectedRoadStreetName = selectedRoad?.properties.street_name

  const handleRoadSelect = useCallback((
    road: RoadFeature | null,
    location: RoadClickLocation | null,
  ) => {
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
    setCurrentLogicalStreet(null)
    setClickedStreetView(null)
    setStreetViewCheckPending(true)
    setStreetViewVisible(true)
    setStreetViewSelectionSource('map')
    setInteractiveStreetName(null)
    setSelectionNotice('')
    setStreetViewCheckNotice('')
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
        const [counts, observations] = await Promise.all([
          fetchUrbanAssetCounts({ streetId, modelProvider: inventoryModelProvider }, abortController.signal),
          inventoryCategory
            ? fetchUrbanAssetObservations(
                { assetType: inventoryCategory, streetId, modelProvider: inventoryModelProvider, limit: 1000, offset: 0 },
                abortController.signal,
              )
            : Promise.resolve(null),
        ])
        const allObservations = [...(observations?.observations ?? [])]
        while (inventoryCategory && observations && allObservations.length < observations.total) {
          if (abortController.signal.aborted) return
          const page = await fetchUrbanAssetObservations({ assetType: inventoryCategory, streetId, modelProvider: inventoryModelProvider, limit: 1000, offset: allObservations.length }, abortController.signal)
          if (!page.observations.length) break
          allObservations.push(...page.observations)
        }
        if (abortController.signal.aborted) return
        setInventoryCounts(counts.counts)
        setInventoryObservations(allObservations)
        setInventoryObservationTotal(observations?.total ?? counts.total)
        setInventoryState('ready')
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setInventoryCounts(EMPTY_URBAN_ASSET_COUNTS)
        setInventoryObservations([])
        setInventoryObservationTotal(0)
        setInventoryError('Urban asset inventory could not be loaded.')
        setInventoryState('error')
      }
    }
    void loadInventory()
    return () => abortController.abort()
  }, [inventoryCategory, inventoryModelProvider, inventoryRefreshRevision, resolvedStreet?.street_id, areaInventoryScope])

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
    if (selectedInventoryObservationId == null) return
    const abortController = new AbortController()

    const loadObservation = async () => {
      setInventoryDetailState('loading')
      setInventoryDetail(null)
      setInventoryEvidenceNotice('')
      try {
        const detail = await fetchUrbanAssetObservation(
          selectedInventoryObservationId,
          abortController.signal,
        )
        if (abortController.signal.aborted) return
        setInventoryDetail(detail)
        setInventoryDetailState('ready')
        const panorama = detail.panorama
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
          heading: panorama.heading,
          pitch: panorama.pitch,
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
  }, [selectedInventoryObservationId])

  const handleInventoryCategoryChange = useCallback((category: UrbanAssetType | null) => {
    setInventoryCategory(category)
    setResultObservations([])
    if (streetViewSelectionSource === 'inventory') {
      setStreetViewVisible(false)
      setStreetViewSelectionSource(null)
    }
  }, [streetViewSelectionSource])

  const handleInventoryObservationSelect = useCallback((observationId: number) => {
    setSelectedInventoryObservationId(observationId)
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
    setResolvedStreet(resolution.street)
    setAnalysisPreparation(preparation)
    setAnalysisAddress(currentLocation.address)
    setAnalysisStreetViewLocation(currentLocation.position)
    setCurrentLocation(null)
    setStreetViewSelectionSource('analysis')
    setStreetViewPosition(currentLocation.position)
    setStreetViewVisible(true)
    setResultObservations([])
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
  }), [])

  const handleReportDownload = useCallback(async (sections: ReportSection[]) => {
    setReportDownloading(true)
    setReportError('')
    try {
      const reportLocation = streetViewPosition ?? roadClickLocation
      await downloadStreetVisualsReport(sections, {
        studyAreaName: 'Coimbatore - Ward 29',
        analysisStreetName: resolvedStreet?.display_name ?? null,
        currentLocationName: currentLocation?.address.street_name
          ?? selectedRoad?.properties.street_name
          ?? null,
        currentCoordinates: reportLocation
          ? { latitude: reportLocation.lat, longitude: reportLocation.lng }
          : null,
        urbanAssetCounts: inventoryCounts,
        urbanAssetTotal: Object.values(inventoryCounts).reduce((total, count) => total + count, 0),
        observations: resultObservations,
      })
      setReportDialogOpen(false)
    } catch {
      setReportError('The PDF report could not be generated. Please try again.')
    } finally {
      setReportDownloading(false)
    }
  }, [
    currentLocation,
    inventoryCounts,
    resolvedStreet,
    resultObservations,
    roadClickLocation,
    selectedRoad,
    streetViewPosition,
  ])

  return (
    <main className="workspace">
      <header className="workspace-header">
        <div className="workspace-header__left">
          <Brand compact />
          <button className="back-button" onClick={onExit} type="button">
            <span aria-hidden="true">←</span>
            <span className="back-label-wide">Return to website</span>
            <span className="back-label-short">Home</span>
          </button>
        </div>
        <div className="workspace-state">
          <span className="status-dot" /> Live map · prototype intelligence workspace
        </div>
        <div className="workspace-header__spacer" aria-hidden="true" />
      </header>

      <div className="workspace-grid">
        <GoogleStudyAreaMap
          currentStreetViewPosition={streetViewPosition}
          dataRevision={selectionRevision}
          focusTarget={mapFocusTarget}
          inventoryObservations={inventoryObservations}
          inventoryModelProvider={inventoryModelProvider}
          onInventoryModelProviderChange={(provider) => {
            setInventoryModelProvider(provider)
            setSelectedInventoryObservationId(null)
            setInventoryDetail(null)
            setInventoryDetailState('idle')
          }}
          onInventoryObservationSelect={handleInventoryObservationSelect}
          onLogicalStreetChange={setCurrentLogicalStreet}
          onRoadSelect={handleRoadSelect}
          onSummaryLoad={handleSummaryLoad}
          resolvedStreet={resolvedStreet}
          resultObservations={resultObservations}
          selectedInventoryObservationId={selectedInventoryObservationId}
          streetViewPanel={streetViewVisible ? (
            <StreetViewPanel
              detection={inventoryStreetViewEvidence ? inventoryDetail : null}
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
            />
          ) : null}
          toolbarActions={(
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
          )}
        />

        <IntelligenceWorkspace
          analysisAddress={analysisAddress}
          analysisPreparation={analysisPreparation}
          analysisStreet={resolvedStreet}
          analysisStreetViewLocation={analysisStreetViewLocation}
          assetBatch={assetBatch}
          assetBatchError={assetBatchError}
          assetBatchState={assetBatchState}
          currentLocation={currentLocation}
          inventoryCategory={inventoryCategory}
          inventoryModelProvider={inventoryModelProvider}
          inventoryCounts={inventoryCounts}
          inventoryDetail={inventoryDetail}
          inventoryDetailState={inventoryDetailState}
          inventoryError={inventoryError}
          inventoryEvidenceNotice={inventoryEvidenceNotice}
          inventoryObservationTotal={inventoryObservationTotal}
          inventoryState={inventoryState}
          location={streetViewPosition ?? roadClickLocation}
          logicalStreet={currentLogicalStreet}
          mapCallbacks={mapCallbacks}
          onObservationsChange={setResultObservations}
          onAnalyzeCurrentLocation={handleAnalyzeCurrentLocation}
          onRetryAssetBatch={handleRetryAssetBatch}
          onStartAssetBatch={handleStartAssetBatch}
          onReviewEvidence={handleInventoryObservationSelect}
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
