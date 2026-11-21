from pathlib import Path
p = Path('frontend/src/components/ChatPanel.jsx')
text = p.read_text(encoding='utf-8')
def edit(old, new):
    global text
    if old not in text:
        raise ValueError(old[:100])
    text = text.replace(old, new, 1)
def splice(start, end, replacement):
    global text
    a = text.index(start)
    b = text.index(end, a + len(start))
    text = text[:a] + replacement + text[b:]

edit("import { dateFilterLabel }", """import Icon from './Icon.jsx'
import { cellDisplay, displayAnswer, routeBadge, tableCsv, tableSummary, visibleColumns } from '../utils/demoDisplay.js'
import { dateFilterLabel }""")
edit('answerText, resultRowSummary, tableColumnLabel, tableCellText, failureCategoryLabel', 'answerText, tableColumnLabel, failureCategoryLabel')
splice('const STARTERS =', 'function copyText', '')
splice('function extractErrorMessage', 'export default function ChatPanel', '''function downloadTable(table) {
  const url = URL.createObjectURL(new Blob([tableCsv(table)], { type: 'text/csv;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'crm-result.csv'
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

''')
edit('  providerMode, model, onModelChange, modelWarning, dateFilter, onOpenDetail, detailOpen, onSelectSource, ownerPilot, starterQuestions,',
     '  providerMode, model, modelWarning, dateFilter, onOpenDetail, detailOpen, onSelectSource, ownerPilot,\n  starterQuestions = [], submitSample, canStop, connection, build,')
edit('if (e.key === \'Enter\' && !e.shiftKey)', "if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing)")
edit('  const retry =', '''  useLayoutEffect(() => {
    if (!submitSample) return
    submitSample.current = submit
    return () => { submitSample.current = null }
  })

  const retry =''')
edit("    navigator.clipboard.writeText(t).then(() => onDone?.(), () => onDone?.())", "    navigator.clipboard.writeText(t).then(() => onDone?.(), () => {})")
edit("  const providerLabel", """  const waiting = useElapsed(busy)
  const statusText = connection === 'ready' ? 'متصل' : connection === 'loading' ? 'در حال اتصال' : 'اتصال در دسترس نیست'
  const providerLabel""")
splice('        <div className="chat-title">', '        <div className="chat-header-actions">', '''        <div className="chat-title">
          <h1>گفتگو</h1>
          <div className="demo-runtime" aria-label="وضعیت اتصال، مدل و نسخه">
            <span className="demo-connection"><i className={connection === 'ready' ? 'online' : ''} />{statusText}</span>
            <button type="button" className="model-badge-btn" onClick={() => onOpenDetail('model')}
              title="تغییر مدل درخواستی"><bdi>{modelLabel}</bdi> · {providerLabel}</button>
            <span>Build <bdi>{build || '—'}</bdi></span>
          </div>
        </div>
''')
edit('🖥 محیط', '<Icon name="info" size={17} /> محیط')
edit('🗓 فیلترها', '<Icon name="calendar" size={17} /> فیلترها')
edit('📎 منابع', '<Icon name="file" size={17} /> منابع')
edit('className="link-btn" onClick={onClear}', 'className="link-btn" disabled={busy} onClick={onClear}')
edit('🗓 {dateFilterLabel', '<Icon name="calendar" size={15} /> {dateFilterLabel')
edit('📁 {fileScopeLabel}', '<Icon name="file" size={15} /> {fileScopeLabel}')
splice('            <div className="starter">', '          {messages.map', '''            <div className="starter">
              <span className="demo-starter-icon"><Icon name="brand" size={34} /></span>
              <div className="demo-eyebrow">دستیار CRM لوناتک</div>
              <h2 className="starter-title">سلام! امروز چه چیزی را بررسی کنیم؟</h2>
              <p className="starter-sub">سؤال خود را دربارهٔ پشتیبانی یا فروش بنویسید، یا یکی از نمونه‌ها را انتخاب کنید.</p>
              <div className="starter-grid">
                {starterQuestions.map(question => (
                  <button key={question} type="button" className="starter-card" disabled={busy}
                    onClick={() => submit(question)}><span>{question}</span><Icon name="arrow" size={18} /></button>
                ))}
              </div>
            </div>
          )}
''')
edit('            const filtApp =', '''            const route = routeBadge(m.meta)
            const answer = m.role === 'assistant' ? displayAnswer(answerText(m)) : { text: answerText(m), technical: [] }
            const tables = [
              ...(showResultTable(m) ? [{ table: m.table, meta: m.meta }] : []),
              ...(m.meta?.status === 'done' && m.meta?.query_executed === true
                ? (m.meta.related_tables || []).map(table => ({ table, title: table.title })) : []),
            ]
            const trace = m.meta?.trace_id || m.requestId?.slice(0, 12)
            const copy = (value, kind) => copyText(value, () => {
              const key = kind + ':' + (m.id || i)
              setCopiedId(key)
              setTimeout(() => setCopiedId(current => current === key ? null : current), 2000)
            })
            const filtApp =''')
