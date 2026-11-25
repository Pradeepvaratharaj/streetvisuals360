import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(
  new URL('../src/utils/buildingFootprintOverlay.ts', import.meta.url),
  'utf8',
)
const js = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText
const {
  buildingUsePopupSummaries,
  buildingUsePolygonIsVisible,
  FOOTPRINT_USE_STYLE,
  streetViewEvidenceLabel,
  INITIAL_SATELLITE_FOOTPRINT_SOURCES,
  matchSolarPotential,
  modeledRoofShapeFromSegments,
  rooftopSummaryRows,
  satelliteFootprintIsVisible,
} = await import(
  `data:text/javascript;base64,${Buffer.from(js).toString('base64')}`
)

test('satellite popup building use comes from the Building Properties overlay', () => {
  const summaries = buildingUsePopupSummaries({
    type: 'FeatureCollection',
    counts: { residential: 1, commercial: 0, other: 0, unclassified: 0 },
    features: [{
      type: 'Feature',
      geometry: { type: 'Polygon', coordinates: [] },
      properties: {
        source: 'open_buildings',
        footprint_id: 'building-17',
        use_class: 'residential',
        observations: 3,
        area_m2: 120,
        confidence: 0.86,
      },
    }],
  })
  assert.deepEqual(summaries['open_buildings:building-17'], {
    useClass: 'residential',
    observations: 3,
  })
})

test('building property classifications use blue residential, red commercial, and yellow mixed-use polygons', () => {
  assert.equal(FOOTPRINT_USE_STYLE.residential.color, '#2563eb')
  assert.equal(FOOTPRINT_USE_STYLE.commercial.color, '#dc2626')
  assert.equal(FOOTPRINT_USE_STYLE.mixed_use.color, '#eab308')
})

test('classification polygons appear only for the pressed building-use filter', () => {
  assert.equal(buildingUsePolygonIsVisible('residential', null), false)
  assert.equal(buildingUsePolygonIsVisible('residential', 'residential'), true)
  assert.equal(buildingUsePolygonIsVisible('commercial', 'residential'), false)
  assert.equal(buildingUsePolygonIsVisible('commercial', 'commercial'), true)
  assert.equal(buildingUsePolygonIsVisible('mixed_use', 'mixed_use'), true)
  assert.equal(buildingUsePolygonIsVisible('mixed_use', 'residential'), false)
})

test('classified building popup exposes saved Street View evidence availability', () => {
  assert.equal(streetViewEvidenceLabel(202), 'Opening saved building view')
  assert.equal(streetViewEvidenceLabel(null), 'Not available')
  assert.equal(streetViewEvidenceLabel('202'), 'Not available')
})

test('satellite map enables Open Buildings with OSM only as a fallback', () => {
  assert.deepEqual(INITIAL_SATELLITE_FOOTPRINT_SOURCES, {
    open_buildings: true,
    osm: true,
  })
})

test('matched OSM polygons are hidden while OSM-only gaps remain visible', () => {
  const enabled = { open_buildings: true, osm: true }
  assert.equal(satelliteFootprintIsVisible('open_buildings', 'open_matched', enabled), true)
  assert.equal(satelliteFootprintIsVisible('open_buildings', 'open_only', enabled), true)
  assert.equal(satelliteFootprintIsVisible('osm', 'osm_matched', enabled), false)
  assert.equal(satelliteFootprintIsVisible('osm', 'osm_only', enabled), true)
})

test('verified visible solar is presented as already installed', () => {
  const rows = rooftopSummaryRows({
    roofShape: null,
    roofMaterial: null,
    aiMaterialGuess: null,
    solarStatus: 'visible',
    panelCount: 4,
  })
  assert.deepEqual(
    rows.find(([label]) => label === 'Installed solar'),
    ['Installed solar', 'Solar is already installed (visible in reviewed imagery)'],
  )
})

