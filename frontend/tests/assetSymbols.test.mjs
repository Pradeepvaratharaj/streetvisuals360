import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/services/assetSymbols.ts', import.meta.url), 'utf8')
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText
const { assetSymbolDrawing, assetMarkerUrl } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`)

test('all five asset markers reuse the category artwork without external image requests', () => {
  assert.equal(Object.keys(assetSymbolDrawing).length, 5)
  for (const [type, drawing] of Object.entries(assetSymbolDrawing)) {
    const url = assetMarkerUrl(type, false, false)
    assert.ok(url.startsWith('data:image/svg+xml;'))
    assert.ok(decodeURIComponent(url).includes(drawing))
  }
})

test('selected markers stand out and verified positions differ from camera sightings', () => {
  assert.ok(decodeURIComponent(assetMarkerUrl('dustbin', true, false)).includes('#f59e0b'))
  assert.ok(decodeURIComponent(assetMarkerUrl('dustbin', false, false)).includes('#0f766e'))
  assert.ok(decodeURIComponent(assetMarkerUrl('dustbin', false, true)).includes('#7c3aed'))
})
