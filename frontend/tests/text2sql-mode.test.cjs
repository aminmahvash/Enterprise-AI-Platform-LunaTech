const test = require('node:test')
const assert = require('node:assert/strict')

test('SQL-free mode requires both server availability and the explicit UI selection', async () => {
  const { supportsText2Sql, usesText2Sql } = await import('../src/utils/text2sqlMode.js')
  assert.equal(supportsText2Sql(null), false)
  assert.equal(usesText2Sql({ text2sql_enabled: false }, true), false)
  assert.equal(usesText2Sql({ text2sql_enabled: 'true' }, true), false)
  assert.equal(usesText2Sql({ text2sql_enabled: true }, false), false)
  assert.equal(usesText2Sql({ text2sql_enabled: true }, true), true)
  assert.equal(usesText2Sql({ capabilities: { text2sql: true } }, true), true)
  assert.equal(usesText2Sql({ capabilities: { text2sql: true } }, false), false)
  assert.equal(usesText2Sql({ capabilities: { text2sql: false } }, true), false)
})

test('owner SQL-free request forwards the selected model to the same-origin route', async () => {
  const { askText2Sql } = await import('../src/services/api.js')
  const original = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options })
    return new Response(JSON.stringify({ status: 'done' }), { headers: { 'content-type': 'application/json' } })
  }
  try {
    await askText2Sql({ question: 'نمونه', providerMode: 'gemini', model: 'gemini-3.5-flash-lite' })
    assert.equal(calls[0].url, '/api/text2sql')
    assert.equal(calls[0].options.credentials, 'same-origin')
    assert.deepEqual(JSON.parse(calls[0].options.body), {
      enabled: true, question: 'نمونه', provider_mode: 'gemini', model: 'gemini-3.5-flash-lite',
    })
  } finally {
    globalThis.fetch = original
  }
})
