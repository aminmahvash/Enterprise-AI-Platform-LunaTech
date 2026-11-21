from pathlib import Path

def edit(name, pairs):
    p = Path(name)
    text = p.read_text(encoding='utf-8')
    for old, new in pairs:
        if old not in text:
            raise ValueError(f'{name}: {old[:70]}')
        text = text.replace(old, new, 1)
    p.write_text(text.rstrip() + '\n', encoding='utf-8', newline='\n')

edit('frontend/src/utils/demoDisplay.js', [
    ("""const instantPattern = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/i""",
     r"""// DateTime values without an offset use the owner-specified CRM source basis.
const CRM_NAIVE_DATETIME_OFFSET = 'Z'
const dateTimePattern = /^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?)(Z|[+-]\d{2}:\d{2})?$/i
const crmDateColumn = /^(?:createdon|modifiedon|scheduledstart|scheduledend|actualstart|actualend|closedon|createdat|modifiedat)$/i"""),
    ("""export function formatTehranTime(value) {
  if (typeof value !== 'string' || !instantPattern.test(value)) return value
  const instant = new Date(value.replace(' ', 'T'))""", """export function formatTehranTime(value, { crmDate = false } = {}) {
  const match = typeof value === 'string' ? value.match(dateTimePattern) : null
  if (!match) return value
  const offset = match[2] || (crmDate ? CRM_NAIVE_DATETIME_OFFSET : '')
  if (!offset) return value
  const instant = new Date(match[1].replace(' ', 'T') + offset)"""),
    ("""  let text = formatTehranTime(tableCellText(table, column, value))""", r"""  const rawClock = table.column_labels?.[column]?.includes('قرارداد موقت')
  const crmDate = !rawClock && crmDateColumn.test(column.replaceAll('_', ''))
  let text = formatTehranTime(tableCellText(table, column, value), { crmDate })"""),
    ("""/gi, formatTehranTime)""", """/gi, stamp => formatTehranTime(stamp))"""),
])
edit('frontend/src/components/LocalOwnerGate.jsx', [
    ('''{state.owner_session && <details className="owner-session-notice">''',
     '''{state.fixture_mode ? <div className="owner-session-notice" role="note">
      پیش‌نمایش TEST · دادهٔ ساختگی و اجرای محلی
    </div> : state.owner_session && <details className="owner-session-notice">'''),
])
edit('frontend/tests/demo-display.test.cjs', [
    ("06:01 UTC maps to 09:31 Tehran once; an unknown source timezone stays untouched",
     "06:01 maps to 09:31 under the CRM UTC default, with no double conversion"),
    ("""  const value = '2026-11-09T06:01:00'
  const table""", """  const value = '2026-11-09T06:01:00'
  assert.equal(cellDisplay({}, 'CreatedOn', value, {}).text, '1405/08/18 09:31')
  assert.equal(cellDisplay({}, 'NoteText', value, {}).text, value)
  assert.equal(cellDisplay({}, 'CreatedOn', '2026-11-09', {}).text, '2026-11-09')
  const rawClock = { column_labels: { CreatedOn: 'زمان ثبت (تهران — قرارداد موقت)' } }
  assert.equal(cellDisplay(rawClock, 'CreatedOn', value, {}).text, value)
  const table"""),
])
for name in ('frontend/src/App.jsx', 'frontend/src/components/AppSidebar.jsx',
             'frontend/src/components/Icon.jsx', 'frontend/src/styles/demo.css'):
    edit(name, [])
