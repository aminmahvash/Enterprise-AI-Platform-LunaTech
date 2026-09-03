// API base is configurable at build time via VITE_API_BASE.
// Default '/api' works behind IIS reverse proxy / Vite proxy in dev.
const API_BASE = import.meta.env?.VITE_API_BASE?.replace(/\/$/, '') || '/api'

export class ApiError extends Error {
  constructor(message, status, requestId) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.requestId = requestId
  }
}

async function handle(res) {
  let detail = 'خطا در درخواست'
  if (!res.ok) {
    // Sometimes FastAPI returns a plain {"detail": "..."}; other times an
    // array of validation errors. Fall back to the HTTP reason text.
    try {
      const data = await res.json()
      if (data.detail) {
        detail = (Array.isArray(data.detail) ? data.detail.map((d) => d.msg || JSON.stringify(d)).join('; ') : data.detail)
      } else {
        detail = JSON.stringify(data)
      }
    } catch (_) {
      detail = res.statusText || detail
    }
  }
  if (!res.ok) {
    throw new ApiError(detail, res.status, res.headers.get('x-request-id'))
  }
  return res.json()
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

export async function listFiles() {
  const res = await fetch(`${API_BASE}/files`)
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

export async function askQuestion(question, options = {}) {
  const payload = { question, request_id: options.requestId }
  if (options.sessionId) payload.session_id = options.sessionId
  if (options.fileIds?.length) payload.file_ids = options.fileIds
  if (options.allFiles) payload.all_files = true
  if (options.maxTokens) payload.max_tokens = options.maxTokens
  if (options.providerMode) payload.provider_mode = options.providerMode
  if (options.model) payload.model = options.model
  if (options.imageB64) payload.image_b64 = options.imageB64
  if (options.dateFilter) payload.date_filter = options.dateFilter
  const res = await fetch(`${API_BASE}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return handle(res)
}

export async function streamLocalQuestion(question, options, handlers = {}) {
  const payload = { question, request_id: options.requestId }
  if (options.sessionId) payload.session_id = options.sessionId
  if (options.fileIds?.length) payload.file_ids = options.fileIds
  if (options.allFiles) payload.all_files = true
  if (options.maxTokens) payload.max_tokens = options.maxTokens
  if (options.providerMode) payload.provider_mode = options.providerMode
  if (options.model) payload.model = options.model
  if (options.dateFilter) payload.date_filter = options.dateFilter

  const res = await fetch(`${API_BASE}/chat/stream`, {
    method: 'POST',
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
      if (event.type === 'stream_started') handlers.onStarted?.(event)
      if (event.type === 'meta') handlers.onMeta?.(event)
      else if (event.type === 'token' || event.type === 'chunk') handlers.onChunk?.(event.content || '')
      else if (event.type === 'error') throw new ApiError(event.message || event.detail || 'خطا در streaming', 200, event.request_id)
      else if (event.type === 'done') handlers.onDone?.(event)
    }
  }
}

export async function cancelLocalStream(requestId) {
  const res = await fetch(`${API_BASE}/chat/stream/${encodeURIComponent(requestId)}/cancel`, { method: 'POST' })
  return handle(res)
}

export async function health() {
  const res = await fetch(`${API_BASE}/health`)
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
