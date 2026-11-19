const digits = value => value.replace(/[۰-۹٠-٩]/g, ch =>
  String(ch.charCodeAt(0) - (ch >= '۰' ? 0x06F0 : 0x0660)))
const identifier = /(?:^|[_\s])(?:guid|id|شناسه|کد)(?:$|[_\s])|[a-z]id$/i
const guid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i
const date = /^\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T].*)?$/

function amount(value) {
  if (typeof value === 'string') {
    const normalized = digits(value.trim()).replaceAll('٫', '.').replaceAll('٬', ',')
    if (!/^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,20})?$/.test(normalized)) return null
    value = Number(normalized.replaceAll(',', ''))
  }
  return typeof value === 'number' && Number.isFinite(value)
    && (Number.isInteger(value) ? Number.isSafeInteger(value) : Math.abs(value) >= 1e-20) ? value : null
}

export function resultChart(table, columns = table.columns || []) {
  const rows = table.rows || []
  if (!table.chart_candidate || columns.length !== 2 || rows.length < 2 || rows.length > 20
      || columns.some(column => identifier.test(column) || identifier.test(table.column_labels?.[column] || ''))) {
    return null
  }
  for (const [labelColumn, numberColumn] of [columns, [...columns].reverse()]) {
    const points = []
    for (const row of rows) {
      const label = row[labelColumn]
      const value = amount(row[numberColumn])
      if (typeof label !== 'string' || !label.trim() || guid.test(label) || amount(label) !== null || value === null) break
      points.push([label, value])
    }
    if (points.length === rows.length) {
      return { kind: points.every(([label]) => date.test(digits(label.trim()))) ? 'line' : 'bar', points }
    }
  }
  return null
}