test('missing solar evidence remains not analyzed', () => {
  const rows = rooftopSummaryRows({
    roofShape: null,
    roofMaterial: null,
    aiMaterialGuess: null,
    solarStatus: 'not_analyzed',
    panelCount: null,
  })
  assert.deepEqual(
    rows.find(([label]) => label === 'Installed solar'),
    ['Installed solar', 'Not analyzed'],
  )
})

test('Google Solar roof segments produce conservative modeled roof shapes', () => {
  assert.deepEqual(modeledRoofShapeFromSegments([
    { area_m2: 90, pitch_degrees: 3 },
    { area_m2: 10, pitch_degrees: 12 },
  ]), { shape: 'flat', weightedPitchDegrees: 3.9 })
  assert.deepEqual(modeledRoofShapeFromSegments([
    { area_m2: 80, pitch_degrees: 15 },
    { area_m2: 20, pitch_degrees: 5 },
  ]), { shape: 'sloped', weightedPitchDegrees: 13 })
  assert.equal(modeledRoofShapeFromSegments([
    { area_m2: 100, pitch_degrees: 8.5 },
  ]), null)
})

test('human rooftop type takes precedence over a modeled Solar API type', () => {
  const modeled = rooftopSummaryRows({
    roofShape: null,
    roofMaterial: null,
    aiMaterialGuess: null,
    solarStatus: null,
    panelCount: null,
    modeledRoofShape: 'sloped',
    modeledRoofPitchDegrees: 13.5,
  }, null, false, false)
  assert.deepEqual(
    modeled.find(([label]) => label === 'Rooftop type'),
    ['Rooftop type', 'sloped (Google Solar API model; 13.5° area-weighted pitch)'],
  )
  const reviewed = rooftopSummaryRows({
    roofShape: 'flat',
    roofMaterial: null,
    aiMaterialGuess: null,
    solarStatus: null,
    panelCount: null,
    modeledRoofShape: 'sloped',
    modeledRoofPitchDegrees: 13.5,
  }, null, false, false)
  assert.deepEqual(
    reviewed.find(([label]) => label === 'Rooftop type'),
    ['Rooftop type', 'flat (human-reviewed)'],
  )
})

test('solar potential is bound to the exact canonical pilot building before spatial fallback', () => {
  const buildings = [
    {
      id: 'open_buildings:7', latitude: 11.03, longitude: 76.98,
      building_type: 'unknown', panels_count: 3, estimated_capacity_kw: 1.2,
      estimated_monthly_generation_kwh: 150, imagery_quality: 'BASE',
      solar_status: 'potential', roof_segment_count: 0, roof_area_m2: 0, roof_segments: [],
    },
    {
      id: 'open_buildings:19', latitude: 11.03001, longitude: 76.98001,
      building_type: 'unknown', panels_count: 6, estimated_capacity_kw: 2.4,
      estimated_monthly_generation_kwh: 300, imagery_quality: 'BASE',
      solar_status: 'potential', roof_segment_count: 0, roof_area_m2: 0, roof_segments: [],
    },
  ]
  assert.equal(
    matchSolarPotential(buildings, null, { lat: 11.03, lng: 76.98 }, 'open_buildings:19')?.id,
    'open_buildings:19',
  )
})

test('large solar screening remains a candidate rather than an installed-solar claim', () => {
  const rows = rooftopSummaryRows({
    roofShape: null,
    roofMaterial: null,
    aiMaterialGuess: null,
    solarStatus: 'coverage_unavailable',
    panelCount: null,
    largeSolarStatus: 'large_array_candidate',
    largeSolarConfidence: 0.72,
    largeSolarEvidence: 'Coherent multi-pixel dark rectangular pattern.',
  })
  assert.deepEqual(
    rows.find(([label]) => label === 'Large solar-array screen'),
    ['Large solar-array screen', 'Candidate detected (72% confidence) – needs verification'],
  )
})
