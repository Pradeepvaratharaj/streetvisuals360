import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/services/api.ts', import.meta.url), 'utf8')
  .replace('import.meta.env.VITE_API_BASE_URL', 'undefined')
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText
let sequence = 0
const api = () => import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}#${sequence++}`)
const ok = (body) => ({ ok: true, json: async () => body })

test('explicit start requests four directions using session CSRF, not a private inference key', async (t) => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, options })
    return ok(url.endsWith('/auth/analysis/session') ? { csrf_token: 'test-only-csrf' } : { run_id: 1 })
  })
  await (await api()).startUrbanAssetStreetBatch('street-1')
  const request = calls[1].options
  assert.equal(JSON.parse(request.body).max_views_per_panorama, 4)
  assert.equal(request.credentials, 'include')
  assert.equal(request.headers['X-SV360-CSRF-Token'], 'test-only-csrf')
  assert.equal(request.headers['X-Urban-Asset-Inference-Key'], undefined)
})

test('map inventory and counts request reviewed unique identities', async (t) => {
  const urls = []
  t.mock.method(globalThis, 'fetch', async (url) => { urls.push(url); return ok({}) })
  const client = await api()
  await client.fetchUrbanAssetCounts({ verifiedUnique: true })
  await client.fetchUrbanAssetObservations({ verifiedUnique: true, assetType: 'dustbin' })
  assert.ok(urls.every((url) => url.includes('verified_unique=true')))
  assert.ok(urls[1].includes('asset_type=dustbin'))
})

test('identity correction is an explicit authenticated review, not new analysis', async (t) => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, options })
    return ok(url.endsWith('/auth/analysis/session') ? { csrf_token: 'test-only-csrf' } : { asset_id: null })
  })
  await (await api()).confirmAssetIdentity(1, [8], 'Incorrect link', null, true)
  assert.ok(calls[1].url.endsWith('/1/identity-review'))
  assert.equal(JSON.parse(calls[1].options.body).return_to_review, true)
  assert.equal(calls.length, 2)
})

test('area preview cannot start imagery processing', async (t) => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, options })
    return ok(url.endsWith('/auth/analysis/session') ? { csrf_token: 'test-only-csrf' } : { total_viewpoints: 8 })
  })
  await (await api()).previewAreaAnalysis()
  assert.equal(calls.length, 2)
  assert.ok(calls[1].url.endsWith('/area-batches/preview'))
  assert.equal(calls[1].options.method, undefined)
})

test('area start sends exact preview identity and approved image budget with CSRF', async (t) => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, options })
    return ok(url.endsWith('/auth/analysis/session') ? { csrf_token: 'test-only-csrf' } : { run_id: 7 })
  })
  await (await api()).startAreaAnalysis({ plan_id: 'test-plan', new_image_requests: 8 })
  assert.deepEqual(JSON.parse(calls[1].options.body), { plan_id: 'test-plan', approved_image_budget: 8, confirm_billable_requests: true })
  assert.equal(calls[1].options.headers['X-SV360-CSRF-Token'], 'test-only-csrf')
})

test('area pause is explicit and does not schedule a replacement run', async (t) => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, options })
    return ok(url.endsWith('/auth/analysis/session') ? { csrf_token: 'test-only-csrf' } : {})
  })
  await (await api()).controlAreaAnalysis(7, true)
  assert.ok(calls[1].url.endsWith('/area-batches/7/control'))
  assert.deepEqual(JSON.parse(calls[1].options.body), { paused: true })
})
