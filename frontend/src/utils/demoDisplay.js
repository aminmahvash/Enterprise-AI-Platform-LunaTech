import { STATUS, tableCellText, tableColumnLabel } from './messageState.js'

const tehranDateTime = new Intl.DateTimeFormat('fa-IR-u-ca-persian-nu-latn', {
  timeZone: 'Asia/Tehran', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
// DateTime values without an offset use the owner-specified CRM source basis.
const CRM_NAIVE_DATETIME_OFFSET = 'Z'
const dateTimePattern = /^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?)(Z|[+-]\d{2}:\d{2})?$/i
const crmDateColumn = /^(?:createdon|modifiedon|scheduledstart|scheduledend|actualstart|actualend|closedon|createdat|modifiedat)$/i
const guidSource = '\\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\\b'
const guid = new RegExp('^' + guidSource + '$', 'i')
const statusCode = /\s*\(کد\s+([0-9۰-۹]+)\)/g
const amountColumn = /amount|price|(?:^|_)revenue|^(?:estimated|actual|weighted)value$/i
const statusColumn = /statecode|status(?:code)?|^state$/i
const publicIds = /^(?:ticket|invoice|order|quote)number$/i

export function formatTehranTime(value, { crmDate = false } = {}) {
  const match = typeof value === 'string' ? value.match(dateTimePattern) : null
  if (!match) return value
  const offset = match[2] || (crmDate ? CRM_NAIVE_DATETIME_OFFSET : '')
  if (!offset) return value
  const instant = new Date(match[1].replace(' ', 'T') + offset)
  if (Number.isNaN(instant.getTime())) return value
  const parts = Object.fromEntries(tehranDateTime.formatToParts(instant).map(({ type, value }) => [type, value]))
  return parts.year + '/' + parts.month + '/' + parts.day + ' ' + parts.hour + ':' + parts.minute
}

function isInternal(column, rows) {
  return (!publicIds.test(column) && /(?:id$|^objecttypecode$|^customeridtype$)/i.test(column))
    || rows.some(row => guid.test(String(row[column])))
}

export function visibleColumns(table) {
  const rows = table.rows || []
  return (table.columns || []).filter(column => !isInternal(column, rows))
}

export function cellDisplay(table, column, value, row) {
  if (value == null) return { text: 'ثبت نشده' }
  const rawClock = table.column_labels?.[column]?.includes('قرارداد موقت')
  const crmDate = !rawClock && crmDateColumn.test(column.replaceAll('_', ''))
  let text = formatTehranTime(tableCellText(table, column, value), { crmDate })
  if (amountColumn.test(column) && /^-?\d+(?:\.\d+)?$/.test(String(value))) {
    const [integer, fraction] = String(value).split('.')
    const decimal = fraction?.replace(/0+$/, '')
    const amount = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (decimal ? '.' + decimal : '')
    // Avoid relabeling explicitly non-IRR CRM amounts without an exchange rate.
    const currency = row?.CurrencyName ?? row?.currency_name
    const unit = !currency || /^(?:irr|rial|ریال)(?:\s+ایران)?$/i.test(currency) ? 'ریال' : currency
    return { text: amount + ' ' + unit, amount: true }
  }
  if (statusColumn.test(column) || statusCode.test(text)) {
    statusCode.lastIndex = 0
    const codes = [...text.matchAll(statusCode)].map(match => match[1])
    text = text.replace(statusCode, '')
    if (/^[0-9۰-۹]+$/.test(text)) return { text: 'وضعیت نامشخص', status: 'neutral', code: text }
    const status = /غیر فعال|غیرفعال|لغو|رد |متوقف|باخته/.test(text) ? 'warning'
      : /فعال|باز|حل|برنده|تکمیل/.test(text) ? 'success' : 'neutral'
    return { text, status, code: codes[0] }
  }
  return { text }
}

export function displayAnswer(content) {
  const technical = []
  const text = content
    .replace(/^(?:[ \t]*(?:شناسهٔ داخلی|شناسه داخلی|شناسه)[ \t]*:[ \t]*)?([^\n]*\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b[^\n]*)/gim,
      line => line.replace(new RegExp(guidSource, 'gi'), id => {
        technical.push(id)
        return '«شناسه در جزئیات فنی»'
      }))
    .replace(statusCode, (raw) => { technical.push(raw.trim()); return '' })
    .replace(/\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})/gi, stamp => formatTehranTime(stamp))
  return { text, technical: [...new Set(technical)] }
}

export function tableSummary(table, meta = {}) {
  const shown = table.rows?.length || 0
  const declared = table.total_rows ?? meta.total_rows
  const partial = table.truncated || table.limit_reached || meta.truncated || meta.limit_reached
  if (Number.isInteger(declared) && declared >= shown) return 'نمایش ' + shown + ' از ' + declared + ' ردیف'
  return partial ? 'نمایش ' + shown + ' ردیف؛ تعداد کل اعلام نشده است' : 'نمایش ' + shown + ' از ' + shown + ' ردیف همین نتیجه'
}

export function tableCsv(table) {
  const columns = visibleColumns(table)
  const quote = value => {
    const text = String(value)
    const formula = /^[\u0000-\u0020]*[=+@-]|^[\t\r\n]/.test(text)
    const safe = formula && !/^-\d+(?:[.,]\d+)*(?: [^\r\n]+)?$/.test(text) ? "'" + text : text
    return '"' + safe.replaceAll('"', '""') + '"'
  }
  return '\uFEFF' + [
    columns.map(column => tableColumnLabel(table, column)),
    ...(table.rows || []).map(row => columns.map(column => cellDisplay(table, column, row[column], row).text)),
  ].map(row => row.map(quote).join(',')).join('\r\n')
}

export function routeBadge(meta) {
  if (meta?.query_executed === true) return 'SQL'
  if (meta?.source_type === 'general_chat' || meta?.route === 'GENERAL_CHAT') return 'مدل'
  if (meta?.route === 'SQL' || ['sql_agent', 'prepared_sql'].includes(meta?.source_type)) return 'SQL'
  return null
}

export function conversationUsage(messages) {
  const entries = new Map()
  for (const m of messages) {
    if (m.role !== 'assistant' || !m.model || ['system', 'mock', ''].includes(m.provider)
        || [STATUS.PENDING, STATUS.STREAMING].includes(m.status)) continue
    const key = JSON.stringify([m.provider, m.model])
    const entry = entries.get(key) || {
      provider: m.provider, model: m.model, requests: 0, timings: 0, elapsed_ms: 0,
      input_tokens: null, output_tokens: null, total_tokens: null, usage_samples: 0,
    }
    entry.requests++
    if (Number.isFinite(m.responseMs)) { entry.timings++; entry.elapsed_ms += m.responseMs }
    if (m.usage) {
      entry.usage_samples++
      for (const field of ['input_tokens', 'output_tokens', 'total_tokens']) {
        if (Number.isInteger(m.usage[field]) && m.usage[field] >= 0) {
          entry[field] = (entry[field] ?? 0) + m.usage[field]
        }
      }
    }
    entries.set(key, entry)
  }
  return [...entries.values()]
}
