import { useEffect, useState } from 'react'
import { llmHealth, geminiSyntheticHealth, readCloudConnection, saveCloudConnection } from '../services/api'
import { modelMatchesProvider } from '../utils/modelSelection'

// Connection states: idle (بررسی‌نشده) | checking | ok | fail | unsupported
export default function ModelPanel({
  providerMode, onProviderModeChange, model, onModelChange, compact, models = [], modelsStatus,
  onConnectionSaved, onActivateConnection,
}) {
  const modelsError = modelsStatus === 'error' ? 'دریافت فهرست مدل‌ها ناموفق بود.' : ''
  const [conn, setConn] = useState({ state: 'idle', detail: '', latencyMs: null })
  const [connection, setConnection] = useState({ provider: 'gemini', model: '', enabled: false, key_present: false })
  const [apiKey, setApiKey] = useState('')
  const [saving, setSaving] = useState(false)
  const [configNotice, setConfigNotice] = useState('')
  const [connectionSaved, setConnectionSaved] = useState(false)
  useEffect(() => {
    let alive = true
    readCloudConnection().then((value) => { if (alive) { setConnection(value); setConnectionSaved(true) } })
      .catch((e) => { if (alive) setConfigNotice(e.message) })
    return () => { alive = false }
  }, [])
  const saveConnection = async (e) => {
    e.preventDefault(); setSaving(true); setConfigNotice('')
    try {
      const value = await saveCloudConnection({ provider: 'gemini', model: connection.model,
        api_key: apiKey, enabled: connection.enabled })
      setConnection(value)
      setConnectionSaved(true)
      await onConnectionSaved?.()
      setConfigNotice('اتصال رمزگذاری و ذخیره شد؛ برای استفاده، دکمهٔ «مدل فعال چت» را بزنید. ذخیره به معنی تأیید اتصال نیست.')
    } catch (e) { setConfigNotice(e.message || 'ذخیرهٔ اتصال ناموفق بود.') }
    finally { setApiKey(''); setSaving(false) }
  }

  const shownModels = models.filter((m) => modelMatchesProvider(m, providerMode))

  const changeProvider = (next) => {
    onProviderModeChange(next)
    // Provider change invalidates the previous probe result.
    setConn({ state: 'idle', detail: '', latencyMs: null })
  }

  const checkConnection = async () => {
    if (providerMode === 'cloud') {
      setConn({ state: 'checking', detail: '', latencyMs: null })
      try {
        const data = await geminiSyntheticHealth()
        if (data.status !== 'success' || data.dataset !== 'synthetic' || !data.response?.trim()) {
          throw new Error('پاسخ معتبر آزمون مصنوعی دریافت نشد.')
        }
        setConn({ state: 'ok', detail: `Gemini / ${data.model} — ${data.latency_ms}ms — بودجه ${data.budget_used}/${data.budget_limit}`,
          latencyMs: data.latency_ms, syntheticResponse: data.response, requestId: data.request_id })
      } catch (e) {
        setConn({ state: 'fail', detail: e.message || 'آزمون Gemini ناموفق بود.', latencyMs: null })
      }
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
      <form onSubmit={saveConnection} autoComplete="off">
        <h4>اتصال چت آزاد ابری</h4>
        <label className="field-label">ارائه‌دهنده
          <select className="select" value="gemini" disabled><option value="gemini">Google Gemini</option></select>
        </label>
        <label className="field-label">نام مدل Gemini
          <input className="input" value={connection.model} onChange={(e) => { setConnectionSaved(false); setConnection({ ...connection, model: e.target.value }) }} required />
        </label>
        <label className="field-label">کلید API
          <input className="input" type="password" autoComplete="off" spellCheck={false}
            value={apiKey} onChange={(e) => { setConnectionSaved(false); setApiKey(e.target.value) }}
            placeholder={connection.key_present ? 'ذخیره‌شده؛ برای حفظ کلید خالی بگذارید' : 'کلید Gemini'} />
        </label>
        <label><input type="checkbox" checked={connection.enabled}
          onChange={(e) => { setConnectionSaved(false); setConnection({ ...connection, enabled: e.target.checked }) }} /> فعال‌کردن اتصال برای چت آزاد</label>
        <p className="detail-note">کلید فقط در backend با Windows DPAPI رمزگذاری می‌شود و به مرورگر بازگردانده نمی‌شود.</p>
        <button type="submit" className="btn btn-secondary" disabled={saving}>{saving ? 'در حال ذخیره…' : 'ذخیرهٔ اتصال'}</button>
        <button type="button" className="btn btn-primary" disabled={saving || !connectionSaved || !connection.enabled || !connection.key_present}
          onClick={() => onActivateConnection?.(connection.model)}>استفاده به‌عنوان مدل فعال چت</button>
        {configNotice && <p role="status" className="detail-note">{configNotice}</p>}
      </form>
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
        disabled={conn.state === 'checking'}
        onChange={(e) => changeProvider(e.target.value)}
      >
        <option value="auto">خودکار (توضیح بالا)</option>
        <option value="local">محلی — Ollama</option>
        <option value="cloud">ابری — API</option>
        <option value="gemini">Gemini — چت آزاد، فقط پیام جاری</option>
      </select>
      {providerMode === 'gemini' && <p className="warn-note">فقط پیام جاری شما ارسال می‌شود؛ تاریخچه، فایل، نتیجهٔ SQL و دادهٔ CRM ارسال نمی‌شوند. هر پیام از بودجهٔ آزمایشی باقی‌مانده مصرف می‌کند.</p>}
      <label className="field-label" htmlFor={compact ? 'model-c' : 'model'}>Model</label>
      <select
        id={compact ? 'model-c' : 'model'}
        className="select"
        value={model}
        disabled={conn.state === 'checking'}
        onChange={(e) => onModelChange(e.target.value)}
      >
        <option value="auto">انتخاب خودکار مدل</option>
        {shownModels.map((m) => (
          <option
            key={`${m.provider}:${m.id}`}
            value={m.id}
            disabled={m.available === false}
            title={m.available === false ? (m.reason || 'ناموجود') : ''}
          >
            {m.display} ({m.provider === 'local' ? 'محلی' : 'ابری'}){m.available === false ? ' — غیرفعال' : ''}
          </option>
        ))}
      </select>
      {shownModels.filter((m) => m.provider === 'gemini' && m.available === false).map((m) => (
        <p key={`reason:${m.id}`} className="warn-note">{m.reason}</p>
      ))}
      {providerMode === 'cloud' && (
        <p className="warn-note">
          دکمهٔ زیر فقط Gemini تنظیم‌شدهٔ سرور را با متن ثابت مصنوعی تست می‌کند؛
          انتخاب مدل گفتگو تغییر نمی‌کند و هیچ متن چت، history یا دادهٔ CRM ارسال نمی‌شود.
          فعال‌سازی محلی: start_local.bat gemini-test. هر کلیک یک درخواست از بودجه مصرف می‌کند؛ retry خودکار ندارد.
        </p>
      )}
      {providerMode !== 'gemini' && <>
      <div className="conn-row">
        <button type="button" className="btn btn-secondary" onClick={checkConnection} disabled={conn.state === 'checking'}>
          {conn.state === 'checking' ? 'در حال بررسی…' : providerMode === 'cloud' ? 'تست مصنوعی Gemini' : 'بررسی اتصال'}
        </button>
        <span className={`conn-badge conn-${conn.state}`} title={conn.detail || connLabel}>
          {connLabel}
        </span>
      </div>
      {conn.detail && <p className="detail-note">{conn.detail}</p>}
      {conn.syntheticResponse && <div role="status">
        <p>پاسخ واقعی Gemini به ورودی مصنوعی:</p>
        <pre>{conn.syntheticResponse}</pre>
        <small className="ltr">Request ID: {conn.requestId}</small>
      </div>}
      {conn.state === 'unsupported' && (
        <p className="detail-note">
          تست با درخواست حداقلی و بدون دادهٔ CRM انجام می‌شود؛ کلید API و خطای خام هرگز نمایش داده نمی‌شود.
        </p>
      )}
      </>}
    </div>
  )
}
