import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(
  new URL('../src/utils/workspaceLanguage.ts', import.meta.url),
  'utf8',
)
const js = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText
const { translateWorkspaceText } = await import(
  `data:text/javascript;base64,${Buffer.from(js).toString('base64')}`
)

test('workspace labels have meaningful Tamil translations', () => {
  assert.equal(translateWorkspaceText('Urban Intelligence', 'ta'), 'நகர்ப்புற நுண்ணறிவு')
  assert.equal(translateWorkspaceText('Commercial', 'ta'), 'வணிகம்')
  assert.equal(translateWorkspaceText('Street View', 'ta'), 'தெருக் காட்சி')
  assert.equal(translateWorkspaceText('Official study area', 'ta'), 'அதிகாரப்பூர்வ ஆய்வுப் பகுதி')
})

test('dynamic workspace labels retain their values in Tamil', () => {
  assert.equal(translateWorkspaceText('Ward 29', 'ta'), 'வார்டு 29')
  assert.equal(translateWorkspaceText('Page 2 of 8', 'ta'), 'பக்கம் 2 / 8')
})

test('English mode preserves the original label', () => {
  assert.equal(translateWorkspaceText('Urban Intelligence', 'en'), 'Urban Intelligence')
})

test('building classification labels use the requested Tamil wording', () => {
  assert.equal(translateWorkspaceText('Residential + Commercial', 'ta'), 'குடியிருப்பு மற்றும் வணிகம்')
  assert.equal(translateWorkspaceText('Religious', 'ta'), 'வழிபாட்டுத் தலங்கள்')
  assert.equal(translateWorkspaceText('Educational', 'ta'), 'கல்விக்கூடங்கள்')
  assert.equal(translateWorkspaceText('Government Building', 'ta'), 'அரசு கட்டிடம்')
  assert.equal(translateWorkspaceText('Visible Signage / OCR', 'ta'), 'பெயர்ப் பலகைகள்')
})

test('secondary study-area controls are bilingual', () => {
  assert.equal(translateWorkspaceText('Secondary boundary', 'ta'), 'துணை எல்லை')
  assert.equal(translateWorkspaceText('Thiruparankundram', 'ta'), 'திருப்பரங்குன்றம்')
  assert.equal(translateWorkspaceText('Choose boundary to view', 'ta'), 'காண வேண்டிய எல்லையைத் தேர்ந்தெடுக்கவும்')
  assert.equal(translateWorkspaceText('Coimbatore · Ward 29 · Primary', 'ta'), 'Coimbatore · வார்டு 29 · முதன்மை')
  assert.equal(translateWorkspaceText('Thiruparankundram · Custom secondary', 'ta'), 'திருப்பரங்குன்றம் · தனிப்பயன் துணை எல்லை')
  assert.equal(translateWorkspaceText('Custom boundary · Ward 97 + marked extension', 'ta'), 'தனிப்பயன் எல்லை · வார்டு 97 + குறிக்கப்பட்ட விரிவாக்கம்')
})
