// API base is configurable at build time via VITE_API_BASE.
// Default '/api' works behind IIS reverse proxy / Vite proxy in dev.
const API_BASE = import.meta.env?.VITE_API_BASE?.replace(/\/$/, '') || '/api'

export async function localPilotInfo() {
  const res = await fetch(`${API_BASE}/local-pilot`, { credentials: 'same-origin' })
  if (res.status === 404) return null
  return handle(res)
}

export async function askText2Sql({ question, choice, sessionId, providerMode, model }) {
  const res = await fetch('/api/text2sql', {
    method: 'POST', credentials: 'same-origin', cache: 'no-store',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled: true, question, choice, session_id: sessionId, provider_mode: providerMode, model }),
  })
  return handle(res)
}

export async function readOwnerDashboard(refresh = false, signal) {
  return handle(await fetch(API_BASE + '/dashboard/owner' + (refresh ? '/refresh' : ''), {
    method: refresh ? 'POST' : 'GET', credentials: 'same-origin', cache: 'no-store', signal,
  }))
}

export async function readUiInfo() {
  const res = await fetch(API_BASE + '/ui_info', { credentials: 'same-origin', cache: 'no-store' })
  return handle(res)
}

export class ApiError extends Error {
  constructor(message, status, requestId, traceId, schemaDetail) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.requestId = requestId
    if (/^[a-f0-9]{12}$/.test(traceId || '')) this.traceId = traceId
    if (schemaDetail) this.schemaDetail = schemaDetail
  }
}

async function handle(res) {
  let detail = 'خطا در درخواست'
  let schemaDetail
  if (!res.ok) {
    // Sometimes FastAPI returns a plain {"detail": "..."}; other times an
    // array of validation errors. Fall back to the HTTP reason text.
    try {
      const data = await res.json()
      if (data.detail) {
        if (data.detail.reason_code && data.detail.field) schemaDetail = data.detail
        detail = (Array.isArray(data.detail) ? data.detail.map((d) => d.msg || JSON.stringify(d)).join('; ')
          : typeof data.detail === 'object' && typeof data.detail.message === 'string' ? data.detail.message : data.detail)
      } else {
        detail = JSON.stringify(data)
      }
    } catch (_) {
      detail = res.statusText || detail
    }
  }
  if (!res.ok) {
    throw new ApiError(detail, res.status, res.headers.get('x-request-id'), res.headers.get('x-trace-id'), schemaDetail)
  }
  const data = await res.json()
  if (data && typeof data === 'object' && ('answer' in data || 'kind' in data)) {
    data.meta = { ...(data.meta || {}), ...runtimeEvidence(res.headers) }
  }
  return data
}

export function runtimeEvidence(headers) {
  const build = headers.get('x-lunatech-build')
  const port = headers.get('x-lunatech-port')
  return {
    ...(/^[a-f0-9]{16}$/.test(build || '') ? { runtime_build_id: build } : {}),
    ...(/^1800[1-9]$|^18010$/.test(port || '') ? { service_port: Number(port) } : {}),
  }
}

export async function uploadFile(file) {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`${API_BASE}/files/upload`, {
    method: 'POST',
    body: form,
  })
  return handle(res)
}

