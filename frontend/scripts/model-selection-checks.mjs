import assert from 'node:assert/strict'
import { readModelSelection, saveModelSelection, activateModelProfile, applyChatProfile, modelSelectionWarning, modelMatchesProvider } from '../src/utils/modelSelection.js'
import { geminiSyntheticHealth, readCloudConnection, saveCloudConnection } from '../src/services/api.js'
const values = new Map()
const storage = { getItem: (key) => values.get(key), setItem: (key, value) => values.set(key, value) }
const models = [{ id: 'A', provider: 'local', available: true }, { id: 'B', provider: 'local', available: true }, { id: 'A', provider: 'openai', available: true }]
assert.deepEqual(readModelSelection(storage), { provider: 'local', model: 'auto' })
values.set('selectedModel', 'A')
assert.equal(readModelSelection(storage).model, 'A')
saveModelSelection(storage, 'cloud', 'A')
assert.deepEqual(readModelSelection(storage), { provider: 'cloud', model: 'A' })
saveModelSelection(storage, 'custom', 'openai/gpt-oss-120b')
assert.deepEqual(readModelSelection(storage), { provider: 'custom', model: 'openai/gpt-oss-120b' })
const profile = { id: 'synthetic-profile', provider: 'custom', model: 'openai/gpt-oss-120b' }
let persistentSelections = 0
let requestSelections = 0
const chooseProfile = async () => { persistentSelections++; return { profiles: [profile] } }
await applyChatProfile(profile, profile.id, chooseProfile, { onActivateConnection: () => { requestSelections++ } })
assert.equal(persistentSelections, 0, 'Reusing the existing active profile must not write persistent settings')
assert.equal(requestSelections, 1)
await applyChatProfile(profile, 'another-profile', chooseProfile, { onActivateConnection: () => { requestSelections++ } })
assert.equal(persistentSelections, 1)
assert.equal(requestSelections, 2)
let atomicCalls = 0
activateModelProfile(profile, {
  onActivateConnection: (provider, model, id) => {
    atomicCalls += 1
    assert.equal(id, profile.id)
    saveModelSelection(storage, provider, model)
  },
  onProviderModeChange: () => assert.fail('stale legacy provider setter ran after atomic activation'),
  onModelChange: () => assert.fail('stale legacy model setter ran after atomic activation'),
})
assert.equal(atomicCalls, 1)
assert.deepEqual(readModelSelection(storage), { provider: 'custom', model: profile.model })
const legacyCalls = []
activateModelProfile(profile, {
  onProviderModeChange: (value) => legacyCalls.push(value),
  onModelChange: (value) => legacyCalls.push(value),
})
assert.deepEqual(legacyCalls, ['custom', profile.model])
assert.equal(modelSelectionWarning('local', 'A', models, 'ready'), '')
assert.equal(modelSelectionWarning('cloud', 'B', models, 'ready').length > 0, true)
assert.equal(modelSelectionWarning('local', 'missing', models, 'ready').length > 0, true)
assert.equal(modelSelectionWarning('local', 'A', models, 'error').length > 0, true)
assert.equal(modelSelectionWarning('local', 'A', [], 'loading').length > 0, true)
assert.equal(modelSelectionWarning('local', 'auto', [], 'ready').length > 0, true)
// Delayed discovery validates current selection without rewriting persisted choice.
saveModelSelection(storage, 'local', 'B')
modelSelectionWarning('local', 'B', models, 'ready')
assert.deepEqual(readModelSelection(storage), { provider: 'local', model: 'B' })
assert.equal(modelSelectionWarning('local', 'embedding', [{ id: 'embedding', provider: 'local', available: true, capabilities: ['embedding'] }], 'ready').length > 0, true)
const gemini = { id: 'fixture-gemini', provider: 'gemini', available: false, capabilities: ['text'] }
assert.equal(modelMatchesProvider(gemini, 'cloud'), false)
assert.equal(modelMatchesProvider(gemini, 'gemini'), true)
assert.equal(modelMatchesProvider(gemini, 'auto'), false)
assert.equal(modelMatchesProvider(gemini, 'local'), false)
assert.equal(modelSelectionWarning('cloud', gemini.id, [gemini], 'ready').length > 0, true)
assert.equal(modelSelectionWarning('cloud', 'auto', [gemini], 'ready').length > 0, true)
assert.deepEqual(readModelSelection(storage), { provider: 'local', model: 'B' })
saveModelSelection(storage, 'gemini', 'fixture-gemini')
assert.deepEqual(readModelSelection(storage), { provider: 'gemini', model: 'fixture-gemini' })
assert.equal(modelSelectionWarning('gemini', 'fixture-gemini', [{ ...gemini, available: true }], 'ready'), '')
assert.equal(modelSelectionWarning('gemini', 'auto', [{ ...gemini, available: true }], 'ready').length > 0, true)
console.log('PASS: selection/persistence/provider checks and Gemini cloud visibility/blocked selection; browser refresh not claimed')
const savedFetch = globalThis.fetch
try {
  const requests = []
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options })
    return { ok: true, json: async () => ({ status: 'success', dataset: 'synthetic', response: 'OK' }) }
  }
  assert.equal((await geminiSyntheticHealth()).response, 'OK')
  assert.equal(requests[0].url, '/api/llm/health')
  assert.equal(requests[0].options.method, 'POST')
  assert.equal(requests[0].options.credentials, 'same-origin')
  assert.deepEqual(JSON.parse(requests[0].options.body), { provider: 'gemini' })
  await saveCloudConnection({ provider: 'gemini', model: 'fixture-gemini', api_key: 'SYNTHETIC_UI_KEY', enabled: true })
  assert.equal(requests[1].url, '/api/llm/connection')
  assert.equal(requests[1].options.method, 'PUT')
  assert.equal(JSON.parse(requests[1].options.body).api_key, 'SYNTHETIC_UI_KEY')
  await readCloudConnection()
  assert.equal(requests[2].url, '/api/llm/connection')
  assert.equal([...values.values()].join('').includes('SYNTHETIC_UI_KEY'), false)
  globalThis.fetch = async () => ({ ok: false, status: 403, headers: new Headers(),
    json: async () => ({ detail: 'synthetic probe disabled' }) })
  await assert.rejects(geminiSyntheticHealth(), /synthetic probe disabled/)
  console.log('PASS: fixed Gemini health payload and HTTP failure propagation; no real API requests')
} finally {
  globalThis.fetch = savedFetch
}
