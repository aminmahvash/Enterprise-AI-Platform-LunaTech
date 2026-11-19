import { useEffect, useState } from 'react'
import { schemaRequest } from '../services/api'

const unavailable = 'منبع متادیتا در دسترس نیست'
const sourceName = item => item.schema + '.' + item.name
const traceNote = data => data?.request_id ? ' · کد پیگیری ' + data.request_id : ''
const errorMessage = error => {
  const trace = error.traceId || error.requestId
  const rejection = error.schemaDetail
  const reason = rejection ? ' · فیلد ' + rejection.field + ' · دلیل ' + rejection.reason_code
    + (rejection.conflicting_table ? ' · جدول متداخل ' + rejection.conflicting_table : '') : ''
  return (error.status ? error.message : 'ارتباط با سرور برقرار نشد. دوباره تلاش کنید.')
    + reason
    + (trace ? ' · کد پیگیری ' + trace : ' · کد پیگیری مرورگر ' + crypto.randomUUID())
}

export default function SchemaBuilderPanel({ provider, model, chatBusy, onSample }) {
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [inventory, setInventory] = useState(null)
  const [source, setSource] = useState(null)
  const [columns, setColumns] = useState(null)
  const [selected, setSelected] = useState([])
  const [titles, setTitles] = useState({})
  const [preview, setPreview] = useState(null)
  const [draft, setDraft] = useState(null)
  const [proposal, setProposal] = useState(null)
  const [versions, setVersions] = useState(null)
  const [sampleSource, setSampleSource] = useState(null)
  const [busy, setBusy] = useState(false)
  const [operation, setOperation] = useState('')
  const [searchRevision, setSearchRevision] = useState(0)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [searchError, setSearchError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    schemaRequest('versions', { signal: controller.signal }).then(setVersions).catch(error => {
      if (!controller.signal.aborted) setError(errorMessage(error))
    })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const params = new URLSearchParams({ q: search, offset: String(offset) })
    setInventory(null)
    setSearchError('')
    schemaRequest('discover?' + params, { signal: controller.signal }).then(data => {
      setInventory(data)
      setStatus('فهرست منابع خوانده شد.' + traceNote(data))
    }).catch(error => {
      if (!controller.signal.aborted) setSearchError(errorMessage(error))
    })
    return () => controller.abort()
  }, [search, offset, versions?.active, searchRevision])

  async function run(label, work) {
    setBusy(true)
    setOperation(label)
    setError('')
    setStatus('')
    try {
      const result = await work()
      setStatus(label + ' انجام شد.' + traceNote(result))
    } catch (error) {
      setError(errorMessage(error))
    } finally {
      setBusy(false)
      setOperation('')
    }
  }

  function open(item, edit = false) {
    setSource(item)
    setDraft(null)
    setProposal(null)
    setColumns(null)
    setSelected([])
    setPreview(null)
    return run('خواندن ستون‌ها', async () => {
      const params = new URLSearchParams({ schema: item.schema, table: item.name })
      const data = await schemaRequest('columns?' + params)
      const saved = versions?.source_details?.[`[${item.schema}].[${item.name}]`]
      const chosen = saved?.columns || Object.keys(data.columns).filter(name => data.columns[name].selected)
      setColumns(data.columns)
      setSelected(chosen)
      setTitles(Object.fromEntries(Object.entries(data.columns).map(([name, info]) => [name, saved?.proposal?.columns?.[name] || info.title || name])))
      if (edit) {
        const draft = await schemaRequest('build-draft', { body: {
          source: { schema_name: item.schema, table: item.name, columns: chosen }, provider, model: model || 'auto', use_model: false,
        } })
        setDraft(draft)
        setProposal(draft.proposal)
        return draft
      }
      return data
    })
  }

  function build() {
    return run('ساخت پیش‌نویس', async () => {
      setDraft(null)
      setProposal(null)
      const data = await schemaRequest('build-draft', { body: {
        source: { schema_name: source.schema, table: source.name, columns: selected },
        provider,
        model: model || 'auto',
        use_model: false,
      } })
      setDraft(data)
      setProposal({ ...data.proposal, columns: Object.fromEntries(selected.map(name => [name, titles[name].trim()])) })
      return data
    })
  }

  function activate() {
    return run('فعال‌سازی نسخهٔ جدید', async () => {
      const data = await schemaRequest('activate', { body: {
        draft_id: draft.draft_id, base_version: draft.base_version, proposal,
      } })
      setDraft(null)
      setProposal(null)
      setStatus('نسخهٔ ' + data.active + ' فعال شد.')
      setVersions(await schemaRequest('versions'))
      window.dispatchEvent(new Event('schema-version-changed'))
      return data
    })
  }

  function rollback(version) {
    return run('بازگشت به نسخهٔ ' + version, async () => {
      const data = await schemaRequest('rollback', { body: { version } })
      setDraft(null)
      setProposal(null)
      setPreview(null)
      setStatus('نسخهٔ ' + data.active + ' فعال شد.')
      setVersions(await schemaRequest('versions'))
      window.dispatchEvent(new Event('schema-version-changed'))
      return data
    })
  }

  const selection = source && { schema_name: source.schema, table: source.name, columns: selected }
  const titled = selected.every(name => titles[name]?.trim())
  const panelSource = source && versions?.panel_sources?.includes(`[${source.schema}].[${source.name}]`)
  const currentStep = operation === 'فعال‌سازی نسخهٔ جدید' ? 4 : draft ? 3 : columns ? 2 : 1
  const buildReason = !source ? 'اول حداقل یک منبع انتخاب کنید.'
    : !source.approved ? 'ابتدا دامنهٔ این منبع را از مسیر رسمی مالک تأیید کنید. سپس پنل را دوباره باز کنید.'
      : !selected.length ? 'اول حداقل یک ستون انتخاب کنید.'
        : !titled ? 'عنوان ستون‌های منتخب را کامل کنید.' : ''

  function readPreview() {
    return run('پیش‌نمایش', async () => {
      const data = await schemaRequest('preview', { body: selection })
      setPreview(data)
      return data
    })
  }

  function deactivate(columns) {
    return run('غیرفعال‌سازی', async () => {
      const data = await schemaRequest('deactivate', { body: { ...selection, columns } })
      setPreview(null)
      setDraft(null)
      setProposal(null)
      setStatus('نسخهٔ ' + data.active + ' فعال شد.')
      setVersions(await schemaRequest('versions'))
      return data
    })
  }

  return (
    <section className="schema-builder" dir="rtl" aria-label="مدیریت اسکیما">
      <ol className="schema-steps" aria-label="مراحل کار">
        {['انتخاب منابع', 'ساخت پیش‌نویس', 'بررسی', 'فعال‌سازی (نسخهٔ جدید)'].map((label, index) => <li
          key={label} aria-current={currentStep === index + 1 ? 'step' : undefined}>
          <span>{(index + 1).toLocaleString('fa-IR')}</span> {label}
        </li>)}
      </ol>
      {versions && <section className="schema-card" aria-label="نسخه‌های اسکیما">
        <h3>نسخه‌ها</h3>
        {versions.history?.filter(version => version.version === versions.active).map(version => <VersionCard
          key={version.version} version={version} active busy={busy} onRollback={rollback} />)}
        <details className="schema-history">
          <summary>تاریخچه</summary>
          <div className="schema-version-list">
            {versions.history?.filter(version => version.version !== versions.active).map(version => <VersionCard
              key={version.version} version={version} busy={busy} onRollback={rollback} />)}
          </div>
        </details>
      </section>}
      {versions && <div className="schema-card" aria-label="اشیای فعال">
        <strong>اشیای فعال</strong>
        <ul className="schema-object-list">
          {versions.sources.map(name => <li key={name}>
            <span>{versions.source_details?.[name]?.title}</span> <bdi>{name}</bdi> <small>فعال در v{versions.active}</small>
            {versions.source_details?.[name] && <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
              onClick={() => { const detail = versions.source_details[name]; open({ schema: detail.schema, name: detail.table, active: true, approved: true }, true) }}>
              ویرایش پیشنهاد مدل / نسخهٔ جدید</button>}
            {versions.samples?.[name]?.length > 0 && <>
              <button type="button" className="btn btn-secondary btn-sm" aria-expanded={sampleSource === name}
                onClick={() => setSampleSource(current => current === name ? null : name)}>سؤال نمونه</button>
              {sampleSource === name && <ul aria-label={'سؤال‌های نمونه ' + name}>
                {versions.samples[name].map(question => <li key={question}>
                  <button type="button" className="btn btn-secondary btn-sm" disabled={chatBusy}
                    onClick={() => onSample?.(question)}>{question}</button>
                  {chatBusy && <small>ابتدا منتظر پایان پاسخ گفتگو بمانید.</small>}
                </li>)}
              </ul>}
            </>}
          </li>)}
        </ul>
      </div>}
      {error && <p role="alert" className="schema-feedback schema-error">{error}</p>}
      {status && <p role="status" className="schema-feedback schema-success">{status}</p>}
      <section className="schema-card" aria-label="انتخاب منبع">
      <h3>انتخاب منبع</h3>
      <p className="schema-hint">برای دیدن همهٔ نماها، DBA مجوز <bdi>VIEW DEFINITION</bdi> روی <bdi>schema dbo</bdi> را به Reader بدهد.</p>
      <form className="schema-toolbar" onSubmit={event => {
        event.preventDefault()
        setSearch(query.trim())
        setOffset(0)
        setSearchRevision(value => value + 1)
        setStatus('')
      }}>
        <label>نام جدول یا نما <input value={query} onChange={event => setQuery(event.target.value)} maxLength={128} /></label>
        <button type="submit" className="btn btn-secondary btn-sm" disabled={busy}>جستجو</button>
      </form>
      {searchError ? <p role="alert" className="schema-feedback schema-error">{searchError}</p>
        : !inventory ? <p role="status">در حال خواندن فهرست</p>
          : inventory.items.length === 0 ? <p>شیء خوانایی با این نام پیدا نشد.</p>
            : <ul className="schema-object-list">
              {inventory.items.map(item => <li key={sourceName(item)}>
                <button type="button" className="btn btn-secondary btn-sm" disabled={busy || item.access === 'none'}
                  onClick={() => open(item)} aria-pressed={source && sourceName(source) === sourceName(item)}>
                  <bdi>{sourceName(item)}</bdi> {item.title && <span>{item.title}</span>}
                  {' · '}{item.active ? `فعال در v${versions?.active}` : item.access === 'none' ? 'نیاز به مجوز' : 'قابل افزودن'}
                  {draft && source && sourceName(source) === sourceName(item) && ' · پیش‌نویس'}
                </button>
                {item.access === 'none' && <small>Reader مجوز خواندن ندارد، از DBA بخواهید.</small>}
                {item.access !== 'none' && !item.approved && <small>افزودن به چت به دامنهٔ مصوب مالک نیاز دارد.</small>}
              </li>)}
            </ul>}
      {(offset > 0 || inventory?.next_offset != null) && <div className="schema-toolbar">
        <button type="button" className="btn btn-secondary btn-sm" disabled={offset === 0}
          onClick={() => setOffset(value => Math.max(0, value - 20))}>صفحهٔ قبل</button>
        {offset === 0 && <small>در صفحهٔ اول هستید.</small>}
        <button type="button" className="btn btn-secondary btn-sm" disabled={inventory?.next_offset == null}
          onClick={() => setOffset(inventory.next_offset)}>صفحهٔ بعد</button>
        {inventory?.next_offset == null && <small>صفحهٔ دیگری وجود ندارد.</small>}
      </div>}
      </section>
      {source && columns && <>
        <fieldset className="schema-fieldset" disabled={busy}>
          <legend>ستون‌های <bdi>{sourceName(source)}</bdi></legend>
          <div className="schema-column-head" aria-hidden="true"><span>ستون و نوع</span><span>عنوان فارسی</span></div>
          <div className="schema-column-list">
            {Object.entries(columns).map(([name, column]) => <div key={name} className="schema-column">
              <label>
              <input type="checkbox" checked={selected.includes(name)} onChange={event => {
                const checked = event.target.checked
                setSelected(current => checked ? [...current, name] : current.filter(value => value !== name))
                setDraft(null)
                setProposal(null)
                setPreview(null)
              }} />
              <bdi>{name}</bdi> <code dir="ltr">{column.type}</code>
              {column.primary && <small>کلید</small>}
              {column.system && <small>سیستمی</small>}
              {column.long_text && <small>متن بلند</small>}
              {column.sensitive && <small>هشدار · ستون حساس</small>}
              </label>
              <input aria-label={'عنوان ' + name} value={titles[name] ?? name} maxLength={120}
                onChange={event => {
                  setTitles(current => ({ ...current, [name]: event.target.value }))
                  setDraft(null)
                  setProposal(null)
                }} />
              {!column.title_verified && titles[name] === name && <small>بدون عنوان CRM</small>}
            </div>)}
          </div>
        </fieldset>
        <div className="schema-actions">
        <button type="button" className="btn btn-secondary" disabled={busy || !selected.length} onClick={readPreview}>پیش‌نمایش ۵ ردیف</button>
        <button type="button" className="btn btn-primary" disabled={busy || !selected.length || !titled || !source.approved}
          aria-describedby="schema-build-reason" onClick={build}>ساخت پیش‌نویس</button>
        {buildReason && <p id="schema-build-reason" className="schema-hint">{buildReason}</p>}
        {panelSource && <>
          <button type="button" className="btn btn-secondary" disabled={busy || !selected.length}
            onClick={() => deactivate(selected)}>غیرفعال‌کردن ستون‌های منتخب</button>
          <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => deactivate([])}>غیرفعال‌کردن نما</button>
        </>}
        </div>
      </>}
      {preview && <div className="schema-preview">
        <table><caption>پیش‌نمایش Reader</caption>
          <thead><tr>{preview.columns.map(name => <th key={name}>{titles[name] || name}</th>)}</tr></thead>
          <tbody>{preview.rows.map((row, index) => <tr key={index}>
            {preview.columns.map(name => <td key={name}>{row[name] == null ? '—' : String(row[name])}</td>)}
          </tr>)}</tbody>
        </table>
      </div>}
      {!source && <p className="schema-hint">اول حداقل یک منبع انتخاب کنید.</p>}
      {busy && <p role="status" className="schema-feedback" aria-live="polite">در حال انجام… {operation}</p>}
      {draft && proposal && <>
        <Structure structure={draft.structure} />
        <Suggestions proposal={proposal} setProposal={setProposal} structure={draft.structure} busy={busy}
          onStatus={setStatus} />
        {draft.semantic_error && <p role="alert" className="schema-feedback schema-error">{draft.semantic_error}{traceNote(draft)}</p>}
        {draft.rejected.length > 0 && <details>
          <summary>پیشنهادهای ردشده ({draft.rejected.length})</summary>
          <ul>{draft.rejected.map((item, index) => <li key={index}>
            <bdi>{item.field}</bdi> · <bdi>{JSON.stringify(item.value)}</bdi>
          </li>)}</ul>
        </details>}
        <button type="button" className="btn btn-primary" disabled={busy || selected.some(name => !proposal.columns[name]?.trim())}
          onClick={activate}>تأیید و فعال‌سازی</button>
        {selected.some(name => !proposal.columns[name]?.trim()) && <p className="schema-hint">پیش از فعال‌سازی، عنوان ستون‌های منتخب را کامل کنید.</p>}
      </>}
    </section>
  )
}

