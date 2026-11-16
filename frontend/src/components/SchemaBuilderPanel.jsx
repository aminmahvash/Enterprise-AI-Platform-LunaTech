import { useEffect, useState } from 'react'
import { schemaRequest } from '../services/api'

const unavailable = 'منبع متادیتا در دسترس نیست'
const sourceName = item => item.schema + '.' + item.name

export default function SchemaBuilderPanel({ provider, model }) {
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [inventory, setInventory] = useState(null)
  const [source, setSource] = useState(null)
  const [columns, setColumns] = useState(null)
  const [selected, setSelected] = useState([])
  const [draft, setDraft] = useState(null)
  const [proposal, setProposal] = useState(null)
  const [versions, setVersions] = useState(null)
  const [targetVersion, setTargetVersion] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [searchError, setSearchError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    schemaRequest('versions', { signal: controller.signal }).then(setVersions).catch(error => {
      if (!controller.signal.aborted) setError(error.message)
    })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const params = new URLSearchParams({ q: search, offset: String(offset) })
    setInventory(null)
    setSearchError('')
    schemaRequest('discover?' + params, { signal: controller.signal }).then(setInventory).catch(error => {
      if (!controller.signal.aborted) setSearchError(error.message)
    })
    return () => controller.abort()
  }, [search, offset])

  async function run(work) {
    setBusy(true)
    setError('')
    setStatus('')
    try {
      await work()
    } catch (error) {
      setError(error.message)
    } finally {
      setBusy(false)
    }
  }

  function open(item) {
    setSource(item)
    setDraft(null)
    setProposal(null)
    setColumns(null)
    setSelected([])
    return run(async () => {
      const params = new URLSearchParams({ schema: item.schema, table: item.name })
      const data = await schemaRequest('columns?' + params)
      setColumns(data.columns)
      setSelected(Object.keys(data.columns).filter(name => data.columns[name].selected))
    })
  }

  function build() {
    return run(async () => {
      setDraft(null)
      setProposal(null)
      const data = await schemaRequest('build-draft', { body: {
        source: { schema_name: source.schema, table: source.name, columns: selected },
        provider,
        model,
      } })
      setDraft(data)
      setProposal(data.proposal)
    })
  }

  function activate() {
    return run(async () => {
      const data = await schemaRequest('activate', { body: {
        draft_id: draft.draft_id, base_version: draft.base_version, proposal,
      } })
      setDraft(null)
      setProposal(null)
      setStatus('نسخهٔ ' + data.active + ' فعال شد.')
      setVersions(await schemaRequest('versions'))
    })
  }

  function rollback() {
    return run(async () => {
      const data = await schemaRequest('rollback', { body: { version: Number(targetVersion) } })
      setDraft(null)
      setProposal(null)
      setStatus('نسخهٔ ' + data.active + ' فعال شد.')
      setVersions(await schemaRequest('versions'))
    })
  }

  return (
    <section className="schema-builder" dir="rtl" aria-label="مدیریت اسکیما">
      {versions && <div className="schema-toolbar">
        <strong>نسخهٔ فعال <bdi>v{versions.active}</bdi></strong>
        <label>نسخهٔ بازگشت
          <select value={targetVersion} onChange={event => setTargetVersion(event.target.value)}>
            <option value="">انتخاب نسخه</option>
            {versions.versions.map(version => <option key={version} value={version}>v{version}</option>)}
          </select>
        </label>
        <button type="button" className="btn btn-secondary btn-sm"
          disabled={busy || targetVersion === '' || Number(targetVersion) === versions.active}
          onClick={rollback}>بازگشت به نسخه</button>
      </div>}
      {versions && <div aria-label="اشیای فعال">
        <strong>اشیای فعال</strong>
        <ul className="schema-object-list">
          {versions.sources.map(name => <li key={name}><bdi>{name}</bdi></li>)}
        </ul>
      </div>}
      {error && <p role="alert" className="warn-note">{error}</p>}
      {status && <p role="status">{status}</p>}
      <form className="schema-toolbar" onSubmit={event => {
        event.preventDefault()
        setSearch(query.trim())
        setOffset(0)
      }}>
        <label>نام جدول یا نما <input value={query} onChange={event => setQuery(event.target.value)} maxLength={128} /></label>
        <button type="submit" className="btn btn-secondary btn-sm">جستجو</button>
      </form>
      {searchError ? <p role="alert">{searchError}</p>
        : !inventory ? <p role="status">در حال خواندن فهرست</p>
          : inventory.items.length === 0 ? <p>شیء خوانایی با این نام پیدا نشد.</p>
            : <ul className="schema-object-list">
              {inventory.items.map(item => <li key={sourceName(item)}>
                <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                  onClick={() => open(item)} aria-pressed={source && sourceName(source) === sourceName(item)}>
                  <bdi>{sourceName(item)}</bdi> · {item.kind === 'V' ? 'نما' : 'جدول'}
                </button>
              </li>)}
            </ul>}
      {(offset > 0 || inventory?.next_offset != null) && <div className="schema-toolbar">
        <button type="button" className="btn btn-secondary btn-sm" disabled={offset === 0}
          onClick={() => setOffset(value => Math.max(0, value - 20))}>صفحهٔ قبل</button>
        <button type="button" className="btn btn-secondary btn-sm" disabled={inventory?.next_offset == null}
          onClick={() => setOffset(inventory.next_offset)}>صفحهٔ بعد</button>
      </div>}
      {source && columns && <>
        <fieldset className="schema-fieldset" disabled={busy}>
          <legend>ستون‌های <bdi>{sourceName(source)}</bdi></legend>
          <div className="schema-column-list">
            {Object.entries(columns).map(([name, column]) => <label key={name}>
              <input type="checkbox" checked={selected.includes(name)} onChange={event => {
                const checked = event.target.checked
                setSelected(current => checked ? [...current, name] : current.filter(value => value !== name))
                setDraft(null)
                setProposal(null)
              }} />
              <bdi>{name}</bdi> <code dir="ltr">{column.type}</code>
              {column.system && <small>سیستمی</small>}
              {column.long_text && <small>متن بلند</small>}
            </label>)}
          </div>
        </fieldset>
        <button type="button" className="btn btn-primary" disabled={busy || !selected.length || !model || model === 'auto'}
          onClick={build}>ساخت پیش‌نویس</button>
      </>}
      {busy && <p role="status">در حال اجرای درخواست</p>}
      {draft && proposal && <>
        <Structure structure={draft.structure} />
        <Suggestions proposal={proposal} setProposal={setProposal} structure={draft.structure} busy={busy} />
        {draft.semantic_error && <p role="alert" className="warn-note">{draft.semantic_error}</p>}
        {draft.rejected.length > 0 && <details>
          <summary>پیشنهادهای ردشده ({draft.rejected.length})</summary>
          <ul>{draft.rejected.map((item, index) => <li key={index}>
            <bdi>{item.field}</bdi> · <bdi>{JSON.stringify(item.value)}</bdi>
          </li>)}</ul>
        </details>}
        <button type="button" className="btn btn-primary" disabled={busy} onClick={activate}>تأیید و فعال‌سازی</button>
      </>}
    </section>
  )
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

function Suggestions({ proposal, setProposal, structure, busy }) {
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
      <textarea key="synonyms" defaultValue={proposal.synonyms.join('\n')}
        onChange={event => update('synonyms', event.target.value.split('\n').map(line => line.trim()).filter(Boolean))} />
    </label>
    <label>ستون‌های پیش‌فرض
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
        onClick={() => update('states', proposal.states.filter((_, i) => i !== index))}>حذف</button>
    </div>)}
    <label>سؤال‌های نمونه، هرکدام در یک خط
      <textarea key="questions" defaultValue={proposal.questions.join('\n')}
        onChange={event => update('questions', event.target.value.split('\n').map(line => line.trim()).filter(Boolean))} />
    </label>
  </fieldset>
}
