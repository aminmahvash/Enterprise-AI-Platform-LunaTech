import { useEffect, useRef, useState } from 'react'
import { askText2Sql } from '../services/api'

function SqlPayload({ result, busy, choose }) {
  return <>
            {result.choices?.length > 0 && choose && (
              <div className="text2sql-choices" aria-label="مشتری‌ها و کارشناسان منطبق">
                {result.choices.map(option => (
                  <button className="btn btn-secondary" type="button" key={option.id} disabled={busy}
                    onClick={() => choose(option)}>{option.label}</button>
                ))}
              </div>
            )}
            {(result.display_table || result.table) && (
              <div className="text2sql-table">
                <table>
                  {(result.display_table || result.table).title && (result.display_table || result.table).title !== result.answer &&
                    <caption>{(result.display_table || result.table).title}</caption>}
                  <thead><tr>{(result.display_table || result.table).columns.map((column, i) => <th key={i} scope="col">{column}</th>)}</tr></thead>
                  <tbody>{(result.display_table || result.table).rows.map((row, i) => <tr key={i}>{row.map((cell, j) => (
                    <td key={j}><bdi>{cell == null ? '—' : String(cell)}</bdi></td>
                  ))}</tr>)}</tbody>
                </table>
              </div>
            )}
            {result.sql && (
              <details>
                <summary>نمایش SQL پارامتری</summary>
                <pre dir="ltr">{result.sql}</pre>
              </details>
            )}
  </>
}

export default function Text2SqlPanel({ active, sampleRef, examples, fixture, providerMode, model }) {
  const [question, setQuestion] = useState('')
  const [entries, setEntries] = useState([])
  const [busy, setBusy] = useState(false)
  const sending = useRef(false)
  const session = useRef(null)
  const bottom = useRef(null)

  const send = async ({ question: text, choice, label }) => {
    if (!active || sending.current || !(text?.trim() || choice)) return
    sending.current = true
    setBusy(true)
    if (text) setQuestion('')
    const prompt = text?.trim() || label
    try {
      const result = await askText2Sql({ question: text?.trim(), choice, sessionId: session.current,
        ...(fixture ? {} : { providerMode, model }) })
      session.current = result.code === 'session' ? null : result.session_id || session.current
      setEntries(previous => [...previous, { prompt, result }])
    } catch (error) {
      if (error.status === 401 || error.status === 403) {
        session.current = null
        setEntries([{ prompt: '', result: { status: 'error', answer: 'نشست محلی یا مجوز این درخواست تأیید نشد.' } }])
      } else {
        setEntries(previous => [...previous, { prompt, result: { status: 'error',
          answer: error.status === 404 ? 'حالت SQL آزاد در سرور خاموش است.' : 'ارتباط با سرویس SQL آزاد برقرار نشد.' } }])
      }
    } finally {
      sending.current = false
      setBusy(false)
    }
  }

  useEffect(() => {
    if (!active) return
    sampleRef.current = text => send({ question: text })
    return () => { sampleRef.current = null }
  })

  useEffect(() => {
    if (active) bottom.current?.scrollIntoView({ block: 'nearest' })
  }, [active, entries.length])

  const clear = () => {
    session.current = null
    setEntries([])
    setQuestion('')
  }

  return (
    <div className="chat-panel text2sql-panel" hidden={!active}>
      <div className="chat-header">
        <div className="chat-title">
          <h1>گفتگوی SQL آزاد</h1>
          <p>{fixture ? 'داده و مدل مصنوعی · بدون اتصال به CRM' : 'خواندن جدول‌ها و نماهای تأییدشده'}</p>
        </div>
        <button className="btn btn-secondary" type="button" disabled={busy} onClick={clear}>گفتگوی تازه</button>
      </div>
      <div className="chat-body" aria-label="نتایج SQL آزاد" aria-live="polite">
        {!entries.length && (
          <div className="starter">
            <p>پاسخ، جدول نتیجه و متن SQL پارامتری را در همین‌جا می‌بینید.</p>
            <div className="starter-grid">
              {examples.map(example => (
                <button className="btn btn-secondary" key={example} type="button" disabled={busy}
                  onClick={() => send({ question: example })}>{example}</button>
              ))}
            </div>
          </div>
        )}
        {entries.map(({ prompt, result }, index) => (
          <article className="text2sql-result" key={result.request_id || index}>
            {prompt && <h2>{prompt}</h2>}
            <p role={result.status === 'error' ? 'alert' : undefined}>{result.answer}</p>
            {result.queries?.map((part, partIndex) => (
              <section key={partIndex}>
                <h3>{part.label}</h3>
                <p>{part.answer}</p>
                <SqlPayload result={part} busy={busy}
                  choose={index === entries.length - 1 ? option => send({ choice: option.id, label: option.label }) : null} />
              </section>
            ))}
            <SqlPayload result={result} busy={busy}
              choose={index === entries.length - 1 ? option => send({ choice: option.id, label: option.label }) : null} />
            {result.executed_model && <p>مدل اجراشده <bdi>{result.executed_model}</bdi></p>}
            {result.request_id && <small dir="ltr">{result.request_id} · {result.elapsed_ms ?? '—'} ms</small>}
          </article>
        ))}
        <div ref={bottom} />
      </div>
      <form className="chat-input" onSubmit={event => { event.preventDefault(); send({ question }) }}>
        <textarea aria-label="سؤال SQL آزاد" placeholder="سؤال خود را دربارهٔ داده‌های مجاز بنویسید…" rows={2}
          maxLength={600} disabled={busy} value={question} onChange={event => setQuestion(event.target.value)} />
        <button className="btn btn-primary" type="submit" disabled={busy || !question.trim()}>
          {busy ? 'در حال پردازش…' : 'ارسال'}
        </button>
      </form>
    </div>
  )
}
