// Pure, JSX-free state machine for assistant messages.
// Statuses: pending (در انتظار) | streaming (در حال دریافت) |
// done (کامل) | error (خطادار) | cancelled (لغوشده).
// Every transition is keyed by requestId so a late event from an older run
// can never mutate a newer message or conversation.

export const STATUS = {
  PENDING: 'pending',
  STREAMING: 'streaming',
  DONE: 'done',
  ERROR: 'error',
  CANCELLED: 'cancelled',
  INCOMPLETE: 'incomplete',
}

export function failureCategoryLabel(meta) {
  return ({ provider_error: 'ارتباط با مدل ناموفق بود', invalid_plan: 'طرح مدل معتبر نبود',
    clarification: 'سؤال نیاز به روشن‌سازی دارد', permission_denied: 'مجوز خواندن معتبر نیست',
    sql_error: 'اجرای SQL ناموفق بود' })[meta?.error_category] || ''
}

export function sqlAgentFailed(meta) {
  if (meta?.source_type === 'general_chat') {
    return !(meta.status === 'done' && meta.intent === 'GENERAL' && meta.query_executed === false)
  }
  if (!['sql_agent', 'prepared_sql'].includes(meta?.source_type)) return false
  if (meta.status === 'clarify') return false
  return !(meta.status === 'done' && meta.intent === 'DATA' && meta.query_executed === true
    && Number.isInteger(meta.row_count) && meta.row_count >= 0)
}

export function settledStatus(meta, kind) {
  if (meta?.status === 'cancelled' || kind === 'cancelled') return STATUS.CANCELLED
  if (['generation_failed','execution_failed','timeout','provider_wait_timeout'].includes(meta?.status)) return STATUS.ERROR
  if (meta?.source_type === 'general_chat' && meta.status === 'incomplete' && meta.finish_reason === 'length'
      && meta.intent === 'GENERAL' && meta.query_executed === false && meta.can_continue === true) return STATUS.INCOMPLETE
  return sqlAgentFailed(meta) ? STATUS.ERROR : STATUS.DONE
}

export function showResultTable(message) {
  const table = message?.table
  if (['permission_denied','sql_error','provider_error','invalid_plan'].includes(message?.meta?.error_category)
      || ['execution_failed','generation_failed','timeout'].includes(message?.meta?.status)) return false
  if (!table || sqlAgentFailed(message.meta)) return false
  // A scalar summary already displays the value; keep the raw alias/table in
  // the response contract without rendering an unexplained duplicate "n".
  return !(message.meta?.answer_type === 'count' && table.columns?.length === 1 && table.rows?.length === 1)
}

export function resultRowSummary(message) {
  if (!showResultTable(message) || message.meta?.query_executed !== true) return ''
  const count = message.table.rows?.length || 0
  return `${count} ردیف در جدول همین پاسخ؛ این تعداد، کل رکوردهای CRM نیست.`
    + (message.meta?.truncated ? ' خروجی محدود شده است.' : '')
}

export function isTerminal(status) {
  return status === STATUS.DONE || status === STATUS.ERROR || status === STATUS.CANCELLED || status === STATUS.INCOMPLETE
}

export function answerText(message) {
  const content = message?.content || ''
  if (message.table && content.trim().startsWith('|') && content.includes('\n|')) {
    const notes = content.split('\n').filter(line => !line.trim().startsWith('|')).join('\n').trim()
    return 'نتیجهٔ پرس‌وجو در جدول زیر آمده است.' + (notes ? '\n' + notes : '')
  }
  return content
}

function sameRun(msg, requestId) {
  if (!requestId) return true
  if (!msg.requestId) return true
  return msg.requestId === requestId
}

export function createPending({ question, filterSnapshot, requestSnapshot, requestId }) {
  return {
    role: 'assistant',
    content: '',
    kind: 'pending',
    status: STATUS.PENDING,
    pending: true,
    streaming: false,
    genTokens: 0,
    generation: null,
    sources: [],
    table: null,
    meta: null,
    effectiveRange: null,
    usage: null,
    provider: '',
    model: '',
    filterSnapshot: filterSnapshot || null,
    // Full effective request input preserved for retry (frozen at send time).
    requestSnapshot: requestSnapshot || null,
    question: question || '',
    requestId: requestId || null,
    cancelled: false,
  }
}

