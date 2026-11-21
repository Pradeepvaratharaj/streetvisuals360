import assert from 'node:assert/strict'
import test from 'node:test'
import { urbanVisualMarkers, urbanVisualRoadSegments } from '../src/utils/urbanVisualAnalysis.ts'
import type { StreetViewCoverageCollection, UrbanVisualView } from '../src/services/api.ts'

function view(overrides: Partial<UrbanVisualView> = {}): UrbanVisualView {
  return {
    job_id: 1, road_id: 8, panorama_id: 'pano', heading: 0, pitch: 0, field_of_view: 90,
    latitude: 11, longitude: 77, image_width: 640, image_height: 640,
    rejected_findings_count: 0, road_assessment_rejected: false,
    road: { status: 'unknown', material: 'unknown', evidence: '' },
    findings: [], ...overrides,
  }
}

test('unknown road has no green marker; clear damage is red', () => {
  const unknown = view()
  assert.deepEqual(urbanVisualMarkers([unknown], 'road-condition', 'street_light'), [])
  const damaged = view({ road: { status: 'damaged', material: 'asphalt', evidence: 'pothole' } })
  assert.equal(urbanVisualMarkers([damaged], 'road-condition', 'street_light')[0].color, 'red')
  const boxedDamage = view({ findings: [{
    observation_id: 1, category: 'road_condition', feature: 'road_surface',
    status: 'damaged', description: 'Visible pothole', recommendation: '',
    confidence: 0.8, bbox_1000: [1, 2, 3, 4],
  }] })
  assert.equal(urbanVisualMarkers([boxedDamage], 'road-condition', 'street_light')[0].color, 'red')
})

test('road defects create a five-metre coverage segment, not a dot or a whole road', () => {
  const defect = view({ road: { status: 'damaged', material: 'asphalt', evidence: 'pothole' } })
  const marker = urbanVisualMarkers([defect], 'road-condition', 'street_light')
  const coverage: StreetViewCoverageCollection['features'] = [{
    type: 'Feature', id: 1,
    geometry: { type: 'LineString', coordinates: [[77, 10.9999], [77, 11.0001]] },
    properties: {
      road_id: 8, availability: 'available', length_m: 22, logical_street_number: null,
      selected_for_analysis: false, panorama_id: null, panorama_latitude: null,
      panorama_longitude: null, imagery_date: null, checked_at: null, panorama_road_distance_m: null,
    },
  }]
  const segments = urbanVisualRoadSegments(marker, coverage)
  assert.equal(segments.length, 1)
  const multiCoverage: StreetViewCoverageCollection['features'] = [{
    ...coverage[0], geometry: { type: 'MultiLineString', coordinates: [coverage[0].geometry.coordinates as number[][]] },
  }]
  assert.equal(urbanVisualRoadSegments(marker, multiCoverage).length, 1)
  const points = segments[0].coordinates
  assert.ok(Math.abs((points[points.length - 1][1] - points[0][1]) * 110540 - 5) < 0.001)
  const atEndpoint = urbanVisualMarkers([view({
    latitude: 10.9999, road: { status: 'damaged', material: 'asphalt', evidence: 'pothole' },
  })], 'road-condition', 'street_light')
  const endpointPoints = urbanVisualRoadSegments(atEndpoint, coverage)[0].coordinates
  assert.ok(Math.abs((endpointPoints[endpointPoints.length - 1][1] - endpointPoints[0][1]) * 110540 - 5) < 0.001)
  assert.deepEqual(urbanVisualRoadSegments(marker, [{ ...coverage[0], properties: { ...coverage[0].properties, road_id: 9 } }]), [])
  assert.deepEqual(urbanVisualRoadSegments(marker, [{ ...coverage[0], properties: { ...coverage[0].properties, availability: 'unavailable' } }]), [])
  const distant = view({ latitude: 11.01, road: { status: 'damaged', material: 'asphalt', evidence: 'pothole' } })
  assert.deepEqual(urbanVisualRoadSegments(urbanVisualMarkers([distant], 'road-condition', 'street_light'), coverage), [])
})

