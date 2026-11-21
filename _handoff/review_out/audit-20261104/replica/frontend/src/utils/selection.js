// Pure helper for detail-selection invalidation (JSX-free, node-testable).
// The open source-detail belongs to exactly one turn context: the answering
// turn (message count), the conversation (session id) and the active filter.
// Any change invalidates the previous selection, so a stale source can never
// be presented as the result of a new turn, a new customer scope, or a new
// filter. The caller keeps the last key in a ref and clears the selection
// whenever the key changes.

export function selectionKey({ messageCount, sessionId, dateFilter }) {
  return `${Number(messageCount) || 0}|${String(sessionId || '')}|${String(dateFilter || 'all')}`
}
