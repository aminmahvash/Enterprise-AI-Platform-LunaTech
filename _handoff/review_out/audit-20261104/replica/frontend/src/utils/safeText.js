// Pure, JSX-free helpers for safe rendering of model/source text.
// Kept free of React so they can be unit-tested directly with node.
// Contract: input text is DATA, never executable.

export function escapeHtml(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

// Only http(s) links may become anchors. Everything else (javascript:,
// data:, blob:, relative URLs, ...) stays inert text.
export function isSafeLinkUrl(url) {
  const raw = String(url ?? '').replace(/&amp;/g, '&').trim()
  if (!/^[Hh][Tt][Tt][Pp][Ss]?:\/\//.test(raw)) return false
  try {
    const parsed = new URL(raw)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:'
  } catch (_) {
    return false
  }
}

const BOLD_RE = /\*\*([^*]+)\*\*/
const TOKEN_RE = /(<strong>.*?<\/strong>)|(https?:\/\/[^\s&<>"')\]]+(?:&amp;[^\s<>"')\]]+)*)/g

// Tokenize an already-escaped string into safe tokens. Bold markers come only
// from our own replacement below (input was escaped first), links only from
// http(s) matches validated by isSafeLinkUrl.
export function tokenizeInline(segment) {
  const escaped = escapeHtml(segment)
  const withBold = escaped.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  const tokens = []
  let last = 0
  let m
  TOKEN_RE.lastIndex = 0
  while ((m = TOKEN_RE.exec(withBold)) !== null) {
    if (m.index > last) tokens.push({ type: 'html', html: withBold.slice(last, m.index) })
    if (m[1]) {
      tokens.push({ type: 'html', html: m[1] })
    } else if (m[2]) {
      const raw = m[2].replace(/&amp;/g, '&')
      if (isSafeLinkUrl(raw)) {
        tokens.push({ type: 'link', href: raw, label: raw.length > 80 ? `${raw.slice(0, 80)}…` : raw })
      } else {
        tokens.push({ type: 'text', text: m[2] })
      }
    }
    last = m.index + m[0].length
  }
  if (last < withBold.length) tokens.push({ type: 'html', html: withBold.slice(last) })
  if (tokens.length === 0) tokens.push({ type: 'text', text: String(segment ?? '') })
  return tokens
}

export function hasBoldSyntax(segment) {
  return BOLD_RE.test(String(segment ?? ''))
}