test('accessibility suggestions and selected image-scoped gaps highlight coverage sections', () => {
  const coverage: StreetViewCoverageCollection['features'] = [{
    type: 'Feature', id: 1,
    geometry: { type: 'LineString', coordinates: [[77, 10.9999], [77, 11.0001]] },
    properties: {
      road_id: 8, availability: 'available', length_m: 22, logical_street_number: null,
      selected_for_analysis: false, panorama_id: null, panorama_latitude: null,
      panorama_longitude: null, imagery_date: null, checked_at: null, panorama_road_distance_m: null,
    },
  }]
  const suggestion = {
    observation_id: 1, category: 'accessibility' as const, feature: 'pedestrian_crossing',
    status: 'suggestion' as const, description: 'Visible intersection',
    recommendation: 'Review crossing need', confidence: 0.8, bbox_1000: [1, 2, 3, 4],
  }
  const viewWithSuggestion = view({ findings: [suggestion] })
  const accessibility = urbanVisualRoadSegments(
    urbanVisualMarkers([viewWithSuggestion], 'accessibility', 'street_light'), coverage,
  )
  assert.equal(accessibility.length, 1)
  assert.equal(accessibility[0].marker.entries[0].finding?.status, 'suggestion')
  const present = { ...suggestion, status: 'visible' as const, recommendation: '' }
  const presentSegments = urbanVisualRoadSegments(
    urbanVisualMarkers([view({ findings: [present] })], 'accessibility', 'street_light'), coverage,
  )
  assert.equal(presentSegments.length, 1)
  assert.equal(presentSegments[0].marker.color, 'green')
  assert.equal(presentSegments[0].marker.entries[0].finding?.status, 'visible')
  const overlapping = urbanVisualRoadSegments(
    urbanVisualMarkers([
      viewWithSuggestion, view({ panorama_id: 'pano2', findings: [present] }),
    ], 'accessibility', 'street_light'), coverage,
  )
  assert.deepEqual(overlapping.map((segment) => segment.marker.color), ['green', 'red'])
  const gap = {
    ...suggestion, category: 'infrastructure_gap' as const, feature: 'street_light',
    status: 'not_visible' as const, description: 'Not visible in this image',
    recommendation: '', bbox_1000: [],
  }
  const missingInView = view({ findings: [gap] })
  const segments = urbanVisualRoadSegments(urbanVisualMarkers([missingInView], 'gap-analysis', 'street_light'), coverage)
  assert.equal(segments.length, 1)
  assert.equal(segments[0].marker.entries[0].finding?.status, 'not_visible')
  assert.equal(urbanVisualRoadSegments(urbanVisualMarkers([missingInView], 'gap-analysis', 'dustbin'), coverage).length, 0)
})

test('gap sightings at the same camera are grouped; visible evidence overrides not-visible views', () => {
  const gap = {
    observation_id: 1, category: 'infrastructure_gap' as const, feature: 'street_light',
    status: 'not_visible' as const, description: 'Not visible in this view',
    recommendation: '', confidence: 0.8, bbox_1000: [],
  }
  const visible = { ...gap, observation_id: 2, status: 'visible' as const, bbox_1000: [1, 2, 3, 4] }
  const markers = urbanVisualMarkers([
    view({ findings: [gap] }), view({ job_id: 2, heading: 90, findings: [visible] }),
  ], 'gap-analysis', 'street_light')
  assert.equal(markers.length, 1)
  assert.equal(markers[0].color, 'green')
  assert.equal(markers[0].entries.length, 2)
  assert.deepEqual(urbanVisualMarkers([view({ findings: [gap] })], 'gap-analysis', 'dustbin'), [])
})

test('infrastructure condition and maintenance findings stay visible until rectified', () => {
  const condition = {
    observation_id: 7,
    run_id: 12,
    category: 'infrastructure_condition' as const,
    feature: 'electric_pole',
    status: 'maintenance_required' as const,
    description: 'Pole is visibly leaning',
    recommendation: '',
    confidence: 0.9,
    bbox_1000: [1, 2, 300, 900],
    maintenance_status: 'open' as const,
    maintenance_notes: '',
    maintenance_updated_at: null,
  }
  const source = view({ findings: [condition] })
  const infrastructure = urbanVisualMarkers([source], 'infrastructure-condition', 'tree')
  const maintenance = urbanVisualMarkers([source], 'maintenance', 'tree')
  assert.equal(infrastructure[0].color, 'red')
  assert.equal(maintenance[0].entries[0].finding?.observation_id, 7)
  assert.equal(maintenance[0].color, 'red')

  const rectified = view({
    findings: [{ ...condition, maintenance_status: 'rectified' }],
  })
  const marker = urbanVisualMarkers([rectified], 'maintenance', 'tree')[0]
  assert.equal(marker.color, 'green')
  const coverage: StreetViewCoverageCollection['features'] = [{
    type: 'Feature', id: 1,
    geometry: { type: 'LineString', coordinates: [[77, 10.9999], [77, 11.0001]] },
    properties: {
      road_id: 8, availability: 'available', length_m: 22, logical_street_number: null,
      selected_for_analysis: false, panorama_id: null, panorama_latitude: null,
      panorama_longitude: null, imagery_date: null, checked_at: null, panorama_road_distance_m: null,
    },
  }]
  assert.equal(urbanVisualRoadSegments([marker], coverage)[0].marker.color, 'green')
})
