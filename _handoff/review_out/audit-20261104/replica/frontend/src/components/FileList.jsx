import { FILE_STATUS } from '../types'

function statusLabel(status) {
  switch (status) {
    case FILE_STATUS.UPLOADED:
      return 'آپلود شد'
    case FILE_STATUS.PROCESSING:
      return 'در حال پردازش'
    case FILE_STATUS.READY:
      return 'آماده'
    case FILE_STATUS.INDEXING_FAILED:
      return 'خطای ایندکس‌گذاری'
    case FILE_STATUS.FAILED:
      return 'خطا'
    default:
      return status
  }
}

export default function FileList({ files, selectedIds, onToggle, onSelectAll, onClear, onDelete }) {
  if (files.length === 0) {
    return <p className="empty-note">هنوز فایلی آپلود نشده است.</p>
  }

  return (
    <>
      <div className="file-selection-actions">
        <button className="link-btn" onClick={onClear}>بدون فایل</button>
        <button className="link-btn" onClick={onSelectAll}>همه فایل‌ها</button>
      </div>
      <ul className="file-list">
      {files.map((f) => (
        <li
          key={f.id}
          className={`file-item ${selectedIds.includes(f.id) ? 'selected' : ''} ${f.status === FILE_STATUS.FAILED ? 'failed' : ''}`}
          onClick={() => f.status === FILE_STATUS.READY && onToggle(f.id)}
        >
          <div className="file-info">
            <input
              type="checkbox"
              checked={selectedIds.includes(f.id)}
              disabled={f.status !== FILE_STATUS.READY}
              onChange={() => onToggle(f.id)}
              onClick={(e) => e.stopPropagation()}
              aria-label={`انتخاب ${f.filename}`}
            />
            <span className="file-name" title={f.filename}>{f.filename}</span>
            <span className={`badge badge-${f.status}`}>{statusLabel(f.status)}</span>
            {f.status === FILE_STATUS.FAILED && f.error && (
              <span className="file-error" title={f.error}>!</span>
            )}
          </div>
          <button
            className="icon-btn danger"
            onClick={(e) => {
              e.stopPropagation()
              onDelete(f.id)
            }}
            title="حذف فایل"
          >
            حذف
          </button>
        </li>
      ))}
      </ul>
    </>
  )
}
