import { useRef, useState } from 'react'
import { askQuestion, cancelLocalStream, streamLocalQuestion } from '../services/api'
import {
  STATUS,
  applyCancel,
  applyChunk,
  applyDone,
  applyMeta,
  createPending,
  finalizeStream,
  toError,
  sqlAgentFailed,
  settledStatus,
} from '../utils/messageState.js'

export const DATE_FILTER_LABELS = {
  all: 'بدون محدودیت زمانی',
  '7d': '۷ روز اخیر',
  '30d': '۳۰ روز اخیر',
  '90d': '۹۰ روز اخیر',
  '365d': '۳۶۵ روز اخیر',
}

export function dateFilterLabel(value) {
  return DATE_FILTER_LABELS[value] || 'نامشخص'
}

function snapshotFilter(dateFilter) {
  const key = dateFilter || 'all'
  return { key, label: dateFilterLabel(key) }
}

function isAuthFailure(err) {
  return err && (err.status === 401 || err.status === 403)
}

export function useChat() {
  const createSession = (id, title) => ({ id, title, messages: [] })
  const initialSessionId = crypto.randomUUID()
  const [busy, setBusy] = useState(false)
  const [authError, setAuthError] = useState(null)
  const [sessionId, setSessionId] = useState(initialSessionId)
  const [sessions, setSessions] = useState(() => [createSession(initialSessionId, 'چت ۱')])
  const [activeSessionId, setActiveSessionId] = useState(initialSessionId)
  // { requestId, abortController, sessionId, messageId }: cancel targets the
  // exact pending message, never "whatever is pending in the live session".
  const activeStreamRef = useRef(null)
  // Synchronous guard: setBusy is async, so rapid double-Enter could pass the
  // `busy` check twice and create duplicate turns. This ref closes the race.
  const sendingRef = useRef(false)
  // Local tab IDs are not backend-owned sessions. Only reuse an ID minted
  // by the server, separately for each conversation.
  const serverSessionsRef = useRef(new Map())

  const activeSession = sessions.find((s) => s.id === activeSessionId) || sessions[0]
  const messages = activeSession?.messages || []

  const updateSessionMessages = (sessionIdToUpdate, updater) => {
    setSessions((current) => current.map((session) => (
      session.id === sessionIdToUpdate ? { ...session, messages: updater(session.messages || []) } : session
    )))
  }

  const patchMessage = (sessionIdToUpdate, messageId, fn) => {
    updateSessionMessages(sessionIdToUpdate, (prev) => prev.map((message) => (
      message.id === messageId ? fn(message) : message
    )))
  }

  // Identity isolation: on 401/403 the principal changed or expired. Drop all
  // locally cached conversations so the previous user's data never stays in
  // the panel, and surface the server message in a fresh chat.
  const resetOnAuthFailure = (err) => {
    setAuthError(err)
    const errId = err.requestId || '-'
    const freshId = crypto.randomUUID()
    const notice = {
      id: crypto.randomUUID(),
      role: 'assistant',
      content: [
        'نشست احراز هویت معتبر نیست.',
        `Request ID: ${errId}`,
        `Status: ${err.status}`,
        `Error: ${err.message}`,
      ].join('\n'),
      kind: 'error',
      status: STATUS.ERROR,
      pending: false,
      streaming: false,
      errorStatus: err.status,
      requestId: errId,
      question: '',
    }
    setSessions([createSession(freshId, 'چت ۱')])
    serverSessionsRef.current.clear()
    setActiveSessionId(freshId)
    setSessionId(freshId)
    updateSessionMessages(freshId, () => [notice])
  }

  const ask = async (question, context = {}) => {
    const q = (question || '').trim()
    if (!q) return null
    if (sendingRef.current) return null
    const visibleResult = [...messages].reverse().find(m => m.role === 'assistant' && m.status === STATUS.DONE && m.table?.result_id)
    context = { ...context, visibleResultId: context.visibleResultId || visibleResult?.table?.result_id }
    sendingRef.current = true
    setBusy(true)
    const started = performance.now()
    const responseMs = () => Math.round(performance.now() - started)
    const targetSessionId = sessionId
    const serverSessionId = serverSessionsRef.current.get(targetSessionId)
    const rememberServerSession = (event) => {
      if (event?.session_id) serverSessionsRef.current.set(targetSessionId, event.session_id)
    }
    const filterSnapshot = snapshotFilter(context.dateFilter)
    // Freeze the EFFECTIVE request input at send time: retry reuses this
    // snapshot, never the panel's live (possibly changed) settings.
    const requestSnapshot = {
      question: q,
      visibleResultId: context.visibleResultId,
      candidateId: context.candidateId,
      fileIds: (context.fileIds || []).slice(),
      allFiles: !!context.allFiles,
      providerMode: context.providerMode || 'auto',
      model: context.model || 'auto',
      dateFilter: filterSnapshot.key,
      stream: context.stream === true,
      imagePresent: !!context.imageB64,
      imageB64: context.imageB64 || null,
    }
    const userMsg = {
      id: crypto.randomUUID(),
      role: 'user',
      content: q,
      kind: 'question',
      filterSnapshot,
      image: context.imagePreview || null,
      fileScope: context.fileIds?.length
        ? { count: context.fileIds.length }
        : (context.allFiles ? { all: true } : { count: 0 }),
    }
    const pendingId = crypto.randomUUID()
    const requestId = context.requestId || crypto.randomUUID()
    const pendingMsg = {
      ...createPending({ question: q, filterSnapshot, requestSnapshot, requestId }),
      id: pendingId,
    }
    updateSessionMessages(targetSessionId, (prev) => [...prev, userMsg, pendingMsg])
    // Stream text requests (both LOCAL and CLOUD) via /api/chat/stream; the
    // backend picks the provider. Image and tabular/analytics stay on /api/chat.
    const abortController = new AbortController()
    const useStream = requestSnapshot.stream
    if (useStream) {
      activeStreamRef.current = {
        requestId, abortController, sessionId: targetSessionId, messageId: pendingId,
      }
    }
    try {
      if (useStream) {
        let doneReceived = false
        await streamLocalQuestion(
          question,
          { ...context, sessionId: serverSessionId, requestId, signal: abortController.signal },
          {
            onStarted: (event) => {
              rememberServerSession(event)
              if (event.trace_id) patchMessage(targetSessionId, pendingId, (m) => ({ ...m, meta: { ...(m.meta || {}), trace_id: event.trace_id } }))
            },
            onMeta: (event) => {
              rememberServerSession(event)
              patchMessage(targetSessionId, pendingId, (m) => applyMeta(m, event))
            },
            onChunk: (content) => patchMessage(targetSessionId, pendingId, (m) => applyChunk(m, content)),
            onDone: (event) => {
              doneReceived = true
              patchMessage(targetSessionId, pendingId, (m) => ({ ...applyDone(m, event), responseMs: responseMs() }))
            },
            onHeartbeat: (event) => {
              patchMessage(targetSessionId, pendingId, (m) => ({
                ...m,
                heartbeat: { model: event.model, elapsedSeconds: event.elapsed_seconds },
              }))
            },
            onProviderRetry: (event) => {
              if (event.request_id === requestId) {
                patchMessage(targetSessionId, pendingId, (m) => ({ ...m, providerRetry: true }))
              }
            },
          },
        )
        setAuthError(null)
        // Transport ended: a message still live without done is INCOMPLETE
        // and must become an error, never a success.
        patchMessage(targetSessionId, pendingId, (m) => finalizeStream(m, { doneReceived }))
        return { requestId }
      }
      const data = await askQuestion(question, { ...context, sessionId: serverSessionId, requestId })
      setAuthError(null)
      rememberServerSession(data)
      const answer = typeof data.answer === 'string' ? data.answer.trim() : ''
      const usage = data.usage || null
      const cost = usage?.estimated_cost_usd
        ? `~$${Number(usage.estimated_cost_usd).toFixed(6)}`
        : ''
      const botMsg = {
        ...createPending({ question: q, filterSnapshot, requestSnapshot, requestId: data.request_id || requestId }),
        id: pendingId,
        content: answer || 'مدل پاسخی متنی برنگرداند. لطفاً دوباره تلاش کنید.',
        kind: data.kind,
        status: settledStatus(data.meta, data.kind),
        cancelled: data.meta?.status === 'cancelled' || data.kind === 'cancelled',
        pending: false,
        streaming: false,
        sources: data.sources || [],
        table: data.table || null,
        meta: data.meta || null,
        effectiveRange: data.meta?.effective_range || null,
        usage,
        cost,
        provider: data.provider || '',
        model: data.model || '',
        retrievedCount: data.retrieved_count || 0,
        progress: data.progress || '',
        elapsedMs: data.elapsed_ms || 0,
        responseMs: responseMs(),
      }
      updateSessionMessages(targetSessionId, (prev) => prev.map((message) => (
        message.id === pendingId ? botMsg : message
      )))
      return botMsg
    } catch (err) {
      if (err.name === 'AbortError') {
        patchMessage(targetSessionId, pendingId, (m) => applyCancel(m))
        return null
      }
      if (isAuthFailure(err)) {
        resetOnAuthFailure(err)
        return null
      }
      // Surface the real cause. The question + frozen request snapshot stay
      // on the message so "تلاش مجدد" resends with a FRESH request id.
      patchMessage(
        targetSessionId,
        pendingId,
        (m) => toError(m, { message: err.message, status: err.status, requestId: err.requestId || requestId, traceId: err.traceId }),
      )
      return null
    } finally {
      if (activeStreamRef.current?.requestId === requestId) activeStreamRef.current = null
      sendingRef.current = false
      setBusy(false)
    }
  }

  const stop = async () => {
    const active = activeStreamRef.current
    if (!active) return
    // Abort the browser read immediately, then signal the backend so it closes
    // Ollama's streaming response and stops generation server-side. Only the
    // exact pending message is marked; a late event for another run can never
    // touch it (transitions are requestId-keyed in messageState.js).
    active.abortController.abort()
    patchMessage(active.sessionId, active.messageId, (m) => applyCancel(m))
    try { await cancelLocalStream(active.requestId) } catch (_) { /* stream cleanup still occurs */ }
  }

  // "پاک‌کردن گفتگو" starts a genuinely fresh conversation: local messages
  // are dropped AND the client session id is rotated, so the server-side
  // session context (customer, filters, reference lists) from the previous
  // turns can never leak into the next turn. Same pattern as newChat, which
  // the backend already accepts; the tab title is kept.
  const clear = () => {
    const nextId = crypto.randomUUID()
    serverSessionsRef.current.delete(sessionId)
    updateSessionMessages(sessionId, () => [])
    setSessions((current) => current.map((s) => (
      s.id === sessionId ? { ...s, id: nextId, messages: [] } : s
    )))
    setActiveSessionId((cur) => (cur === sessionId ? nextId : cur))
    setSessionId(nextId)
  }
  const newChat = () => {
    const nextId = crypto.randomUUID()
    setSessions((current) => [...current, createSession(nextId, `چت ${current.length + 1}`)])
    setActiveSessionId(nextId)
    setSessionId(nextId)
  }

  const switchChat = (id) => {
    setActiveSessionId(id)
    setSessionId(id)
  }

  const renameChat = (id, title) => {
    const t = (title || '').trim().slice(0, 60)
    if (!t) return
    setSessions((current) => current.map((s) => (s.id === id ? { ...s, title: t } : s)))
  }

  const deleteChat = (id) => {
    serverSessionsRef.current.delete(id)
    setSessions((current) => {
      const next = current.length <= 1
        ? [createSession(crypto.randomUUID(), 'چت ۱')]
        : current.filter((s) => s.id !== id)
      if (!next.some((s) => s.id === activeSessionId)) {
        const fallback = next[0]
        setActiveSessionId(fallback.id)
        setSessionId(fallback.id)
      }
      return next
    })
  }

  return { messages, ask, stop, busy, canStop: Boolean(activeStreamRef.current), clear, newChat, switchChat, renameChat, deleteChat, sessionId, sessions, serverSessions: sessions.filter(s => serverSessionsRef.current.has(s.id)), activeSessionId, authError }
}