function VersionCard({ version, active, busy, onRollback }) {
  const date = version.utc && new Date(version.utc)
  const timestamp = date && !Number.isNaN(date.getTime())
    ? date.toLocaleString('fa-IR-u-ca-persian', { timeZone: 'Asia/Tehran' })
    : 'زمان در نسخه ذخیره نشده است'
  return <article className={'schema-version' + (active ? ' schema-version-active' : '')}>
    <div className="schema-toolbar">
      <strong>نسخهٔ <bdi>v{version.version}</bdi></strong>
      {active && <span className="schema-active-badge">فعال</span>}
      <span>{version.source_count?.toLocaleString('fa-IR')} جدول</span>
    </div>
    <p><time dateTime={version.utc || undefined}>{timestamp}</time></p>
    {version.previous_version != null ? <>
      <p>تغییر جدول‌ها نسبت به <bdi>v{version.previous_version}</bdi></p>
      <p>افزوده‌شده {version.added_sources.map(name => <bdi className="schema-token" key={name}>{name}</bdi>)}
        {!version.added_sources.length && '—'}</p>
      <p>حذف‌شده {version.removed_sources.map(name => <bdi className="schema-token" key={name}>{name}</bdi>)}
        {!version.removed_sources.length && '—'}</p>
    </> : <p>نسخهٔ پایه</p>}
    {!active && <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
      onClick={() => onRollback(version.version)}>بازگشت به این نسخه</button>}
  </article>
}

