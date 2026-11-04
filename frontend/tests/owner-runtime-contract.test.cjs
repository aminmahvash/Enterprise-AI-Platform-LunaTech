const test = require('node:test')
const assert = require('node:assert/strict')
test('runtime evidence is server supplied and rejects unknown identifiers', async () => {
  const { runtimeEvidence } = await import('../src/services/api.js')
  assert.deepEqual(runtimeEvidence(new Headers({ 'x-lunatech-build': '0123456789abcdef', 'x-lunatech-port': '18004' })), { runtime_build_id: '0123456789abcdef', service_port: 18004 })
  assert.deepEqual(runtimeEvidence(new Headers({ 'x-lunatech-build': 'unverified', 'x-lunatech-port': '8000' })), {})
})
test('two valid rows settle as data, not an error; invalid envelopes still fail', async () => {
  const { settledStatus, showResultTable } = await import('../src/utils/messageState.js')
  const meta = { source_type: 'prepared_sql', intent: 'DATA', status: 'done', query_executed: true, row_count: 2 }
  assert.equal(settledStatus(meta, 'prepared_sql'), 'done')
  assert.equal(showResultTable({ meta, table: { columns: ['title'], rows: [{ title: 'SYNTHETIC_A' }, { title: 'SYNTHETIC_B' }] } }), true)
  assert.equal(settledStatus({ ...meta, intent: undefined }, 'prepared_sql'), 'error')
  assert.equal(settledStatus({ ...meta, status: 'execution_failed' }, 'prepared_sql'), 'error')
})
