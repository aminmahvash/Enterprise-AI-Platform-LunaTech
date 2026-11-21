// ============================================================================
// SIMULATED frontend checks — LABELED CLEARLY: these are NOT live-connection
// or end-to-end tests. They feed SYNTHETIC events into the REAL pure modules
// (src/utils/safeText.js, src/utils/messageState.js) that the production UI
// uses, and assert the contract-driven behavior. No backend, no browser.
// Run: node scripts/simulated-checks.mjs  (from frontend/)
// ============================================================================
import assert from 'node:assert/strict'
import { escapeHtml, isSafeLinkUrl, tokenizeInline } from '../src/utils/safeText.js'
import {
  STATUS,
  applyCancel,
  applyChunk,
  applyDone,
  applyMeta,
  createPending,
  filterApplication,
  finalizeStream,
  isTerminal,
  providerBadge,
  reasonLabel,
  sourceTypeLabel,
  toError,
  sqlAgentFailed,
  showResultTable,
  answerText,
  resultRowSummary,
  tableColumnLabel,
  tableCellText,
} from '../src/utils/messageState.js'
import { selectionKey } from '../src/utils/selection.js'

let passed = 0
check('table display mappings supplement raw values; no guessed status labels', () => {
  const table = { columns: ['state', 'n'], rows: [{ state: 0, n: 3 }],
    column_labels: { state: 'وضعیت کلی', n: 'تعداد' }, value_labels: { state: { '0': 'فعال مصنوعی (کد 0)' } } }
  assert.equal(tableColumnLabel(table, 'n'), 'تعداد')
  assert.equal(tableColumnLabel(table, 'unmapped'), 'unmapped')
  assert.equal(tableCellText(table, 'state', 0), 'فعال مصنوعی (کد 0)')
  assert.equal(tableCellText(table, 'state', 77), '77')
  assert.equal(tableCellText(table, 'state', null), 'NULL')
  assert.equal(tableCellText(table, 'state', false), 'false')
  assert.deepEqual(table.rows, [{ state: 0, n: 3 }])
})
check('429 remains an error with the same copyable request ID after SSE done', () => {
  let msg = createPending({ requestId: 'synthetic-429' })
  msg = applyMeta(msg, { meta: { source_type: 'sql_agent', status: 'generation_failed', code: 'OPENAI_QUOTA', query_executed: false } })
  msg = applyChunk(msg, 'ارائه‌دهنده خطای 429 داد؛ کمی بعد دوباره امتحان کنید.')
  msg = applyDone(msg, { status: 'generation_failed' })
  assert.equal(msg.status, STATUS.ERROR)
  assert.equal(msg.requestId, 'synthetic-429')
  assert.match(msg.content, /429/)
  assert.equal(showResultTable(msg), false)
})
check('row summary uses this response table, never a model-declared record count', () => {
  const m={meta:{source_type:'sql_agent',status:'done',intent:'DATA',query_executed:true,row_count:3,answer_type:'single_record'},
    table:{columns:['Title'],rows:[{Title:'A'},{Title:'B'},{Title:'C'}]}}
  assert.equal(resultRowSummary(m),'3 ردیف در جدول همین پاسخ؛ این تعداد، کل رکوردهای CRM نیست.')
  assert.match(resultRowSummary({...m,meta:{...m.meta,truncated:true}}),/خروجی محدود شده است/)
  const failed={...m,meta:{...m.meta,status:'execution_failed'}}
  assert.equal(showResultTable(failed),false)
  assert.equal(resultRowSummary(failed),'')
})
check('prepared SQL failure is terminal and scalar aliases do not render twice', () => {
  assert.equal(sqlAgentFailed({source_type:'prepared_sql',status:'execution_failed'}),true)
  assert.equal(sqlAgentFailed({source_type:'prepared_sql',status:'done',intent:'DATA',query_executed:true,row_count:1}),false)
  assert.equal(showResultTable({meta:{answer_type:'count'},table:{columns:['n'],rows:[{n:0}]}}),false)
  assert.equal(showResultTable({meta:{answer_type:'list'},table:{columns:['Name'],rows:[{Name:'synthetic'}]}}),true)
  const grouped = {content:'| state | n |\n| --- | --- |\n| 0 | 7 |\nنتیجه محدود شد',table:{columns:['state','n'],rows:[{state:0,n:7}]}}
  assert.equal(showResultTable(grouped),true)
  assert.equal(answerText(grouped),'نتیجهٔ پرس‌وجو در جدول زیر آمده است.\nنتیجه محدود شد')
})
check('SQL Agent failure/unknown metadata never becomes UI success', () => {
  for (const status of ['execution_failed', 'pipeline_failed', 'unknown', undefined]) {
    const meta = { source_type: 'sql_agent', status, query_executed: false }
    assert.equal(sqlAgentFailed(meta), true)
    let msg = createPending({ requestId: 'sql-test' })
    msg = applyMeta(msg, { meta })
    msg = applyChunk(msg, 'خطای اجرای SQL')
    msg = applyDone(msg, {})
    assert.equal(msg.status, STATUS.ERROR)
    assert.equal(msg.content, 'خطای اجرای SQL')
  }
})
check('SQL Agent zero/NULL rows remain real rows; clarification stays distinct', () => {
  assert.equal(sqlAgentFailed({ source_type: 'sql_agent', status: 'done', intent: 'DATA', query_executed: true, row_count: 1 }), false)
  assert.equal(sqlAgentFailed({ source_type: 'sql_agent', status: 'clarify', query_executed: false }), false)
  assert.equal(sqlAgentFailed({ source_type: 'sql_agent', status: 'done', intent: 'DATA', query_executed: true, row_count: true }), true)
})
function check(name, fn) {
  fn()
  passed += 1
  console.log(`  ok - ${name}`)
}