function Structure({ structure }) {
  return <details open>
    <summary>ساختار خوانده‌شده</summary>
    {structure.unavailable.map(source => <p key={source}><bdi>{source}</bdi> · {unavailable}</p>)}
    <dl>
      <dt>کلیدها</dt>
      <dd>{[...new Set([...structure.keys.primary_attributes, ...structure.keys.indexes.map(item => item.name)])]
        .map(name => <bdi key={name} className="schema-token">{name}</bdi>)}</dd>
      {structure.relationships && <>
        <dt>رابطه‌ها</dt>
        <dd>{structure.relationships.map(item => <div key={item.name}>
          <bdi>{item.source_column} → {item.target_table}.{item.target_column}</bdi>
        </div>)}</dd>
      </>}
      {structure.regarding && <><dt>مرجع چندنوعی</dt>
        <dd><bdi>{structure.regarding.lookup} / {structure.regarding.discriminator}</bdi></dd></>}
      {structure.option_labels && <><dt>کدهای گزینه</dt><dd>
        {Object.entries(structure.option_labels).map(([name, options]) => <div key={name}>
          <bdi>{name}</bdi>
          <ul>{options.map(option => <li key={option.code}>
            <bdi>{option.code}</bdi> · {option.label} ({option.language})
          </li>)}</ul>
        </div>)}
      </dd></>}
      {Object.entries(structure.money).map(([name, currency]) => <div key={name}>
        <dt>ستون مبلغ <bdi>{name}</bdi></dt>
        <dd>{currency ? <bdi>{currency}</bdi> : unavailable}</dd>
      </div>)}
    </dl>
  </details>
}

