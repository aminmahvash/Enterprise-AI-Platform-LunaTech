import { useMemo, useRef, useState } from 'react'
import { FILE_STATUS } from '../types'

// Exactly the frozen contract set (§4): pdf, docx, txt, csv, xlsx. The server
// is authoritative; anything else gets a 400 shown verbatim.
const ACCEPT = '.pdf,.txt,.docx,.csv,.xlsx'

function statusLabel(status) {
  switch (status) {
    case FILE_STATUS.UPLOADED: return 'آپلود شد'
    case FILE_STATUS.PROCESSING: return 'در حال پردازش'
    case FILE_STATUS.READY: return 'آمادهٔ بازیابی'
    case FILE_STATUS.INDEXING_FAILED: return 'خطای ایندکس‌گذاری'
    case FILE_STATUS.FAILED: return 'خطا'
    default: return status
  }
}

function formatSize(bytes) {
  if (bytes == null) return '—'
  const n = Number(bytes)
  if (!Number.isFinite(n)) return '—'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(2)} MB`
}

export default function FilesPanel({
  files, selectedIds, onToggle, onSelectAll, onClear,
  onUpload, uploads, onDismissUpload, onDelete, loading, loadError,
}) {
  const inputRef = useRef(null)
  const [query, setQuery] = useState('')
  const [confirmId, setConfirmId] = useState(null)
  const [error, setError] = useState('')

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return files
    return files.filter((f) => (f.filename || '').toLowerCase().includes(q))
  }, [files, query])

  const pick = (file) => {
    if (!file || loading) return
    setError('')
    onUpload(file).catch((e) => setError(e.message || String(e)))
  }

  return (
    <div className="detail-section">
      <h3 className="detail-title">فایل‌ها</h3>
      <div
        className="upload-box"
        onClick={() => !loading && inputRef.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          const file = e.dataTransfer.files?.[0]
          if (file && !loading) pick(file)
        }}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if ((e.key === 'Enter' || e.key === ' ') && !loading) {
            e.preventDefault()
            inputRef.current?.click()
          }
        }}
        aria-label="آپلود فایل"
      >
        <input ref={inputRef} type="file" accept={ACCEPT} hidden onChange={(e) => { pick(e.target.files?.[0]); e.target.value = '' }} />
        <div className="upload-icon">⬆</div>
        <p className="upload-title">{loading ? 'در حال آپلود…' : 'فایل را اینجا بکشید یا کلیک کنید'}</p>
        <p className="upload-hint">فرمت‌های مجاز: PDF ، Word ، Excel ، CSV ، TXT — سقف حجم را سرور اعمال می‌کند (پیش‌فرض ۲۰MB)</p>
        <p className="upload-hint">تعیین «پایگاه دانش مقصد» در backend وجود ندارد؛ بدون انتخاب مقصد آپلود می‌شود.</p>
      </div>

      {uploads.length > 0 && (
        <ul className="upload-progress-list">
          {uploads.map((u) => (
            <li key={u.id} className="upload-progress-row">
              <span className="file-name" title={u.name}>{u.name}</span>
              {u.stage === 'uploading' && (
                <span className="progress-line">
                  <span className="progress-bar small"><span className="progress-fill" style={{ width: `${u.percent ?? 0}%` }} /></span>
                  <span className="ltr">{u.percent != null ? `${u.percent}%` : `${formatSize(u.loaded)} ارسال شد`}</span>
                </span>
              )}
              {u.stage === 'processing' && <span className="badge badge-processing">آپلود شد — در حال پردازش سرور</span>}
              {u.stage === 'failed' && (
                <span className="error-inline">
                  خطا: {u.error}
                  <button type="button" className="link-btn" onClick={() => onDismissUpload(u.id)}>بستن</button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <p className="error-note">خطای آپلود: {error}</p>}
      {loadError && <p className="error-note">خطا در دریافت فهرست: {loadError}</p>}

      <div className="file-tools">
        <input
          className="search-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="جست‌وجو در نام فایل…"
          aria-label="جست‌وجو در فایل‌ها"
        />
        <div className="file-selection-actions">
          <button type="button" className="link-btn" onClick={onClear}>بدون فایل</button>
          <button type="button" className="link-btn" onClick={onSelectAll}>همه فایل‌های آماده</button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <p className="empty-note">{files.length === 0 ? 'هنوز فایلی آپلود نشده است.' : 'فایلی با این نام پیدا نشد.'}</p>
      ) : (
        <ul className="file-list">
          {filtered.map((f) => {
            const ready = f.status === FILE_STATUS.READY
            const failed = f.status === FILE_STATUS.FAILED || f.status === FILE_STATUS.INDEXING_FAILED
            return (
              <li
                key={f.id}
                className={`file-item ${selectedIds.includes(f.id) ? 'selected' : ''} ${failed ? 'failed' : ''}`}
              >
                <div className="file-info">
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(f.id)}
                    disabled={!ready}
                    onChange={() => onToggle(f.id)}
                    aria-label={`انتخاب ${f.filename}`}
                  />
                  <div className="file-text">
                    <span className="file-name" title={f.filename}>{f.filename}</span>
                    <span className="file-sub">
                      <span className="ltr">{formatSize(f.size)}</span>
                      {' · '}
                      {f.kind === 'tabular' ? 'جدولی (analytics)' : 'متنی (RAG)'}
                    </span>
                  </div>
                  <span className={`badge badge-${f.status}`}>{statusLabel(f.status)}</span>
                  {failed && f.error && <span className="file-error" title={f.error}>!</span>}
                </div>
                {confirmId === f.id ? (
                  <span className="confirm-row">
                    حذف شود؟
                    <button type="button" className="btn btn-danger-sm" onClick={() => { onDelete(f.id); setConfirmId(null) }}>بله</button>
                    <button type="button" className="link-btn" onClick={() => setConfirmId(null)}>انصراف</button>
                  </span>
                ) : (
                  <button type="button" className="icon-btn danger" onClick={() => setConfirmId(f.id)} title="حذف فایل">حذف</button>
                )}
              </li>
            )
          })}
        </ul>
      )}
      <p className="detail-note">
        آپلود موفق یعنی دریافت توسط سرور؛ «آمادهٔ بازیابی» مرحله‌ای جداست.
        تلاش مجدد سروری وجود ندارد — در صورت خطا فایل را دوباره آپلود کنید.
      </p>
    </div>
  )
}
