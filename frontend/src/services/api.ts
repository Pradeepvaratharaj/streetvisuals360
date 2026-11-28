const API_BASE_URL = import.meta.env.VITE_API_BASE_URL
  ?? (import.meta.env.PROD ? '/api' : 'http://localhost:8000')
let analysisCsrfToken: string | null = null
let analysisSessionRequest: Promise<string> | null = null
let analysisSessionRenewal: Promise<string> | null = null
let analysisSessionGeneration = 0

export type UrbanVisualCategory =
  | 'road'
  | 'road-condition'
  | 'accessibility'
  | 'gap-analysis'
  | 'infrastructure-condition'
  | 'maintenance'
export type UrbanGapAsset =
  | 'road_sign'
  | 'electric_pole'
  | 'street_light'
  | 'transformer'
  | 'dustbin'
  | 'street_board'
  | 'tree'
export type UrbanVisualMaintenanceStatus = 'open' | 'in_progress' | 'rectified'
export type UrbanVisualFinding = {
  observation_id: number
  run_id?: number
  category:
    | 'road_condition'
    | 'road_features'
    | 'accessibility'
    | 'infrastructure_gap'
    | 'infrastructure_condition'
  feature: string
  status: 'visible' | 'damaged' | 'maintenance_required' | 'suggestion' | 'not_visible'
  description: string
  recommendation: string
  confidence: number
  bbox_1000: number[]
  maintenance_status?: UrbanVisualMaintenanceStatus
  maintenance_notes?: string
  maintenance_updated_at?: string | null
}
export type UrbanVisualView = {
  job_id: number
  road_id: number | null
  street_name: string | null
  panorama_id: string
  heading: number
  pitch: number
  field_of_view: number
  latitude: number
  longitude: number
  image_width: number
  image_height: number
  rejected_findings_count: number
  road_assessment_rejected: boolean
  road: {
    status: 'good' | 'damaged' | 'unknown'
    material: string
    evidence: string
  }
  findings: UrbanVisualFinding[]
}
export type UrbanVisualResults = { run_id: number | null; views: UrbanVisualView[] }

export async function fetchUrbanVisualResults(signal?: AbortSignal): Promise<UrbanVisualResults> {
  const response = await fetch(`${API_BASE_URL}/intelligence/urban-analysis/observations`, { signal })
  if (!response.ok) throw new Error('Urban analysis observations could not be loaded.')
  return response.json() as Promise<UrbanVisualResults>
}

export type PublicServiceType =
  | 'government_building'
  | 'bus_stop'
  | 'police_station'
  | 'fire_station'
  | 'post_office'
  | 'healthcare'
  | 'education'
  | 'library'
  | 'community_service'
  | 'other'

export type PublicServiceFeature = {
  type: 'Feature'
  id: string
  geometry: { type: 'Point'; coordinates: [number, number] }
  properties: {
    name: string | null
    service_type: PublicServiceType
    amenity: string | null
    government: string | null
    operator: string | null
    operator_type: string | null
    ownership: string | null
    address: string | null
    phone: string | null
    website: string | null
    opening_hours: string | null
    wheelchair: string | null
    route_ref: string | null
    shelter: string | null
    osm_element_type: 'node' | 'way' | 'relation'
    osm_element_id: number
    source: 'OpenStreetMap'
    source_url: string
    provenance: 'INDEPENDENT_REFERENCE'
  }
}

export type PublicServiceCollection = {
  type: 'FeatureCollection'
  features: PublicServiceFeature[]
  scope?: 'bbox' | 'coimbatore_city'
  scope_name?: string
  source?: 'OpenStreetMap contributors'
  license?: 'ODbL'
  coverage_notice?: string
}

/** Fetch OpenStreetMap public-service reference points within a bounding box. */
export async function fetchPublicServices(
  min_lat: number,
  min_lon: number,
  max_lat: number,
  max_lon: number,
  signal?: AbortSignal,
): Promise<PublicServiceCollection> {
  const response = await fetch(
    `${API_BASE_URL}/public-services?min_lat=${min_lat}&min_lon=${min_lon}&max_lat=${max_lat}&max_lon=${max_lon}`,
    { signal },
  )
  if (!response.ok) throw new Error('Public services data could not be loaded.')
  return response.json() as Promise<PublicServiceCollection>
}

/** Fetch community-mapped public-service references within the Coimbatore city extent. */
export async function fetchCoimbatoreCityPublicServices(
  signal?: AbortSignal,
): Promise<PublicServiceCollection> {
  const response = await fetch(
    `${API_BASE_URL}/public-services?scope=coimbatore_city`,
    { signal },
  )
  if (!response.ok) throw new Error('Coimbatore city public services data could not be loaded.')
  return response.json() as Promise<PublicServiceCollection>
}

export async function updateUrbanVisualMaintenance(
  runId: number,
  observationId: number,
  status: UrbanVisualMaintenanceStatus,
  notes: string,
): Promise<{
  observation_id: number
  maintenance_status: UrbanVisualMaintenanceStatus
  maintenance_notes: string
  maintenance_updated_at: string
}> {
  const request = async (csrfToken: string) => fetch(
    `${API_BASE_URL}/intelligence/urban-analysis/runs/${runId}/observations/${observationId}/maintenance`,
    {
      method: 'PATCH',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'X-SV360-CSRF-Token': csrfToken,
      },
      body: JSON.stringify({ status, notes }),
    },
  )
  let response = await request(await ensureAnalysisSession())
  if (response.status === 401 || response.status === 403) {
    response = await request(await ensureAnalysisSession(true))
  }
  return batchResponse(response)
}

async function requestAnalysisSession(generation: number): Promise<string> {
  const response = await fetch(`${API_BASE_URL}/auth/analysis/session`, {
    method: 'POST',
    credentials: 'include',
  })
  const session = await batchResponse<{
    authenticated: true
    csrf_token: string
    expires_at: number
    user_id: string
  }>(response)
  if (generation === analysisSessionGeneration) {
    analysisCsrfToken = session.csrf_token
  }
  return session.csrf_token
}

async function ensureAnalysisSession(forceRenewal = false): Promise<string> {
  if (forceRenewal) {
    if (analysisSessionRenewal) return analysisSessionRenewal
    analysisSessionGeneration += 1
    analysisCsrfToken = null
    analysisSessionRequest = null
    const generation = analysisSessionGeneration
    const renewal = requestAnalysisSession(generation)
    analysisSessionRenewal = renewal
    try {
      return await renewal
    } finally {
      if (analysisSessionRenewal === renewal) analysisSessionRenewal = null
    }
  }
  if (analysisSessionRenewal) return analysisSessionRenewal
  if (analysisCsrfToken) return analysisCsrfToken
  if (!analysisSessionRequest) {
    const request = requestAnalysisSession(analysisSessionGeneration)
    analysisSessionRequest = request
    void request.then(
      () => {
        if (analysisSessionRequest === request) analysisSessionRequest = null
      },
      () => {
        if (analysisSessionRequest === request) analysisSessionRequest = null
      },
    )
  }
  return analysisSessionRequest
}

export async function synthesizeVoice(
  text: string,
  language: 'en' | 'ta',
  signal?: AbortSignal,
): Promise<{
  success: boolean
  audio_base64: string | null
  provider: string | null
  error: string | null
}> {
  const request = (csrfToken: string) => fetch(`${API_BASE_URL}/api/v1/voice/synthesize`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-SV360-CSRF-Token': csrfToken,
    },
    body: JSON.stringify({ text, language }),
    signal,
  })
  let response = await request(await ensureAnalysisSession())
  if (response.status === 401 || response.status === 403) {
    response = await request(await ensureAnalysisSession(true))
  }
  if (!response.ok) {
    let detail = 'Server speech is unavailable.'
    try {
      const payload = await response.json() as { detail?: string }
      if (payload.detail) detail = payload.detail
    } catch {
      // Keep the safe generic message when the server does not return JSON.
    }
    throw new Error(detail)
  }
  return response.json()
}

async function fetchWithAnalysisSession(
  url: string,
  signal?: AbortSignal,
): Promise<Response> {
  await ensureAnalysisSession()
  const request = () => fetch(url, { credentials: 'include', signal })
  let response = await request()
  if (response.status === 401) {
    await ensureAnalysisSession(true)
    response = await request()
  }
  return response
}

export type StudyAreaProperties = {
  townname: string
  ward_lgd_name: string
  state: string
  zone: string
  data_source: 'FARMWISEAI_PROVIDED'
}

export type StudyAreaCollection = {
  type: 'FeatureCollection'
  features: Array<{
    type: 'Feature'
    id?: number
    geometry: {
      type: 'MultiPolygon'
      coordinates: number[][][][]
    }
    properties: StudyAreaProperties
  }>
}

export type SecondaryStudyAreaProperties = Omit<StudyAreaProperties, 'data_source'> & {
  ward_name: string
  boundary_role: 'secondary'
  boundary_kind?: 'custom_study_area'
  official_ward?: string
  approximate?: boolean
  data_source: 'CUSTOM_THIRUPARANKUNDRAM_STUDY_AREA_2026'
}

export type SecondaryStudyAreaCollection = {
  type: 'FeatureCollection'
  features: Array<{
    type: 'Feature'
    id?: string
    geometry: {
      type: 'MultiPolygon'
      coordinates: number[][][][]
    }
    properties: SecondaryStudyAreaProperties
  }>
}