// meta/chunk/done events from chat_service.stream_ask via /api/chat/stream:
// types are meta | chunk(token) | done | error. Only applied when the message
// is still live AND belongs to the same run.
export function applyMeta(msg, event = {}) {
  if (!msg || msg.role !== 'assistant') return msg
  if (isTerminal(msg.status)) return msg
  if (!sameRun(msg, event.request_id || event.requestId)) return msg
  return {
    ...msg,
    kind: event.kind || 'general',
    provider: event.provider ?? msg.provider,
    model: event.model ?? msg.model,
    sources: Array.isArray(event.sources) ? event.sources : msg.sources,
    table: event.table || null,
    meta: event.meta || null,
    effectiveRange: event.meta?.effective_range || event.effective_range || msg.effectiveRange || null,
  }
}

export function applyChunk(msg, content) {
  if (!msg || msg.role !== 'assistant') return msg
  if (isTerminal(msg.status)) return msg
  if (msg.cancelled) return msg
  return {
    ...msg,
    content: `${msg.content || ''}${content || ''}`,
    pending: false,
    streaming: true,
    status: STATUS.STREAMING,
    genTokens: (msg.genTokens || 0) + 1,
  }
}

export function applyDone(msg, event = {}) {
  if (!msg || msg.role !== 'assistant') return msg
  if (isTerminal(msg.status)) return msg
  if (!sameRun(msg, event.request_id || event.requestId)) return msg
  if (event.cancelled) {
    return { ...msg, pending: false, streaming: false, cancelled: true, status: STATUS.CANCELLED }
  }
  return {
    ...msg,
    pending: false,
    streaming: false,
    status: settledStatus(msg.meta, msg.kind),
    cancelled: false,
    usage: event.usage || null,
    generation: event.generation || null,
    provider: msg.provider || event.provider || '',
    model: msg.model || event.model || '',
    effectiveRange: msg.effectiveRange || event.meta?.effective_range || null,
  }
}

// Transport ended. A message still live without a done event is INCOMPLETE:
// it must become an error, never a success.
export function finalizeStream(msg, { doneReceived }) {
  if (!msg || msg.role !== 'assistant') return msg
  if (isTerminal(msg.status)) return msg
  if (doneReceived) {
    // A done event was claimed but the message never settled (should not
    // happen): still do not call it a success without usage/closure.
    return toError(msg, {
      message: 'پاسخ ناقص ماند؛ پایان موفق تأیید نشد.',
      status: 200,
      requestId: msg.requestId,
    })
  }
  return toError(msg, {
    message: 'دریافت پاسخ ناقص ماند (پایان استریم بدون رویداد done).',
    status: 200,
    requestId: msg.requestId,
  })
}

export function toError(msg, { message, status, requestId, traceId }) {
  const errId = requestId || msg.requestId || '-'
  const detailed = [
    'خطا در درخواست',
    `Request ID: ${errId}`,
    `Status: ${status ?? '-'}`,
    `Error: ${message || 'خطای نامشخص'}`,
  ].join('\n')
  return {
    ...msg,
    content: detailed,
    kind: 'error',
    pending: false,
    streaming: false,
    status: STATUS.ERROR,
    errorStatus: status ?? '-',
    requestId: errId,
    ...(traceId ? { meta: { ...(msg.meta || {}), trace_id: traceId } } : {}),
  }
}

export function applyCancel(msg) {
  if (!msg || msg.role !== 'assistant') return msg
  if (isTerminal(msg.status)) return msg
  return { ...msg, pending: false, streaming: false, cancelled: true, status: STATUS.CANCELLED }
}

