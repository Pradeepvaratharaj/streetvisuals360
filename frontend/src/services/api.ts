const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'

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

export type RoadCollection = {
  type: 'FeatureCollection'
  features: RoadFeature[]
}

export type StreetViewCoverageCollection = {
  type: 'FeatureCollection'
  features: Array<{
    type: 'Feature'
    id: number
    geometry: { type: 'LineString'; coordinates: number[][] }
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

export function fetchSelectedRoads(signal?: AbortSignal): Promise<RoadCollection> {
  return fetchRoadCollection('/roads/selected', signal)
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