export type RoadProperties = {
  id: number
  source_id: string
  street_name: string | null
  road_type: string
  length_m: number
  selected_for_analysis: boolean
  area_character: 'residential' | 'commercial' | 'mixed' | 'unknown'
  streetview_status: 'unchecked' | 'available' | 'partial' | 'unavailable' | 'error'
  analysis_status: 'not_started' | 'pending' | 'completed' | 'failed'
  data_source: 'INDEPENDENT_REFERENCE'
  source_name: 'OpenStreetMap'
}

export type RoadFeature = {
  type: 'Feature'
  id: number
  geometry: {
    type: 'MultiLineString'
    coordinates: number[][][]
  }
  properties: RoadProperties
}

export type RoadReportLabel = {
  road_id: number
  street_name: string | null
  locality: string | null
}

export type RoadReportData = {
  labels: RoadReportLabel[]
  solar_counts: Array<{ road_id: number; solar_potential_buildings: number }>
}

export type RoadCollection = {
  type: 'FeatureCollection'
  features: RoadFeature[]
}

export type StreetViewCoverageCollection = {
  type: 'FeatureCollection'
  features: Array<{
    type: 'Feature'
    id: number
    geometry: { type: 'LineString'; coordinates: number[][] } | { type: 'MultiLineString'; coordinates: number[][][] }
    properties: {
      road_id: number
      availability: 'available' | 'unavailable'
      length_m: number
      logical_street_number: number | null
      selected_for_analysis: boolean
      panorama_id: string | null
      panorama_latitude: number | null
      panorama_longitude: number | null
      imagery_date: string | null
      checked_at: string | null
      panorama_road_distance_m: number | null
    }
  }>
}

export type CorridorCollection = {
  type: 'FeatureCollection'
  features: Array<{
    type: 'Feature'
    id: number
    geometry: { type: 'MultiPolygon'; coordinates: number[][][][] }
    properties: {
      corridor_id: string
      street_name: string | null
      logical_street_id: string
      display_name: string
      corridor_type: 'street' | 'road' | 'neutral'
      name_source: 'osm' | 'google_geocoding' | 'unresolved'
      naming_confidence: number
      review_required: boolean
      verified_length_m: number
      maximum_continuous_verified_length_m: number
      total_original_length_m: number
      coverage_status: 'verified' | 'partial'
      road_ids: number[]
      verified_coverage_geometry: {
        type: 'MultiLineString'
        coordinates: number[][][]
      }
      label_position: { lat: number; lng: number }
    }
  }>
}

export type RoadSummary = {
  selected_streets: number
  total_length_m: number
  total_length_km: number
  minimum_target_km: number
  coverage_target_met: boolean
  selected_length_km: number
  total_road_count: number
  total_road_length_km: number
  streetview_available_length_km: number
  streetview_unavailable_length_km: number
  streetview_partial_length_km: number
  streetview_unchecked_length_km: number
  streetview_error_length_km: number
  streetview_available_percentage: number
  streetview_unavailable_percentage: number
  streetview_partial_percentage: number
  streetview_unchecked_percentage: number
  streetview_error_percentage: number
  checked_road_count: number
  unchecked_road_count: number
  verified_road_count: number
  error_road_count: number
  selected_named_corridor_count: number
  selected_unnamed_segment_count: number
  selected_unnamed_corridor_count: number
  selected_logical_corridor_count: number
  coverage_method: string
}

export type StreetRangeDomain = 'urban' | 'building'

export type StreetRangeAnalysisResult = {
  domain: StreetRangeDomain
  asset_counts: Record<string, number>
  total_assets: number
  road_ids: number[]
  street_names: string[]
  asset_corridor_m: number
  route_coordinates: Array<{ latitude: number; longitude: number }>
  snapped_start: { latitude: number; longitude: number }
  snapped_end: { latitude: number; longitude: number }
  route_length_m: number
  route_source: 'street_view_coverage' | 'road_network_fallback'
  building_observation_ids: number[]
}

export type StreetViewSample = {
  sample_index: number
  latitude: number
  longitude: number
  panorama_id?: string | null
  panorama_latitude?: number | null
  panorama_longitude?: number | null
  imagery_date?: string | null
  availability: 'available' | 'unavailable' | 'error'
  status_detail: string
  checked_at?: string
}

export type RoadStreetViewResult = {
  road_id: number
  streetview_status: RoadProperties['streetview_status']
  sample_count: number
  metadata_requests?: number
  cached_sample_count: number
  available_sample_count: number
  unavailable_sample_count: number
  error_sample_count: number
  unique_panorama_count: number
  panorama_ids: string[]
  checked_at?: string | null
  samples: StreetViewSample[]
  coverage_note: string
}

export type ClickedStreetViewResult = {
  road_id: number
  clicked_latitude: number
  clicked_longitude: number
  cached: boolean
  cache_distance_m: number
  metadata_requests: number
  availability: 'available' | 'unavailable' | 'error'
  status_detail: string
  panorama_id?: string | null
  panorama_latitude?: number | null
  panorama_longitude?: number | null
  imagery_date?: string | null
  panorama_road_distance_m?: number | null
  panorama_click_distance_m?: number | null
  checked_at: string | null
}

export type StreetViewSummary = {
  total_road_segments: number
  selected_segments: number
  total_road_length_km: number
  selected_length_km: number
  streetview_unchecked: number
  streetview_available: number
  streetview_partial: number
  streetview_unavailable: number
  streetview_errors: number
  stored_samples: number
  unique_panoramas: number
}

export type ResolvedStreet = {
  street_id: string
  display_name: string
  normalized_name: string
  entity_type: 'street' | 'road' | 'place'
  source: 'osm' | 'google_geocoding'
  provider_place_id: string | null
  resolution_confidence: number
  metadata: Record<string, unknown>
  road_ids: number[]
  geometry: {
    type: 'LineString' | 'MultiLineString'
    coordinates: number[][] | number[][][]
  }
  bounds: { south: number; west: number; north: number; east: number }
  center: { lat: number; lng: number }
  within_study_area: boolean
}

export type LocationAddress = {
  street_name: string
  locality: string | null
  taluk: string | null
  district: string | null
  formatted_address: string | null
}

export type CurrentLocationContext = {
  road_id: number
  position: { lat: number; lng: number }
  address: LocationAddress
}

export type LocationResolution = {
  status: 'resolved' | 'ambiguous' | 'unresolved' | 'outside_study_area' | 'no_road_match' | 'api_error'
  query: string
  cached: boolean
  google_requests: number
  street: ResolvedStreet | null
  candidates: Array<{
    street_id?: string
    display_name: string
    road_ids: number[]
    bounds: ResolvedStreet['bounds']
    center: ResolvedStreet['center']
    source: string
  }>
  error_code: string | null
}

export type StreetViewAnalysisLocation = {
  checkpoint_id: string
  road_id: number
  checkpoint: { latitude: number; longitude: number }
  panorama_id: string | null
  panorama_coordinates: { latitude: number; longitude: number } | null
  imagery_date: string | null
  validation_state: 'available' | 'unavailable' | 'unresolved'
  heading: number | null
  panorama_road_distance_m: number | null
}

export type StreetPreparation = {
  street_id: string
  display_name: string
  road_ids: number[]
  geometry: ResolvedStreet['geometry']
  bounds: ResolvedStreet['bounds']
  spacing_m: number
  expected_checkpoint_count: number
  cached_checkpoint_count: number
  available_checkpoint_count: number
  unavailable_checkpoint_count: number
  unresolved_cached_checkpoint_count: number
  new_metadata_requests_required: number
  metadata_requests_made: number
  unique_panorama_count: number
  analysis_locations: StreetViewAnalysisLocation[]
  checkpoint_evidence: StreetViewAnalysisLocation[]
  status: 'ready' | 'no_street_view'
  note: string
}

export type MockReviewStatus = 'pending_review' | 'approved' | 'rejected' | 'needs_review'

export type PreAiObservation = {
  observation_id: string
  data_source: 'MOCK_PRE_AI'
  is_mock: true
  street_id: string
  street_name: string
  road_id: number
  checkpoint_id: string | null
  panorama_id: string | null
  latitude: number
  longitude: number
  imagery_date: string | null
  evidence_reference: string | null
  category: 'asset' | 'building'
  object_type: string
  attributes: {
    asset_type?: string
    condition?: string
    building_usage?: string
    visible_floors?: number
    building_type?: string
    ocr_text?: string | null
    match_status?: string
  }
  confidence: number
  analysis_timestamp: string
  model_provider: 'mock'
  model_name: string
  model_version: string
  review_status: MockReviewStatus
  reviewer_notes: string | null
}

export type StructuredPreAiQuery = {
  raw_query: string
  valid: boolean
  errors: string[]
  domain: 'location' | 'urban_intelligence' | 'building_property' | 'satellite_intelligence'
  intent: string
  entity: string | null
  location_text: string | null
  uses_current_location: boolean
  usage: string | null
  min_visible_floors: number | null
  match_status: string | null
  max_confidence: number | null
}

