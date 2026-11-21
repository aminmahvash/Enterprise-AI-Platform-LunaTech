import { useEffect, useState } from 'react'
import { listModels, llmHealth } from '../services/api'

// Connection states: idle (بررسی‌نشده) | checking | ok | fail | unsupported
export default function ModelPanel({
  providerMode, onProviderModeChange, model, onModelChange, compact,
}) {
  const [models, setModels] = useState([])
  const [modelsError, setModelsError] = useState('')
  const [conn, setConn] = useState({ state: 'idle', detail: '', latencyMs: null })

  useEffect(() => {
    let alive = true
    listModels()
      .then((data) => {
        if (!alive) return
        setModels(data.models || [])
        setModelsError('')
      })
      .catch((e) => {
        if (!alive) return
        setModels([])
        setModelsError(e.message || String(e))
      })
    return () => { alive = false }
  }, [])

  const shownModels = models.filter((m) => {
    if (providerMode === 'local') return m.provider === 'local'
    if (providerMode === 'cloud') return m.provider === 'openai'
    return true
  })

  const changeProvider = (next) => {
    onProviderModeChange(next)
    if (model !== 'auto') onModelChange('auto')
    // Provider change invalidates the previous probe result.
    setConn({ state: 'idle', detail: '', latencyMs: null })
  }

  const checkConnection = async () => {
    if (providerMode === 'cloud') {
      // No backend probe exists for cloud providers: stay honest.
      setConn({
        state: 'unsupported',
        detail: 'backend پروب اتصال ابری ندارد؛ وضعیت «بررسی‌نشده» می‌ماند.',
        latencyMs: null,
      })
      return
    }
    setConn({ state: 'checking', detail: '', latencyMs: null })
    try {
      const data = await llmHealth()
      if (data.ollama === 'connected') {
        setConn({
          state: 'ok',
          detail: `متصل به Ollama — ${data.models_count ?? 0} مدل (پاسخ ${data.response_time_ms ?? '-'}ms)`,
          latencyMs: data.response_time_ms ?? null,
        })
      } else {
        setConn({
          state: 'fail',
          detail: data.error ? `Ollama در دسترس نیست: ${data.error}` : 'Ollama در دسترس نیست.',
          latencyMs: data.response_time_ms ?? null,
        })
      }
    } catch (e) {
      setConn({ state: 'fail', detail: e.message || String(e), latencyMs: null })
    }
  }

  const connLabel = {
    idle: 'بررسی‌نشده',
    checking: 'در حال بررسی…',
    ok: 'موفق',
    fail: 'ناموفق',
    unsupported: 'بررسی‌نشده',
  }[conn.state]

  return (
    <div className="detail-section">
      <h3 className="detail-title">تنظیمات مدل (مجاز سمت سرور)</h3>
      <p className="detail-note">
        فهرست از <span className="ltr">GET /api/chat/models</span> خوانده می‌شود؛ هیچ مدل hard-coded وجود ندارد.
        گزینهٔ <strong>خودکار</strong> یعنی مسیریاب backend بر اساس نوع سؤال انتخاب می‌کند
        (تصویر → مدل بینایی، داشبورد → مدل داشبورد، سؤال سنگین → مدل قوی).
      </p>
      {modelsError && <p className="error-note">خطا در دریافت مدل‌ها: {modelsError}</p>}
      <label className="field-label" htmlFor={compact ? 'provider-c' : 'provider'}>Provider</label>
      <select
        id={compact ? 'provider-c' : 'provider'}
        className="select"
        value={providerMode}
        onChange={(e) => changeProvider(e.target.value)}
      >
        <option value="auto">خودکار (توضیح بالا)</option>
        <option value="local">محلی — Ollama</option>
        <option value="cloud">ابری — API</option>
      </select>
      <label className="field-label" htmlFor={compact ? 'model-c' : 'model'}>Model</label>
      <select
        id={compact ? 'model-c' : 'model'}
        className="select"
        value={model}
        onChange={(e) => onModelChange(e.target.value)}
      >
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
      {providerMode === 'cloud' && (
        <p className="warn-note">
          حالت ابری تابع سیاست pilot سمت سرور است؛ در صورت عدم مجوز، backend خطای ۴۰۰ سیاستی برمی‌گرداند.
          انتخاب UI مجوز ارسال داده نیست.
        </p>
      )}
      <div className="conn-row">
        <button type="button" className="btn btn-secondary" onClick={checkConnection} disabled={conn.state === 'checking'}>
          {conn.state === 'checking' ? 'در حال بررسی…' : 'بررسی اتصال'}
        </button>
        <span className={`conn-badge conn-${conn.state}`} title={conn.detail || connLabel}>
          {connLabel}
        </span>
      </div>
      {conn.detail && <p className="detail-note">{conn.detail}</p>}
      {conn.state === 'unsupported' && (
        <p className="detail-note">
          تست با درخواست حداقلی و بدون دادهٔ CRM انجام می‌شود؛ کلید API و خطای خام هرگز نمایش داده نمی‌شود.
        </p>
      )}
    </div>
  )
}
