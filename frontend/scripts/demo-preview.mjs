import { createHash, randomUUID } from 'node:crypto'
import { readFile, readdir } from 'node:fs/promises'
import { createServer } from 'node:http'
import { extname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = fileURLToPath(new URL('../', import.meta.url))
const dist = join(frontend, 'dist-owner-pilot')
const origin = 'http://127.0.0.1:18005'
const rawFixtures = await readFile(join(frontend, 'tests', 'fixtures', 'demo-chat.json'))
const cases = JSON.parse(rawFixtures)
const assetHash = createHash('sha256').update(rawFixtures)
const mime = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8' }
const assets = new Map()
for (const entry of (await readdir(dist, { recursive: true })).sort()) {
  const type = mime[extname(entry)]
  if (!type) continue
  const url = '/' + entry.replaceAll('\\', '/')
  const content = await readFile(join(dist, entry))
  assets.set(url, { type, content })
  assetHash.update(url).update(content)
}
const build = assetHash.digest('hex').slice(0, 16)
const models = [{ id: 'qwen2.5:14B', provider: 'local', available: true, display: 'TEST · مدل نمونه', capabilities: ['text'] }]
const readOnly = new Map([
  ['/api/local-owner/status', { owner_session: true, authenticated: true, fixture_mode: true }],
  ['/api/chat/models', { models }],
  ['/api/files', []],
  ['/api/local-pilot', { mock_mode: true, local_test: true, owner_session: true, build_id: build,
    model: models[0].id, provider: 'local', model_choices: models }],
  ['/api/ui_info', { tables: [
    { name: 'Incident', label: 'تیکت' }, { name: 'AnnotationBase', label: 'یادداشت' },
  ], today: [{ provider: 'local', model: models[0].id, requests: 1, timings: 1, elapsed_ms: 450,
    input_tokens: 256, output_tokens: 74, total_tokens: 330, usage_samples: 1 }],
  knowledge: { enabled: false } }],
])
const byQuestion = new Map([
  ['تیکت‌های باز را نشان بده', 'list'],
  ['قدیمی‌ترین تیکت باز کدام است؟', 'record'],
  ['برای این تیکت چه پاسخی بدهم؟', 'record'],
  ['نام نمونه را پیدا کن', 'clarification'],
  ['مشتری', 'list'],
  ['خطای نمونه را نشان بده', 'error'],
])
const security = {
  'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
  'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
}
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i
const sendJson = (res, code, body) => {
  res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' })
  res.end(JSON.stringify(body))
}

async function chat(req, res, stream) {
  let raw = ''
  for await (const chunk of req) {
    raw += chunk
    if (raw.length > 65536) return sendJson(res, 413, { detail: 'TEST · اندازهٔ پیام زیاد است.' })
  }
  let payload
  try { payload = JSON.parse(raw) } catch { return sendJson(res, 400, { detail: 'TEST · ورودی نامعتبر است.' }) }
  const { session_id, request_id, question } = payload || {}
  const fixture = cases[byQuestion.get(question) || 'error']
  const response = { ...fixture,
    session_id: uuid.test(session_id) ? session_id : randomUUID(),
    request_id: uuid.test(request_id) ? request_id : randomUUID(),
  }
  res.setHeader('X-Lunatech-Build', build)
  res.setHeader('X-Lunatech-Port', '18005')
  if (!stream) return sendJson(res, 200, response)
  const envelope = { request_id: response.request_id, session_id: response.session_id }
  const event = (type, fields) => 'data: ' + JSON.stringify({ type, ...envelope, ...fields }) + '\n\n'
  res.writeHead(200, { 'Content-Type': 'text/event-stream; charset=utf-8' })
  res.write(event('stream_started', {}))
  res.write(event('meta', { kind: response.kind, sources: response.sources, table: response.table,
    meta: response.meta, provider: response.provider, model: response.model }))
  res.write(event('token', { content: response.answer }))
  res.end(event('done', { usage: response.usage, provider: response.provider, model: response.model }))
}

const server = createServer(async (req, res) => {
  for (const [key, value] of Object.entries(security)) res.setHeader(key, value)
  if (req.headers.host !== '127.0.0.1:18005' || (req.headers.origin && req.headers.origin !== origin)) {
    return sendJson(res, 403, { detail: 'TEST · فقط همین مبدأ محلی مجاز است.' })
  }
  const { pathname } = new URL(req.url, origin)
  if (req.method === 'GET' && readOnly.has(pathname)) return sendJson(res, 200, readOnly.get(pathname))
  if (req.method === 'POST' && (pathname === '/api/chat' || pathname === '/api/chat/stream')) {
    return chat(req, res, pathname.endsWith('/stream')).catch(() => {
      if (!res.headersSent) sendJson(res, 400, { detail: 'TEST · درخواست خوانده نشد.' })
      else res.end()
    })
  }
  if (req.method === 'POST' && /^\/api\/chat\/stream\/[0-9a-f-]+\/cancel$/i.test(pathname)) {
    return sendJson(res, 200, { cancelled: true })
  }
  if (req.method === 'GET' && pathname === '/favicon.ico') { res.writeHead(204); return res.end() }
  const asset = assets.get(pathname === '/' ? '/index.html' : pathname)
  if (req.method !== 'GET' || !asset) return sendJson(res, 404, { detail: 'TEST · مسیر موجود نیست.' })
  res.writeHead(200, { 'Content-Type': asset.type })
  res.end(asset.content)
})
server.listen(18005, '127.0.0.1', () => console.log(JSON.stringify({ mode: 'TEST', origin, pid: process.pid, build })))
