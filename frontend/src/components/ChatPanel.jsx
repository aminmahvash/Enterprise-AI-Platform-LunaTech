import { useEffect, useRef, useState } from 'react'
import { listModels } from '../services/api'

export default function ChatPanel({
  selected, allFileCount, busy, onAsk, onStop, messages, onClear,
  providerMode, onProviderModeChange, model, onModelChange,
  dateFilter, onDateFilterChange,
}) {
  const [question, setQuestion] = useState('')
  const [models, setModels] = useState([])
  const [imagePreview, setImagePreview] = useState(null)
  const [imageB64, setImageB64] = useState(null)
  const bottomRef = useRef(null)
  const fileInputRef = useRef(null)

  useEffect(() => {
    listModels()
      .then((data) => setModels(data.models || []))
      .catch(() => {})
  }, [])

  // Show models matching the chosen provider mode. "خودکار" lists every
  // model (all local + all cloud) so the user can pick freely.
  const shownModels = models.filter((m) => {
    if (providerMode === 'local') return m.provider === 'local'
    if (providerMode === 'cloud') return m.provider === 'openai'
    return true
  })

  const changeProvider = (event) => {
    const nextMode = event.target.value
    onProviderModeChange(nextMode)
    // A model override owns its provider. Clear it when switching provider so
    // the following request cannot contain a stale Cloud model in Local mode
    // (or the reverse).
    if (model !== 'auto') onModelChange('auto')
  }

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  const onPickImage = (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      setImageB64(String(reader.result).split(',')[1] || '')
      setImagePreview(reader.result)
    }
    reader.readAsDataURL(file)
    e.target.value = ''
  }

  const submit = () => {
    const q = question.trim()
    if (!q || busy) return
    // Provider owns routing. Auto + no explicit model defaults to the local
    // Qwen model; a model selected from the list carries its own provider.
    const chosenProvider = (() => {
      if (providerMode === 'local') return 'local'
      if (providerMode === 'cloud') return 'openai'
      if (model && model !== 'auto') {
        const found = models.find((m) => m.id === model)
        return found ? found.provider : 'openai'
      }
      return 'local'
    })()
    onAsk(q, {
      fileIds: selected.map((file) => file.id),
      providerMode,
      model: model === 'auto' ? undefined : model,
      imageB64: imageB64 || undefined,
      dateFilter,
      // Backend streams both LOCAL and CLOUD uniformly via /api/chat/stream.
      // Image and tabular/analytics requests keep their non-stream engine.
      stream: !imageB64 && !selected.some((f) => f.kind === 'tabular'),
    })
    setQuestion('')
    setImageB64(null)
    setImagePreview(null)
  }

  const handleKeyDown = (e) => {
    // Enter = send, Shift+Enter = newline.
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      submit()
    }
  }

  return (
    <div className="chat-panel">
      <div className="chat-header">
        <h2>دستیار هوش مصنوعی</h2>
        <select className="date-filter" value={dateFilter || 'all'} onChange={(event) => onDateFilterChange(event.target.value)} disabled={busy} title="بازه زمانی اعمال‌شده روی بازیابی داده‌ها">
          <option value="today">امروز</option>
          <option value="7d">۷ روز اخیر</option>
          <option value="30d">۳۰ روز اخیر</option>
          <option value="60d">۲ ماه اخیر</option>
          <option value="all">همه داده‌ها</option>
        </select>
        <select className="provider-selector" value={providerMode} onChange={changeProvider} disabled={busy}>
          <option value="auto">خودکار</option>
          <option value="local">محلی - Ollama</option>
          <option value="cloud">ابری - API</option>
        </select>
        <select className="provider-selector" value={model} onChange={(event) => onModelChange(event.target.value)} disabled={busy}>
          <option value="auto">انتخاب خودکار مدل</option>
          {shownModels.map((m) => (
            <option
              key={m.id}
              value={m.id}
              disabled={m.available === false}
              title={m.available === false ? (m.reason || 'ناموجود') : ''}
            >
              {m.display} ({m.provider === 'openai' ? 'ابری' : 'محلی'}){m.available === false ? ' — ناموجود' : ''}
            </option>
          ))}
        </select>
        <span className="chat-file" title={selected.map((file) => file.filename).join('، ')}>
          {selected.length === 0 ? 'بدون فایل: گفتگوی عمومی' : selected.length === allFileCount ? 'همه فایل‌ها' : `${selected.length} فایل انتخاب شده`}
        </span>
        {messages.length > 0 && (
          <button className="link-btn" onClick={onClear}>پاک‌کردن گفتگو</button>
        )}
      </div>

      <div className="chat-body">
        {selected.length === 0 && messages.length === 0 && !imagePreview && (
          <div className="chat-placeholder">
            می‌توانید سؤال عمومی بپرسید، تصویر آپلود کنید یا برای گفتگو با اسناد، فایل انتخاب کنید.
          </div>
        )}
        {imagePreview && (
          <div className="image-attach">
            <img src={imagePreview} alt="attached" />
            <button className="link-btn" onClick={() => { setImagePreview(null); setImageB64(null); }}>حذف تصویر</button>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={m.id || i} className={`message ${m.role}`}>
            <div className="bubble">{m.pending ? <TypingIndicator /> : (m.content || '')}</div>
            {m.table && <DataTable table={m.table} />}
            {m.streaming && (
              <div className="usage streaming-status">Generating{m.genTokens ? `... ${m.genTokens} tokens` : '...'}</div>
            )}
            {m.cancelled && !m.streaming && m.content && (
              <div className="usage">تولید متوقف شد</div>
            )}
            {m.generation && !m.cancelled && (
              <div className="usage gen-stats">
                Generated {m.generation.tokens ?? '-'} tokens | {m.generation.tokens_per_sec ?? '-'} tok/s | {m.generation.duration_s ?? '-'}s
              </div>
            )}
            {m.progress && !m.pending && !m.streaming && (
              <div className="usage">{m.progress}{m.elapsedMs ? ` | ${(m.elapsedMs / 1000).toFixed(1)}s` : ''}</div>
            )}
            {m.usage && (
              <div className="usage">
                Provider: {m.provider || 'نامشخص'}{m.model ? ` (${m.model})` : ''} | In: {m.usage.input_tokens ?? '-'} | Out: {m.usage.output_tokens ?? '-'} | Total: {m.usage.total_tokens ?? '-'}
                {m.usage.reasoning_tokens != null ? ` | Reasoning: ${m.usage.reasoning_tokens}` : ''}
                {m.cost ? ` | ${m.cost}` : ''}
              </div>
            )}
            {m.retrievedCount > 0 && (
              <div className="usage">بخش‌های بازیابی‌شده: {m.retrievedCount}</div>
            )}
            {m.sources && m.sources.length > 0 && (
              <details className="sources">
                <summary>منابع ({m.sources.length})</summary>
                {m.sources.map((s, j) => (
                  <div key={j} className="source-text">
                    {s.type === 'sql' ? (
                      <strong>SQL / {s.table} / ID: {s.record_id}</strong>
                    ) : (
                      <strong>{s.filename || s.metadata?.filename || 'فایل'}</strong>
                    )}
                    {s.type !== 'sql' && s.page && ` | صفحه ${s.page}`}
                    {s.date && s.type === 'sql' && ` | ${s.date}`}
                    {s.distance != null && ` | فاصله: ${Number(s.distance).toFixed(4)}`}
                    <p>{s.preview || s.text}</p>
                  </div>
                ))}
              </details>
            )}
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      <div className="chat-input">
        <textarea
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={handleKeyDown}
          rows={1}
          placeholder={selected.length ? 'سؤال خود را درباره فایل‌های انتخاب‌شده بنویسید… (Enter ارسال • Shift+Enter خط جدید)' : 'سؤال عمومی یا درباره تصویر بنویسید… (Enter ارسال • Shift+Enter خط جدید)'}
          disabled={busy}
        />
        <button type="button" className="icon-btn" onClick={() => fileInputRef.current?.click()} disabled={busy} title="آپلود تصویر">🖼</button>
        <input ref={fileInputRef} type="file" accept="image/*" hidden onChange={onPickImage} />
        {busy ? (
          <button type="button" className="send-btn" onClick={onStop}>توقف</button>
        ) : (
          <button type="button" className="send-btn" onClick={submit} disabled={!question.trim() && !imageB64}>ارسال</button>
        )}
      </div>
    </div>
  )
}

function TypingIndicator() {
  return <span className="typing-indicator"><span></span><span></span><span></span></span>
}

function DataTable({ table }) {
  return (
    <div className="data-table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            {table.columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, i) => (
            <tr key={i}>
              {table.columns.map((c) => (
                <td key={c}>{String(row[c] ?? '')}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
