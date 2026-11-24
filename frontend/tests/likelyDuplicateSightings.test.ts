import assert from 'node:assert/strict'
import test from 'node:test'
import type { BuildingObservation, UrbanAssetInventoryItem, UrbanVisualResults } from '../src/services/api.ts'
import {
  deduplicateUrbanAssetsBySavedImage, suppressLikelyDuplicateBuildings,
  suppressLikelyDuplicateUrbanAssets, suppressLikelyDuplicateVisualFindings,
} from '../src/utils/likelyDuplicateSightings.ts'

function asset(id: number, longitude: number, overrides: Partial<UrbanAssetInventoryItem> = {}): UrbanAssetInventoryItem {
  return {
    observation_id: id, asset_type: 'street_light', confidence: 0.8, street_id: null, road_id: 1,
    observation_location: { type: 'Point', coordinates: [longitude, 11] },
    asset_location: null, location_role: 'camera_observation',
    model: { model_id: 1, model_name: 'nova', model_version: '1', provider: 'amazon-bedrock', model_type: 'object_detection' },
    review_status: 'needs_review', analysis_timestamp: '',
    panorama: {
      evidence_id: id, panorama_id: `pano-${id}`, checkpoint_sample_id: null,
      streetview_location_cache_id: null, camera_location: { type: 'Point', coordinates: [longitude, 11] },
      heading: 0, pitch: 0, field_of_view: 90,
      bounding_region: { image_width: 1000, image_height: 1000, pixels: { x1: 100, y1: 100, x2: 300, y2: 500 } },
    },
    ...overrides,
  }
}

test('suppresses overlapping same-class sightings at nearby cameras but keeps distinct evidence', () => {
  const first = asset(1, 77)
  const duplicate = asset(2, 77.00001, { confidence: 0.9 })
  const otherClass = asset(3, 77.00001, { asset_type: 'tree' })
  const far = asset(4, 77.001)
  const noEvidence = asset(5, 77, { panorama: null })
  const opposite = asset(6, 77, { panorama: { ...first.panorama!, heading: 180 } })
  const distinct = asset(7, 77, { panorama: {
    ...first.panorama!,
    bounding_region: { image_width: 1000, image_height: 1000, pixels: { x1: 600, y1: 100, x2: 800, y2: 500 } },
  } })
  assert.deepEqual(
    suppressLikelyDuplicateUrbanAssets([first, duplicate, otherClass, far, noEvidence, opposite, distinct])
      .map((item) => item.observation_id),
    [2, 3, 4, 5, 6, 7],
  )
})

test('preserves input order, human reviews, invalid boxes, and distinct statuses', () => {
  const first = asset(10, 77)
  const higher = asset(2, 77.00001, { confidence: 0.9 })
  const verified = asset(3, 77, { review_status: 'human_verified' })
  const rejected = asset(4, 77, { review_status: 'human_rejected' })
  const otherStatus = asset(5, 77, { review_status: 'pending' })
  const invalidBox = asset(6, 77, { panorama: {
    ...first.panorama!, bounding_region: { image_width: 1000, image_height: 1000,
      pixels: { x1: 100, y1: 100, x2: 100, y2: 500 } },
  } })
  assert.deepEqual(suppressLikelyDuplicateUrbanAssets([verified, first, rejected, higher, otherStatus, invalidBox])
    .map((item) => item.observation_id), [3, 4, 2, 5, 6])
})

test('matches nearby cameras across grid boundaries and wrapped headings', () => {
  const first = asset(1, 0, { panorama: { ...asset(1, 0).panorama!, heading: 359 } })
  const second = asset(2, -0.000001, { panorama: { ...asset(2, -0.000001).panorama!, heading: -1 } })
  assert.deepEqual(suppressLikelyDuplicateUrbanAssets([first, second]).map((item) => item.observation_id), [1])
})

test('consolidates multiple detections saved from the exact same Street View image', () => {
  const first = asset(10, 77, { panorama: { ...asset(10, 77).panorama!, panorama_id: 'same' } })
  const higher = asset(11, 77, { confidence: 0.95, panorama: {
    ...asset(11, 77).panorama!, panorama_id: 'same',
  } })
  const opposite = asset(12, 77, { panorama: {
    ...asset(12, 77).panorama!, panorama_id: 'same', heading: 180,
  } })
  const noPanorama = asset(13, 77, { panorama: null })

  assert.deepEqual(
    deduplicateUrbanAssetsBySavedImage([first, higher, opposite, noPanorama])
      .map((item) => item.observation_id),
    [11, 12, 13],
  )
})

test('building deduplication retains differing use, condition and human review', () => {
  const makeBuilding = (id: number, overrides: Partial<BuildingObservation> = {}): BuildingObservation => ({
    observation_id: id, run_id: 1, street_id: 's', road_id: 1, building_use: 'residential',
    confidence: 0.8, review_status: 'needs_review', analysis_timestamp: '',
    observation_location: { type: 'Point', coordinates: [77, 11] }, visible_floors: 1,
    commercial_activity: null, building_condition: 'good', frontage_type: null,
    use_confidence: null, floor_confidence: null, condition_confidence: null,
    attributes: {}, observation_metadata: {}, model: asset(id, 77).model,
    panorama: asset(id, 77).panorama, run_status: 'completed', run_target_reference: null,
    ...overrides,
  })
  const input = [makeBuilding(1), makeBuilding(2, { confidence: 0.9 }),
    makeBuilding(3, { building_use: 'commercial' }), makeBuilding(4, { building_condition: 'damaged' }),
    makeBuilding(5, { review_status: 'human_verified' })]
  assert.deepEqual(suppressLikelyDuplicateBuildings(input).map((item) => item.observation_id), [2, 3, 4, 5])
  assert.equal(input.length, 5)
})

test('visual deduplication retains different statuses and does not mutate saved results', () => {
  const results: UrbanVisualResults = {
    run_id: 1,
    views: [1, 2, 3].map((id) => ({
      job_id: id, road_id: 1, panorama_id: `pano-${id}`, heading: 0, pitch: 0, field_of_view: 90,
      latitude: 11, longitude: 77 + id * 0.000001, image_width: 640, image_height: 640,
      rejected_findings_count: 0, road_assessment_rejected: false,
      road: { status: 'unknown', material: 'unknown', evidence: '' },
      findings: [{
        observation_id: id, category: 'accessibility', feature: 'footpath',
        status: id === 3 ? 'suggestion' : 'visible', description: 'Visible',
        recommendation: id === 3 ? 'Review' : '', confidence: id / 4,
        bbox_1000: [100, 100, 300, 500],
      }],
    })),
  }
  const filtered = suppressLikelyDuplicateVisualFindings(results)
  assert.deepEqual(filtered.views.flatMap((view) => view.findings.map((item) => item.observation_id)), [2, 3])
  assert.equal(results.views[0].findings.length, 1)

  results.views[0].findings[0].maintenance_status = 'rectified'
  results.views[1].findings[0].maintenance_status = 'open'
  assert.deepEqual(
    suppressLikelyDuplicateVisualFindings(results).views.flatMap((view) => view.findings.map((item) => item.observation_id)),
    [1, 2, 3],
  )
})