// Provider/model badge rule, grounded in the backend contract:
// - provider === "system" (backend system answer, e.g. model "catalog") is the
//   ONLY case shown as a system answer without model usage.
// - a missing value is "نامشخص", never guessed.
export function providerBadge({ provider, model }) {
  if (provider === 'system' || provider === 'template' || model === 'catalog' || model === 'rule-based') {
    return { type: 'system', text: 'پاسخ سیستمی؛ بدون استفاده از مدل' }
  }
  if (provider || model) {
    const provDisplay = {
      local: 'محلی / Ollama',
      openai: 'OpenAI',
      anthropic: 'Anthropic / Claude',
      gemini: 'Google Gemini',
      custom: 'Custom',
    }[provider] || provider || 'نامشخص'
    return { type: 'model', text: `${provDisplay}${model ? ` · ${model}` : ''}` }
  }
  return { type: 'unknown', text: 'مدل: نامشخص' }
}

// Server-reported filter application, taken ONLY from the response.
// Shapes (frozen contract v1.1.0 + implemented code):
// - meta.effective_time_filter (contract): {requested_preset, effective_start,
//   effective_end, date_field, status, label}.
// - message.effectiveRange (implemented code: meta.effective_range):
//   {start_date, end_date, label}.
// - meta.query_executed === false -> no retrieval ran.
// - otherwise -> unreported (never guessed from UI state).
export function filterApplication(message) {
  const meta = message?.meta
  const tf = meta?.effective_time_filter
  if (tf && typeof tf === 'object') {
    const status = String(tf.status || 'reported')
    const range = `${tf.effective_start || '…'} → ${tf.effective_end || '…'}`
    const field = tf.date_field ? ` · فیلد: ${tf.date_field}` : ''
    const requested = tf.requested_preset ? ` · درخواستی: ${tf.requested_preset}` : ''
    const label = tf.label ? ` (${tf.label})` : ''
    if (status === 'applied') {
      return { state: 'applied', text: `بازهٔ مؤثر سرور${label}: ${range}${field}${requested}` }
    }
    return { state: 'reported', text: `وضعیت فیلتر از سرور: ${status}${label} · ${range}${field}${requested}` }
  }
  const range = message?.effectiveRange
  if (meta && meta.query_executed === false) {
    return { state: 'not_run', text: 'بدون اجرای کوئری روی داده‌ها' }
  }
  if (range && (range.start_date || range.end_date)) {
    const label = range.label ? ` (${range.label})` : ''
    return {
      state: 'applied',
      text: `بازهٔ مؤثر سرور${label}: ${range.start_date || '…'} تا ${range.end_date || '…'}`,
    }
  }
  return { state: 'unreported', text: 'وضعیت اعمال فیلتر از سرور گزارش نشد' }
}

// Server-reported outcome reasons (meta.reason). Labels below cover ONLY codes
// verified in backend/app/services/chat_service.py and incident_sql.py.
// Unknown codes are shown raw (ltr) — surfaced, never guessed, never hidden.
const REASON_LABELS = {
  ordinal_out_of_bounds: 'مورد درخواستی خارج از فهرست نمایش‌داده‌شده است',
  ordinal_no_context: 'بدون فهرست قبلی؛ ابتدا فهرست بگیرید',
  followup_no_context: 'زمینهٔ پیگیری یافت نشد',
  orphan_slot_fragment: 'سؤال ناقص بدون زمینهٔ قبلی',
  empty_context_list_ask: 'فهرست زمینه خالی است',
  unrecognized_input: 'ورودی شناسایی نشد',
  customer_not_found: 'مشتری یافت نشد؛ رکورد دیگری جایگزین نشد',
  customer_ambiguous: 'مشتری مبهم است؛ لطفاً دقیق مشخص کنید',
  customer_unresolved_or_ambiguous: 'مشتری تعیین‌تکلیف نشد',
  customer_resolve_error: 'خطا در تشخیص مشتری',
  customer_resolve_malformed: 'نام مشتری معتبر نیست',
  customer_unrecognized_status: 'وضعیت نامشخص برای این مشتری',
  missing_customer_scope: 'محدودهٔ مشتری مشخص نیست',
  missing_customer_identity: 'هویت مشتری مشخص نیست',
  unknown_status: 'وضعیت پشتیبانی‌نشده',
  ambiguous_owner_name: 'نام مالک مبهم است',
  scope_not_guaranteed: 'محدوده تضمین نشد',
  account_ambiguous: 'حساب مبهم است',
  focus_missing: 'تمرکز مشتری منقضی شده؛ دوباره مشخص کنید',
  plural_owner_no_set: 'مجموعهٔ نمایشی برای مالک‌ها وجود ندارد',
  result_kind_mismatch: 'نوع نتیجه با مسیر همخوان نبود',
  filter_coverage: 'پوشش فیلتر ناقص است',
  filter_coverage_error: 'خطای پوشش فیلتر',
  model_interpretation_error: 'خطا در تفسیر مدل',
  invalid_record_id: 'شناسهٔ رکورد نامعتبر است',
  cancelled_before_start: 'لغو پیش از شروع تولید',
}