console.log('[SIMULATED] safeText: markdown/HTML injection safety (synthetic inputs)')

check('script tag is escaped, never executable', () => {
  const out = escapeHtml('<script>alert(1)</script>')
  assert.ok(!out.includes('<script>'))
  assert.ok(out.includes('&lt;script&gt;'))
})

check('event-handler attributes are escaped', () => {
  const toks = tokenizeInline('<img src=x onerror=alert(1)>')
  const html = toks.map((t) => t.html || t.text || '').join('')
  assert.ok(!html.includes('<img'))
})

check('javascript: URL is NOT linkified', () => {
  assert.equal(isSafeLinkUrl('javascript:alert(1)'), false)
  const toks = tokenizeInline('کلیک javascript:alert(1) کن')
  assert.ok(!toks.some((t) => t.type === 'link'))
})

check('data:/blob:/relative URLs are NOT linkified', () => {
  assert.equal(isSafeLinkUrl('data:text/html,<b>x</b>'), false)
  assert.equal(isSafeLinkUrl('/api/chat'), false)
  assert.equal(isSafeLinkUrl('HTTPS://example.com/a?b=1&c=2'), true)
})

check('http(s) URL becomes a single validated link token', () => {
  const toks = tokenizeInline('متن https://example.com/x پایان')
  const links = toks.filter((t) => t.type === 'link')
  assert.equal(links.length, 1)
  assert.equal(links[0].href, 'https://example.com/x')
})

check('bold markers cannot smuggle tags', () => {
  const toks = tokenizeInline('**<img src=x>**')
  const html = toks.map((t) => t.html || '').join('')
  assert.ok(html.includes('&lt;img'))
  assert.ok(!html.includes('<img'))
})

console.log('[SIMULATED] messageState: message lifecycle (synthetic SSE events)')

const snap = () => ({ key: '30d', label: '۳۰ روز اخیر' })
const req = (over = {}) => ({
  question: 'س؟', fileIds: [], allFiles: false, providerMode: 'auto',
  model: 'auto', dateFilter: '30d', stream: true, imagePresent: false, imageB64: null, ...over,
})

check('pending -> chunk(s) -> done settles as done with content joined', () => {
  let m = createPending({ question: 'س؟', filterSnapshot: snap(), requestSnapshot: req(), requestId: 'r1' })
  assert.equal(m.status, STATUS.PENDING)
  m = applyMeta(m, { kind: 'crm_task', provider: 'local', model: 'qwen', sources: [{ type: 'crm_task' }] })
  m = applyChunk(m, 'الف')
  m = applyChunk(m, 'ب')
  assert.equal(m.status, STATUS.STREAMING)
  m = applyDone(m, { cancelled: false, usage: { total_tokens: 5 } })
  assert.equal(m.status, STATUS.DONE)
  assert.equal(m.content, 'الفب')
  assert.equal(m.kind, 'crm_task')
})

check('transport end WITHOUT done becomes error, never success', () => {
  let m = createPending({ question: 'س؟', filterSnapshot: snap(), requestSnapshot: req(), requestId: 'r2' })
  m = applyChunk(m, 'ناقص…')
  m = finalizeStream(m, { doneReceived: false })
  assert.equal(m.status, STATUS.ERROR)
  assert.equal(m.kind, 'error')
})

check('cancelled message ignores late chunk/meta/done (stale response guard)', () => {
  let m = createPending({ question: 'س؟', filterSnapshot: snap(), requestSnapshot: req(), requestId: 'r3' })
  m = applyChunk(m, 'جزئی')
  m = applyCancel(m)
  assert.equal(m.status, STATUS.CANCELLED)
  const frozen = m.content
  m = applyChunk(m, 'دیررس')
  m = applyMeta(m, { kind: 'general' })
  m = applyDone(m, { cancelled: false })
  assert.equal(m.content, frozen)
  assert.equal(m.status, STATUS.CANCELLED)
})