export type RoutedPreAiQuery = {
  status: string
  structured_query: StructuredPreAiQuery
  resolution: LocationResolution | null
  streetview_preparation: StreetPreparation | null
  observations: PreAiObservation[]
  result_count: number
  message: string
  data_source?: 'MOCK_PRE_AI'
  is_mock?: true
}

export type MockAnalytics = {
  data_source: 'MOCK_PRE_AI'
  is_mock: true
  kpis: {
    observation_count: number
    asset_count: number
    building_count: number
    commercial_building_count: number
    matched_building_count: number
    unmatched_building_count: number
    task_five_count: number
    review_count: number
  }
  by_street: Array<{
    street_id: string
    street_name: string
    bounds: ResolvedStreet['bounds']
    center: ResolvedStreet['center']
    asset_count: number
    building_count: number
    unmatched_building_count: number
    task_five_count: number
  }>
  observations: PreAiObservation[]
}

export type UrbanAssetType =
  | 'road_sign'
  | 'electric_pole'
  | 'street_light'
  | 'transformer'
  | 'dustbin'
  | 'street_board'
  | 'tree'
  | 'government_building'

export type UrbanAssetModelProvider = 'ultralytics' | 'amazon-bedrock'
export type UrbanAssetModelView = UrbanAssetModelProvider | 'all'

export type SavedObservationReviewStatus =
  | 'pending'
  | 'auto_verified'
  | 'needs_review'
  | 'human_verified'
  | 'human_rejected'

export type InventoryGeometry = {
  type: string
  coordinates?: unknown
  geometries?: unknown[]
}

export type UrbanAssetModelReference = {
  model_id: number
  model_name: string
  model_version: string
  provider: string
  model_type: string
}

export type UrbanAssetPanoramaReference = {
  evidence_id: number
  panorama_id: string
  checkpoint_sample_id: number | null
  streetview_location_cache_id: number | null
  camera_location: InventoryGeometry | null
  heading: number | null
  pitch: number | null
  field_of_view: number | null
  bounding_region: Record<string, unknown> | null
}

export type UrbanAssetInventoryItem = {
  observation_id: number
  asset_type: UrbanAssetType
  confidence: number
  street_id: string | null
  street_name: string | null
  road_id: number | null
  observation_location: InventoryGeometry
  asset_location: InventoryGeometry | null
  location_role: 'observation' | 'camera_observation'
  model: UrbanAssetModelReference
  review_status: SavedObservationReviewStatus
  analysis_timestamp: string
  panorama: UrbanAssetPanoramaReference | null
}

export type UrbanAssetCategoryCounts = Record<UrbanAssetType, number>

export type UrbanAssetInventoryList = {
  data_source: 'SAVED_AI_OBSERVATIONS'
  is_mock: false
  inference_triggered: false
  total: number
  limit: number
  offset: number
  observations: UrbanAssetInventoryItem[]
}

export type UrbanAssetInventoryCounts = {
  data_source: 'SAVED_AI_OBSERVATIONS'
  is_mock: false
  inference_triggered: false
  total: number
  counts: UrbanAssetCategoryCounts
}

export type UrbanAssetQueryResponse = {
  status: 'success' | 'no_observations' | 'unsupported_query' | 'domain_unavailable'
    | 'property_records_unavailable' | 'confirmation_required'
  domain: 'urban' | 'building' | 'combined' | 'satellite' | 'other'
  structured_query: {
    domain: 'urban' | 'building' | 'combined' | 'satellite' | 'other'
    operation: 'show' | 'count' | 'gap' | 'review_queue' | 'analyze'
    asset_type: UrbanAssetType | 'all' | 'unknown'
    building_use: 'all' | 'commercial' | 'residential' | 'mixed_use' | 'unknown'
    minimum_visible_floors: number
    maximum_floor_confidence: number
    property_match_status: 'any' | 'matched' | 'unmatched'
    interval_m: number
    search_terms: string[]
  }
  data_source: 'SAVED_AI_OBSERVATIONS'
  is_mock: false
  result_count: number
  returned_count: number
  truncated: boolean
  observations: UrbanAssetInventoryItem[]
  building_observations: BuildingObservation[]
  building_footprints?: {
    type: 'FeatureCollection'
    features: NonNullable<AssistantSpatialAnalysis['geojson']>['features']
  }
  unique_building_count?: number
  review_queue: BuildingObservation[]
  gap_locations: Array<{
    road_id: number
    sample_index: number
    interval_m: number
    location: InventoryGeometry
  }>
  property_records_available: boolean
  requires_confirmation: boolean
  inference_triggered: false
  message: string
}

export type UrbanAssetEvidenceReference = {
  evidence_id: number
  source_type: 'streetview' | 'satellite' | 'other'
  checkpoint_sample_id: number | null
  streetview_location_cache_id: number | null
  panorama_id: string | null
  camera_location: InventoryGeometry | null
  heading: number | null
  pitch: number | null
  field_of_view: number | null
  bounding_region: Record<string, unknown> | null
  source_metadata: Record<string, unknown>
  created_at: string
}

export type UrbanAssetInventoryDetail = UrbanAssetInventoryItem & {
  asset_subtype: string | null
  condition: string | null
  condition_confidence: number | null
  attributes: Record<string, unknown>
  observation_metadata: Record<string, unknown>
  run: {
    run_id: number
    status: string
    target_type: string
    target_street_id: string | null
    target_road_id: number | null
    target_reference: string | null
    started_at: string | null
    completed_at: string | null
    created_at: string
  }
  evidence: UrbanAssetEvidenceReference[]
}

export type BuildingObservation = {
  observation_id: number
  run_id: number
  street_id: string
  road_id: number
  building_use: string
  confidence: number
  review_status: SavedObservationReviewStatus
  analysis_timestamp: string
  observation_location: InventoryGeometry
  visible_floors: number | null
  commercial_activity: string | null
  building_condition: string | null
  frontage_type: string | null
  use_confidence: number | null
  floor_confidence: number | null
  condition_confidence: number | null
  attributes: Record<string, unknown>
  observation_metadata: Record<string, unknown>
  model: UrbanAssetModelReference
  panorama: UrbanAssetPanoramaReference | null
  run_status: string
  run_target_reference: string | null
}

export type BuildingObservationList = {
  data_source: 'SAVED_AI_OBSERVATIONS'
  is_mock: false
  inference_triggered: false
  total: number
  limit: number
  offset: number
  observations: BuildingObservation[]
}

export type SolarPotentialBuilding = {
  id: string
  latitude: number
  longitude: number
  building_type: 'residential' | 'commercial' | 'unknown'
  panels_count: number
  estimated_capacity_kw: number
  estimated_monthly_generation_kwh: number
  imagery_quality: string
  solar_status: 'potential'
  roof_segment_count: number
  roof_area_m2: number
  roof_segments: Array<{
    segment_index: number
    area_m2: number
    pitch_degrees?: number
    azimuth_degrees?: number
    height_at_center_m?: number
    center?: { latitude: number; longitude: number }
  }>
}

export type SolarPotentialMapBuilding = {
  id: string
  latitude: number
  longitude: number
  building_type: 'residential' | 'commercial' | 'unknown'
  analysis_status: 'modeled' | 'unavailable' | 'api_error'
  panels_count: number | null
  estimated_capacity_kw: number | null
  estimated_bimonthly_generation_units: number | null
  imagery_quality: string
  roof_segment_count: number
  roof_area_m2: number
  estimated_bimonthly_bill_savings_min_inr: number | null
  estimated_bimonthly_bill_savings_max_inr: number | null
  tariff_min_inr_per_kwh: number | null
  tariff_max_inr_per_kwh: number | null
  tariff_reference: string | null
}

export type SolarPotentialScan = {
  scan_id: string
  status: 'queued' | 'loading_footprints' | 'running' | 'completed' | 'failed'
  available_buildings: number
  total_buildings: number
  completed_buildings: number
  potential_buildings: number
  unavailable_buildings: number
  failed_buildings: number
  failure_reasons: Record<string, number>
  error: string | null
  buildings: SolarPotentialBuilding[]
  attribution: string
}

export type UrbanAssetInventoryFilters = {
  verifiedUnique?: boolean
  runId?: number
  modelProvider?: UrbanAssetModelProvider
  includeArchivedYolo?: boolean
  assetType?: UrbanAssetType
  streetId?: string
  roadId?: number
  roadIds?: number[]
  bounds?: { west: number; south: number; east: number; north: number }
  reviewStatus?: SavedObservationReviewStatus
  limit?: number
  offset?: number
  includeTotal?: boolean
}

export type UrbanAssetBatchStatus =
  | 'pending'
  | 'running'
  | 'completed'
  | 'partial'
  | 'failed'

export type UrbanAssetBatchFailure = {
  job_id: number
  panorama_id: string
  view_identifier: string
  status: 'failed' | 'skipped'
  reason_code: string
}

