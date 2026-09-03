import { useRef, useState } from 'react'
import { askQuestion, cancelLocalStream, streamLocalQuestion } from '../services/api'

export function useChat() {
  const createSession = (id, title) => ({ id, title, messages: [] })
  const initialSessionId = crypto.randomUUID()
  const [busy, setBusy] = useState(false)
  const [sessionId, setSessionId] = useState(initialSessionId)
  const [sessions, setSessions] = useState(() => [createSession(initialSessionId, 'چت ۱')])
  const [activeSessionId, setActiveSessionId] = useState(initialSessionId)
  const activeStreamRef = useRef(null)

  const activeSession = sessions.find((s) => s.id === activeSessionId) || sessions[0]
  const messages = activeSession?.messages || []

  const updateSessionMessages = (sessionIdToUpdate, updater) => {
    setSessions((current) => current.map((session) => (
      session.id === sessionIdToUpdate ? { ...session, messages: updater(session.messages || []) } : session
    )))
  }

  const ask = async (question, context) => {
    setBusy(true)
    const userMsg = { role: 'user', content: question, kind: 'question' }
    const pendingId = crypto.randomUUID()
    const pendingMsg = {
      id: pendingId,
      role: 'assistant',
      content: '',
      kind: 'pending',
      pending: true,
      streaming: false,
      genTokens: 0,
      generation: null,
    }
    updateSessionMessages(sessionId, (prev) => [...prev, userMsg, pendingMsg])
    // Stream text requests (both LOCAL and CLOUD) via /api/chat/stream; the
    // backend picks the provider. Image and tabular/analytics stay on /api/chat.
    const requestId = context.requestId || crypto.randomUUID()
    const abortController = new AbortController()
    const useStream = context.stream === true
    if (useStream) activeStreamRef.current = { requestId, abortController }
    try {
      if (useStream) {
        let meta = {}
        await streamLocalQuestion(question, { ...context, sessionId, requestId, signal: abortController.signal }, {
          onMeta: (event) => {
            meta = event
            updateSessionMessages(sessionId, (prev) => prev.map((message) => (
              message.id === pendingId
                ? {
                    ...message,
                    kind: event.kind || 'general',
                    provider: event.provider,
                    model: event.model,
                    sources: event.sources || [],
                    table: event.table || null,
                    meta: event.meta || null,
                  }
                : message
            )))
          },
          onChunk: (content) => updateSessionMessages(sessionId, (prev) => prev.map((message) => (
            message.id === pendingId
              ? { ...message, content: `${message.content}${content}`, pending: false, streaming: true, genTokens: (message.genTokens || 0) + 1 }
              : message
          ))),
          onDone: (event) => updateSessionMessages(sessionId, (prev) => prev.map((message) => (
            message.id === pendingId
              ? { ...message, pending: false, streaming: false, cancelled: !!event.cancelled, usage: event.usage || null, generation: event.generation || null }
              : message
          ))),
        })
        return
      }
      const data = await askQuestion(question, { ...context, sessionId, requestId })
      const answer = typeof data.answer === 'string' ? data.answer.trim() : ''
      const usage = data.usage || null
      const cost = usage?.estimated_cost_usd
        ? `~$${Number(usage.estimated_cost_usd).toFixed(6)}`
        : ''
      const botMsg = {
        id: pendingId,
        role: 'assistant',
        content: answer || 'مدل پاسخی متنی برنگرداند. لطفاً دوباره تلاش کنید.',
        kind: data.kind,
        sources: data.sources || [],
        table: data.table || null,
        usage,
        cost,
        provider: data.provider || '',
        model: data.model || '',
        retrievedCount: data.retrieved_count || 0,
        progress: data.progress || '',
        elapsedMs: data.elapsed_ms || 0,
      }
      updateSessionMessages(sessionId, (prev) => prev.map((message) => (
        message.id === pendingId ? botMsg : message
      )))
      return botMsg
    } catch (err) {
      if (err.name === 'AbortError') {
        updateSessionMessages(sessionId, (prev) => prev.map((message) => (
          message.id === pendingId ? { ...message, pending: false, cancelled: true } : message
        )))
        return
      }
      // Surface the real cause, not a generic "خطا در درخواست".
      const errId = err.requestId || requestId
      const errStatus = err.status || '-'
      const errProvider = context.providerMode || '-'
      const errModel = context.model || '-'
      const detailed = [
        `خطا در درخواست`,
        `Request ID: ${errId}`,
        `Provider: ${errProvider}`,
        `Model: ${errModel}`,
        `Status: ${errStatus}`,
        `Error: ${err.message}`,
      ].join('\n')
      updateSessionMessages(sessionId, (prev) => prev.map((message) => (
        message.id === pendingId ? { ...message, content: detailed, kind: 'error', pending: false } : message
      )))
    } finally {
      if (activeStreamRef.current?.requestId === requestId) activeStreamRef.current = null
      setBusy(false)
    }
  }

  const stop = async () => {
    const active = activeStreamRef.current
    if (!active) return
    // Abort the browser read immediately, then signal the backend so it closes
    // Ollama's streaming response and stops generation server-side. The
    // partial answer already rendered stays in place.
    active.abortController.abort()
    updateSessionMessages(sessionId, (prev) => prev.map((message) => (
      message.pending || message.streaming
        ? { ...message, streaming: false, cancelled: true }
        : message
    )))
    try { await cancelLocalStream(active.requestId) } catch (_) { /* stream cleanup still occurs */ }
    activeStreamRef.current = null
    setBusy(false)
  }

  const clear = () => updateSessionMessages(sessionId, () => [])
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

  return { messages, ask, stop, busy, clear, newChat, switchChat, sessionId, sessions, activeSessionId }
}
