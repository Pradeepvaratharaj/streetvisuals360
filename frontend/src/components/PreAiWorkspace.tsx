import { useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import {
  chatWithAssistant,
  type AssistantSpatialAnalysis,
  type AssistantBuildingUseClass,
  submitFloorReviewDecision,
  type CurrentLocationContext,
  type BuildingObservation,
  fetchMockAnalytics,
  fetchResolvedStreet,
  type LocationAddress,
  routePreAiQuery,
  updateMockObservationReview,
  type LocationResolution,
  type MockAnalytics,
  type MockReviewStatus,
  type PreAiObservation,
  type ResolvedStreet,
  type StreetPreparation,
  querySavedFieldArea,
  querySavedUrbanAssets,
  querySavedSatelliteReviews,
  type UrbanAssetInventoryItem,
  type UrbanAssetType,
  type UrbanAssetModelView,
} from '../services/api'
import logo from '../assets/street-visuals-360-logo.png'
import { useSpeechRecognition } from '../hooks/useSpeechRecognition'
import { localeForLanguage, type VoiceLanguage } from '../types/voice'
import { LanguageSelector } from './voice/LanguageSelector'
import { VoiceInputControl } from './voice/VoiceInputControl'
import { VoiceOutputToggle } from './voice/VoiceOutputToggle'
import { VoicePlayer } from './voice/VoicePlayer'
import { VoiceStatusIndicator } from './voice/VoiceStatusIndicator'
import type { RoadClickLocation } from './GoogleStudyAreaMap'
import type { SatelliteAnalysis } from '../utils/mapObservationVisibility'

type PreAiWorkspaceProps = {
  analysisAddress: LocationAddress | null
  analysisPreparation: StreetPreparation | null
  analysisStreet: ResolvedStreet | null
  analysisStreetViewLocation: RoadClickLocation | null
  currentLocation: CurrentLocationContext | null
  buildingAnalysisActive: boolean
  onAnalyzeCurrentLocation: () => Promise<ResolvedStreet>
  onDoAnalysisCurrentLocation: () => Promise<ResolvedStreet>
  onResolvedStreetChange: (
    street: ResolvedStreet | null,
    preparation?: StreetPreparation | null,
  ) => void
  onObservationsChange: (observations: PreAiObservation[]) => void
  onUrbanQueryResults: (observations: UrbanAssetInventoryItem[] | null) => void
  onBuildingQueryResults: (observations: BuildingObservation[] | null) => void
  onBuildingUseFilterChange: (useClass: AssistantBuildingUseClass | null) => void
  onQueryGapResults: (locations: Array<{ lat: number; lng: number }> | null) => void
  onSpatialAnalysisChange: (analysis: AssistantSpatialAnalysis | null) => void
  onUrbanAnalysisChange: (analysis: 'road' | 'road-condition' | 'trees' | 'accessibility' | 'infrastructure-condition' | 'gap-analysis' | 'maintenance' | 'field-verification') => void
  onSatelliteQueryResults: (buildingIds: string[]) => void
  onSatelliteAnalysisChange: (analysis: SatelliteAnalysis) => void
  onReviewEvidence: (observationId: number) => void
  inventoryModelProvider: UrbanAssetModelView
  onInventoryCategoryChange: (category: UrbanAssetType | null) => void
  onDomainChange: (
    domain: 'location' | 'urban_intelligence' | 'building_property' | 'satellite_intelligence'
  ) => void
  mapChatMode?: boolean
  onOpenMapChat?: () => void
  onCloseMapChat?: () => void
}

type LoadState = 'idle' | 'loading' | 'ready' | 'error'
type DashboardFilter = 'all' | 'matched' | 'unmatched' | 'task5'
type ChatTurn = {
  id: number
  question: string
  answer: string
  state: LoadState
  spatialAnalysis?: AssistantSpatialAnalysis | null
}

function titleCase(value: string): string {
  return value.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function PreAiWorkspace({
  analysisAddress,
  analysisPreparation,
  analysisStreet,
  analysisStreetViewLocation,
  currentLocation,
  buildingAnalysisActive,
  onAnalyzeCurrentLocation,
  onDoAnalysisCurrentLocation,
  onResolvedStreetChange,
  onObservationsChange,
  onUrbanQueryResults,
  onBuildingQueryResults,
  onBuildingUseFilterChange,
  onQueryGapResults,
  onSpatialAnalysisChange,
  onUrbanAnalysisChange,
  onSatelliteQueryResults,
  onSatelliteAnalysisChange,
  onReviewEvidence,
  inventoryModelProvider,
  onInventoryCategoryChange,
  onDomainChange,
  mapChatMode = false,
  onOpenMapChat,
  onCloseMapChat,
}: PreAiWorkspaceProps) {
  const [query, setQuery] = useState('')
  const [loadState, setLoadState] = useState<LoadState>('idle')
  const [notice, setNotice] = useState('')
  const [resolution, setResolution] = useState<LocationResolution | null>(null)
  const [preparation, setPreparation] = useState<StreetPreparation | null>(null)
  const [analytics, setAnalytics] = useState<MockAnalytics | null>(null)
  const [analyticsStreetId, setAnalyticsStreetId] = useState<string | null>(null)
  const [activeDomain, setActiveDomain] = useState<'urban_intelligence' | 'building_property' | null>(null)
  const [observations, setObservations] = useState<PreAiObservation[]>([])
  const [selectedObservation, setSelectedObservation] = useState<PreAiObservation | null>(null)
  const [dashboardFilter, setDashboardFilter] = useState<DashboardFilter>('all')
  const [currentAnalysisPending, setCurrentAnalysisPending] = useState(false)
  const [urbanQuery, setUrbanQuery] = useState<Awaited<ReturnType<typeof querySavedUrbanAssets>> | null>(null)
  const [urbanQueryStreetId, setUrbanQueryStreetId] = useState<string | null>(null)
  const [lastQuestion, setLastQuestion] = useState('')
  const [chatTurns, setChatTurns] = useState<ChatTurn[]>([])
  const [conversationId, setConversationId] = useState<string | null>(() => (
    localStorage.getItem('sv360-assistant-conversation')
  ))
  const [attachedImage, setAttachedImage] = useState<{ file: File; previewUrl: string } | null>(null)
  const [reviewCorrections, setReviewCorrections] = useState<Record<number, string>>({})
  const [language, setLanguage] = useState<VoiceLanguage>(() => (
    localStorage.getItem('sv360-assistant-language') === 'ta' ? 'ta' : 'en'
  ))
  const [voiceOutput, setVoiceOutput] = useState(() => (
    localStorage.getItem('sv360-assistant-voice-output') === 'true'
  ))
  const [autoPlayToken, setAutoPlayToken] = useState(0)
  const [assistantSpeaking, setAssistantSpeaking] = useState(false)
  const imageInputRef = useRef<HTMLInputElement | null>(null)
  const composerRef = useRef<HTMLFormElement | null>(null)
  const chatEndRef = useRef<HTMLDivElement | null>(null)
  const activeChatTurnRef = useRef<number | null>(null)
  const nextChatTurnRef = useRef(1)
  const lastAutoSpokenRef = useRef('')
  const speechRecognition = useSpeechRecognition(
    localeForLanguage(language),
    (transcript) => setQuery((current) => current ? `${current} ${transcript}` : transcript),
  )
  const cancelSpeechRecognition = speechRecognition.cancel
  const visibleUrbanQuery = urbanQueryStreetId === analysisStreet?.street_id ? urbanQuery : null

  useEffect(() => () => {
    if (attachedImage) URL.revokeObjectURL(attachedImage.previewUrl)
  }, [attachedImage])

  useEffect(() => {
    localStorage.setItem('sv360-assistant-language', language)
  }, [language])

  useEffect(() => {
    localStorage.setItem('sv360-assistant-voice-output', String(voiceOutput))
  }, [voiceOutput])

  useEffect(() => {
    if (assistantSpeaking) cancelSpeechRecognition()
  }, [assistantSpeaking, cancelSpeechRecognition])

  useEffect(() => {
    if (!voiceOutput || loadState !== 'ready' || !notice) return
    const responseKey = `${lastQuestion}\u0000${notice}`
    if (lastAutoSpokenRef.current === responseKey) return
    lastAutoSpokenRef.current = responseKey
    setAutoPlayToken((current) => current + 1)
  }, [lastQuestion, loadState, notice, voiceOutput])

  useEffect(() => {
    const activeTurn = activeChatTurnRef.current
    if (activeTurn === null || !notice) return
    setChatTurns((turns) => turns.map((turn) => turn.id === activeTurn
      ? { ...turn, answer: notice, state: loadState }
      : turn))
  }, [loadState, notice])

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [chatTurns])

  useEffect(() => {
    onBuildingQueryResults(null)
    onQueryGapResults(null)
    onSpatialAnalysisChange(null)
  }, [analysisStreet?.street_id, onBuildingQueryResults, onQueryGapResults, onSpatialAnalysisChange])

  const runQuery = async (event: FormEvent) => {
    event.preventDefault()
    const value = query.trim()
    if (!value) return
    const turnId = nextChatTurnRef.current
    nextChatTurnRef.current += 1
    activeChatTurnRef.current = turnId
    setChatTurns((turns) => [
      ...turns,
      { id: turnId, question: value, answer: '', state: 'loading' },
    ])
    setQuery('')
    setLastQuestion(value)
    onOpenMapChat?.()
    setLoadState('loading')
    if (mapChatMode) {
      setNotice('Thinking...')
      try {
        const result = await chatWithAssistant(value, conversationId, {
          selected_street_id: analysisStreet?.street_id ?? null,
          current_location: currentLocation?.position ?? null,
          active_intelligence_category: activeDomain,
          filters: {
            model_provider: inventoryModelProvider,
            dashboard_filter: dashboardFilter,
          },
          language,
          voice_output: voiceOutput,
        })
        if (result.conversation_id !== conversationId) {
          setConversationId(result.conversation_id)
          localStorage.setItem('sv360-assistant-conversation', result.conversation_id)
        }
        const ui = result.ui
        if (ui.domain) {
          onDomainChange(ui.domain)
          setActiveDomain(
            ui.domain === 'urban_intelligence' || ui.domain === 'building_property'
              ? ui.domain
              : null,
          )
          // Assistant navigation replaces the previous domain's map result.
          // Without these explicit resets, a valid asset response can leave an
          // earlier building polygon layer visible (and vice versa).
          if (ui.domain === 'urban_intelligence') {
            onBuildingQueryResults(null)
            onBuildingUseFilterChange(null)
            onSpatialAnalysisChange(null)
            onSatelliteQueryResults([])
            onSatelliteAnalysisChange('')
          } else if (ui.domain === 'building_property') {
            onUrbanQueryResults(null)
            onInventoryCategoryChange(null)
            onQueryGapResults(null)
            onSatelliteQueryResults([])
            onSatelliteAnalysisChange('')
          } else if (ui.domain === 'satellite_intelligence') {
            onUrbanQueryResults(null)
            onInventoryCategoryChange(null)
            onBuildingQueryResults(null)
            onBuildingUseFilterChange(null)
            onSpatialAnalysisChange(null)
            onQueryGapResults(null)
          }
        }
        if (ui.street) onResolvedStreetChange(ui.street)
        if (ui.asset_type !== undefined) {
          onInventoryCategoryChange(
            ui.asset_type && ui.asset_type !== 'all' ? ui.asset_type : null,
          )
        }
        if (ui.urban_analysis) {
          onUrbanAnalysisChange(ui.urban_analysis)
          onInventoryCategoryChange(ui.urban_analysis === 'trees' ? 'tree' : null)
        }
        if (ui.urban_observations !== undefined) {
          onUrbanQueryResults(ui.urban_observations)
        }
        if (ui.building_observations !== undefined) {
          onBuildingQueryResults(ui.building_observations)
        }
        if (ui.building_use !== undefined) {
          onBuildingUseFilterChange(ui.building_use ?? null)
          if (ui.spatial_analysis?.operation === 'filter_classified_building_footprints') {
            onBuildingQueryResults(null)
            onQueryGapResults(null)
          }
        }
        if (ui.gap_locations !== undefined && ui.gap_locations !== null) {
          onQueryGapResults(ui.gap_locations)
        }
        if (ui.satellite_analysis) {
          onSatelliteAnalysisChange(ui.satellite_analysis)
        }
        if (ui.satellite_building_ids !== undefined && ui.satellite_building_ids !== null) {
          onSatelliteQueryResults(ui.satellite_building_ids)
        }
        if (ui.spatial_analysis) {
          onSpatialAnalysisChange(ui.spatial_analysis)
          const pointLocations = ui.spatial_analysis.geojson?.features.flatMap((feature) => {
            if (feature.geometry.type !== 'Point' || !Array.isArray(feature.geometry.coordinates)) return []
            const [lng, lat] = feature.geometry.coordinates
            return typeof lat === 'number' && typeof lng === 'number' ? [{ lat, lng }] : []
          }) ?? []
          onQueryGapResults(pointLocations)
          setChatTurns((turns) => turns.map((turn) => turn.id === turnId
            ? { ...turn, spatialAnalysis: ui.spatial_analysis }
            : turn))
        } else if (ui.domain === 'building_property') {
          onSpatialAnalysisChange(null)
        }
        setNotice(result.message)
        setLoadState('ready')
      } catch (error) {
        setLoadState('error')
        setNotice(error instanceof Error
          ? error.message
          : 'The conversational assistant is unavailable.')
      }
      return
    }
    const satelliteQuestion = /\b(rooftops?|solar|panels?)\b/i.test(value)
    if (satelliteQuestion) {
      setNotice('Searching saved human-reviewed rooftop and solar observations…')
      setUrbanQuery(null)
      onUrbanQueryResults(null)
      try {
        const result = await querySavedSatelliteReviews(value)
        onSatelliteAnalysisChange(/\bsolar|panels?\b/i.test(value) ? 'solar-detection' : 'rooftop')
        onSatelliteQueryResults(result.matched_building_ids)
        onDomainChange('satellite_intelligence')
        setNotice(result.message)
        setLoadState('ready')
      } catch (error) {
        onSatelliteQueryResults([])
        setNotice(error instanceof Error ? error.message : 'Satellite review search failed.')
        setLoadState('error')
      }
      return
    }
    if (!analysisStreet && !currentLocation) {
      setNotice('Interpreting the field-area query and searching saved observations...')
      setUrbanQuery(null)
      setUrbanQueryStreetId(null)
      onBuildingQueryResults(null)
      onQueryGapResults(null)
      onUrbanQueryResults([])
      try {
        const result = await querySavedFieldArea(value)
        if (result.domain !== 'other') {
          if (result.domain === 'building') {
            onInventoryCategoryChange(null)
            onDomainChange('building_property')
          } else if (result.domain === 'satellite') {
            onInventoryCategoryChange(null)
            onDomainChange('satellite_intelligence')
          } else {
            const assetType = result.structured_query.asset_type
            onInventoryCategoryChange(
              assetType !== 'all' && assetType !== 'unknown' ? assetType : null,
            )
            onDomainChange('urban_intelligence')
          }
          onUrbanQueryResults(result.observations)
          const footprintFeatures = result.building_footprints?.features ?? []
          if (result.domain === 'building' && footprintFeatures.length > 0) {
            const buildingUse = result.structured_query.building_use
            onBuildingUseFilterChange(
              buildingUse === 'residential' || buildingUse === 'commercial' || buildingUse === 'mixed_use'
                ? buildingUse
                : null,
            )
            onBuildingQueryResults(null)
            onSpatialAnalysisChange({
              analysis_id: `saved-field-area-${Date.now()}`,
              query_id: `saved-field-area-${Date.now()}`,
              operation: 'filter_classified_building_footprints',
              data_sources: ['Open Buildings footprint geometry', 'saved Street View facade observations'],
              filters: result.structured_query,
              counts: { matching_footprints: result.unique_building_count ?? footprintFeatures.length },
              geojson: { type: 'FeatureCollection', features: footprintFeatures },
              limitations: [
                'Footprints are Open Buildings geometry, not surveyed property boundaries.',
                'Building classifications are linked to saved facade evidence.',
              ],
            })
          } else {
            onBuildingQueryResults(result.building_observations)
            onSpatialAnalysisChange(null)
          }
          onQueryGapResults(result.gap_locations.flatMap((gap) => {
            const coordinates = gap.location.coordinates
            return gap.location.type === 'Point'
              && Array.isArray(coordinates)
              && typeof coordinates[0] === 'number'
              && typeof coordinates[1] === 'number'
              ? [{ lat: coordinates[1], lng: coordinates[0] }]
              : []
          }))
          setNotice(result.message)
          setLoadState(result.status === 'success' || result.status === 'no_observations'
            ? 'ready'
            : 'error')
          return
        }
      } catch (error) {
        onUrbanQueryResults(null)
        setNotice(error instanceof Error
          ? error.message
          : 'Saved field-area asset observations could not be loaded.')
        setLoadState('error')
        return
      }
    }
    const hasStreetContext = Boolean(analysisStreet || currentLocation)
    setNotice(analysisStreet
      ? 'Asking Nova Lite about saved urban asset observations...'
      : currentLocation
        ? 'Resolving the selected street before asking Nova Lite...'
        : 'Analyzing your query...')
    setUrbanQuery(null)
    setUrbanQueryStreetId(null)
    onBuildingQueryResults(null)
    onQueryGapResults(null)
    onUrbanQueryResults(hasStreetContext ? [] : null)
    let queryStreet = analysisStreet
    if (!queryStreet && currentLocation) {
      try {
        queryStreet = await onAnalyzeCurrentLocation()
      } catch (error) {
        onUrbanQueryResults(null)
        setLoadState('error')
        setNotice(error instanceof Error
          ? error.message
          : 'The selected street could not be prepared for an urban asset query.')
        return
      }
    }
    if (queryStreet) {
      try {
        const routed = await querySavedUrbanAssets(
          value,
          queryStreet.street_id,
          inventoryModelProvider === 'all' ? undefined : inventoryModelProvider,
        )
        setUrbanQuery(routed)
        setUrbanQueryStreetId(queryStreet.street_id)
        onUrbanQueryResults(routed.observations)
        onBuildingQueryResults(routed.building_observations)
        onQueryGapResults(routed.gap_locations.flatMap((gap) => {
          const coordinates = gap.location.coordinates
          return gap.location.type === 'Point'
            && Array.isArray(coordinates)
            && typeof coordinates[0] === 'number'
            && typeof coordinates[1] === 'number'
            ? [{ lat: coordinates[1], lng: coordinates[0] }]
            : []
        }))
        setObservations([])
        setSelectedObservation(null)
        onObservationsChange([])
        setAnalytics(null)
        setAnalyticsStreetId(null)
        if (routed.domain === 'urban' || routed.domain === 'combined') {
          setActiveDomain('urban_intelligence')
          onDomainChange('urban_intelligence')
        } else if (routed.domain === 'building') {
          setActiveDomain('building_property')
          onDomainChange('building_property')
        }
        setNotice(routed.message)
        setLoadState(routed.status === 'success' || routed.status === 'no_observations'
          ? 'ready'
          : 'error')
      } catch (error) {
        onUrbanQueryResults(null)
        setLoadState('error')
        setNotice(error instanceof Error
          ? error.message
          : 'Nova Lite could not search saved urban asset observations.')
      }
      return
    }
    try {
      const routed = await routePreAiQuery(value)
      onDomainChange(routed.structured_query.domain)
      if (routed.resolution) {
        setResolution(routed.resolution)
        setPreparation(routed.streetview_preparation)
      }
      setObservations(routed.observations)
      setSelectedObservation(routed.observations[0] ?? null)
      onObservationsChange(routed.observations)
      const street = routed.resolution?.street
      if (street) {
        onResolvedStreetChange(street, routed.streetview_preparation)
        if (
          routed.structured_query.domain === 'urban_intelligence'
          || routed.structured_query.domain === 'building_property'
        ) {
          setActiveDomain(routed.structured_query.domain)
          setAnalytics(await fetchMockAnalytics(street.street_id))
          setAnalyticsStreetId(street.street_id)
        } else {
          setActiveDomain(null)
          setAnalytics(null)
          setAnalyticsStreetId(null)
        }
      } else if (routed.resolution) {
        onResolvedStreetChange(null)
        setActiveDomain(null)
        setAnalytics(null)
        setAnalyticsStreetId(null)
      }
      setNotice(
        routed.status === 'success'
        && routed.structured_query.domain === 'location'
        && Boolean(street)
          ? ''
          : routed.status === 'validation_error'
            && /supported asset or building target/i.test(routed.message)
              ? 'Click a road on the map to select a street, then ask Nova Lite about its saved urban asset observations.'
              : routed.message,
      )
      setLoadState(routed.status === 'success' || routed.status === 'no_observations' ? 'ready' : 'error')
    } catch {
      setLoadState('error')
      setNotice('The query could not be routed. Confirm that the backend is available.')
    }
  }

  const decideFloorReview = async (
    turnId: number,
    taskId: number,
    status: 'approved' | 'rejected' | 'corrected',
  ) => {
    const correctionText = reviewCorrections[taskId]
    const correction = correctionText === undefined || correctionText === ''
      ? undefined
      : Number(correctionText)
    if (status === 'corrected' && (!Number.isInteger(correction) || correction! < 0 || correction! > 100)) {
      setNotice('Enter a corrected visible-floor count between 0 and 100.')
      return
    }
    try {
      const result = await submitFloorReviewDecision(taskId, status, correction)
      setChatTurns((turns) => turns.map((turn) => {
        if (turn.id !== turnId || !turn.spatialAnalysis?.review_queue) return turn
        return {
          ...turn,
          spatialAnalysis: {
            ...turn.spatialAnalysis,
            review_queue: {
              ...turn.spatialAnalysis.review_queue,
              tasks: turn.spatialAnalysis.review_queue.tasks.map((task) => (
                task.review_task_id === taskId
                  ? { ...task, status: result.status as typeof task.status }
                  : task
              )),
            },
          },
        }
      }))
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'The review decision could not be saved.')
    }
  }

  const selectImage = (file: File | undefined) => {
    setAttachedImage((current) => {
      if (current) URL.revokeObjectURL(current.previewUrl)
      return file ? { file, previewUrl: URL.createObjectURL(file) } : null
    })
  }

  const reviewObservation = async (status: MockReviewStatus) => {
    if (!selectedObservation) return
    try {
      const updated = await updateMockObservationReview(selectedObservation.observation_id, status)
      const update = (items: PreAiObservation[]) => items.map(
        (item) => item.observation_id === updated.observation_id ? updated : item,
      )
      setObservations(update)
      onObservationsChange(update(observations))
      setSelectedObservation(updated)
      if (resolution?.street) {
        setAnalytics(await fetchMockAnalytics(resolution.street.street_id))
        setAnalyticsStreetId(resolution.street.street_id)
      }
      setNotice(`Review status updated to ${titleCase(status)}.`)
    } catch {
      setNotice('The review status could not be updated.')
    }
  }

  const focusAnalyticsStreet = async (streetId: string) => {
    try {
      const street = await fetchResolvedStreet(streetId)
      onResolvedStreetChange(street)
      setResolution({
        status: 'resolved', query: street.display_name, cached: true,
        google_requests: 0, street, candidates: [], error_code: null,
      })
    } catch {
      setNotice('The selected street could not be focused on the map.')
    }
  }

  const analyzeCurrentLocation = async () => {
    setCurrentAnalysisPending(true)
    setLoadState('loading')
    setNotice('Preparing the current street for analysis...')
    try {
      await onDoAnalysisCurrentLocation()
      setNotice(buildingAnalysisActive
        ? 'Building analysis started for this street. Saved observations will appear as views finish.'
        : '')
      setLoadState('ready')
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'The current street could not be analyzed.')
      setLoadState('error')
    } finally {
      setCurrentAnalysisPending(false)
    }
  }

  const filteredDashboardObservations = useMemo(() => {
    const items = analytics?.observations ?? []
    if (dashboardFilter === 'unmatched') {
      return items.filter((item) => item.attributes.match_status === 'unmatched')
    }
    if (dashboardFilter === 'matched') {
      return items.filter((item) => item.attributes.match_status === 'matched')
    }
    if (dashboardFilter === 'task5') {
      return items.filter((item) => (
        item.attributes.match_status === 'unmatched'
        && item.attributes.building_usage === 'commercial'
        && (item.attributes.visible_floors ?? 0) > 2
      ))
    }
    return items
  }, [analytics, dashboardFilter])

  const maxStreetValue = Math.max(
    1,
    ...(analytics?.by_street.map((street) => street.unmatched_building_count) ?? [1]),
  )

  const displayedPreparation = analysisPreparation ?? preparation
  const activeAddress = analysisStreet ? analysisAddress : currentLocation?.address ?? null
  const activeObservations = analysisStreet
    ? observations.filter((observation) => observation.street_id === analysisStreet.street_id)
    : []
  const dashboardTitle = activeDomain === 'building_property'
    ? 'Building & Property Dashboard'
    : 'Urban Intelligence Dashboard'

  const submitOnEnter = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      composerRef.current?.requestSubmit()
    }
  }

  if (mapChatMode) {
    return (
      <section className="pre-ai-workspace pre-ai-workspace--chat" aria-label="Field area map chat">
        <header className="map-chat-header">
          <div className="map-chat-header__identity">
            <img alt="" className="map-chat-header__logo" src={logo} />
            <div>
              <span>Field area assistant</span>
              <strong>Conversational AI</strong>
            </div>
          </div>
          <button aria-label="Close map chat" onClick={onCloseMapChat} type="button">&times;</button>
        </header>

        <div className="map-chat-messages" aria-live="polite">
          <div className="map-chat-message map-chat-message--assistant">
            Ask a general question or explore saved street, building, urban-asset, rooftop, and map information. I will use project tools only when they are needed.
          </div>
          {chatTurns.map((turn, index) => (
            <div className="map-chat-turn" key={turn.id}>
              <div className="map-chat-message map-chat-message--user">{turn.question}</div>
              <div className={`map-chat-message map-chat-message--assistant map-chat-message--${turn.state}`}>
                {turn.state === 'loading' && <span className="map-chat-typing" aria-hidden="true" />}
                {turn.answer || 'Processing your query...'}
                {turn.state !== 'loading' && turn.answer && (
                  <VoicePlayer
                    autoPlayToken={index === chatTurns.length - 1 ? autoPlayToken : 0}
                    language={language}
                    onSpeakingChange={setAssistantSpeaking}
                    text={turn.answer}
                  />
                )}
              </div>
              {turn.spatialAnalysis && (
                <section className="map-chat-analysis" aria-label="Spatial analysis result">
                  <header>
                    <strong>Spatial analysis</strong>
                    <small>{turn.spatialAnalysis.analysis_id.slice(0, 8)}</small>
                  </header>
                  <div className="map-chat-analysis__counts">
                    {Object.entries(turn.spatialAnalysis.counts).map(([label, value]) => (
                      <span key={label}><b>{value ?? 'Not available'}</b>{titleCase(label)}</span>
                    ))}
                  </div>
                  {turn.spatialAnalysis.charts?.map((chart) => {
                    const maximum = Math.max(1, ...chart.rows.map((row) => row.value))
                    return (
                      <div className="street-bar-chart" key={chart.title}>
                        <strong>{chart.title}</strong>
                        {chart.rows.slice(0, 20).map((row, rowIndex) => (
                          <button
                            disabled={!row.street_id}
                            key={`${row.label}-${rowIndex}`}
                            onClick={() => row.street_id && focusAnalyticsStreet(row.street_id)}
                            type="button"
                          >
                            <span>{row.label}</span>
                            <i style={{ width: `${Math.max(4, row.value / maximum * 100)}%` }} />
                            <b>{row.value}</b>
                          </button>
                        ))}
                      </div>
                    )
                  })}
                  {turn.spatialAnalysis.review_queue && (
                    <div className="map-chat-review-queue">
                      <strong>{turn.spatialAnalysis.review_queue.count} persistent floor-review task(s)</strong>
                      {turn.spatialAnalysis.review_queue.tasks.slice(0, 10).map((task) => (
                        <article key={task.review_task_id}>
                          <span>Observation {task.observation_id}</span>
                          <small>
                            Predicted {task.predicted_value.visible_floors ?? 'Not available'} floor(s)
                            {' · '}{task.confidence == null ? 'Confidence not available' : `${Math.round(task.confidence * 100)}%`}
                            {' · '}{titleCase(task.status)}
                          </small>
                          {task.status === 'pending' && <div>
                            <button onClick={() => decideFloorReview(turn.id, task.review_task_id, 'approved')} type="button">Approve</button>
                            <button onClick={() => decideFloorReview(turn.id, task.review_task_id, 'rejected')} type="button">Reject</button>
                            <input
                              aria-label={`Corrected floors for observation ${task.observation_id}`}
                              max={100} min={0}
                              onChange={(event) => setReviewCorrections((values) => ({ ...values, [task.review_task_id]: event.target.value }))}
                              placeholder="Floors" type="number" value={reviewCorrections[task.review_task_id] ?? ''}
                            />
                            <button onClick={() => decideFloorReview(turn.id, task.review_task_id, 'corrected')} type="button">Correct</button>
                          </div>}
                        </article>
                      ))}
                    </div>
                  )}
                  {turn.spatialAnalysis.limitations && turn.spatialAnalysis.limitations.length > 0 && (
                    <details><summary>Evidence limits</summary><ul>
                      {turn.spatialAnalysis.limitations.map((item) => <li key={item}>{item}</li>)}
                    </ul></details>
                  )}
                </section>
              )}
            </div>
          ))}
          <div aria-hidden="true" ref={chatEndRef} />
        </div>

        {attachedImage && (
          <div className="map-chat-attachment">
            <img alt="Selected attachment preview" src={attachedImage.previewUrl} />
            <div>
              <strong>{attachedImage.file.name}</strong>
              <small>Attached for reference. Image analysis is not connected yet.</small>
            </div>
            <button aria-label="Remove attached image" onClick={() => selectImage(undefined)} type="button">&times;</button>
          </div>
        )}

        <form className="map-chat-composer" onSubmit={runQuery} ref={composerRef}>
          <div className="map-chat-preferences">
            <LanguageSelector
              disabled={loadState === 'loading' || speechRecognition.isListening}
              onChange={setLanguage}
              value={language}
            />
            <VoiceOutputToggle enabled={voiceOutput} onChange={setVoiceOutput} />
          </div>
          <label className="sr-only" htmlFor="map-chat-query">Ask about the field area</label>
          <textarea
            id="map-chat-query"
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={submitOnEnter}
            placeholder="Ask about this field area..."
            rows={2}
            value={query}
          />
          {(speechRecognition.interimTranscript || speechRecognition.error) && (
            <VoiceStatusIndicator
              detail={speechRecognition.error || speechRecognition.interimTranscript}
              status={speechRecognition.error ? 'error' : 'transcribing'}
            />
          )}
          <div className="map-chat-actions">
            <input
              accept="image/*"
              className="sr-only"
              onChange={(event) => selectImage(event.target.files?.[0])}
              ref={imageInputRef}
              type="file"
            />
            <button
              aria-label="Attach image"
              className="map-chat-tool"
              onClick={() => imageInputRef.current?.click()}
              title="Attach image"
              type="button"
            >
              <svg aria-hidden="true" viewBox="0 0 24 24">
                <rect height="16" rx="3" width="18" x="3" y="4" />
                <circle cx="8.5" cy="9" r="1.5" />
                <path d="m5.5 17 4.2-4.3 3.1 3 2.2-2.2 3.5 3.5" />
              </svg>
            </button>
            <VoiceInputControl
              disabled={loadState === 'loading' || assistantSpeaking}
              isListening={speechRecognition.isListening}
              onCancel={speechRecognition.cancel}
              onStart={speechRecognition.start}
              onStop={speechRecognition.stop}
              supported={speechRecognition.supported}
            />
            <button className="map-chat-send" disabled={loadState === 'loading' || !query.trim()} type="submit">
              {loadState === 'loading' ? 'Asking...' : 'Send'}
            </button>
          </div>
        </form>
      </section>
    )
  }

  return (
    <section className="pre-ai-workspace" aria-label="Street intelligence query">
      <form className="workspace-query simplified-workspace-query" onSubmit={runQuery}>
        <label htmlFor="workspace-query">
          {analysisStreet || currentLocation
            ? 'Ask Nova Lite about urban assets'
            : 'Ask Street Visuals 360'}
        </label>
        <div>
          <input
            id="workspace-query"
            onChange={(event) => setQuery(event.target.value)}
            placeholder={analysisStreet || currentLocation
              ? 'Ask about road signs, poles, street lights, dustbins...'
              : 'Search a location or click a road to query its saved urban assets...'}
            value={query}
          />
          <button disabled={loadState === 'loading'} type="submit">Ask</button>
        </div>
      </form>

      {notice && (
        <p className={`pre-ai-notice pre-ai-notice--${loadState}`} aria-live="polite">{notice}</p>
      )}

      {visibleUrbanQuery && ['urban', 'combined'].includes(visibleUrbanQuery.domain) && (
        <section className="mock-results urban-query-results">
          <header>
            <strong>Saved urban asset matches</strong>
            <span>{visibleUrbanQuery.observations.length} found</span>
          </header>
          {visibleUrbanQuery.observations.length > 0 && (
            <div>
              {visibleUrbanQuery.observations.slice(0, 8).map((observation) => (
                <button
                  key={observation.observation_id}
                  onClick={() => onReviewEvidence(observation.observation_id)}
                  type="button"
                >
                  <strong>{titleCase(observation.asset_type)}</strong>
                  <small>
                    {Math.round(observation.confidence * 100)}% confidence ·{' '}
                    {observation.model.provider === 'ultralytics' ? 'YOLO' : 'Nova Lite'}
                  </small>
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {visibleUrbanQuery && visibleUrbanQuery.building_observations.length > 0 && (
        <section className="mock-results urban-query-results">
          <header>
            <strong>{visibleUrbanQuery.structured_query.operation === 'review_queue'
              ? 'Floor-count review queue'
              : 'Saved building matches'}</strong>
            <span>{visibleUrbanQuery.building_observations.length} found</span>
          </header>
          <div>
            {visibleUrbanQuery.building_observations.slice(0, 8).map((observation) => (
              <button key={observation.observation_id} type="button">
                <strong>{titleCase(observation.building_use || 'Not available')}</strong>
                <small>
                  {observation.visible_floors == null
                    ? 'Visible floors: Not available'
                    : `${observation.visible_floors} visible floor${observation.visible_floors === 1 ? '' : 's'}`}
                  {' - '}{observation.floor_confidence == null
                    ? 'confidence Not available'
                    : `${Math.round(observation.floor_confidence * 100)}% floor confidence`}
                </small>
              </button>
            ))}
          </div>
        </section>
      )}

      {visibleUrbanQuery && visibleUrbanQuery.gap_locations.length > 0 && (
        <section className="mock-results urban-query-results">
          <header>
            <strong>Saved-evidence gaps</strong>
            <span>{visibleUrbanQuery.gap_locations.length} sampled locations</span>
          </header>
          <p>No saved detection was found within the requested interval. This does not confirm that the physical asset is absent.</p>
        </section>
      )}

      {resolution?.status === 'ambiguous' && resolution.candidates.length > 0 && (
        <div className="ambiguity-list">
          {resolution.candidates.map((candidate, index) => (
            <div key={`${candidate.display_name}-${index}`}>
              <strong>{candidate.display_name}</strong>
              <small>Road IDs: {candidate.road_ids.join(', ')}</small>
            </div>
          ))}
        </div>
      )}

      {(analysisStreet || currentLocation) && (
        <div className="resolved-street-card">
          <span>{analysisStreet ? 'Analysis street' : 'Current location'}</span>
          <div className="resolved-street-card__title-row">
            <strong>{analysisStreet?.display_name || activeAddress?.street_name || 'Unnamed road'}</strong>
            <div className="resolved-street-card__coordinate">
              <span>{analysisStreet && analysisStreetViewLocation
                ? 'Current Street View location'
                : 'Centroid'}</span>
              <b>{analysisStreet
                ? analysisStreetViewLocation
                  ? `${analysisStreetViewLocation.lat.toFixed(6)}, ${analysisStreetViewLocation.lng.toFixed(6)}`
                  : `${analysisStreet.center.lat.toFixed(6)}, ${analysisStreet.center.lng.toFixed(6)}`
                : currentLocation
                  ? `${currentLocation.position.lat.toFixed(6)}, ${currentLocation.position.lng.toFixed(6)}`
                  : 'Unavailable'}</b>
            </div>
          </div>
          {analysisStreet && (
            <small>{analysisStreet.road_ids.length} connected road segment(s)</small>
          )}
          <dl>
            <div><dt>Village / Locality</dt><dd>{activeAddress?.locality || 'Unavailable'}</dd></div>
            <div><dt>Taluk</dt><dd>{activeAddress?.taluk || 'Unavailable'}</dd></div>
            <div><dt>District</dt><dd>{activeAddress?.district || 'Unavailable'}</dd></div>
            {analysisStreet && displayedPreparation && (
              <div>
                <dt>Street View locations</dt>
                <dd>{displayedPreparation.unique_panorama_count}</dd>
              </div>
            )}
          </dl>
          {currentLocation && (
            <button
              className="current-location-analysis-button"
              disabled={currentAnalysisPending}
              onClick={() => void analyzeCurrentLocation()}
              type="button"
            >
              {currentAnalysisPending ? 'Preparing...' : 'Do Analysis'}
            </button>
          )}
        </div>
      )}

      {analysisStreet && analytics && analyticsStreetId === analysisStreet.street_id && (
        <section className="working-dashboard">
          <header><strong>{dashboardTitle}</strong><small>Current Analysis Street</small></header>
          <div className="working-kpis">
            <div><span>Assets</span><b>{analytics.kpis.asset_count}</b></div>
            <div><span>Buildings</span><b>{analytics.kpis.building_count}</b></div>
            <div><span>Commercial</span><b>{analytics.kpis.commercial_building_count}</b></div>
            <div><span>Matched</span><b>{analytics.kpis.matched_building_count}</b></div>
            <div><span>Unmatched</span><b>{analytics.kpis.unmatched_building_count}</b></div>
            <div><span>Priority matches</span><b>{analytics.kpis.task_five_count}</b></div>
          </div>
          <div className="dashboard-filters" aria-label="Dashboard filters">
            {(['all', 'matched', 'unmatched', 'task5'] as DashboardFilter[]).map((filter) => (
              <button
                aria-pressed={dashboardFilter === filter}
                className={dashboardFilter === filter ? 'is-active' : ''}
                key={filter}
                onClick={() => setDashboardFilter(filter)}
                type="button"
              >
                {filter === 'task5' ? 'Commercial >2 floors unmatched' : titleCase(filter)}
              </button>
            ))}
          </div>
          <p className="dashboard-filter-count">{filteredDashboardObservations.length} record(s) in filter</p>
          <div className="street-bar-chart" aria-label="Unmatched buildings by street">
            <strong>Unmatched buildings by street</strong>
            {analytics.by_street.map((street) => (
              <button key={street.street_id} onClick={() => focusAnalyticsStreet(street.street_id)} type="button">
                <span>{street.street_name}</span>
                <i style={{ width: `${Math.max(8, street.unmatched_building_count / maxStreetValue * 100)}%` }} />
                <b>{street.unmatched_building_count}</b>
              </button>
            ))}
          </div>
        </section>
      )}

      {activeObservations.length > 0 && (
        <section className="mock-results">
          <header><strong>Query results</strong><span>{activeObservations.length} observation(s)</span></header>
          <div>
            {activeObservations.map((observation) => (
              <button
                className={selectedObservation?.observation_id === observation.observation_id ? 'is-active' : ''}
                key={observation.observation_id}
                onClick={() => setSelectedObservation(observation)}
                type="button"
              >
                <strong>{titleCase(observation.object_type)}</strong>
                <small>{Math.round(observation.confidence * 100)}% · {titleCase(observation.review_status)}</small>
              </button>
            ))}
          </div>
        </section>
      )}

      {analysisStreet && selectedObservation?.street_id === analysisStreet.street_id && (
        <section className="evidence-review-panel">
          <header><strong>Evidence &amp; Human Review</strong></header>
          <dl>
            <div><dt>Object</dt><dd>{titleCase(selectedObservation.object_type)}</dd></div>
            <div><dt>Street</dt><dd>{selectedObservation.street_name}</dd></div>
            <div><dt>Road ID</dt><dd>{selectedObservation.road_id}</dd></div>
            <div><dt>Panorama</dt><dd>{selectedObservation.panorama_id ?? 'Unavailable'}</dd></div>
            <div><dt>Imagery</dt><dd>{selectedObservation.imagery_date ?? 'Unknown'}</dd></div>
            <div><dt>Confidence</dt><dd>{Math.round(selectedObservation.confidence * 100)}%</dd></div>
            <div><dt>Usage</dt><dd>{titleCase(selectedObservation.attributes.building_usage ?? 'not applicable')}</dd></div>
            <div><dt>Visible floors</dt><dd>{selectedObservation.attributes.visible_floors ?? '—'}</dd></div>
            <div><dt>OCR</dt><dd>{selectedObservation.attributes.ocr_text ?? '—'}</dd></div>
            <div><dt>Property match</dt><dd>{titleCase(selectedObservation.attributes.match_status ?? 'not applicable')}</dd></div>
            <div><dt>Review</dt><dd>{titleCase(selectedObservation.review_status)}</dd></div>
          </dl>
          <div className="review-actions">
            <button onClick={() => reviewObservation('approved')} type="button">Approve</button>
            <button onClick={() => reviewObservation('rejected')} type="button">Reject</button>
            <button onClick={() => reviewObservation('needs_review')} type="button">Needs review</button>
            <button onClick={() => reviewObservation('pending_review')} type="button">Reopen</button>
          </div>
        </section>
      )}
    </section>
  )
}

export default PreAiWorkspace