function Suggestions({ proposal, setProposal, structure, busy, onStatus }) {
  function update(key, value) {
    setProposal(current => ({ ...current, [key]: value }))
  }
  return <fieldset className="schema-fieldset" disabled={busy}>
    <legend>پیشنهاد مدل</legend>
    <label>عنوان فارسی جدول
      <input value={proposal.table_title} maxLength={100} onChange={event => update('table_title', event.target.value)} />
    </label>
    <details>
      <summary>عنوان‌های فارسی ستون‌ها</summary>
      {Object.keys(structure.columns).map(name => <label key={name}>
        <bdi>{name}</bdi>
        <input value={proposal.columns[name] || ''} maxLength={120} onChange={event => {
          const columns = { ...proposal.columns }
          if (event.target.value) columns[name] = event.target.value
          else delete columns[name]
          update('columns', columns)
        }} />
      </label>)}
    </details>
    <label>مترادف‌ها، هرکدام در یک خط
      <small>راهنمای جدول در هر دو مرحلهٔ فهم و تولید SQL مصرف می‌شود؛ مجوز تازه‌ای ایجاد نمی‌کند.</small>
      <small>حداکثر ۲۰ مترادف</small>
      <textarea key="synonyms" defaultValue={proposal.synonyms.join('\n')}
        onChange={event => update('synonyms', event.target.value.split('\n').map(line => line.trim()).filter(Boolean))} />
    </label>
    <label>پیشنهاد مدل / راهنمای مصوب جدول
      <textarea maxLength={3000} value={proposal.guidance || ''} onChange={event => update('guidance', event.target.value)} />
      <small>حداکثر ۳۰۰۰ نویسه؛ پس از بررسی مالک با نسخهٔ جدید ذخیره می‌شود.</small>
    </label>
    <label>
      <input type="checkbox" checked={proposal.overview_include === true}
        onChange={event => update('overview_include', event.target.checked)} />
      در خلاصهٔ مروری
    </label>
    <label>کاربران سیستمی، هر نام در یک خط
      <textarea value={(proposal.system_users || []).join('\n')} onChange={event => update('system_users', event.target.value.split('\n').filter(Boolean))} />
    </label>
    <label>ستون‌های نام کاربر
      <select multiple value={proposal.person_columns || []} onChange={event => update('person_columns', Array.from(event.target.selectedOptions, item => item.value))}>
        {Object.keys(structure.columns).map(name => <option key={name}>{name}</option>)}
      </select>
    </label>
    <label>ستون‌های پیش‌فرض
      <small>حداکثر ۳۰ ستون، همراه ستون کلید</small>
      <select multiple value={proposal.default_columns}
        onChange={event => update('default_columns', Array.from(event.target.selectedOptions, option => option.value))}>
        {Object.keys(structure.columns).map(name => <option key={name}>{name}</option>)}
      </select>
    </label>
    {proposal.states.map((item, index) => <div className="schema-toolbar" key={index}>
      <bdi>{item.column} · {item.code}</bdi>
      <select aria-label="معنی وضعیت" value={item.meaning} onChange={event => {
        update('states', proposal.states.map((state, i) => i === index ? { ...state, meaning: event.target.value } : state))
      }}><option>باز</option><option>بسته</option></select>
      <button type="button" className="btn btn-secondary btn-sm"
        onClick={() => {
          update('states', proposal.states.filter((_, i) => i !== index))
          onStatus('پیشنهاد معنای وضعیت از پیش‌نویس حذف شد.')
        }}>حذف</button>
    </div>)}
    <label>سؤال‌های نمونه، هرکدام در یک خط
      <small>حداکثر ۳ سؤال</small>
      <textarea key="questions" defaultValue={proposal.questions.join('\n')}
        onChange={event => update('questions', event.target.value.split('\n').map(line => line.trim()).filter(Boolean))} />
    </label>
  </fieldset>
}