// Source-type labels. The server classifies each source explicitly via
// `type` (crm_task / sql / file / ...). The panel renders ONLY that declared
// type as a Persian label plus the business record id. Raw table names,
// database names and mapping internals are never displayed and never used
// to infer capability.
const SOURCE_TYPE_LABELS = {
  crm_task: 'تسک',
  sql: 'رکورد',
  file: 'فایل',
}

export function sourceTypeLabel(type) {
  const code = String(type || '').trim().toLowerCase()
  if (!code) return { known: false, code: '', text: 'منبع' }
  if (Object.prototype.hasOwnProperty.call(SOURCE_TYPE_LABELS, code)) {
    return { known: true, code, text: SOURCE_TYPE_LABELS[code] }
  }
  return { known: false, code, text: 'منبع' }
}

export function reasonLabel(reason) {
  const code = String(reason || '').trim()
  if (!code) return null
  if (Object.prototype.hasOwnProperty.call(REASON_LABELS, code)) {
    return { known: true, code, text: REASON_LABELS[code] }
  }
  return { known: false, code, text: code }
}

export function tableColumnLabel(table, column) {
  const labels = table?.column_labels
  const label = labels && Object.prototype.hasOwnProperty.call(labels, column) ? labels[column] : null
  if (typeof label === 'string' && label) return label
  const fallback = {
    'InvoiceNumber': 'شماره فاکتور',
    'TotalAmount': 'مبلغ کل',
    'CustomerName': 'نام مشتری',
    'CurrencyName': 'ارز',
    'OrderNumber': 'شماره سفارش',
    'QuoteNumber': 'شماره پیش‌فاکتور',
    'TicketNumber': 'شماره تیکت',
    'Title': 'عنوان',
    'CreatedOn': 'تاریخ ثبت',
    'CustomerIdType': 'نوع مشتری',
    'ticket_count': 'تعداد تیکت'
  }
  return fallback[column] || column
}

export function tableCellText(table, column, value) {
  const labels = table?.value_labels?.[column]
  if ((Number.isInteger(value) || typeof value === 'string') && labels && Object.prototype.hasOwnProperty.call(labels, String(value))) {
    const label = labels[String(value)]
    if (typeof label === 'string' && label) return label
  }
  if (value === null) return 'NULL'
  const colLower = String(column || '').toLowerCase()
  if (colLower === 'customeridtype') {
    if (String(value) === '1') return 'مشتری حقوقی'
    if (String(value) === '2') return 'مشتری حقیقی'
  }
  if (typeof value === 'number' || (typeof value === 'string' && /^-?\d+(\.\d+)?$/.test(value) && (colLower.includes('amount') || colLower.includes('price') || colLower.includes('discount') || colLower.includes('total') || colLower.includes('count')))) {
    const num = Number(value)
    if (!isNaN(num)) {
      if (Number.isInteger(num)) {
        return num.toLocaleString('en-US')
      }
      const fixed = num.toFixed(4).replace(/0+$/, '').replace(/\.$/, '')
      const parts = fixed.split('.')
      const intPart = Number(parts[0]).toLocaleString('en-US')
      return parts[1] ? intPart + '.' + parts[1] : intPart
    }
  }
  return String(value ?? '')
}