edit('🗓 {m.filterSnapshot.label}', '<Icon name="calendar" size={14} /> {m.filterSnapshot.label}')
splice('              <div className="bubble">', '              {status === STATUS.INCOMPLETE', '''              {m.role === 'assistant' && <div className="demo-answer-heading">
                <span><Icon name="brand" size={18} /> دستیار CRM</span>
                {route && !isLive && <span className="demo-route" dir="auto">{route}</span>}
              </div>}
              <div className={'bubble' + (isError ? ' bubble-error' : '')} role={isError ? 'alert' : undefined}>
                {status === STATUS.PENDING && !m.content
                  ? <TypingIndicator elapsed={waiting} isLocal={m.requestSnapshot?.providerMode === 'local'} />
                  : isError
                    ? <><Icon name="alert" /><div><strong>پاسخ این درخواست آماده نشد.</strong>
                        <p>می‌توانید دوباره تلاش کنید یا کد پیگیری را برای بررسی کپی کنید.</p></div></>
                    : renderSafeText(answer.text)}
              </div>
''')
splice('              {showResultTable(m) &&', '              {failureCategoryLabel', '''              {tables.map(({ table, title, meta }, index) =>
                <DataTable key={index} table={table} title={title} meta={meta} />)}
''')
splice('              {status === STATUS.STREAMING &&', "              {m.role === 'assistant' && !isLive && i === messages.length - 1 && Array.isArray(m.meta?.confirmation_options)", '''              {status === STATUS.STREAMING && <div className="demo-wait-text" role="status">
                در حال دریافت پاسخ · {waiting} ثانیه
              </div>}
''')
splice('              {m.generation && status === STATUS.DONE', '              {m.progress && status === STATUS.DONE', '')
edit('🗓 {m.filterSnapshot.label}', '<Icon name="calendar" size={14} /> {m.filterSnapshot.label}')
edit("                  <details\n                    className=", '''                  {!isError && answer.text && <button type="button" className="demo-action" onClick={() => copy(answer.text, 'answer')}>
                    <Icon name={copiedId === 'answer:' + (m.id || i) ? 'check' : 'copy'} size={16} />
                    {copiedId === 'answer:' + (m.id || i) ? 'کپی شد' : 'کپی پاسخ'}
                  </button>}
                  <details
                    className=''')
edit("""<div><span className="usage" data-testid="trace-id">کد پیگیری: <span dir="ltr">{m.meta?.trace_id || m.requestId?.slice(0, 12) || '—'}</span></span></div>""", """<div className="demo-trace"><span className="usage" data-testid="trace-id">کد پیگیری: <bdi>{trace || '—'}</bdi></span>
                        {trace && <button type="button" className="demo-action" onClick={() => copy(trace, 'trace')}>
                          <Icon name="copy" size={16} /> {copiedId === 'trace:' + (m.id || i) ? 'کپی شد' : 'کپی کد پیگیری'}
                        </button>}</div>
                      {answer.technical.length > 0 && <ul>{answer.technical.map(item => <li key={item}><bdi>{item}</bdi></li>)}</ul>}
                      {m.generation && <div className="usage gen-stats">
                        Generated {m.generation.tokens ?? '-'} tokens | {m.generation.tokens_per_sec ?? '-'} tok/s | {m.generation.duration_s ?? '-'}s
                      </div>}
                      {m.genTokens > 0 && <div className="usage">قطعه‌های دریافت‌شده: {m.genTokens}</div>}""")
splice('              {m.usage && (', '              {m.retrievedCount > 0', '')
edit('                  {m.usage && (', '                  {m.usage && (') if False else None
edit('disabled={busy} onClick={() => retry(m)}', 'disabled={busy || !m.requestSnapshot?.question} onClick={() => retry(m)}')
edit('                      تلاش مجدد', '                      <Icon name="refresh" size={17} /> تلاش مجدد')
edit("onClick={() => copyText(m.requestId, () => { setCopiedId(m.id); setTimeout(() => setCopiedId(null), 2000) })}", "onClick={() => copy(m.requestId, 'request')}")
edit("{copiedId === m.id ? 'کپی شد ✓' : 'کپی شناسهٔ پیگیری'}", "<Icon name=\"copy\" size={17} /> {copiedId === 'request:' + (m.id || i) ? 'کپی شد' : 'کپی شناسهٔ پیگیری'}")
edit("const icon = isFile ? '📄' : '🗄'", "const icon = isFile ? 'file' : 'table'")
edit(": `${s.record_id ? `${s.record_id}` : ''}`", ": s.record_id && !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(s.record_id) ? s.record_id : ''")
edit("{icon} {kind.text}", "<Icon name={icon} size={16} /> {kind.text}")
edit("↓ رفتن به آخرین پیام", "<Icon name=\"down\" size={16} /> رفتن به آخرین پیام")
edit("⚠️ {modelWarning}", "<Icon name=\"alert\" size={17} /> {modelWarning}")
edit(">🖼</button>", ' aria-label="پیوست تصویر"><Icon name="image" /></button>')
edit("""        {busy ? (
          <button type="button" className="send-btn" onClick={onStop}>توقف</button>
        ) : (""", """        {busy ? (
          canStop ? <button type="button" className="send-btn" onClick={onStop} aria-label="توقف پاسخ" title="توقف پاسخ">
            <Icon name="stop" />
          </button> : <span className="demo-send-wait" role="status" aria-label="در حال دریافت پاسخ"><span /></span>
        ) : (""")
