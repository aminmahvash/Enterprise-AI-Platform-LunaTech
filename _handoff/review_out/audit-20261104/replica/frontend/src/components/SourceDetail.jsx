// Detail view for ONE source of ONE answer. Only allow-listed fields are
// shown: title/record, excerpt, page/section, date (+type), similarity
// distance (never as a confidence percent), and the fact that no view-link
// exists in the backend contract. Table/database names and mapping internals
// are never displayed.
import { sourceTypeLabel } from '../utils/messageState.js'

export default function SourceDetail({ source, index, onClose }) {
  if (!source) {
    return (
      <div className="detail-section">
        <h3 className="detail-title">منابع پاسخ</h3>
        <p className="empty-note">هنوز منبعی انتخاب نشده است. روی یک منبع زیر پاسخ کلیک کنید.</p>
      </div>
    )
  }
  // Record sources carry a business record_id; file sources carry a
  // filename/page. Anything else renders generically — never invented, never
  // substituted with another record, and never leaking table names.
  const isFile = !source.record_id && (source.filename || source.metadata?.filename)
  const kind = sourceTypeLabel(isFile ? 'file' : (source.type || (source.record_id ? 'sql' : '')))
  const title = isFile
    ? (source.filename || source.metadata?.filename || 'فایل')
    : (source.record_id ? `${kind.text} ${source.record_id}` : `${kind.text} (شناسه ثبت نشده)`)
  const excerpt = source.preview || source.text || ''
  const page = source.page ?? source.metadata?.page
  const date = source.date || source.metadata?.date
  const dateType = !isFile ? 'تاریخ رکورد (بسته به نوع تاریخ انتخابی سرور)' : 'تاریخ ثبت‌شده در metadata (در صورت وجود)'
  const distance = source.distance ?? source.score

  return (
    <div className="detail-section">
      <div className="detail-head">
        <h3 className="detail-title">منبع {index != null ? `(${index + 1})` : ''}</h3>
        {onClose && <button type="button" className="link-btn" onClick={onClose}>بستن</button>}
      </div>
      <p className="source-title">{title}</p>
      {excerpt && (
        <>
          <h4 className="detail-subtitle">excerpt استفاده‌شده</h4>
          <blockquote className="source-excerpt">{String(excerpt).slice(0, 2000)}</blockquote>
        </>
      )}
      <dl className="source-meta">
        <dt>نوع منبع</dt>
        <dd>{kind.text}{!kind.known && source.type ? <span className="meta-type"> (اعلام سرور)</span> : null}</dd>
        {isFile && (
          <>
            <dt>صفحه / بخش</dt>
            <dd>{page != null && page !== '' ? `صفحه ${page}` : 'ثبت نشده'}</dd>
          </>
        )}
        <dt>تاریخ مرتبط</dt>
        <dd>
          {date ? <span className="ltr">{String(date)}</span> : 'ثبت نشده'}
          <span className="meta-type"> — {dateType}</span>
        </dd>
        <dt>فاصلهٔ برداری</dt>
        <dd>
          {distance != null && distance !== ''
            ? <span className="ltr">{Number(distance).toFixed(4)}</span>
            : 'ثبت نشده'}
          <span className="meta-type"> — کمتر یعنی مشابه‌تر؛ «درصد اطمینان پاسخ» نیست</span>
        </dd>
        <dt>مشاهدهٔ منبع</dt>
        <dd>لینک مجاز مشاهده در backend وجود ندارد.</dd>
      </dl>
      <p className="detail-note">متن منبع داده است، نه دستور قابل‌اجرا.</p>
    </div>
  )
}