check('events from another run (other requestId) are ignored', () => {
  let m = createPending({ question: 'س؟', filterSnapshot: snap(), requestSnapshot: req(), requestId: 'r4' })
  m = applyChunk(m, 'الف')
  const after = applyDone(m, { cancelled: false, request_id: 'OTHER' })
  assert.equal(after.status, STATUS.STREAMING)
  assert.equal(after.content, 'الف')
})

check('done(cancelled=true) marks cancelled, keeps partial text flagged', () => {
  let m = createPending({ question: 'س؟', filterSnapshot: snap(), requestSnapshot: req(), requestId: 'r5' })
  m = applyChunk(m, 'جزئی')
  m = applyDone(m, { cancelled: true })
  assert.equal(m.status, STATUS.CANCELLED)
  assert.equal(m.cancelled, true)
})

check('terminal states: isTerminal only for done/error/cancelled', () => {
  assert.equal(isTerminal(STATUS.DONE), true)
  assert.equal(isTerminal(STATUS.ERROR), true)
  assert.equal(isTerminal(STATUS.CANCELLED), true)
  assert.equal(isTerminal(STATUS.PENDING), false)
  assert.equal(isTerminal(STATUS.STREAMING), false)
})

check('toError preserves question + frozen snapshot for retry', () => {
  const rs = req()
  let m = createPending({ question: 'س؟', filterSnapshot: snap(), requestSnapshot: rs, requestId: 'r6' })
  m = toError(m, { message: 'boom', status: 502, requestId: 'r6' })
  assert.equal(m.status, STATUS.ERROR)
  assert.equal(m.question, 'س؟')
  assert.equal(m.requestSnapshot, rs)
  assert.ok(m.content.includes('Request ID: r6'))
})

console.log('[SIMULATED] providerBadge + filterApplication + reasonLabel (synthetic responses)')

check('provider=system is the ONLY system badge; missing is unknown', () => {
  assert.equal(providerBadge({ provider: 'system', model: 'catalog' }).type, 'system')
  assert.equal(providerBadge({ provider: '', model: '' }).type, 'unknown')
  assert.equal(providerBadge({ provider: 'local', model: 'qwen' }).type, 'model')
  assert.equal(providerBadge({ provider: '', model: 'qwen' }).type, 'model')
})

check('effective_time_filter(applied) renders requested vs effective separately', () => {
  const r = filterApplication({
    meta: {
      effective_time_filter: {
        requested_preset: '30d', effective_start: '2026-09-08', effective_end: '2026-10-09',
        date_field: 'ScheduledEnd', status: 'applied', label: '۱ ماه اخیر',
      },
    },
  })
  assert.equal(r.state, 'applied')
  assert.ok(r.text.includes('2026-09-08'))
  assert.ok(r.text.includes('ScheduledEnd'))
  assert.ok(r.text.includes('30d'))
})

check('query_executed=false means no retrieval ran', () => {
  const r = filterApplication({ meta: { query_executed: false, reason: 'customer_not_found' } })
  assert.equal(r.state, 'not_run')
})

check('legacy effective_range still understood; absent meta is unreported', () => {
  const a = filterApplication({ effectiveRange: { start_date: '2026-01-01', end_date: '2026-02-01' } })
  assert.equal(a.state, 'applied')
  const b = filterApplication({ meta: {}, sources: [] })
  assert.equal(b.state, 'unreported')
})

check('known server reasons get Persian labels; unknown codes pass through raw', () => {
  assert.equal(reasonLabel('ordinal_out_of_bounds').known, true)
  assert.ok(reasonLabel('customer_not_found').text.includes('یافت نشد'))
  const u = reasonLabel('some_future_code_xyz')
  assert.equal(u.known, false)
  assert.equal(u.code, 'some_future_code_xyz')
  assert.equal(reasonLabel(''), null)
})

console.log('[SIMULATED] source labels + selection invalidation (synthetic contexts)')

check('source types render Persian labels; table names never surface', () => {
  assert.equal(sourceTypeLabel('crm_task').text, 'تسک')
  assert.equal(sourceTypeLabel('SQL').text, 'رکورد')
  assert.equal(sourceTypeLabel('file').text, 'فایل')
  const u = sourceTypeLabel('whatever_future')
  assert.equal(u.known, false)
  assert.equal(u.text, 'منبع')
})

check('selection key changes on new turn, session switch, or filter change', () => {
  const base = { messageCount: 4, sessionId: 's1', dateFilter: '30d' }
  const k0 = selectionKey(base)
  assert.notEqual(selectionKey({ ...base, messageCount: 6 }), k0)
  assert.notEqual(selectionKey({ ...base, sessionId: 's2' }), k0)
  assert.notEqual(selectionKey({ ...base, dateFilter: '7d' }), k0)
  assert.equal(selectionKey({ ...base }), k0)
})

console.log(`\n[SIMULATED] ALL ${passed} CHECKS PASSED (synthetic only — not a live/backend/browser test)`)