export type UrbanAssetBatchProgress = {
  run_id: number
  street_id: string
  street_name: string
  status: UrbanAssetBatchStatus
  total_viewpoints: number
  pending_viewpoints: number
  running_viewpoints: number
  completed_viewpoints: number
  failed_viewpoints: number
  skipped_viewpoints: number
  processed_viewpoints: number
  raw_detection_count: number
  raw_detection_counts_by_class: Partial<UrbanAssetCategoryCounts>
  raw_detection_counts_by_model: Record<string, Partial<UrbanAssetCategoryCounts>>
  verified_unique_asset_count: number
  verified_unique_asset_counts_by_class: Partial<UrbanAssetCategoryCounts>
  unique_asset_count_basis: 'human_verified_canonical_objects'
  duplicate_handling: 'conservative_no_cross_view_assumption'
  failures: UrbanAssetBatchFailure[]
  processing_metadata: Record<string, unknown>
  created_at: string
  started_at: string | null
  completed_at: string | null
}

export type UrbanAssetBatchScheduleResponse = UrbanAssetBatchProgress & {
  created: boolean
  unique_panoramas: number
  scheduled_viewpoints: number
  excluded_outside_authorized_scope: number
}

export type BuildingStreetBatchProgress = {
  run_id: number
  street_id: string
  street_name: string
  status: UrbanAssetBatchStatus
  total_viewpoints: number
  pending_viewpoints: number
  running_viewpoints: number
  completed_viewpoints: number
  failed_viewpoints: number
  skipped_viewpoints: number
  processed_viewpoints: number
  building_observation_count: number
  observation_counts_by_use: Record<string, number>
  observation_counts_by_model: Record<string, Record<string, number>>
  failures: UrbanAssetBatchFailure[]
  processing_metadata: Record<string, unknown>
  created_at: string
  started_at: string | null
  completed_at: string | null
}

export type BuildingStreetBatchScheduleResponse = BuildingStreetBatchProgress & {
  created: boolean
  unique_panoramas: number
  scheduled_viewpoints: number
  excluded_outside_authorized_scope: number
}

export class BatchAnalysisApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'BatchAnalysisApiError'
    this.status = status
  }
}

async function batchResponse<T>(response: Response): Promise<T> {
  if (response.ok) return response.json() as Promise<T>
  let detail = ''
  try {
    const payload = await response.json() as { detail?: unknown }
    if (typeof payload.detail === 'string') detail = payload.detail
  } catch {
    // Preserve the status-based fallback when the server does not return JSON.
  }
  const fallback = response.status === 401 || response.status === 403
    ? 'Asset analysis access is not authorized.'
    : response.status === 409
      ? 'The authorized imagery quota is exhausted or this batch conflicts with an existing request.'
      : response.status === 503
        ? 'Asset analysis is unavailable. Live imagery retrieval may be disabled or inference may not be configured.'
        : 'Asset analysis request failed.'
  throw new BatchAnalysisApiError(response.status, detail || fallback)
}

function isStudyAreaCollection(value: unknown): value is StudyAreaCollection {
  if (!value || typeof value !== 'object') return false

  const collection = value as Partial<StudyAreaCollection>
  return (
    collection.type === 'FeatureCollection' &&
    Array.isArray(collection.features) &&
    collection.features.every(
      (feature) =>
        feature.type === 'Feature' &&
        feature.geometry?.type === 'MultiPolygon' &&
        Array.isArray(feature.geometry.coordinates) &&
        feature.properties?.data_source === 'FARMWISEAI_PROVIDED',
    )
  )
}

export async function fetchStudyArea(signal: AbortSignal): Promise<StudyAreaCollection> {
  const response = await fetch(`${API_BASE_URL}/study-area`, {
    headers: { Accept: 'application/geo+json, application/json' },
    signal,
  })

  if (!response.ok) {
    throw new Error('Study-area request failed')
  }

  const data: unknown = await response.json()
  if (!isStudyAreaCollection(data)) {
    throw new Error('Study-area response is not valid GeoJSON')
  }

  return data
}

function isSecondaryStudyAreaCollection(value: unknown): value is SecondaryStudyAreaCollection {
  if (!value || typeof value !== 'object') return false
  const collection = value as Partial<SecondaryStudyAreaCollection>
  return collection.type === 'FeatureCollection' &&
    Array.isArray(collection.features) &&
    collection.features.every((feature) =>
      feature.type === 'Feature' &&
      feature.geometry?.type === 'MultiPolygon' &&
      Array.isArray(feature.geometry.coordinates) &&
      feature.properties?.boundary_role === 'secondary' &&
      feature.properties.data_source === 'CUSTOM_THIRUPARANKUNDRAM_STUDY_AREA_2026')
}

export async function fetchSecondaryStudyArea(
  signal: AbortSignal,
): Promise<SecondaryStudyAreaCollection> {
  const response = await fetch(`${API_BASE_URL}/study-area/secondary`, {
    headers: { Accept: 'application/geo+json, application/json' },
    signal,
  })
  if (!response.ok) throw new Error('Secondary study-area request failed')
  const data: unknown = await response.json()
  if (!isSecondaryStudyAreaCollection(data)) {
    throw new Error('Secondary study-area response is not valid GeoJSON')
  }
  return data
}

export async function startSolarPotentialScan(): Promise<SolarPotentialScan> {
  const startRequest = (csrfToken: string) => fetch(
    `${API_BASE_URL}/intelligence/satellite/solar-potential/scans`,
    {
      method: 'POST',
      credentials: 'include',
      headers: { 'X-SV360-CSRF-Token': csrfToken },
    },
  )
  let response = await startRequest(await ensureAnalysisSession())
  if (response.status === 401) {
    response = await startRequest(await ensureAnalysisSession(true))
  }
  return batchResponse<SolarPotentialScan>(response)
}

export async function fetchSolarPotentialScan(
  scanId: string,
  signal: AbortSignal,
): Promise<SolarPotentialScan> {
  const response = await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/satellite/solar-potential/scans/${encodeURIComponent(scanId)}`,
    signal,
  )
  return batchResponse<SolarPotentialScan>(response)
}

export type BuildingFootprintComparison = {
  open_buildings_total: number
  open_buildings_matched_to_osm: number
  open_buildings_not_in_osm: number
  osm_buildings_total: number
  osm_buildings_matched_to_open_buildings: number
  osm_buildings_not_in_open_buildings: number
  open_buildings_area_m2: number
  osm_buildings_area_m2: number
  match_rule: string
  osm_snapshot_at: string | null
  attribution: string
}

export async function fetchBuildingFootprintComparison(
  signal: AbortSignal,
): Promise<BuildingFootprintComparison> {
  const response = await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/satellite/building-footprints/comparison`,
    signal,
  )
  return batchResponse<BuildingFootprintComparison>(response)
}

export type BuildingUseClass = 'residential' | 'commercial' | 'mixed_use' | 'other' | 'unclassified'
export type AssistantBuildingUseClass = BuildingUseClass
  | 'industrial' | 'educational' | 'government' | 'institutional' | 'religious'

export type BuildingFootprintOverlay = {
  type: 'FeatureCollection'
  features: Array<{
    type: 'Feature'
    geometry: { type: 'Polygon' | 'MultiPolygon'; coordinates: unknown }
    properties: {
      source: 'open_buildings' | 'osm'
      footprint_id: string
      status: 'open_matched' | 'open_only' | 'osm_matched' | 'osm_only'
      area_m2: number | null
      confidence: number | null
    }
  }>
}

export async function fetchBuildingFootprintOverlay(
  signal: AbortSignal,
): Promise<BuildingFootprintOverlay> {
  const response = await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/satellite/building-footprints/overlay`,
    signal,
  )
  return batchResponse<BuildingFootprintOverlay>(response)
}

export type BuildingUseFootprintOverlay = {
  type: 'FeatureCollection'
  counts: Record<BuildingUseClass, number>
  features: Array<{
    type: 'Feature'
    geometry: { type: 'Polygon' | 'MultiPolygon'; coordinates: unknown }
    properties: {
      source: 'open_buildings'
      footprint_id: string
      use_class: BuildingUseClass
      building_subtype?: AssistantBuildingUseClass | null
      observations: number
      evidence_observation_id: number | null
      visible_floors: number | null
      floor_evidence_observation_id: number | null
      area_m2: number | null
      confidence: number | null
    }
  }>
}

export async function fetchBuildingUseFootprintOverlay(
  signal: AbortSignal,
): Promise<BuildingUseFootprintOverlay> {
  const response = await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/satellite/building-footprints/use-overlay`,
    signal,
  )
  return batchResponse<BuildingUseFootprintOverlay>(response)
}

export type RooftopShape = 'flat' | 'sloped' | 'complex' | 'unknown'
export type RooftopMaterial = 'concrete' | 'metal' | 'tile' | 'other' | 'unknown'
export type SolarObservationStatus = 'visible' | 'not_visible' | 'uncertain' | 'not_analyzed'
export type SatelliteReviewStatus = 'reviewed' | 'needs_review' | 'draft'

export type RooftopObservation = {
  id: number
  roof_shape: RooftopShape
  roof_material: RooftopMaterial
  review_status: SatelliteReviewStatus
  reviewer_id: string
  confidence: number | null
  notes: string | null
  observation_date: string
  created_at: string
  observation_source: 'human_review'
}

export type SolarObservation = {
  id: number
  solar_status: SolarObservationStatus
  approximate_panel_count: number | null
  approximate_coverage_percent: number | null
  review_status: SatelliteReviewStatus
  reviewer_id: string
  confidence: number | null
  notes: string | null
  observation_date: string
  imagery_acquisition_date: string | null
  created_at: string
  observation_source: 'human_review'
}

