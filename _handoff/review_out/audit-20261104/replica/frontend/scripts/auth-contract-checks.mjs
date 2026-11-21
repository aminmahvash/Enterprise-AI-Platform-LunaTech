// Isolated HTTP-client contracts. These do not simulate a successful login.
import assert from 'node:assert/strict'
import { ApiError, askQuestion, listFiles, streamLocalQuestion } from '../src/services/api.js'

const calls = []
globalThis.fetch = async (url, options = {}) => {
  calls.push({ url, options })
  return {
    ok: false, status: 401,
    headers: new Headers({ 'WWW-Authenticate': 'Bearer' }),
    json: async () => ({ detail: 'AUTH_REQUIRED' }),
  }
}
let callbacks = 0
for (const invoke of [
  () => listFiles(),
  () => askQuestion('synthetic'),
  () => streamLocalQuestion('synthetic', {}, {
    onStarted: () => callbacks++, onMeta: () => callbacks++,
    onChunk: () => callbacks++, onDone: () => callbacks++,
  }),
]) {
  await assert.rejects(invoke, error => error instanceof ApiError && error.status === 401 && error.message === 'AUTH_REQUIRED')
}
assert.deepEqual(calls.map(call => call.url), ['/api/files', '/api/chat', '/api/chat/stream'])
for (const { options } of calls) {
  assert.equal(options.credentials, 'same-origin')
  assert.equal(new Headers(options.headers).has('Authorization'), false)
  assert.equal(new Headers(options.headers).has('X-User-ID'), false)
  assert.equal(new Headers(options.headers).has('X-Organization-ID'), false)
}
assert.equal(callbacks, 0)
console.log('PASS: files, normal chat and SSE use same-origin credentials and reject 401; no invented identity or successful stream')
