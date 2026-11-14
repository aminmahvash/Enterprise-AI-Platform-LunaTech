import { useEffect, useRef, useState } from 'react'
import { schemaRequest } from '../services/api'

const unavailable = 'منبع متادیتا در دسترس نیست'
const baseWarning = 'جدول پایه (بدون نام رابطه‌ها)'
const sourceName = item => item.schema + '.' + item.name

export default function SchemaBuilderPanel({ provider, model }) {
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [inventory, setInventory] = useState(null)
  const [basket, setBasket] = useState([])
  const [reviews, setReviews] = useState([])
  const [activeTab, setActiveTab] = useState('')
  const [versions, setVersions] = useState(null)
  const [targetVersion, setTargetVersion] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [searchError, setSearchError] = useState('')
  const operation = useRef(false)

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
    if (operation.current) return
    operation.current = true
    setBusy(true)
    setError('')
    setStatus('')
    try {
      await work()
    } catch (error) {
      setError(error.message)
    } finally {
      setBusy(false)
      operation.current = false
    }
  }

  function toggle(item) {
    const key = sourceName(item)
    setBasket(current => current.some(other => sourceName(other) === key)
      ? current.filter(other => sourceName(other) !== key)
      : current.length < 10 ? [...current, item] : current)
  }

  function build() {
    return run(async () => {
      setReviews([])
      setActiveTab(sourceName(basket[0]))
      for (const [index, item] of basket.entries()) {
        setStatus('پیش‌نویس ' + (index + 1) + ' از ' + basket.length + ' · ' + sourceName(item))
        let review
        try {
          const data = await schemaRequest('build-draft', { body: {
            source: { schema_name: item.schema, table: item.name },
            provider,
            model,
          } })
          review = { item, draft: data, proposal: data.proposal, selected: data.proposal.default_columns, confirmBase: false }
        } catch (error) {
          review = { item, error: error.message }
        }
        setReviews(current => [...current, review])
      }
      setStatus('ساخت پیش‌نویس‌ها پایان یافت.')
    })
  }

  const eligible = reviews.filter(review => review.draft && review.selected.length
    && (!review.item.base_table || review.confirmBase))
  const review = reviews.find(item => sourceName(item.item) === activeTab)

  function activate() {
    return run(async () => {
      const drafts = eligible.map(({ draft, proposal, selected, confirmBase }) => {
        const allowed = new Set(selected)
        return {
          draft_id: draft.draft_id, base_version: draft.base_version, selected_columns: selected, confirm_base: confirmBase,
          proposal: {
            ...proposal,
            columns: Object.fromEntries(Object.entries(proposal.columns).filter(([name]) => allowed.has(name))),
            reasons: Object.fromEntries(Object.entries(proposal.reasons || {}).filter(([name]) => allowed.has(name))),
            default_columns: proposal.default_columns.filter(name => allowed.has(name)),
            states: proposal.states.filter(item => allowed.has(item.column)),
          },
        }
      })
      const data = await schemaRequest('activate-batch', { body: { drafts } })
      setReviews([])
      setStatus('نسخهٔ ' + data.active + ' فعال شد.')
      setVersions(await schemaRequest('versions'))
    })
  }

  function rollback() {
    return run(async () => {
      const data = await schemaRequest('rollback', { body: { version: Number(targetVersion) } })
      setReviews([])
      setStatus('نسخهٔ ' + data.active + ' فعال شد.')
      setVersions(await schemaRequest('versions'))
    })
  }

  function updateReview(update) {
    setReviews(current => current.map(item => sourceName(item.item) === activeTab ? update(item) : item))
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
                <label className="schema-object-check">
                  <input type="checkbox" disabled={busy || (basket.length >= 10 && !basket.some(other => sourceName(other) === sourceName(item)))}
                    checked={basket.some(other => sourceName(other) === sourceName(item))} onChange={() => toggle(item)} />
                  <bdi>{sourceName(item)}</bdi> · {item.base_table ? baseWarning : item.kind === 'V' ? 'نما' : 'جدول'}
                </label>
              </li>)}
            </ul>}
      {(offset > 0 || inventory?.next_offset != null) && <div className="schema-toolbar">
        <button type="button" className="btn btn-secondary btn-sm" disabled={offset === 0}
          onClick={() => setOffset(value => Math.max(0, value - 20))}>صفحهٔ قبل</button>
        <button type="button" className="btn btn-secondary btn-sm" disabled={inventory?.next_offset == null}
          onClick={() => setOffset(inventory.next_offset)}>صفحهٔ بعد</button>
      </div>}
      <fieldset className="schema-fieldset" disabled={busy}>
        <legend>سبد انتخاب ({basket.length})</legend>
        {basket.map(item => <div className="schema-toolbar" key={sourceName(item)}>
          <bdi>{sourceName(item)}</bdi>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => toggle(item)}>حذف از سبد</button>
        </div>)}
        <button type="button" className="btn btn-primary" disabled={!basket.length || !model || model === 'auto'}
          onClick={build}>ساخت پیش‌نویس برای همه</button>
      </fieldset>
      {!!reviews.length && <div role="tablist" aria-label="پیش‌نویس‌ها" className="schema-toolbar">
        {reviews.map(({ item }) => <button type="button" role="tab" key={sourceName(item)}
          className="btn btn-secondary btn-sm" aria-selected={sourceName(item) === activeTab}
          onClick={() => setActiveTab(sourceName(item))}><bdi>{sourceName(item)}</bdi></button>)}
      </div>}
      {review && <div role="tabpanel" key={activeTab}>
        {review.error ? <p role="alert">{review.error}</p> : <>
          <ReviewColumns review={review} update={updateReview} busy={busy} />
          <Structure structure={review.draft.structure} />
          <Suggestions proposal={review.proposal}
            setProposal={change => updateReview(current => ({ ...current, proposal: change(current.proposal) }))}
            structure={{ ...review.draft.structure, columns: Object.fromEntries(review.selected.map(name => [name, review.draft.structure.columns[name]])) }}
            busy={busy} />
          {review.draft.semantic_error && <p role="alert" className="warn-note">{review.draft.semantic_error}</p>}
          {!!review.draft.rejected.length && <details>
            <summary>پیشنهادهای ردشده ({review.draft.rejected.length})</summary>
            <ul>{review.draft.rejected.map((item, index) => <li key={index}><bdi>{item.field}</bdi> · <bdi>{JSON.stringify(item.value)}</bdi></li>)}</ul>
          </details>}
          {!!review.item.base_table && <label className="schema-object-check">
            <input type="checkbox" disabled={busy} checked={review.confirmBase}
              onChange={event => updateReview(current => ({ ...current, confirmBase: event.target.checked }))} />
            فعال‌سازی {baseWarning} را تأیید می‌کنم
          </label>}
        </>}
      </div>}
      {!!reviews.length && <button type="button" className="btn btn-primary"
        disabled={busy || !eligible.length || reviews.some(item => item.draft && item.selected.length
          && item.item.base_table && !item.confirmBase)}
        onClick={activate}>تأیید و فعال‌سازی همه ({eligible.length})</button>}
    </section>
  )
}

