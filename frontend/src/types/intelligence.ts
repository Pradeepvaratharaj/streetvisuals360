import type { UrbanGapAsset, UrbanVisualCategory } from '../services/api'

export type IntelligenceDomain = 'urban' | 'property' | 'satellite' | 'review'

export type MapFocusTarget = {
  domain: IntelligenceDomain
  recordId: string
  latitude?: number
  longitude?: number
  streetId?: string
  streetName?: string | null
  zoom?: number
}

export type IntelligenceQueryRequest = {
  query: string
  preferredDomain?: IntelligenceDomain
}

export type ObservationCondition =
  | 'normal'
  | 'potential_issue'
  | 'obstructed'
  | 'damaged'
  | 'uncertain'
  | 'review_required'

export type ReviewStatus =
  | 'pending_review'
  | 'verified'
  | 'rejected'
  | 'needs_field_verification'
  | 'resolved'

export type UrbanAssetRecord = {
  asset_id: string
  asset_type: string
  latitude: number
  longitude: number
  street_id: string
  street_name: string | null
  confidence: number | null
  condition: ObservationCondition | null
  evidence: string | null
  analysis_timestamp: string
}

export type RoadConditionRecord = {
  issue_id: string
  issue_type: string
  latitude: number
  longitude: number
  street_id: string
  street_name: string | null
  confidence: number | null
  severity: string | null
  condition: ObservationCondition | null
  evidence: string | null
  analysis_timestamp: string
}

export type AccessibilityObservation = {
  observation_id: string
  observation_type: string
  latitude: number
  longitude: number
  street_id: string
  street_name: string | null
  confidence: number | null
  evidence: string | null
  analysis_timestamp: string
}

export type FieldVerificationRecord = {
  verification_id: string
  domain: IntelligenceDomain
  record_id: string
  street_view_observation: string | null
  imagery_date: string | null
  field_verification_required: boolean
  geotagged_photo_url: string | null
  verification_status: ReviewStatus
  reviewer_notes: string | null
}

export type BuildingUsage =
  | 'residential'
  | 'commercial'
  | 'mixed_use'
  | 'industrial'
  | 'educational'
  | 'government'
  | 'institutional'
  | 'religious'
  | 'unknown'
export type PropertyMatchStatus = 'matched' | 'unmatched' | 'review_needed'

export type BuildingObservation = {
  building_id: string
  property_id: string | null
  street_id: string
  street_name: string | null
  latitude: number
  longitude: number
  building_usage: BuildingUsage
  visible_floors: number | null
  building_type: string | null
  visible_signage: boolean | null
  ocr_text: string | null
  commercial_indicators: string[]
  confidence: number | null
  evidence: string | null
  observation_date: string | null
}

export type PropertyMatchRecord = {
  property_id: string
  survey_number: string | null
  building_id: string | null
  street_id: string
  street_name: string | null
  owner_reference: string | null
  record_information: string | null
  match_status: PropertyMatchStatus
  match_confidence: number | null
  review_status: ReviewStatus
  evidence: string | null
  observation_date: string | null
}

export type PropertySearchMode =
  | 'Location'
  | 'Survey Number'
  | 'Patta'
  | 'ULPIN'
  | 'Shop Name'

export type PropertySearchContext = {
  mode: PropertySearchMode
  query: string
}

export type PropertyComparisonData = {
  propertyId?: string | null
  buildingId?: string | null
  surveyNumber?: string | null
  street?: string | null
  latitude?: number | null
  longitude?: number | null
  parcelLatitude?: number | null
  parcelLongitude?: number | null
  observedUsage?: BuildingUsage | null
  recordedUsage?: string | null
  observedFloors?: number | null
  recordedFloors?: number | null
  buildingType?: string | null
  recordedBuildingType?: string | null
  signageText?: string | null
  referenceInformation?: string | null
  recordAvailable?: boolean
  matchStatus?: PropertyMatchStatus | null
  matchConfidence?: number | null
  evidence?: string | null
  observationDate?: string | null
  reviewStatus?: ReviewStatus | null
}

export type SatelliteAnalysisType =
  | 'solar_potential'
  | 'parking'
  | 'building_rooftop'
  | 'open_space_land_use'

export type SatelliteObservationRecord = {
  observationId: string
  analysisType: SatelliteAnalysisType
  latitude: number
  longitude: number
  geometryId?: string | null
  areaLabel?: string | null
  confidence?: number | null
  evidence?: string | null
  observationDate?: string | null
}

export type ReviewItem = {
  review_id: string
  domain: IntelligenceDomain
  category: string
  record_id: string
  status: ReviewStatus
  confidence: number | null
  latitude: number | null
  longitude: number | null
  street_id: string | null
  reviewer_notes: string | null
}

export type IntelligenceMapCallbacks = {
  onFocusRecord: (target: MapFocusTarget) => void
  onFocusStreet: (streetId: string, domain: IntelligenceDomain) => void
  onClearMapResults: (domain: IntelligenceDomain) => void
  onUrbanVisualSelection: (category: UrbanVisualCategory | null, gapAsset: UrbanGapAsset) => void
}