// Real network-level upload progress via XHR (fetch cannot report upload
// progress). onProgress receives {loaded, total, percent} from the browser's
// own upload events — never synthesized. Resolves with the parsed FileOut.
export function uploadFileWithProgress(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${API_BASE}/files/upload`)
    if (xhr.upload && onProgress) {
      xhr.upload.onprogress = (e) => {
        if (!e.lengthComputable) {
          onProgress({ loaded: e.loaded || 0, total: 0, percent: null })
          return
        }
        const percent = e.total > 0 ? Math.round((e.loaded / e.total) * 100) : null
        onProgress({ loaded: e.loaded, total: e.total, percent })
      }
    }
    xhr.onload = () => {
      const requestId = xhr.getResponseHeader('x-request-id')
      let data = null
      try {
        data = xhr.responseText ? JSON.parse(xhr.responseText) : null
      } catch (_) {
        data = null
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data)
        return
      }
      let detail = xhr.statusText || 'خطا در آپلود فایل'
      if (data && data.detail) {
        detail = Array.isArray(data.detail)
          ? data.detail.map((d) => d.msg || JSON.stringify(d)).join('; ')
          : data.detail
      }
      reject(new ApiError(detail, xhr.status, requestId))
    }
    xhr.onerror = () => reject(new ApiError('ارتباط با سرور قطع شد.', 0, null))
    xhr.onabort = () => reject(new ApiError('آپلود لغو شد.', 0, null))
    const form = new FormData()
    form.append('file', file)
    xhr.send(form)
  })
}

export async function listFiles() {
  const res = await fetch(`${API_BASE}/files`, { credentials: 'same-origin' })
  return handle(res)
}

export async function deleteFile(id) {
  const res = await fetch(`${API_BASE}/files/${id}`, { method: 'DELETE' })
  return handle(res)
}

export async function listModels() {
  const res = await fetch(`${API_BASE}/chat/models`)
  return handle(res)
}

// Time-filter wire rule (frozen contract v1.1.0 + implemented backend code):
// ONLY date_filter is sent, NEVER time_filter alongside it. Rationale:
// backend/app/api/chat.py forwards solely payload.date_filter to the service
// (payload.time_filter is schema-validated but dropped), while the schema
// rejects mismatched date_filter+time_filter pairs with 400. Sending only
// date_filter can therefore never produce TIME_FILTER_CONFLICT, and the
// schema synthesizes the matching time_filter internally. Custom start/end
// and field selection stay disabled in the UI until the backend wires
// time_filter through api/chat.py into chat_service.
export async function catalogRequest(path, body) {
  const res = await fetch(`${API_BASE}/catalog/${path}`, {
    method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin',
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  return handle(res)
}

export async function askQuestion(question, options = {}) {
  const payload = { question, request_id: options.requestId }
  if (options.candidateId) payload.candidate_id = options.candidateId
  if (options.sessionId) payload.session_id = options.sessionId
  if (options.fileIds?.length) payload.file_ids = options.fileIds
  if (options.allFiles) payload.all_files = true
  if (options.maxTokens) payload.max_tokens = options.maxTokens
  if (options.providerMode) payload.provider_mode = options.providerMode
  if (options.model && options.model !== 'auto') payload.model = options.model
  if (options.imageB64) payload.image_b64 = options.imageB64
  if (options.dateFilter) payload.date_filter = options.dateFilter
  if (options.visibleResultId) payload.visible_result_id = options.visibleResultId
  const res = await fetch(`${API_BASE}/chat`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return handle(res)
}

export async function streamLocalQuestion(question, options, handlers = {}) {
  const payload = { question, request_id: options.requestId }
  if (options.candidateId) payload.candidate_id = options.candidateId
  if (options.sessionId) payload.session_id = options.sessionId
  if (options.fileIds?.length) payload.file_ids = options.fileIds
  if (options.allFiles) payload.all_files = true
  if (options.maxTokens) payload.max_tokens = options.maxTokens
  if (options.providerMode) payload.provider_mode = options.providerMode
  if (options.model && options.model !== 'auto') payload.model = options.model
  if (options.dateFilter) payload.date_filter = options.dateFilter
  if (options.visibleResultId) payload.visible_result_id = options.visibleResultId

  const res = await fetch(`${API_BASE}/chat/stream`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(payload),
    signal: options.signal,
  })
  if (!res.ok) return handle(res)

  const reader = res.body?.getReader()
  if (!reader) throw new Error('مرورگر streaming response را پشتیبانی نمی‌کند.')
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    // Network reads can split an SSE frame anywhere, including inside JSON.
    // Keep only incomplete frames in the buffer and parse complete frames now.
    const events = buffer.split(/\r?\n\r?\n/)
    buffer = events.pop() || ''
    for (const raw of events) {
      const line = raw.split(/\r?\n/).find((part) => part.startsWith('data: '))
      if (!line) continue
      let event
      try {
        event = JSON.parse(line.slice(6))
      } catch (error) {
        throw new Error(`SSE event نامعتبر دریافت شد: ${error.message}`)
      }
      if (event.type === 'meta') event.meta = { ...(event.meta || {}), ...runtimeEvidence(res.headers) }
      if (event.type === 'stream_started') handlers.onStarted?.(event)
      if (event.type === 'meta') handlers.onMeta?.(event)
      else if (event.type === 'token' || event.type === 'chunk') handlers.onChunk?.(event.content || '')
      else if (event.type === 'error') throw new ApiError(event.message || event.detail || 'خطا در streaming', Number.isInteger(event.status) ? event.status : 502, event.request_id)
      else if (event.type === 'done') handlers.onDone?.(event)
      else if (event.type === 'heartbeat') handlers.onHeartbeat?.(event)
      else if (event.type === 'provider_retry') handlers.onProviderRetry?.(event)
    }
  }
}

export async function schemaRequest(path, { body, signal } = {}) {
  return handle(await fetch(API_BASE + '/schema/' + path, {
    credentials: 'same-origin',
    signal,
    ...(body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  }))
}

export async function explainDisplayResult(result, cancel = false, statusOnly = false) {
  const response = await fetch(API_BASE + '/chat', {
    method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      question: '', session_id: result.session, provider_mode: result.provider, model: result.model,
      fluent_result_id: result.id, cancel_fluent: cancel, fluent_status_only: statusOnly,
    }),
  })
  const data = await handle(response)
  return { ...data.meta, answer: data.answer, trace: response.headers.get('x-trace-id') || data.request_id }
}

export async function cancelLocalStream(requestId) {
  const res = await fetch(`${API_BASE}/chat/stream/${encodeURIComponent(requestId)}/cancel`, { method: 'POST' })
  return handle(res)
}

export async function health() {
  const res = await fetch(`${API_BASE}/health`)
  return handle(res)
}

// ---- Real connectivity probes (no synthetic success anywhere) ----
// GET /api/llm/health probes the live Ollama server (local provider only).
export async function llmHealth() {
  const res = await fetch(`${API_BASE}/llm/health`)
  return handle(res)
}

export async function geminiSyntheticHealth() {
  const res = await fetch(`${API_BASE}/llm/health`, {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ provider: 'gemini' }),
  })
  return handle(res)
}

export async function readCloudConnection() {
  return handle(await fetch(`${API_BASE}/llm/connection`, { credentials: 'same-origin' }))
}

export async function saveCloudConnection(value) {
  return handle(await fetch(`${API_BASE}/llm/connection`, {
    method: 'PUT', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(value),
  }))
}

export async function listConnectionProfiles() {
  const res = await fetch(`${API_BASE}/llm/connection/profiles`, { credentials: 'same-origin' })
  return handle(res)
}

export async function createConnectionProfile(profile) {
  const res = await fetch(`${API_BASE}/llm/connection/profiles`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(profile),
  })
  return handle(res)
}

export async function updateConnectionProfile(profileId, profile) {
  const res = await fetch(`${API_BASE}/llm/connection/profiles/${encodeURIComponent(profileId)}`, {
    method: 'PUT',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(profile),
  })
  return handle(res)
}

export async function deleteConnectionProfile(profileId) {
  const res = await fetch(`${API_BASE}/llm/connection/profiles/${encodeURIComponent(profileId)}`, {
    method: 'DELETE',
    credentials: 'same-origin',
  })
  return handle(res)
}

export async function selectConnectionProfile(profileId) {
  const res = await fetch(`${API_BASE}/llm/connection/select`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ profile_id: profileId }),
  })
  return handle(res)
}

export async function testConnectionProfile(payload) {
  const res = await fetch(`${API_BASE}/llm/connection/test`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return handle(res)
}

export async function recordCloudConsent(consent = true) {
  const res = await fetch(`${API_BASE}/llm/connection/consent`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ consent: Boolean(consent) }),
  })
  return handle(res)
}

// GET /api/llm/models is the same registry as /chat/models with availability.
export async function listLlmModels() {
  const res = await fetch(`${API_BASE}/llm/models`)
  return handle(res)
}

// Read-only SQL connectivity diagnostic (TCP + SELECT 1 + visibility).
export async function sqlTest() {
  const res = await fetch(`${API_BASE}/rag/sql-test`)
  return handle(res)
}

export async function embeddingTest() {
  const res = await fetch(`${API_BASE}/rag/embedding-test`)
  return handle(res)
}

// ---- Generic SQL-table RAG endpoints ----
// NOTE: the backend still exposes POST /api/rag/index-table and /api/rag/query
// (used by app.services.kb_builder and backend/test_rag_sql.py). They simply
// have no UI caller: the panel that used them was unused and was removed, so
// the matching client wrappers were removed with it. Re-add them here if a UI
// for manual table indexing / raw RAG queries is built again.
export async function ragStatus() {
  const res = await fetch(`${API_BASE}/rag/status`)
  return handle(res)
}

// ---- Knowledge-base build (SQL -> ChromaDB) with live progress ----
export async function buildKnowledgeBase(options = {}) {
  const payload = { force: options.force ?? false }
  if (options.database) payload.database = options.database
  if (options.table) payload.table = options.table
  if (options.idColumn) payload.id_column = options.idColumn
  if (options.limit) payload.limit = options.limit
  const res = await fetch(`${API_BASE}/rag/build`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return handle(res)
}

export async function getKbProgress() {
  const res = await fetch(`${API_BASE}/rag/progress`)
  return handle(res)
}