function ReviewColumns({ review, update, busy }) {
  const [filter, setFilter] = useState('')
  const { draft, proposal, selected } = review
  const important = draft.proposal.default_columns
  function column(name) {
    const field = draft.structure.columns[name]
    const percent = draft.non_null_percent?.[name]
    return <label key={name}>
      <input type="checkbox" checked={selected.includes(name)} onChange={event => {
        const checked = event.target.checked
        update(current => ({
          ...current,
          selected: checked ? [...current.selected, name] : current.selected.filter(value => value !== name),
          proposal: { ...current.proposal, default_columns: checked
            ? [...new Set([...current.proposal.default_columns, name])]
            : current.proposal.default_columns.filter(value => value !== name) },
        }))
      }} />
      <bdi>{name}</bdi>
      {proposal.columns[name] && <strong>{proposal.columns[name]}</strong>}
      <code dir="ltr">{field.type}</code>
      {percent != null && <small>{percent}٪ پر</small>}
      {proposal.reasons?.[name] && <small>{proposal.reasons[name]}</small>}
    </label>
  }
  return <fieldset className="schema-fieldset" disabled={busy}>
    <legend>ستون‌های پیشنهادی ({selected.length})</legend>
    <div className="schema-column-list">{important.map(column)}</div>
    <details>
      <summary>سایر ستون‌ها (کم‌کاربرد / خالی)</summary>
      <label>جستجوی ستون <input value={filter} onChange={event => setFilter(event.target.value)} /></label>
      <div className="schema-column-list">
        {Object.keys(draft.structure.columns)
          .filter(name => !important.includes(name) && name.toLowerCase().includes(filter.trim().toLowerCase()))
          .map(column)}
      </div>
    </details>
  </fieldset>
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
      <select multiple value={proposal.default_columns.filter(name => name in structure.columns)}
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
