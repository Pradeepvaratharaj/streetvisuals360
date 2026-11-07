import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(
  new URL('../src/utils/solarPotentialCapacityInput.ts', import.meta.url),
  'utf8',
)
const js = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText
const { calculateScaledSolarEstimates } = await import(
  `data:text/javascript;base64,${Buffer.from(js).toString('base64')}`
)

test('manual capacity scales generation and bill offset proportionally', () => {
  const result = calculateScaledSolarEstimates(3, 82, 22374.4, 105159.68, 258424.32)
  assert.equal(result.bimonthlyGenerationUnits.toFixed(1), '818.6')
  assert.equal(result.bimonthlyBillOffsetMinInr.toFixed(2), '3847.31')
  assert.equal(result.bimonthlyBillOffsetMaxInr.toFixed(2), '9454.55')
})

test('clearing manual capacity restores maximum estimates', () => {
  assert.deepEqual(
    calculateScaledSolarEstimates(null, 82, 22374.4, 105159.68, 258424.32),
    {
      bimonthlyGenerationUnits: 22374.4,
      bimonthlyBillOffsetMinInr: 105159.68,
      bimonthlyBillOffsetMaxInr: 258424.32,
    },
  )
})