export type RooftopBuilding = {
  building_id: string
  source_dataset: 'open_buildings' | 'osm'
  source_identifier: string
  original_dataset: string | null
  approximate_area_m2: number | null
  source_confidence: number | null
  reconciliation_status: 'matched' | 'source_only' | 'not_evaluated'
  street_id: string | null
  street_name: string | null
  latitude: number
  longitude: number
  geometry: { type: 'Polygon' | 'MultiPolygon'; coordinates: unknown }
  rooftop_observation: RooftopObservation | null
  solar_observation: SolarObservation | null
  review_history?: Array<{
    observation_type: 'rooftop' | 'solar'
    observation_id: number
    reviewer_id: string
    action: 'created' | 'superseded'
    review_status: SatelliteReviewStatus
    notes: string | null
    created_at: string
  }>
}

export type RooftopStatistics = {
  rooftop: {
    total_mapped_buildings: number
    buildings_reviewed: number
    flat: number
    sloped: number
    complex: number
    unknown: number
  }
  solar: {
    buildings_reviewed: number
    visible: number
    not_visible: number
    uncertain: number
    not_analyzed: number
  }
  streets: Array<{
    street_id: string | null
    street_name: string
    total_mapped_buildings: number
    rooftops_reviewed: number
    solar_reviewed: number
    solar_visible: number
    solar_not_visible: number
    solar_uncertain: number
  }>
  observation_label: 'Human-reviewed visual observations'
}

export type RooftopReviewInput = {
  roof_shape: RooftopShape
  roof_material: RooftopMaterial
  review_status: SatelliteReviewStatus
  confidence: number | null
  notes: string | null
  observation_date: string
}

export type SolarReviewInput = {
  solar_status: SolarObservationStatus
  approximate_panel_count: number | null
  approximate_coverage_percent: number | null
  review_status: SatelliteReviewStatus
  confidence: number | null
  notes: string | null
  observation_date: string
  imagery_acquisition_date: string | null
}

function buildingPath(buildingId: string): string {
  return buildingId.split('/').map(encodeURIComponent).join('/')
}

export async function fetchRooftopBuildings(
  signal?: AbortSignal,
  filters: { roofShape?: RooftopShape; solarStatus?: SolarObservationStatus; reviewed?: boolean; streetId?: string } = {},
): Promise<{ items: RooftopBuilding[]; total: number; limit: number; offset: number }> {
  const query = new URLSearchParams()
  if (filters.roofShape) query.set('roof_shape', filters.roofShape)
  if (filters.solarStatus) query.set('solar_status', filters.solarStatus)
  if (filters.reviewed != null) query.set('reviewed', String(filters.reviewed))
  if (filters.streetId) query.set('street_id', filters.streetId)
  const suffix = query.size ? `?${query.toString()}` : ''
  return batchResponse(await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/satellite/rooftops${suffix}`,
    signal,
  ))
}

export async function fetchRooftopBuilding(
  buildingId: string,
  signal?: AbortSignal,
): Promise<RooftopBuilding> {
  return batchResponse(await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/satellite/rooftops/${buildingPath(buildingId)}`,
    signal,
  ))
}

export type CoarseScreeningItem = {
  screening_id: string
  building_id: string
  source_dataset: 'open_buildings' | 'osm'
  source_identifier: string
  latitude: number | null
  longitude: number | null
  footprint_area_m2: number | null
  material_guess: string | null
  structural_suitability: 'HIGH' | 'MODERATE' | 'LOW' | null
  evidence: string | null
  analyzed_at: string | null
  data_source_type: 'SENTINEL_2_COARSE'
  model_id: string | null
  imagery_scene_count: number
  rooftop_analysis: {
    status: 'coarse_screened' | 'human_reviewed' | 'extraction_failed' | 'inference_failed' | 'not_analyzed'
    roof_shape: RooftopShape | null
    roof_material: RooftopMaterial | null
    review_status: SatelliteReviewStatus | null
  }
  solar_potential: {
    status: 'modeled' | 'unavailable' | 'api_error' | 'not_analyzed'
    panels_modeled?: number
    estimated_capacity_kw?: number
    estimated_monthly_generation_kwh?: number
    imagery_quality?: string
    roof_area_m2?: number
    roof_segment_count?: number
    roof_segments?: Array<{
      area_m2: number
      pitch_degrees?: number
      azimuth_degrees?: number
      height_at_center_m?: number
    }>
    shared_google_building?: boolean
    estimated_monthly_bill_savings_min_inr?: number
    estimated_monthly_bill_savings_max_inr?: number
    estimated_bimonthly_generation_units?: number
    estimated_bimonthly_bill_savings_min_inr?: number
    estimated_bimonthly_bill_savings_max_inr?: number
    tariff_min_inr_per_kwh?: number
    tariff_max_inr_per_kwh?: number
    tariff_reference?: string
    checked_at?: string | null
    expires_at?: string | null
  }
  solar_detection: {
    status: SolarObservationStatus | 'coverage_unavailable'
    message: string
    approximate_panel_count: number | null
    review_status: SatelliteReviewStatus | null
    observation_date: string | null
  }
  large_solar_screening: {
    status: 'large_array_candidate' | 'no_large_array_evidence' | 'indeterminate' | 'not_analyzed'
    confidence: number | null
    evidence: string | null
    analyzed_at: string | null
    label: string
  }
}

export type CoarseScreeningResponse = {
  items: CoarseScreeningItem[]
  total: number
  use_case_progress: {
    rooftop: { completed: number; total: number }
    solar_potential: { completed: number; modeled: number; total: number }
    solar_detection: { completed: number; total: number }
  }
  label: string
  limitations: string
}

export type OpenSpaceItem = {
  id: string
  land_cover_class: string
  area_m2: number
  latitude: number
  longitude: number
  nearest_building_m: number | null
  likely_use: string
  reason: string
  data_source: string
  imagery_window: string
  geometry: { type: 'Polygon'; coordinates: number[][][] }
  direction_clearance_m: number
  direction_center: { type: 'Point'; coordinates: number[] }
  direction_lines: { type: 'MultiLineString'; coordinates: number[][][] }
  direction_outline: { type: 'Polygon'; coordinates: number[][][] }
  detected_at: string
}

export type OpenSpaceResponse = {
  items: OpenSpaceItem[]
  total: number
  min_area_m2: number
  fallback_min_area_m2: number
  building_clearance_m: number
  road_clearance_m: number
  railway_clearance_m: number
  min_direction_clearance_m: number
  min_direction_gap_m: number
  label: string
  limitations: string
}

export async function fetchOpenSpace(signal?: AbortSignal): Promise<OpenSpaceResponse> {
  return batchResponse(await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/satellite/open-space`,
    signal,
  ))
}

export async function fetchCoarseScreening(signal?: AbortSignal): Promise<CoarseScreeningResponse> {
  return batchResponse(await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/satellite/coarse-screening`,
    signal,
  ))
}

