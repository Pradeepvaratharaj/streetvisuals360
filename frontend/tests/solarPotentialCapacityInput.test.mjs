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
  const result = calculateScaledSolarEstimates(3, 82, 11187.2, 55376.64, 135924.48)
  assert.equal(result.monthlyGenerationKwh.toFixed(1), '409.3')
  assert.equal(result.monthlyBillOffsetMinInr.toFixed(2), '2025.97')
  assert.equal(result.monthlyBillOffsetMaxInr.toFixed(2), '4972.85')
})

test('clearing manual capacity restores maximum estimates', () => {
  assert.deepEqual(
    calculateScaledSolarEstimates(null, 82, 11187.2, 55376.64, 135924.48),
    {
      monthlyGenerationKwh: 11187.2,
      monthlyBillOffsetMinInr: 55376.64,
      monthlyBillOffsetMaxInr: 135924.48,
    },
  )
})
