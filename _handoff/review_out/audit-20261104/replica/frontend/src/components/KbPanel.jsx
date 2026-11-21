import { useEffect, useRef, useState } from 'react'
import { buildKnowledgeBase, getKbProgress, ragStatus } from '../services/api'

function fmtElapsed(seconds) {
  const m = Math.floor((seconds || 0) / 60)
  const s = (seconds || 0) % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

export default function KbPanel({ onFinished }) {
  const [status, setStatus] = useState(null)
  const [statusError, setStatusError] = useState('')
  const [progress, setProgress] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const timerRef = useRef(null)

  const loadStatus = () => {
    ragStatus()
      .then((s) => { setStatus(s); setStatusError('') })
      .catch((e) => setStatusError(e.message || String(e)))
  }

  useEffect(() => {
    loadStatus()
    const id = setInterval(loadStatus, 15000)
    return () => clearInterval(id)
  }, [])

  const poll = async () => {
    try {
      const data = await getKbProgress()
      setProgress(data)
      setError('')
      if (data.status === 'running') {
        timerRef.current = setTimeout(poll, 1000)
      } else {
        if (timerRef.current) clearTimeout(timerRef.current)
        setBusy(false)
        if (data.status === 'success' || data.status === 'error') {
          loadStatus()
          onFinished?.()
        }
      }
    } catch (e) {
      setError(e.message || String(e))
      if (timerRef.current) clearTimeout(timerRef.current)
      setBusy(false)
    }
  }

  useEffect(() => () => clearTimeout(timerRef.current), [])

  const start = (force) => {
    setBusy(true)
    setError('')
    setProgress(null)
    buildKnowledgeBase({ force })
      .then(() => { timerRef.current = setTimeout(poll, 500) })
      .catch((e) => { setBusy(false); setError(e.message || String(e)) })
  }

  const running = !!progress && progress.status === 'running'
  const isDone = !!progress && (progress.status === 'success' || progress.status === 'error')
  const tables = status?.tables_indexed ? Object.keys(status.tables_indexed) : []
  const vectorCount = status?.vector_count ?? status?.vector_db?.chunks ?? null
  const sqlOk = status?.sql_server?.status === 'ok'
  const vectorOk = status?.vector_db?.status === 'ok'
  const embed = status?.embedding || null

  return (
    <div className="detail-section">
      <h3 className="detail-title">پایگاه دانش (ساختار فعلی، بدون بازنویسی)</h3>
      {statusError && <p className="error-note">خطا در وضعیت: {statusError}</p>}
      {!status && !statusError && <p className="empty-note">در حال بررسی وضعیت…</p>}
      {status && (
        <div className="kb-cards">
          <div className="kb-card">
            <span className="kb-card-label">SQL Server</span>
            <span className={`kb-card-value ${sqlOk ? 'good' : 'bad'}`}>{sqlOk ? 'متصل' : 'قطع'}</span>
          </div>
          <div className="kb-card">
            <span className="kb-card-label">بردارها / چانک‌ها</span>
            <span className="kb-card-value ltr">{vectorCount != null ? Number(vectorCount).toLocaleString('fa-IR') : '—'}</span>
            <span className="kb-card-sub">ChromaDB: {vectorOk ? 'آماده' : 'خطا'}</span>
          </div>
          <div className="kb-card">
            <span className="kb-card-label">منابع ایندکس‌شده</span>
            <span className="kb-card-value">{tables.length > 0 ? tables.length : 'هیچکدام'}</span>
          </div>
          <div className="kb-card">
            <span className="kb-card-label">Embedding</span>
            <span className={`kb-card-value ${embed?.status === 'error' ? 'bad' : 'good'}`}>
              {embed?.status === 'error' ? 'خطا' : 'آماده'}
            </span>
            {embed?.model && <span className="kb-card-sub ltr">{embed.model}</span>}
          </div>
        </div>
      )}
      {status && !tables.length && !running && (
        <p className="detail-note">پایگاه دانش خالی است. با «ساخت پایگاه دانش» شروع کنید.</p>
      )}
      {status?.last_sync && (
        <p className="detail-note">آخرین همگام‌سازی: {new Date(status.last_sync).toLocaleString('fa-IR')}</p>
      )}

      <details className="advanced-ops">
        <summary>عملیات پیشرفته (نیازمند نقش/قابلیت تأییدشدهٔ سرور)</summary>
        <p className="detail-note">
          backend هیچ endpoint اعلام قابلیت ندارد؛ این عملیات فقط با مجوز سرور اجرا می‌شود
          (401/403 سرور عیناً نمایش داده می‌شود). frontend مرجع مجوز نیست.
        </p>
        <div className="kb-actions">
          <button type="button" className="btn btn-primary" onClick={() => start(true)} disabled={busy}>🛠 ساخت پایگاه دانش</button>
          <button type="button" className="btn btn-secondary" onClick={() => start(false)} disabled={busy} title="فقط داده‌های جدید/تغییرکرده">🔄 به‌روزرسانی</button>
        </div>
      </details>

      {busy && (
        <div className="kb-progress" role="status">
          <div className="kb-line">در حال ساخت Knowledge Base…</div>
          {progress && (
            <>
              <div className="kb-phase">{progress.phase_label || progress.phase || '…'}</div>
              <div className="progress-bar"><div className="progress-fill" style={{ width: `${progress.percent || 0}%` }} /></div>
              <div className="kb-stats">
                <span className="ltr">{progress.percent || 0}%</span>
                <span className="ltr">Elapsed: {fmtElapsed(progress.elapsed_s || 0)}</span>
              </div>
              <div className="kb-stats">
                <span className="ltr">Records: {(progress.records_processed ?? 0).toLocaleString()} / {(progress.records_total ?? 0).toLocaleString()}</span>
              </div>
              <div className="kb-stats">
                <span className="ltr">Chunks: {(progress.chunks ?? 0).toLocaleString()}</span>
                <span className="ltr">Embeddings: {(progress.embeddings ?? 0).toLocaleString()}</span>
              </div>
            </>
          )}
        </div>
      )}

      {isDone && (
        <div className={`kb-result ${progress.status === 'success' ? 'success' : 'error'}`} role="status">
          {progress.status === 'success' ? '✓ پایگاه دانش با موفقیت ساخته شد' : '✗ ساخت پایگاه دانش ناموفق بود'}
          {progress.status === 'success' ? (
            <div className="kb-result-grid">
              <span className="ltr">Records: {(progress.records_processed ?? 0).toLocaleString()}</span>
              <span className="ltr">Chunks: {(progress.chunks ?? 0).toLocaleString()}</span>
              <span className="ltr">Vectors: {(progress.embeddings ?? 0).toLocaleString()}</span>
              <span className="ltr">Build Time: {fmtElapsed(progress.elapsed_s || 0)}</span>
              <span>Last Sync: {progress.synced_at ? new Date(progress.synced_at).toLocaleString('fa-IR') : 'هنوز انجام نشده'}</span>
            </div>
          ) : (
            <div className="kb-error-text">{progress.error || 'خطای نامشخص'}</div>
          )}
        </div>
      )}
      {error && <div className="rag-error">{error}</div>}
      <p className="detail-note">
        انتخاب «محدودهٔ جست‌وجو از پایگاه‌های مجاز» در backend وجود ندارد؛
        محدودهٔ جست‌وجو = فایل‌های انتخاب‌شده + منابع ایندکس‌شدهٔ مجاز سرور.
      </p>
    </div>
  )
}