export async function fetchRooftopStatistics(signal?: AbortSignal): Promise<RooftopStatistics> {
  return batchResponse(await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/satellite/rooftop-statistics`,
    signal,
  ))
}

async function saveSatelliteReview<T>(url: string, body: unknown): Promise<T> {
  const request = (csrf: string) => fetch(url, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrf },
    body: JSON.stringify(body),
  })
  let response = await request(await ensureAnalysisSession())
  if (response.status === 401 || response.status === 403) {
    response = await request(await ensureAnalysisSession(true))
  }
  return batchResponse<T>(response)
}

export async function saveRooftopReview(
  buildingId: string,
  input: RooftopReviewInput,
): Promise<RooftopBuilding> {
  return saveSatelliteReview(
    `${API_BASE_URL}/intelligence/satellite/rooftops/${buildingPath(buildingId)}/review`,
    { ...input, imagery_provider: 'google_maps_human_view', authorization_basis: 'human_visual_review_only' },
  )
}

export async function saveSolarReview(
  buildingId: string,
  input: SolarReviewInput,
): Promise<RooftopBuilding> {
  return saveSatelliteReview(
    `${API_BASE_URL}/intelligence/satellite/solar/${buildingPath(buildingId)}/review`,
    { ...input, imagery_provider: 'google_maps_human_view', authorization_basis: 'human_visual_review_only' },
  )
}

export type SatelliteReviewQueryResponse = {
  status: 'success' | 'no_observations'
  result_count: number
  items: RooftopBuilding[]
  matched_building_ids: string[]
  message: string
  observation_label: 'Human-reviewed visual observations'
  inference_triggered: false
}

export async function querySavedSatelliteReviews(
  query: string,
): Promise<SatelliteReviewQueryResponse> {
  const csrf = await ensureAnalysisSession()
  const response = await fetch(`${API_BASE_URL}/intelligence/satellite/query`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrf },
    body: JSON.stringify({ query }),
  })
  return batchResponse<SatelliteReviewQueryResponse>(response)
}

function isRoadCollection(value: unknown): value is RoadCollection {
  if (!value || typeof value !== 'object') return false

  const collection = value as Partial<RoadCollection>
  return (
    collection.type === 'FeatureCollection' &&
    Array.isArray(collection.features) &&
    collection.features.every(
      (feature) =>
        feature.type === 'Feature' &&
        feature.geometry?.type === 'MultiLineString' &&
        Array.isArray(feature.geometry.coordinates) &&
        feature.properties?.data_source === 'INDEPENDENT_REFERENCE' &&
        feature.properties?.source_name === 'OpenStreetMap',
    )
  )
}

async function fetchRoadCollection(path: string, signal?: AbortSignal): Promise<RoadCollection> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: { Accept: 'application/geo+json, application/json' },
    signal,
  })
  if (!response.ok) throw new Error('Road request failed')

  const data: unknown = await response.json()
  if (!isRoadCollection(data)) throw new Error('Road response is not valid GeoJSON')
  return data
}

export function fetchRoads(signal?: AbortSignal): Promise<RoadCollection> {
  return fetchRoadCollection('/roads', signal)
}

export async function analyzeStreetRange(
  domain: StreetRangeDomain,
  start: { lat: number; lng: number },
  end: { lat: number; lng: number },
): Promise<StreetRangeAnalysisResult> {
  const response = await fetch(`${API_BASE_URL}/intelligence/street-range-counts`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      domain,
      start: { latitude: start.lat, longitude: start.lng },
      end: { latitude: end.lat, longitude: end.lng },
    }),
  })
  if (!response.ok) {
    let message = 'Street range analysis failed'
    try {
      const body: unknown = await response.json()
      if (
        body
        && typeof body === 'object'
        && 'detail' in body
        && typeof body.detail === 'string'
      ) {
        message = body.detail
      }
    } catch {
      message = 'Street range analysis failed'
    }
    throw new Error(message)
  }
  return response.json() as Promise<StreetRangeAnalysisResult>
}

export function fetchSelectedRoads(signal?: AbortSignal): Promise<RoadCollection> {
  return fetchRoadCollection('/roads/selected', signal)
}

export async function fetchRoadReportData(
  roadIds: number[],
  solarBuildings: SolarPotentialBuilding[],
): Promise<RoadReportData> {
  if (roadIds.length === 0) return { labels: [], solar_counts: [] }
  const response = await fetch(`${API_BASE_URL}/roads/report-data`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      road_ids: [...new Set(roadIds)],
      solar_buildings: solarBuildings.map(({ latitude, longitude }) => ({
        latitude,
        longitude,
      })),
    }),
  })
  if (!response.ok) throw new Error('Street-wise report data request failed')
  return response.json() as Promise<RoadReportData>
}

export async function fetchRoad(roadId: number, signal?: AbortSignal): Promise<RoadFeature> {
  const response = await fetch(`${API_BASE_URL}/roads/${roadId}`, { signal })
  if (!response.ok) throw new Error('Road request failed')
  return response.json() as Promise<RoadFeature>
}

export async function fetchStreetViewCoverage(
  signal?: AbortSignal,
): Promise<StreetViewCoverageCollection> {
  const response = await fetch(`${API_BASE_URL}/streetview/coverage`, { signal })
  if (!response.ok) throw new Error('Street View coverage request failed')
  return response.json() as Promise<StreetViewCoverageCollection>
}

export async function fetchCorridors(signal?: AbortSignal): Promise<CorridorCollection> {
  const response = await fetch(`${API_BASE_URL}/roads/corridors`, { signal })
  if (!response.ok) throw new Error('Road-corridor request failed')
  return response.json() as Promise<CorridorCollection>
}

export async function fetchRoadSummary(signal?: AbortSignal): Promise<RoadSummary> {
  const response = await fetch(`${API_BASE_URL}/roads/summary`, { signal })
  if (!response.ok) throw new Error('Road-summary request failed')
  return response.json() as Promise<RoadSummary>
}

export async function updateRoadSelection(
  roadId: number,
  selectedForAnalysis: boolean,
): Promise<{ road: RoadFeature; summary: RoadSummary }> {
  const response = await fetch(`${API_BASE_URL}/roads/${roadId}/selection`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ selected_for_analysis: selectedForAnalysis }),
  })
  if (!response.ok) throw new Error('Road-selection update failed')
  return response.json() as Promise<{ road: RoadFeature; summary: RoadSummary }>
}

export async function fetchRoadStreetView(
  roadId: number,
  signal?: AbortSignal,
): Promise<RoadStreetViewResult> {
  const response = await fetch(`${API_BASE_URL}/streetview/roads/${roadId}`, { signal })
  if (!response.ok) throw new Error('Street View road-status request failed')
  return response.json() as Promise<RoadStreetViewResult>
}

export async function checkRoadStreetView(roadId: number): Promise<RoadStreetViewResult> {
  const response = await fetch(
    `${API_BASE_URL}/streetview/roads/${roadId}/check?spacing_m=50&radius_m=50`,
    { method: 'POST' },
  )
  if (!response.ok) throw new Error('Street View metadata check failed')
  return response.json() as Promise<RoadStreetViewResult>
}

export async function checkClickedStreetView(
  roadId: number,
  latitude: number,
  longitude: number,
  signal?: AbortSignal,
  refresh = false,
): Promise<ClickedStreetViewResult> {
  const response = await fetch(`${API_BASE_URL}/streetview/locations/check`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ road_id: roadId, latitude, longitude, refresh }),
    signal,
  })
  if (!response.ok) throw new Error('Clicked-location Street View check failed')
  return response.json() as Promise<ClickedStreetViewResult>
}

export async function fetchStreetViewSummary(
  signal?: AbortSignal,
): Promise<StreetViewSummary> {
  const response = await fetch(`${API_BASE_URL}/streetview/summary`, { signal })
  if (!response.ok) throw new Error('Street View summary request failed')
  return response.json() as Promise<StreetViewSummary>
}

export async function resolveStreetPlace(
  locationText: string,
  allowGoogle = true,
  roadId?: number,
  position?: { lat: number; lng: number },
): Promise<LocationResolution> {
  const response = await fetch(`${API_BASE_URL}/locations/resolve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      location_text: locationText,
      allow_google: allowGoogle,
      road_id: roadId,
      latitude: position?.lat,
      longitude: position?.lng,
    }),
  })
  if (!response.ok) throw new Error('Street/place resolution failed')
  return response.json() as Promise<LocationResolution>
}

export async function fetchResolvedStreet(streetId: string): Promise<ResolvedStreet> {
  const response = await fetch(`${API_BASE_URL}/locations/${encodeURIComponent(streetId)}`)
  if (!response.ok) throw new Error('Analysis street request failed')
  return response.json() as Promise<ResolvedStreet>
}

export async function prepareResolvedStreet(streetId: string): Promise<StreetPreparation> {
  const response = await fetch(
    `${API_BASE_URL}/locations/${encodeURIComponent(streetId)}/streetview-preparation`,
  )
  if (!response.ok) throw new Error('Street View preparation failed')
  return response.json() as Promise<StreetPreparation>
}

export async function routePreAiQuery(
  query: string,
  contextStreetId?: string,
): Promise<RoutedPreAiQuery> {
  const response = await fetch(`${API_BASE_URL}/intelligence/queries/route`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      query,
      allow_google: true,
      context_street_id: contextStreetId || null,
    }),
  })
  if (!response.ok) throw new Error('Intelligence query routing failed')
  return response.json() as Promise<RoutedPreAiQuery>
}

export async function fetchMockAnalytics(streetId?: string): Promise<MockAnalytics> {
  const query = streetId ? `?street_id=${encodeURIComponent(streetId)}` : ''
  const response = await fetch(`${API_BASE_URL}/intelligence/analytics/mock${query}`)
  if (!response.ok) throw new Error('Mock analytics request failed')
  return response.json() as Promise<MockAnalytics>
}

export async function updateMockObservationReview(
  observationId: string,
  reviewStatus: MockReviewStatus,
  reviewerNotes?: string,
): Promise<PreAiObservation> {
  const response = await fetch(
    `${API_BASE_URL}/intelligence/observations/mock/${encodeURIComponent(observationId)}/review`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ review_status: reviewStatus, reviewer_notes: reviewerNotes || null }),
    },
  )
  if (!response.ok) throw new Error('Review update failed')
  return response.json() as Promise<PreAiObservation>
}

function urbanAssetInventoryQuery(
  filters: UrbanAssetInventoryFilters,
  includeAssetType: boolean,
): string {
  const query = new URLSearchParams()
  if (filters.verifiedUnique) query.set('verified_unique', 'true')
  if (filters.runId != null) query.set('run_id', String(filters.runId))
  if (filters.modelProvider) query.set('model_provider', filters.modelProvider)
  if (filters.includeArchivedYolo) query.set('include_archived_yolo', 'true')
  if (includeAssetType && filters.assetType) query.set('asset_type', filters.assetType)
  if (filters.streetId) query.set('street_id', filters.streetId)
  if (filters.roadId != null) query.set('road_id', String(filters.roadId))
  filters.roadIds?.forEach((roadId) => query.append('road_ids', String(roadId)))
  if (filters.bounds) {
    query.set('west', String(filters.bounds.west))
    query.set('south', String(filters.bounds.south))
    query.set('east', String(filters.bounds.east))
    query.set('north', String(filters.bounds.north))
  }
  if (filters.reviewStatus) query.set('review_status', filters.reviewStatus)
  if (filters.limit != null) query.set('limit', String(filters.limit))
  if (filters.offset != null) query.set('offset', String(filters.offset))
  if (filters.includeTotal === false) query.set('include_total', 'false')
  const value = query.toString()
  return value ? `?${value}` : ''
}