edit("            title={modelWarning ? 'ابتدا مدل معتبری انتخاب کنید' : 'ارسال'}", "            title={modelWarning ? 'ابتدا مدل معتبری انتخاب کنید' : 'ارسال'} aria-label=\"ارسال\"")
edit("            ارسال\n", "            <Icon name=\"send\" size={23} />\n")
splice('function TypingIndicator', '\n\n', '') if False else None
text = text[:text.index('function TypingIndicator')] + '''function useElapsed(busy) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    setSeconds(0)
    if (!busy) return
    const start = performance.now()
    const timer = setInterval(() => setSeconds(Math.floor((performance.now() - start) / 1000)), 250)
    return () => clearInterval(timer)
  }, [busy])
  return seconds
}

function TypingIndicator({ isLocal, elapsed }) {
  return (
    <span className="typing-indicator-wrap" role="status">
      <span className="typing-indicator" aria-hidden="true"><span /><span /><span /></span>
      <span>{isLocal ? 'مدل محلی در حال پردازش است' : 'در حال آماده‌سازی پاسخ'} · {elapsed} ثانیه</span>
    </span>
  )
}

function DataTable({ table, title, meta }) {
  const rows = table.rows || []
  const columns = visibleColumns(table)
  const internalColumns = (table.columns || []).filter(column => !columns.includes(column))
  const details = rows.flatMap((row, index) => {
    const fields = [
      ...internalColumns.filter(column => row[column] != null).map(column => [column, row[column]]),
      ...columns.map(column => [column, cellDisplay(table, column, row[column], row).code])
        .filter(([, code]) => code != null),
    ]
    return fields.length ? [{ index, fields }] : []
  })
  return (
    <section className="demo-result">
      {columns.length > 0 && <>
        <div className="demo-result-head"><strong><Icon name="table" size={18} /> {title || 'نتیجهٔ پرس‌وجو'}</strong></div>
        <div className="data-table-wrap" tabIndex={0} aria-label="جدول نتایج">
          <table className="data-table">
            <thead><tr>{columns.map(column => <th key={column} scope="col">{tableColumnLabel(table, column)}</th>)}</tr></thead>
            <tbody>{rows.map((row, index) => (
              <tr key={index}>{columns.map(column => (
                <td key={column}><ResultCell cell={cellDisplay(table, column, row[column], row)} /></td>
              ))}</tr>
            ))}</tbody>
          </table>
        </div>
        <div className="demo-result-foot">
          <span>{tableSummary(table, meta)}</span>
          <button type="button" className="demo-action" disabled={!rows.length} onClick={() => downloadTable(table)}>
            <Icon name="download" size={17} /> خروجی CSV
          </button>
        </div>
      </>}
      {(table.display_notes || []).map((note, index) => <p className="detail-note" key={index}>{note}</p>)}
      {table.footnote && <p className="table-footnote" dir="auto">{table.footnote}</p>}
      {details.length > 0 && <details className="tech-details demo-table-details">
        <summary>جزئیات فنی جدول</summary>
        <ol>{details.map(({ index, fields }) => <li key={index} value={index + 1}>
          {fields.map(([column, value]) => <div key={column}>{tableColumnLabel(table, column)} · <bdi>{String(value)}</bdi></div>)}
        </li>)}</ol>
      </details>}
    </section>
  )
}

function ResultCell({ cell: { text, status, amount } }) {
  if (status) return <span className={'demo-status-chip ' + status} dir="auto">{text}</span>
  if (text.length > 160) return <details className="cell-detail" dir="auto">
    <summary>{text.slice(0, 160)}… — متن کامل</summary><div>{text}</div>
  </details>
  return <span className={amount ? 'cell demo-amount' : 'cell'} dir="auto">{text}</span>
}
'''
p.write_text(text, encoding='utf-8', newline='\n')

