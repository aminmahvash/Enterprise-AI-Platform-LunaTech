const assert = require('node:assert/strict')
const { test } = require('node:test')

test('Tehran date crosses local midnight and the Jalali month boundary', async () => {
  const { formatTehranTime } = await import('../src/utils/demoDisplay.js')
  assert.equal(formatTehranTime('2026-11-08T20:29:00Z'), '1405/08/17 23:59')
  assert.equal(formatTehranTime('2026-11-08T20:30:00Z'), '1405/08/18 00:00')
  assert.equal(formatTehranTime('2026-10-22T20:29:00Z'), '1405/07/30 23:59')
  assert.equal(formatTehranTime('2026-10-22T20:30:00Z'), '1405/08/01 00:00')
})

test('06:01 maps to 09:31 under the CRM UTC default, with no double conversion', async () => {
  const { formatTehranTime, cellDisplay } = await import('../src/utils/demoDisplay.js')
  assert.equal(formatTehranTime('2026-11-09T06:01:00Z'), '1405/08/18 09:31')
  assert.equal(formatTehranTime('2026-11-09T09:31:00+03:30'), '1405/08/18 09:31')
  assert.equal(formatTehranTime('2026-11-09T06:01:00'), '2026-11-09T06:01:00')
  const value = '2026-11-09T06:01:00'
  assert.equal(cellDisplay({}, 'CreatedOn', value, {}).text, '1405/08/18 09:31')
  assert.equal(cellDisplay({}, 'NoteText', value, {}).text, value)
  assert.equal(cellDisplay({}, 'CreatedOn', '2026-11-09', {}).text, '2026-11-09')
  const rawClock = { column_labels: { CreatedOn: 'زمان ثبت (تهران — قرارداد موقت)' } }
  assert.equal(cellDisplay(rawClock, 'CreatedOn', value, {}).text, value)
  const table = { value_labels: { CreatedOn: { [value]: '2026-11-09T09:31:00+03:30' } } }
  assert.equal(cellDisplay(table, 'CreatedOn', value, {}).text, '1405/08/18 09:31')
})

test('related table count and CSV use the displayed rows and columns', async () => {
  const { tableCsv, tableSummary, cellDisplay } = await import('../src/utils/demoDisplay.js')
  const table = {
    columns: ['AnnotationId', 'Subject', 'StatusCode', 'TotalAmount'],
    rows: Array.from({ length: 8 }, (_, i) => ({ AnnotationId: 'id' + i,
      Subject: i ? 'یادداشت ' + i : '=1+1', StatusCode: 1, TotalAmount: '1234567.1250' })),
    value_labels: { StatusCode: { 1: 'باز (کد 1)' } },
  }
  assert.equal(tableSummary(table, { row_count: 1 }), 'نمایش 8 از 8 ردیف همین نتیجه')
  assert.equal(tableSummary({ ...table, total_rows: 12 }), 'نمایش 8 از 12 ردیف')
  assert.match(tableSummary({ ...table, truncated: true }), /تعداد کل اعلام نشده/)
  assert.equal(cellDisplay(table, 'StatusCode', 1, table.rows[0]).code, '1')
  const csv = tableCsv(table)
  assert.equal(csv.charCodeAt(0), 0xFEFF)
  assert.equal(csv.split('\r\n').length, 9)
  assert.match(csv, /"'=1\+1","باز","1,234,567.125 ریال"/)
  assert.doesNotMatch(csv, /AnnotationId|id0|کد 1/)
})