export async function fetchUrbanAssetObservations(
  filters: UrbanAssetInventoryFilters,
  signal?: AbortSignal,
): Promise<UrbanAssetInventoryList> {
  const query = urbanAssetInventoryQuery(filters, true)
  const response = await fetch(
    `${API_BASE_URL}/intelligence/urban-assets/observations${query}`,
    { signal },
  )
  if (!response.ok) throw new Error('Urban asset observations request failed')
  return response.json() as Promise<UrbanAssetInventoryList>
}

export async function fetchUrbanAssetCounts(
  filters: Omit<UrbanAssetInventoryFilters, 'assetType' | 'limit' | 'offset'> = {},
  signal?: AbortSignal,
): Promise<UrbanAssetInventoryCounts> {
  const query = urbanAssetInventoryQuery(filters, false)
  const response = await fetch(
    `${API_BASE_URL}/intelligence/urban-assets/counts${query}`,
    { signal },
  )
  if (!response.ok) throw new Error('Urban asset counts request failed')
  return response.json() as Promise<UrbanAssetInventoryCounts>
}

export async function querySavedUrbanAssets(
  query: string,
  streetId: string,
  modelProvider?: UrbanAssetModelProvider,
): Promise<UrbanAssetQueryResponse> {
  const csrfToken = await ensureAnalysisSession()
  const response = await fetch(`${API_BASE_URL}/intelligence/queries/urban-assets`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrfToken },
    body: JSON.stringify({
      query,
      street_id: streetId,
      model_provider: modelProvider,
    }),
  })
  return batchResponse<UrbanAssetQueryResponse>(response)
}

export async function querySavedFieldArea(
  query: string,
): Promise<UrbanAssetQueryResponse> {
  const request = (csrfToken: string) => fetch(
    `${API_BASE_URL}/intelligence/queries/field-area`,
    {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'X-SV360-CSRF-Token': csrfToken,
      },
      body: JSON.stringify({ query }),
    },
  )
  let response = await request(await ensureAnalysisSession())
  if (response.status === 401 || response.status === 403) {
    response = await request(await ensureAnalysisSession(true))
  }
  if (!response.ok) {
    let message = 'Dynamic field-area query failed.'
    try {
      const payload = await response.json() as { detail?: string }
      if (payload.detail) message = payload.detail
    } catch {
      // Preserve the safe generic message for non-JSON failures.
    }
    throw new Error(message)
  }
  return response.json() as Promise<UrbanAssetQueryResponse>
}

export type AssistantClientContext = {
  selected_street_id?: string | null
  selected_parcel_id?: string | null
  selected_building_id?: string | null
  current_location?: { lat: number; lng: number } | null
  active_intelligence_category?: 'location' | 'urban_intelligence'
    | 'building_property' | 'satellite_intelligence' | null
  filters?: Record<string, unknown>
  language: 'en' | 'ta'
  voice_output: boolean
}

export type AssistantSpatialAnalysis = {
  analysis_id: string
  query_id: string
  operation: string
  data_sources: string[]
  filters: Record<string, unknown>
  counts: Record<string, number | null>
  geojson?: {
    type: 'FeatureCollection'
    features: Array<{
      type: 'Feature'
      geometry: { type: string; coordinates: unknown }
      properties: Record<string, unknown>
    }>
  }
  charts?: Array<{
    type: 'bar'
    title: string
    rows: Array<{ label: string; value: number; street_id?: string | null }>
    click_action?: string
  }>
  tables?: Array<{ title: string; rows: Array<Record<string, unknown>> }>
  review_queue?: {
    task_type: string
    count: number
    tasks: Array<{
      review_task_id: number
      observation_id: number
      status: 'pending' | 'approved' | 'rejected' | 'corrected'
      predicted_value: { visible_floors?: number | null }
      confidence?: number | null
      evidence: Record<string, unknown>
    }>
  }
  limitations?: string[]
  followups?: string[]
  evidence_status?: string
}

export async function submitFloorReviewDecision(
  reviewTaskId: number,
  status: 'approved' | 'rejected' | 'corrected',
  correctedVisibleFloors?: number,
): Promise<{ review_task_id: number; status: string }> {
  const request = (csrfToken: string) => fetch(
    `${API_BASE_URL}/assistant/floor-review-tasks/${reviewTaskId}/decision`,
    {
      method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrfToken },
      body: JSON.stringify({
        status,
        corrected_visible_floors: status === 'corrected' ? correctedVisibleFloors : null,
        notes: 'Reviewed in Field Area Assistant',
      }),
    },
  )
  let response = await request(await ensureAnalysisSession())
  if (response.status === 401 || response.status === 403) response = await request(await ensureAnalysisSession(true))
  if (!response.ok) {
    const payload = await response.json().catch(() => ({})) as { detail?: string }
    throw new Error(payload.detail ?? 'The review decision could not be saved.')
  }
  return response.json() as Promise<{ review_task_id: number; status: string }>
}

export type AssistantChatResponse = {
  conversation_id: string
  message_id: number
  message: string
  spoken_message: string
  query_id?: string | null
  analysis_id?: string | null
  ui: {
    domain?: 'location' | 'urban_intelligence' | 'building_property' | 'satellite_intelligence' | null
    asset_type?: UrbanAssetType | 'all' | null
    urban_analysis?: 'road' | 'road-condition' | 'trees' | 'accessibility' | 'infrastructure-condition' | 'gap-analysis' | 'maintenance' | 'field-verification' | null
    street?: ResolvedStreet | null
    urban_observations?: UrbanAssetInventoryItem[] | null
    building_observations?: BuildingObservation[] | null
    building_use?: AssistantBuildingUseClass | null
    gap_locations?: Array<{ lat: number; lng: number }> | null
    satellite_building_ids?: string[] | null
    satellite_analysis?: 'solar' | 'solar-detection' | 'rooftop' | 'open-space' | null
    spatial_analysis?: AssistantSpatialAnalysis | null
  }
  tools: Array<{ name: string; status: 'success' | 'error'; duration_ms: number }>
  model_id: string
  usage: { input_tokens?: number; output_tokens?: number; total_tokens?: number }
}

export async function chatWithAssistant(
  message: string,
  conversationId: string | null,
  context: AssistantClientContext,
): Promise<AssistantChatResponse> {
  const request = (csrfToken: string) => fetch(`${API_BASE_URL}/assistant/chat`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-SV360-CSRF-Token': csrfToken,
    },
    body: JSON.stringify({
      conversation_id: conversationId,
      message,
      context,
    }),
  })
  let response = await request(await ensureAnalysisSession())
  if (response.status === 401 || response.status === 403) {
    response = await request(await ensureAnalysisSession(true))
  }
  if (!response.ok) {
    let messageText = 'The conversational assistant is unavailable.'
    try {
      const payload = await response.json() as { detail?: string }
      if (payload.detail) messageText = payload.detail
    } catch {
      // Preserve the safe generic message for non-JSON failures.
    }
    throw new Error(messageText)
  }
  return response.json() as Promise<AssistantChatResponse>
}

export async function fetchUrbanAssetObservation(
  observationId: number,
  signal?: AbortSignal,
  includeArchivedYolo = false,
): Promise<UrbanAssetInventoryDetail> {
  const query = includeArchivedYolo ? '?include_archived_yolo=true' : ''
  const response = await fetch(
    `${API_BASE_URL}/intelligence/urban-assets/observations/${observationId}${query}`,
    { signal },
  )
  if (!response.ok) throw new Error('Urban asset observation details request failed')
  return response.json() as Promise<UrbanAssetInventoryDetail>
}

export async function updateUrbanAssetObservationReview(
  observationId: number,
  reviewStatus: SavedObservationReviewStatus,
  reviewerNotes?: string,
): Promise<{ observation_id: number; review_status: SavedObservationReviewStatus }> {
  const request = (csrfToken: string) => fetch(
    `${API_BASE_URL}/intelligence/urban-assets/observations/${observationId}/review`,
    {
      method: 'PATCH',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrfToken },
      body: JSON.stringify({
        review_status: reviewStatus,
        metadata: reviewerNotes?.trim() ? { reviewer_notes: reviewerNotes.trim() } : null,
      }),
    },
  )
  let response = await request(await ensureAnalysisSession())
  if (response.status === 401 || response.status === 403) {
    response = await request(await ensureAnalysisSession(true))
  }
  return batchResponse(response)
}

export async function startUrbanAssetStreetBatch(
  streetId: string,
): Promise<UrbanAssetBatchScheduleResponse> {
  const csrfToken = await ensureAnalysisSession()
  const response = await fetch(`${API_BASE_URL}/intelligence/urban-assets/street-batches`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrfToken },
    body: JSON.stringify({
      street_id: streetId,
      confidence_threshold: 0.25,
      max_views_per_panorama: 4,
      requested_query: 'Frontend explicit urban asset analysis',
      confirm_billable_inference: true,
    }),
  })
  return batchResponse<UrbanAssetBatchScheduleResponse>(response)
}

