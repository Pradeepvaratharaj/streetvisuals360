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
  observationIsVisibleForModule,
  shouldShowUrbanInventory,
} = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`)

test('urban inventory markers require the urban module and an explicit asset selection or query', () => {
  assert.equal(shouldShowUrbanInventory('urban', false, false), false)
  assert.equal(shouldShowUrbanInventory('urban', true, false), true)
  assert.equal(shouldShowUrbanInventory('urban', false, true), true)
  assert.equal(shouldShowUrbanInventory('property', true, true), false)
  assert.equal(shouldShowUrbanInventory('satellite', true, true), false)
})

test('query-result markers are isolated by active intelligence module', () => {
  assert.equal(observationIsVisibleForModule('urban', 'asset'), true)
  assert.equal(observationIsVisibleForModule('urban', 'building'), false)
  assert.equal(observationIsVisibleForModule('property', 'building'), true)
  assert.equal(observationIsVisibleForModule('property', 'asset'), false)
  assert.equal(observationIsVisibleForModule('satellite', 'asset'), false)
  assert.equal(observationIsVisibleForModule('satellite', 'building'), false)
})
