const test = require('node:test')
const assert = require('node:assert/strict')

test('SQL-free mode requires both server availability and the explicit UI selection', async () => {
  const { supportsText2Sql, usesText2Sql } = await import('../src/utils/text2sqlMode.js')
  assert.equal(supportsText2Sql(null), false)
  assert.equal(usesText2Sql({ text2sql_enabled: false }, true), false)
  assert.equal(usesText2Sql({ text2sql_enabled: 'true' }, true), false)
  assert.equal(usesText2Sql({ text2sql_enabled: true }, false), false)
  assert.equal(usesText2Sql({ text2sql_enabled: true }, true), true)
})
