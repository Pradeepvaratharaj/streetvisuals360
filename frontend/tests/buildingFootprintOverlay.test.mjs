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
  INITIAL_SATELLITE_FOOTPRINT_SOURCES,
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

test('building property classifications use blue residential and red commercial polygons', () => {
  assert.equal(FOOTPRINT_USE_STYLE.residential.color, '#2563eb')
  assert.equal(FOOTPRINT_USE_STYLE.commercial.color, '#dc2626')
})

test('classification polygons appear only for the pressed building-use filter', () => {
  assert.equal(buildingUsePolygonIsVisible('residential', null), false)
  assert.equal(buildingUsePolygonIsVisible('residential', 'residential'), true)
  assert.equal(buildingUsePolygonIsVisible('commercial', 'residential'), false)
  assert.equal(buildingUsePolygonIsVisible('commercial', 'commercial'), true)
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