export async function fetchUrbanAssetStreetBatch(
  runId: number,
  signal?: AbortSignal,
): Promise<UrbanAssetBatchProgress> {
  const response = await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/urban-assets/street-batches/${runId}`,
    signal,
  )
  return batchResponse<UrbanAssetBatchProgress>(response)
}

export async function startBuildingStreetBatch(
  streetId: string,
): Promise<BuildingStreetBatchScheduleResponse> {
  const csrfToken = await ensureAnalysisSession()
  const response = await fetch(`${API_BASE_URL}/intelligence/buildings/street-batches`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrfToken },
    body: JSON.stringify({
      street_id: streetId,
      confidence_threshold: 0.25,
      max_views_per_panorama: 4,
      requested_query: 'Frontend explicit building intelligence analysis',
      confirm_billable_inference: true,
    }),
  })
  return batchResponse<BuildingStreetBatchScheduleResponse>(response)
}

export async function fetchBuildingStreetBatch(
  runId: number,
  signal?: AbortSignal,
): Promise<BuildingStreetBatchProgress> {
  const response = await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/buildings/street-batches/${runId}`,
    signal,
  )
  return batchResponse<BuildingStreetBatchProgress>(response)
}

export async function retryBuildingStreetBatch(
  runId: number,
  reason: string,
): Promise<{ run_id: number; retried_jobs: number; status: UrbanAssetBatchStatus; quota_accounting: 'preserved' }> {
  const csrfToken = await ensureAnalysisSession()
  const response = await fetch(
    `${API_BASE_URL}/intelligence/buildings/street-batches/${runId}/retry`,
    {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrfToken },
      body: JSON.stringify({ approved_by: 'authenticated-session', reason }),
    },
  )
  return batchResponse<{
    run_id: number
    retried_jobs: number
    status: UrbanAssetBatchStatus
    quota_accounting: 'preserved'
  }>(response)
}

export async function fetchBuildingObservations(
  streetId: string,
  signal?: AbortSignal,
  offset = 0,
): Promise<BuildingObservationList> {
  const query = new URLSearchParams({
    street_id: streetId,
    limit: '1000',
    offset: String(offset),
  })
  const response = await fetch(
    `${API_BASE_URL}/intelligence/buildings/observations?${query.toString()}`,
    { credentials: 'include', signal },
  )
  return batchResponse<BuildingObservationList>(response)
}

export async function fetchStudyAreaBuildingObservations(
  signal?: AbortSignal,
  offset = 0,
): Promise<BuildingObservationList> {
  const query = new URLSearchParams({
    limit: '1000',
    offset: String(offset),
  })
  const response = await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/buildings/observations/study-area?${query.toString()}`,
    signal,
  )
  return batchResponse<BuildingObservationList>(response)
}

export async function fetchBuildingAreaObservations(
  runId: number,
  signal?: AbortSignal,
  offset = 0,
): Promise<BuildingObservationList> {
  const query = new URLSearchParams({
    limit: '1000',
    offset: String(offset),
  })
  const response = await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/buildings/area-runs/${runId}/observations?${query.toString()}`,
    signal,
  )
  return batchResponse<BuildingObservationList>(response)
}

export type AreaPlan = {
  plan_id: string; known_eligible_panoramas: number; total_viewpoints: number
  new_image_requests: number; reused_viewpoints: number; remaining_quota: number
  unresolved_street_panoramas: number; excluded_by_geographic_authorization: number
  blocked_retrievals: number; can_schedule: boolean; live_retrieval_enabled: boolean
  coverage_basis: string; intelligence_type?: 'urban' | 'building'
}
export type AreaProgress = {
  run_id: number; status: 'pending' | 'running' | 'paused' | 'completed' | 'partial' | 'failed'
  total_viewpoints: number; completed_viewpoints: number; failed_viewpoints: number
  pending_viewpoints: number; running_viewpoints: number
  raw_counts: Partial<UrbanAssetCategoryCounts>; verified_unique_counts: Partial<UrbanAssetCategoryCounts>
  model_raw_counts: Record<string, Partial<UrbanAssetCategoryCounts>>
  streets: { key: string; street_id: string | null; street_name: string; association: string
    total_viewpoints: number; completed_viewpoints: number; failed_viewpoints: number
    raw_counts: Partial<UrbanAssetCategoryCounts>; model_raw_counts: Record<string, Partial<UrbanAssetCategoryCounts>>
    verified_unique_counts: Partial<UrbanAssetCategoryCounts> }[]
  failures: { job_id: number; reason: string }[]
}
export async function previewAreaAnalysis(): Promise<AreaPlan> {
  return batchResponse<AreaPlan>(await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/urban-assets/area-batches/preview`,
  ))
}
export async function startAreaAnalysis(plan: AreaPlan): Promise<{ run_id: number }> {
  const csrf = await ensureAnalysisSession()
  return batchResponse(await fetch(`${API_BASE_URL}/intelligence/urban-assets/area-batches`, {
    method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrf },
    body: JSON.stringify({ plan_id: plan.plan_id, approved_image_budget: plan.new_image_requests, confirm_billable_requests: true }),
  }))
}
export async function fetchAreaAnalysis(runId: number, signal?: AbortSignal): Promise<AreaProgress> {
  return batchResponse(await fetchWithAnalysisSession(
    `${API_BASE_URL}/intelligence/urban-assets/area-batches/${runId}`,
    signal,
  ))
}
export async function controlAreaAnalysis(runId: number, paused: boolean) {
  const csrf = await ensureAnalysisSession()
  return batchResponse(await fetch(`${API_BASE_URL}/intelligence/urban-assets/area-batches/${runId}/control`, {
    method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrf },
    body: JSON.stringify({ paused }),
  }))
}

export type BuildingAreaProgress = {
  run_id: number
  status: AreaProgress['status']
  total_viewpoints: number
  completed_viewpoints: number
  failed_viewpoints: number
  pending_viewpoints: number
  running_viewpoints: number
  coverage_basis: string
  new_image_requests: number
  raw_counts: Record<string, number>
  failures: { job_id: number; reason: string }[]
}

const BUILDING_AREA_BATCH_URL = `${API_BASE_URL}/intelligence/buildings/area-batches`

export async function previewBuildingAreaAnalysis(): Promise<AreaPlan> {
  return batchResponse<AreaPlan>(await fetchWithAnalysisSession(
    `${BUILDING_AREA_BATCH_URL}/preview`,
  ))
}

export async function startBuildingAreaAnalysis(
  plan: AreaPlan,
): Promise<{ run_id: number; created: boolean }> {
  const csrf = await ensureAnalysisSession()
  return batchResponse(await fetch(BUILDING_AREA_BATCH_URL, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-SV360-CSRF-Token': csrf,
    },
    body: JSON.stringify({
      plan_id: plan.plan_id,
      approved_image_budget: plan.new_image_requests,
      confirm_billable_requests: true,
    }),
  }))
}

export async function fetchBuildingAreaAnalysis(
  runId: number,
  signal?: AbortSignal,
): Promise<BuildingAreaProgress> {
  return batchResponse(await fetchWithAnalysisSession(
    `${BUILDING_AREA_BATCH_URL}/${runId}`,
    signal,
  ))
}

export async function controlBuildingAreaAnalysis(
  runId: number,
  paused: boolean,
): Promise<{ run_id: number; paused: boolean }> {
  const csrf = await ensureAnalysisSession()
  return batchResponse(await fetch(`${BUILDING_AREA_BATCH_URL}/${runId}/control`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-SV360-CSRF-Token': csrf,
    },
    body: JSON.stringify({ paused }),
  }))
}

export type AssetIdentityQueue = {
  possible_duplicate_pairs: [number, number][]
  observations: { observation_id: number; asset_type: UrbanAssetType; confidence: number; review_status: string; asset_id: number | null }[]
  assets: { asset_id: number; asset_type: UrbanAssetType }[]
  has_more: boolean
  offset: number
}

export async function fetchAssetIdentityQueue(runId: number, offset: number, signal?: AbortSignal): Promise<AssetIdentityQueue> {
  const response = await fetch(`${API_BASE_URL}/intelligence/urban-assets/street-batches/${runId}/identity-review?offset=${offset}`, { credentials: 'include', signal })
  return batchResponse<AssetIdentityQueue>(response)
}

export async function confirmAssetIdentity(runId: number, ids: number[], notes: string, existingAssetId: number | null, returnToReview = false) {
  const csrfToken = await ensureAnalysisSession()
  const response = await fetch(`${API_BASE_URL}/intelligence/urban-assets/street-batches/${runId}/identity-review`, {
    method: 'POST', credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrfToken },
    body: JSON.stringify({ observation_ids: ids, notes, existing_asset_id: existingAssetId, return_to_review: returnToReview }),
  })
  return batchResponse<{ asset_id: number | null }>(response)
}

export async function retryUrbanAssetStreetBatch(
  runId: number,
  reason: string,
): Promise<{ run_id: number; retried_jobs: number; status: UrbanAssetBatchStatus; quota_accounting: 'preserved' }> {
  const csrfToken = await ensureAnalysisSession()
  const response = await fetch(
    `${API_BASE_URL}/intelligence/urban-assets/street-batches/${runId}/retry`,
    {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-SV360-CSRF-Token': csrfToken },
      body: JSON.stringify({
        approved_by: 'authenticated-session',
        reason,
      }),
    },
  )
  return batchResponse(response)
}
