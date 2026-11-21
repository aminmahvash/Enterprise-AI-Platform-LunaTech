// Minimal SAFE text renderer for model answers and source excerpts.
// Source text is DATA, never executable: everything is HTML-escaped first,
// then a small set of safe inline/block patterns is applied. No raw HTML from
// the server or the model ever reaches the DOM (rendered via React children,
// with links created only for http(s) URLs).

import { escapeHtml, tokenizeInline } from './safeText.js'

export function escapeForHtml(text) {
  return escapeHtml(String(text ?? ''))
}

// Split into blocks: fenced code, tables are rendered separately by the
// caller; here we handle paragraphs, headings, lists and code spans.
export function renderSafeText(text) {
  const input = String(text ?? '')
  const parts = []
  const fenceRe = /```(\w*)\n?([\s\S]*?)(?:```|$)/g
  let last = 0
  let m
  let key = 0
  const pushInline = (segment) => {
    // Split by inline code spans first.
    const codeRe = /`([^`\n]+)`/g
    let cLast = 0
    let c
    const nodes = []
    while ((c = codeRe.exec(segment)) !== null) {
      if (c.index > cLast) nodes.push(inlineRich(segment.slice(cLast, c.index), `t${key++}`))
      nodes.push(<code key={`c${key++}`} className="inline-code ltr" dir="ltr">{c[1]}</code>)
      cLast = c.index + c[0].length
    }
    if (cLast < segment.length) nodes.push(inlineRich(segment.slice(cLast), `t${key++}`))
    return nodes
  }
  while ((m = fenceRe.exec(input)) !== null) {
    if (m.index > last) {
      const before = input.slice(last, m.index)
      parts.push(...blockNodes(before, pushInline, key))
      key += 100
    }
    parts.push(
      <pre key={`f${key++}`} className="code-block" dir="ltr"><code>{m[2].replace(/\n$/, '')}</code></pre>,
    )
    last = m.index + m[0].length
  }
  if (last < input.length) {
    parts.push(...blockNodes(input.slice(last), pushInline, key))
  }
  return parts
}

function blockNodes(segment, pushInline, keyBase) {
  const lines = String(segment).split('\n')
  const out = []
  let listBuf = []
  let k = keyBase
  const flushList = () => {
    if (listBuf.length) {
      out.push(
        <ul key={`ul${k++}`} className="md-list">
          {listBuf.map((item, i) => <li key={i}>{pushInline(item)}</li>)}
        </ul>,
      )
      listBuf = []
    }
  }
  for (const rawLine of lines) {
    const line = rawLine.trim()
    if (!line) {
      flushList()
      continue
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/)
    if (heading) {
      flushList()
      const level = heading[1].length
      const Tag = `h${Math.min(4, level + 2)}`
      out.push(<Tag key={`h${k++}`} className="md-heading">{pushInline(heading[2])}</Tag>)
      continue
    }
    const li = line.match(/^([-*•]|\d+[.)])\s+(.*)$/)
    if (li) {
      listBuf.push(li[2])
      continue
    }
    flushList()
    out.push(<p key={`p${k++}`} className="md-para">{pushInline(rawLine)}</p>)
  }
  flushList()
  return out
}

function inlineRich(segment, key) {
  // Pure token stream (see safeText.js): 'html' chunks contain ONLY escaped
  // text plus our own <strong> tags; 'link' is validated http(s); 'text' is
  // rendered as a React child (never innerHTML).
  const tokens = tokenizeInline(segment)
  const nodes = tokens.map((tok, i) => {
    if (tok.type === 'link') {
      return (
        <a key={`${key}-a${i}`} href={tok.href} target="_blank" rel="noreferrer" className="ltr" dir="ltr">
          {tok.label}
        </a>
      )
    }
    if (tok.type === 'html') {
      return <span key={`${key}-h${i}`} dangerouslySetInnerHTML={{ __html: tok.html }} />
    }
    return <span key={`${key}-t${i}`}>{tok.text}</span>
  })
  return <span key={key}>{nodes}</span>
}
