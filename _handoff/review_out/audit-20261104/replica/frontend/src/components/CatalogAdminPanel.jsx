import { useEffect, useRef, useState } from 'react'
import { catalogRequest } from '../services/api.js'
import { filterCatalogPage } from '../utils/catalogDisplay.js'
import { reviewAndPublishIncident } from '../utils/catalogActions.js'

const DATA_LABELS = { has_data: 'دارای داده قابل مشاهده', no_visible_data_observed: 'در بررسی محدود داده‌ای دیده نشد', unknown: 'نامعلوم', blocked: 'بررسی مسدود یا ناموفق' }
export function catalogDataLabel(value) { return DATA_LABELS[value] || 'نامعلوم' }

export default function CatalogAdminPanel() {
  const [state, setState] = useState(null)
  const [page, setPage] = useState({ items: [], total: 0 })
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState([])
  const [draftId, setDraftId] = useState('')
  const [editor, setEditor] = useState(null)
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [jobs, setJobs] = useState({})
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const stop = useRef(false)
  const draft = state?.drafts?.[draftId]
  const active = state?.versions?.[state?.active]
  const reload = async (nextOffset = offset) => {
    const [s, p] = await Promise.all([catalogRequest('state'), catalogRequest(`entities?offset=${nextOffset}&limit=5`)])
    setState(s); setPage(p); return s
  }
  useEffect(() => { reload(offset).catch(e => { setError(e.message); setState(null); setPage({ items: [], total: 0 }) }) }, [offset])
  const run = async (action) => {
    setBusy(true); setError(''); setNotice('')
    try { await action() } catch (e) { setError(e.message); if (e.status === 401 || e.status === 403) { setState(null); setEditor(null) } }
    finally { setBusy(false) }
  }
  const chooseDraft = (id, data = state) => {
    setDirty(false)
    setDraftId(id)
    const d = data?.drafts?.[id]?.document
    setEditor(d ? { columns: [...d.columns], list_fields: [...d.list_fields], detail_fields: [...d.detail_fields], relationships: [...d.relationships] } : null)
  }
  const toggleField = (field, value, checked) => {
    setDirty(true)
    setEditor(old => {
      const next = { ...old, [field]: checked ? [...old[field], value] : old[field].filter(x => x !== value) }
      if (field === 'columns' && !checked) {
        next.list_fields = next.list_fields.filter(x => x !== value)
        next.detail_fields = next.detail_fields.filter(x => x !== value)
      }
      return next
    })
  }
  const extract = () => run(async () => {
    stop.current = false; let current = await reload()
    let preferredDraft = ''
    setJobs(Object.fromEntries(selected.map(id => [id, 'در صف'])))
    for (const id of selected) {
      if (stop.current) { setJobs(old => ({ ...old, [id]: 'متوقف شد' })); continue }
      setJobs(old => ({ ...old, [id]: 'در حال استخراج' }))
      const result = await catalogRequest('extract', { entities: [id], generation: current.generation })
      const item = result.results[0]
      if (item.status === 'blocked') stop.current = true
      setJobs(old => ({ ...old, [id]: item.status === 'success' ? 'استخراج شد؛ نیازمند بازبینی' : 'خطا؛ منتشر نشد' }))
      current = await reload()
      if (item.draft_id) chooseDraft(item.draft_id, current)
      if (item.draft_id && item.entity === 'incident') preferredDraft = item.draft_id
    }
    if (preferredDraft) chooseDraft(preferredDraft, current)
    setNotice(stop.current ? 'استخراج متوقف شد؛ هیچ پیش‌نویسی خودکار فعال نشد.' : 'پردازش انتخاب‌ها پایان یافت؛ وضعیت هر مورد جداست و هیچ پیش‌نویسی خودکار فعال نشد.')
  })
  const review = () => run(async () => {
    await catalogRequest('review', { draft_id: draftId, revision: draft.revision, changes: editor })
    const current = await reload(); chooseDraft(draftId, current)
    setNotice('انتخاب فیلدها و روابط بازبینی شد؛ هنوز منتشر نشده است.')
  })
  const publish = (action) => run(async () => {
    await catalogRequest('publish', { generation: state.generation, ...action })
    await reload(); setNotice('نسخه فعال با ذخیره اتمیک تغییر کرد. درخواست‌های تازه نسخه جدید را مصرف می‌کنند.')
  })
  const activate = () => run(async () => {
    await reviewAndPublishIncident(catalogRequest, draft, editor)
    const current = await reload(); chooseDraft(draftId, current)
    setNotice('تیکت با انتخاب‌های تأییدشده فعال شد؛ اکنون می‌توانید سؤال بپرسید.')
  })
  return <section className="detail-section catalog-admin" aria-label="کاتالوگ ادمین">
    <h3>انتخاب منابع دستیار</h3>
    <p>۱. انتخاب جدول ← ۲. آماده‌سازی ← ۳. تأیید و فعال‌سازی</p>
    <p>جدول را انتخاب کنید و «آماده‌سازی» را بزنید. پیشنهاد فیلدها نمایش داده می‌شود؛ با تأیید شما فعال خواهد شد. تنظیمات پیشرفته اختیاری است.</p>
    <p>این پنل مجوز SQL یا grant ایجاد نمی‌کند.</p>
    <p className="warn-note">در این دور فقط تیکت (Incident) و وابستگی‌های از قبل مجاز آن در چت فعال‌اند؛ موجودیت‌های دیگر فقط پیش‌نویس می‌شوند. نام فارسی، راهنمای کاتالوگ است مگر منشأ رسمی برچسب مشخص باشد.</p>
    <label>جستجو در همین صفحه <input aria-label="جستجو در همین صفحه کاتالوگ" maxLength={80} value={search} onChange={e => setSearch(e.target.value)} /></label>
    <label>وضعیت کاتالوگ <select aria-label="فیلتر وضعیت کاتالوگ" value={statusFilter} onChange={e => setStatusFilter(e.target.value)}>
      <option value="all">همه</option><option value="active">فعال در چت</option><option value="disabled">غیرفعال در چت</option><option value="draft_only">فقط پیش‌نویس</option>
    </select></label>
    <p>جستجو و فیلتر فقط روی صفحه بارگذاری‌شده‌اند؛ برای منابع دیگر از صفحه بعد استفاده کنید. انتخاب‌های قبلی حفظ می‌شوند.</p>
    {error && <p role="alert" className="warn-note">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!state && !error && <p role="status">در حال بارگذاری کاتالوگ…</p>}
    {state && <>
      <p>نسخه فعال: <code>{state.active.slice(0, 12)}</code> · انتشار {state.epoch} · {active?.enabled ? 'تیکت فعال' : 'تیکت غیرفعال'}</p>
      <button className="btn btn-secondary" disabled={busy} onClick={() => run(async () => { await reload(); setNotice('آخرین نسخه پنل بارگذاری شد.') })}>بارگذاری آخرین نسخه پنل</button>
      <button className="btn btn-secondary" disabled={busy} onClick={() => run(async () => { await catalogRequest('check-data', { offset, limit: 5 }); await reload() })}>بررسی محدود وجود داده در این صفحه</button>
      <table className="data-table"><thead><tr><th>انتخاب</th><th>موجودیت و منبع مجاز</th><th>وضعیت</th></tr></thead><tbody>
        {filterCatalogPage(page.items, search, statusFilter).map(item => <tr key={item.id}>
          <td><input type="checkbox" aria-label={`انتخاب ${item.id}`} disabled={busy} checked={selected.includes(item.id)} onChange={e => setSelected(old => e.target.checked ? [...old, item.id] : old.filter(x => x !== item.id))} /></td>
          <td>{item.label} · <bdi>{item.logical_name} / {item.source}</bdi><small> · مجاز در اتصال فعلی</small></td>
          <td>{catalogDataLabel(item.data?.status)}؛ تعداد نامشخص<br />{item.catalog_status === 'draft_only' ? 'فقط پیش‌نویس؛ انتشار مجاز نیست' : item.catalog_status === 'active' ? 'فعال در چت' : 'غیرفعال در چت'}
            {item.data?.checked_at && <small> · بررسی {new Date(item.data.checked_at).toLocaleString('fa-IR')}</small>}
            {jobs[item.id] && <p role="status">{jobs[item.id]}</p>}
          </td>
        </tr>)}
      </tbody></table>
      <button className="btn btn-secondary" disabled={busy || offset === 0} onClick={() => setOffset(n => Math.max(0, n - 5))}>قبلی</button>
      <button className="btn btn-secondary" disabled={busy || offset + 5 >= page.total} onClick={() => setOffset(n => n + 5)}>بعدی</button>
      <button className="btn" disabled={busy || !selected.length || selected.length > 5} onClick={extract}>آماده‌سازی جدول‌های انتخاب‌شده ({selected.length}/۵)</button>
      {busy && <button className="btn btn-secondary" onClick={() => { stop.current = true }}>توقف پس از موجودیت جاری</button>}
      <h4>پیش‌نویس و بازبینی</h4>
      <select aria-label="انتخاب پیش‌نویس" disabled={busy} value={draftId} onChange={e => chooseDraft(e.target.value)}>
        <option value="">یک پیش‌نویس انتخاب کنید</option>
        {Object.values(state.drafts).map(d => <option key={d.id} value={d.id}>{d.entity} · نسخه بازبینی {d.revision} · {d.reviewed ? 'بازبینی‌شده' : 'تأییدنشده'}</option>)}
      </select>
      {draft && editor && <>
        <h4>پیشنهاد آماده برای تأیید</h4>
        <p>موجودیت: <bdi>{draft.entity}</bdi> · {editor.list_fields.length} فیلد برای فهرست و {editor.detail_fields.length} فیلد برای جزئیات انتخاب شده است.</p>
        <p>فهرست: <bdi>{editor.list_fields.join('، ')}</bdi></p>
        <p>جزئیات: <bdi>{editor.detail_fields.join('، ')}</bdi></p>
        <p>با دکمه زیر، همین پیشنهاد و انتخاب‌های فعلی شما بازبینی و تأیید می‌شوند. برای تغییر فیلدها، جزئیات پیشرفته را باز کنید.</p>
        <button className="btn" disabled={busy || draft.entity !== 'incident'} onClick={activate}>تأیید پیشنهاد و فعال‌سازی تیکت</button>
        {draft.entity !== 'incident' && <p>این موجودیت در این نسخه فعال نیست؛ پیشنهاد آن فقط ذخیره می‌شود.</p>}
        <details><summary>جزئیات و تغییر فیلدها (اختیاری)</summary>
        <p>منشأ: {draft.document.provenance.source} · آخرین بررسی {draft.document.provenance.checked_at || 'نامعلوم'}</p>
        <p className="warn-note">مبنای زمانی CreatedOn هنوز تأیید نشده است؛ مرتب‌سازی بر اساس ایجاد، فیلتر امروز/دیروز را فعال نمی‌کند. کلید اصلی اعلام‌شده با اثبات constraint فیزیکی یکی نیست.</p>
        <table className="data-table"><thead><tr><th>ستون و نوع</th><th>فعال</th><th>فهرست</th><th>جزئیات</th></tr></thead><tbody>
          {Object.keys(draft.document.column_metadata).map(column => <tr key={column}>
            <td><bdi>{column}</bdi><small> · {draft.document.column_metadata[column].data_type} · {draft.document.column_metadata[column].is_nullable ? 'null مجاز' : 'بدون null'}</small></td>
            {['columns', 'list_fields', 'detail_fields'].map(field => <td key={field}><input type="checkbox" aria-label={`${field} ${column}`} disabled={busy || (field === 'columns' && ['IncidentId', 'StateCode', 'CreatedOn'].includes(column)) || (field !== 'columns' && !editor.columns.includes(column))} checked={editor[field].includes(column)} onChange={e => toggleField(field, column, e.target.checked)} /></td>)}
          </tr>)}
        </tbody></table>
        <h4>گزینه‌ها و زبان واقعی برچسب</h4>
        {Object.entries(draft.document.option_values).map(([column, info]) => <p key={column}><bdi>{column}</bdi> · زبان {info.language_id ?? 'نامعلوم'} · {info.source}: {(info.values || []).map(v => `${v.value}: ${v.label}`).join('؛ ')}</p>)}
        <h4>روابط از قبل تأییدشده</h4>
        {draft.document.relationship_metadata.length ? draft.document.relationship_metadata.map(({ name }) => <label key={name}><input type="checkbox" disabled={busy} checked={editor.relationships.includes(name)} onChange={e => toggleField('relationships', name, e.target.checked)} /><bdi>{name}</bdi></label>) : <p>رابطه فعال و مجاز ثبت نشده است؛ رابطه‌ای حدس زده نمی‌شود.</p>}
        {(draft.document.relationship_metadata || []).map(rel => <p key={rel.name}><bdi>{rel.from}.{rel.from_column} → {rel.to}.{rel.to_column}</bdi> · {rel.polymorphic ? `قید نوع: ${rel.polymorphic.from_type_column} = ${rel.polymorphic.to_type_value}` : 'رابطه تک‌مقصدی ثبت‌شده'}</p>)}
        <p>ترتیب معنایی اولویت: بالا ← عادی ← پایین؛ فقط با انطباق برچسب رسمی همین موجودیت. گزینه نامعلوم به انتهای فهرست می‌رود.</p>
        <button className="btn btn-secondary" disabled={busy} onClick={review}>تأیید بازبینی فیلدها و روابط</button>
        <button className="btn" disabled={busy || dirty || !draft.reviewed || draft.entity !== 'incident'} onClick={() => publish({ draft_id: draftId })}>انتشار نسخه بازبینی‌شده Incident</button>
        {draft.entity !== 'incident' && <p>این موجودیت در این دور فقط پیش‌نویس است؛ API نیز انتشار آن را رد می‌کند.</p>}
        </details>
      </>}
      <details><summary>تنظیمات پیشرفته: نسخه‌ها و غیرفعال‌سازی</summary>
      <h4>کنترل نسخه فعال</h4>
      <button className="btn btn-secondary" disabled={busy} onClick={() => publish({ enabled: !active?.enabled })}>{active?.enabled ? 'غیرفعال‌کردن Incident' : 'فعال‌کردن نسخه تأییدشده Incident'}</button>
      <p>خواندنِ از قبل پذیرفته‌شده با timeout موجود تمام می‌شود؛ تأیید غیرفعال‌سازی منتظر آن می‌ماند. پس از تأیید، درخواست تازه با snapshot قدیمی اجرا نمی‌شود.</p>
      {Object.keys(state.versions).filter(v => v !== state.active).map(v => <button className="btn btn-secondary" key={v} disabled={busy} onClick={() => publish({ rollback: v })}>بازگشت به {v.slice(0, 12)}</button>)}
      </details>
    </>}
  </section>
}
