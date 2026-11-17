import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(
  new URL('../src/utils/mapObservationVisibility.ts', import.meta.url),
  'utf8',
)
const js = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText
const {
  googleMapTypeForModule,
  mapProviderForModule,
  observationIsVisibleForModule,
  roadOverlaysVisibleForModule,
  shouldShowUrbanInventory,
} = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`)

test('satellite intelligence exclusively uses the Google satellite basemap', () => {
  assert.equal(mapProviderForModule('satellite', 'maplibre'), 'google')
  assert.equal(mapProviderForModule('satellite', 'google'), 'google')
  assert.equal(googleMapTypeForModule('satellite'), 'satellite')
  assert.equal(googleMapTypeForModule('urban'), 'roadmap')
  assert.equal(googleMapTypeForModule('property'), 'roadmap')
})

test('satellite intelligence hides all road overlays', () => {
  assert.equal(roadOverlaysVisibleForModule('satellite'), false)
  assert.equal(roadOverlaysVisibleForModule('urban'), true)
  assert.equal(roadOverlaysVisibleForModule('property'), true)
})

test('non-satellite modules preserve the officer preferred map provider', () => {
  assert.equal(mapProviderForModule('urban', 'maplibre'), 'maplibre')
  assert.equal(mapProviderForModule('property', 'google'), 'google')
})

test('urban inventory markers require the urban module and a selected, queried, or loaded inventory', () => {
  assert.equal(shouldShowUrbanInventory('urban', false, false), false)
  assert.equal(shouldShowUrbanInventory('urban', true, false), true)
  assert.equal(shouldShowUrbanInventory('urban', false, true), true)
  assert.equal(shouldShowUrbanInventory('urban', false, false, true), true)
  assert.equal(shouldShowUrbanInventory('property', true, true), false)
  assert.equal(shouldShowUrbanInventory('satellite', false, false, true), false)
})

test('query-result markers are isolated by active intelligence module', () => {
  assert.equal(observationIsVisibleForModule('urban', 'asset'), true)
  assert.equal(observationIsVisibleForModule('urban', 'building'), false)
  assert.equal(observationIsVisibleForModule('property', 'building'), true)
  assert.equal(observationIsVisibleForModule('property', 'asset'), false)
  assert.equal(observationIsVisibleForModule('satellite', 'asset'), false)
  assert.equal(observationIsVisibleForModule('satellite', 'building'), false)
})
