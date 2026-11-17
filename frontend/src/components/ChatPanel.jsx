import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import Icon from './Icon.jsx'
import FluentDisplay from './FluentDisplay.jsx'
import { cellDisplay, displayAnswer, routeBadge, tableCsv, tableSummary, visibleColumns } from '../utils/demoDisplay.js'
import { dateFilterLabel } from '../hooks/useChat.js'
import { renderSafeText } from '../utils/markdown.jsx'
import { STATUS, filterApplication, providerBadge, reasonLabel, sourceTypeLabel, showResultTable, answerText, tableColumnLabel, failureCategoryLabel } from '../utils/messageState.js'

// Vision path (existing capability, kept): an attached image forces the
// non-stream /api/chat engine with image_b64; text-only stays on stream.

// How close to the bottom (px) still counts as "the user is following the
// conversation". Within this band we keep auto-scrolling; outside it we never
// move the viewport on our own.
const NEAR_BOTTOM_PX = 100
const EXECUTION_LABEL = {
  prepared: 'کوئری آماده',
  pilot: 'کوئری پایلوت',
  text2sql: 'SQL مدل',
  followup: 'پیگیری از نتیجهٔ قبلی',
  chitchat: 'پاسخ عمومی',
  general: 'پاسخ عمومی',
  scope_refusal: 'خارج از دادهٔ مجاز',
  error: 'خطا',
  understand: 'فهم درخواست',
}

function copyText(text, onDone) {
  const t = String(text || '')
  if (!t) return
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(t).then(() => onDone?.(), () => {})
    return
  }
  const ta = document.createElement('textarea')
  ta.value = t
  document.body.appendChild(ta)
  ta.select()
  try { document.execCommand('copy') } catch (_) { /* clipboard unavailable */ }
  document.body.removeChild(ta)
  onDone?.()
}

function downloadTable(table) {
  const url = URL.createObjectURL(new Blob([tableCsv(table)], { type: 'text/csv;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'crm-result.csv'
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export default function ChatPanel({
  selected, allFileCount, busy, onAsk, onStop, messages, onClear,
  providerMode, model, modelWarning, dateFilter, onOpenDetail, detailOpen, onSelectSource, ownerPilot,
  starterQuestions = [], submitSample, canStop, connection, build, schemaBuilder,
}) {
  const [question, setQuestion] = useState('')
  const [copiedId, setCopiedId] = useState(null)
  const [imagePreview, setImagePreview] = useState(null)
  const [imageB64, setImageB64] = useState(null)
  const imageInputRef = useRef(null)
  const bodyRef = useRef(null)
  const // "Sticky" = follow new content. Starts true so a fresh chat behaves as
    // before; flipped off as soon as the user scrolls away from the bottom.
    stickyRef = useRef(true)
  const [showJumpButton, setShowJumpButton] = useState(false)
  const [hasNewBelow, setHasNewBelow] = useState(false)
  const prevLenRef = useRef(0)

  const isNearBottom = useCallback(() => {
    const el = bodyRef.current
    if (!el) return true
    // scrollTop is positive-down even in RTL, so this works for both directions.
    return el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR_BOTTOM_PX
  }, [])

  const scrollToBottom = useCallback((behavior = 'smooth') => {
    const el = bodyRef.current
    if (!el) return
    // Scroll the messages container itself, never the whole window, so the
    // surrounding page/sidebar layout stays put.
    el.scrollTo({ top: el.scrollHeight, behavior })
  }, [])

  const jumpToLatest = useCallback(() => {
    stickyRef.current = true
    setShowJumpButton(false)
    setHasNewBelow(false)
    scrollToBottom('smooth')
  }, [scrollToBottom])

  // Single source of truth for sticky state: the user's own scrolling.
  const onBodyScroll = useCallback(() => {
    const near = isNearBottom()
    stickyRef.current = near
    // Only advertise the jump button when there is actually something below.
    setShowJumpButton(!near && messages.length > 0)
    if (near) setHasNewBelow(false)
  }, [isNearBottom, messages.length])

  // Follow new content ONLY while sticky. Streaming mutates `messages` on every
  // token, so this must never scroll unconditionally or it yanks the viewport
  // away from a user who is reading earlier answers.
  // useLayoutEffect runs before paint => no visible jitter while streaming.
  useLayoutEffect(() => {
    // Empty history (new chat / "پاک‌کردن گفتگو" / switching tabs to a fresh
    // session) has nothing to follow: reset to a clean sticky state.
    if (messages.length === 0) {
      stickyRef.current = true
      setShowJumpButton(false)
      setHasNewBelow(false)
      prevLenRef.current = 0
      return
    }
    const grew = messages.length > prevLenRef.current
    prevLenRef.current = messages.length
    if (!stickyRef.current) {
      if (!isNearBottom()) {
        setShowJumpButton(true)
        if (grew) setHasNewBelow(true)
      }
      return
    }
    // 'auto' during streaming: a queued 'smooth' animation per token fights
    // itself and feels laggy on long SQL tables / RAG answers.
    scrollToBottom('auto')
  }, [messages, isNearBottom, scrollToBottom])

  useEffect(() => {
    setCopiedId(null)
  }, [messages.length])

  const onPickImage = (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      setImageB64(String(reader.result).split(',')[1] || '')
      setImagePreview(reader.result)
    }
    reader.readAsDataURL(file)
    e.target.value = ''
  }

  const submit = (text, candidateId) => {
    if (modelWarning) {
      onOpenDetail('model')
      return
    }
    const q = (text ?? question).trim()
    if ((!q && !imageB64) || busy) return
    // Sending is an explicit intent to see your own message and its answer, so
    // re-arm sticky follow for this turn even if the user had scrolled up.
    stickyRef.current = true
    setShowJumpButton(false)
    setHasNewBelow(false)
    onAsk(q, {
      candidateId,
      fileIds: providerMode === 'gemini' ? [] : selected.map((file) => file.id),
      providerMode,
      model: model === 'auto' ? undefined : model,
      imageB64: providerMode === 'gemini' ? undefined : imageB64 || undefined,
      imagePreview: providerMode === 'gemini' ? undefined : imagePreview || undefined,
      dateFilter,
      // Backend streams both LOCAL and CLOUD uniformly via /api/chat/stream.
      // Image and tabular/analytics requests keep their non-stream engine.
      stream: !imageB64 && !selected.some((f) => f.kind === 'tabular'),
    })
    setQuestion('')
    setImageB64(null)
    setImagePreview(null)
  }

  useLayoutEffect(() => {
    if (!submitSample) return
    submitSample.current = submit
    return () => { submitSample.current = null }
  })

  const retry = (msg) => {
    // Retry replays the FROZEN effective input of the failed turn (stored on
    // the message at send time), never the panel's live settings — so a
    // changed filter/model cannot silently alter what is resent. The request
    // id is always fresh (generated inside ask): no duplicate turn is created
    // even on double-click (also guarded by busy + sendingRef).
    const snap = msg?.requestSnapshot
    if (!snap?.question || busy) return
    stickyRef.current = true
    setShowJumpButton(false)
    setHasNewBelow(false)
    onAsk(snap.question, {
      visibleResultId: snap.visibleResultId,
      candidateId: snap.candidateId,
      fileIds: (snap.fileIds || []).slice(),
      allFiles: snap.allFiles,
      providerMode: snap.providerMode,
      model: snap.model === 'auto' ? undefined : snap.model,
      imageB64: snap.imageB64 || undefined,
      dateFilter: snap.dateFilter,
      stream: snap.stream,
    })
  }

  const handleKeyDown = (e) => {
    // Enter = send, Shift+Enter = newline.
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      submit()
    }
  }

  const waiting = useElapsed(busy)
  const statusText = connection === 'ready' ? 'متصل' : connection === 'loading' ? 'در حال اتصال' : 'اتصال در دسترس نیست'
  const providerLabel = providerMode === 'gemini' ? 'Gemini · چت آزاد، فقط پیام جاری' : providerMode === 'local' ? 'محلی' : providerMode === 'cloud' ? 'ابری' : ({ custom: 'Custom', openai: 'OpenAI', anthropic: 'Anthropic' }[providerMode] || 'خودکار')
  const modelLabel = !model || model === 'auto' ? 'انتخاب خودکار' : model
  const fileScopeLabel = ownerPilot ? 'منابع مجاز CRM' : selected.length === 0
    ? 'بدون فایل: گفتگوی عمومی'
    : (allFileCount > 0 && selected.length === allFileCount ? 'همه فایل‌ها' : `${selected.length} فایل انتخاب شده`)

  return (
    <div className="chat-panel">
      <div className="chat-header">
        <div className="chat-title">
          <h1>گفتگو</h1>
          <div className="demo-runtime" aria-label="وضعیت اتصال، مدل و نسخه">
            <span className="demo-connection"><i className={connection === 'ready' ? 'online' : ''} />{statusText}</span>
            <button type="button" className="model-badge-btn" onClick={() => onOpenDetail('model')}
              title="تغییر مدل درخواستی"><bdi>{modelLabel}</bdi> · {providerLabel}</button>
            <span>Build <bdi>{build || '—'}</bdi></span>
          </div>
        </div>
        <div className="chat-header-actions">
          {schemaBuilder && <button type="button" className="btn btn-secondary" onClick={() => onOpenDetail('schema')}>
            <Icon name="table" size={17} /> مدیریت اسکیما
          </button>}
          <button type="button" className="btn btn-ghost" onClick={() => onOpenDetail('env')} title="اطلاعات محیط و اتصال داده">
            <Icon name="info" size={17} /> محیط
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => onOpenDetail('filters')} title="بازکردن فیلترها">
            <Icon name="calendar" size={17} /> فیلترها
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => onOpenDetail('sources')} title="بازکردن منابع">
            <Icon name="file" size={17} /> منابع
          </button>
          {messages.length > 0 && (
            <button type="button" className="link-btn" disabled={busy} onClick={onClear}>پاک‌کردن گفتگو</button>
          )}
        </div>
      </div>

      <div className="chip-row" aria-label="فیلترهای فعال">
        <button type="button" className="chip" onClick={() => onOpenDetail('filters')} title="فیلتر زمان فعال — کلیک برای تغییر">
          <Icon name="calendar" size={15} /> {dateFilterLabel(dateFilter)}
        </button>
        <span className="chip chip-static" title={selected.map((f) => f.filename).join('، ')}>
          <Icon name="file" size={15} /> {fileScopeLabel}
        </span>
        <span className="chip-hint">پیگیری، همین فیلتر را حفظ می‌کند</span>
      </div>

      <div className="chat-body-wrap">
        <div className="chat-body" ref={bodyRef} onScroll={onBodyScroll} tabIndex={0} aria-label="پیام‌ها">
          {messages.length === 0 && (
            <div className="starter">
              <span className="demo-starter-icon"><Icon name="brand" size={34} /></span>
              <div className="demo-eyebrow">دستیار CRM لوناتک</div>
              <h2 className="starter-title">سلام! امروز چه چیزی را بررسی کنیم؟</h2>
              <p className="starter-sub">سؤال خود را دربارهٔ پشتیبانی یا فروش بنویسید، یا یکی از نمونه‌ها را انتخاب کنید.</p>
              <div className="starter-grid">
                {starterQuestions.map(question => (
                  <button key={question} type="button" className="starter-card" disabled={busy}
                    onClick={() => submit(question)}><span>{question}</span><Icon name="arrow" size={18} /></button>
                ))}
              </div>
            </div>
          )}
          {messages.map((m, i) => {
            const status = m.status || (m.kind === 'error' ? STATUS.ERROR : (m.streaming ? STATUS.STREAMING : (m.pending ? STATUS.PENDING : STATUS.DONE)))
            const isLive = status === STATUS.PENDING || status === STATUS.STREAMING
            const isError = status === STATUS.ERROR || m.kind === 'error'
            const badge = providerBadge({ provider: m.provider, model: m.model })
            const route = isError ? null : routeBadge(m.meta)
            const answer = m.role === 'assistant' ? displayAnswer(answerText(m)) : { text: answerText(m), technical: [] }
            const tables = [
              ...(showResultTable(m) ? [{ table: m.table, meta: m.meta,
                title: m.table?.title === answer.text ? undefined : m.table?.title }] : []),
              ...(m.meta?.status === 'done' && m.meta?.query_executed === true
                ? (m.meta.related_tables || []).map(table => ({ table, title: table.title })) : []),
            ]
            const trace = m.meta?.trace_id || m.requestId?.slice(0, 12)
            const copy = (value, kind) => copyText(value, () => {
              const key = kind + ':' + (m.id || i)
              setCopiedId(key)
              setTimeout(() => setCopiedId(current => current === key ? null : current), 2000)
            })
            const filtApp = filterApplication(m)
            const reason = reasonLabel(m.meta?.reason)
            const requested = m.requestSnapshot
              ? `${m.requestSnapshot.providerMode || 'auto'}${m.requestSnapshot.model && m.requestSnapshot.model !== 'auto' ? ` · ${m.requestSnapshot.model}` : ''}`
              : null
            return (
            <div key={m.id || i} className={`message ${m.role}`}>
              {m.role === 'user' && m.filterSnapshot && m.filterSnapshot.key !== 'all' && (
                <span className="msg-filter"><Icon name="calendar" size={14} /> {m.filterSnapshot.label}</span>
              )}
              {m.role === 'user' && m.image && (
                <div className="image-attach sent">
                  <img src={m.image} alt="تصویر پیوست‌شدهٔ شما" />
                </div>
              )}
              {m.role === 'assistant' && <div className="demo-answer-heading">
                <span><Icon name="brand" size={18} /> دستیار CRM</span>
                {route && !isLive && <span className="demo-route" dir="auto">{route}</span>}
              </div>}
              {m.meta?.assumption && <p className="warn-note">{m.meta.assumption}</p>}
              {m.meta?.clarification_note && <p className="warn-note">{m.meta.clarification_note}</p>}
              {(!m.meta?.fluent_result || answer.text) && <div className={'bubble' + (isError ? ' bubble-error' : '')} role={isError ? 'alert' : undefined}>
                {status === STATUS.PENDING && !m.content
                  ? m.providerRetry
                    ? <span role="status">سرویس شلوغ است، در حال تلاش دوباره…</span>
                    : <TypingIndicator elapsed={waiting} isLocal={m.requestSnapshot?.providerMode === 'local'} />
                  : isError
                    ? <><Icon name="alert" /><div><strong>{['provider_temporary', 'model_timeout', 'PROJECTION_STAR', 'COLUMN_NOT_ALLOWED'].includes(m.meta?.reason)
                        ? answer.text : 'پاسخ این درخواست آماده نشد.'}</strong>
                        {m.meta?.reason === 'provider_temporary' && m.requestId &&
                          <p>کد پیگیری <bdi>{m.meta.trace_id || m.requestId}</bdi></p>}
                        <p>می‌توانید دوباره تلاش کنید یا کد پیگیری را برای بررسی کپی کنید.</p></div></>
                    : renderSafeText(answer.text)}
              </div>}
              {status === STATUS.INCOMPLETE && <div className="warn-note" role="status">
                پاسخ ناتمام است؛ برای ادامهٔ همین پاسخ «ادامه بده» بنویسید. ادامه خودکار اجرا نمی‌شود.
              </div>}
              {tables.map(({ table, title, meta }, index) =>
                <DataTable key={index} table={table} title={title} meta={meta} />)}
              {m.meta?.fluent_result && <details className="answer-reason">
                <summary>SQL اجراشده</summary>
                {m.meta.executed_sql.map((sql, index) => <pre dir="ltr" key={index}><code>{sql}</code></pre>)}
                <button type="button" className="demo-action" onClick={() => copy(m.meta.executed_sql.join('\n\n'), 'sql')}>
                  <Icon name="copy" size={16} />{copiedId === 'sql:' + (m.id || i) ? 'کپی شد' : 'کپی SQL'}
                </button>
              </details>}
              {m.meta?.record_detail && <section dir="rtl">
                <h4>عنوان</h4><p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{m.meta.record_detail.Title ?? 'ثبت نشده'}</p>
                <h4>شرح تیکت</h4><p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{m.meta.record_detail.Description ?? 'ثبت نشده'}</p>
              </section>}
              {m.meta?.fluent_result && <FluentDisplay key={m.meta.fluent_result.id} result={m.meta.fluent_result} />}
              {failureCategoryLabel(m.meta) && <div className="usage" role="status">{failureCategoryLabel(m.meta)}</div>}
              {m.role === 'assistant' && !isLive && i === messages.length - 1 && Array.isArray(m.meta?.entity_options) && (
                <div className="clarification-options" aria-label="انتخاب مشتری یا کارشناس">
                  {m.meta.entity_options.map((label, index) => (
                    <button key={index} type="button" className="btn btn-secondary btn-sm" disabled={busy}
                      onClick={() => submit(`گزینه ${index + 1}`, m.meta.candidate_options?.[index]?.id)}>{label}</button>
                  ))}
                  {m.meta.clarification_free_id && <FreeClarification key={m.meta.clarification_free_id}
                    busy={busy} onSubmit={text => submit(text, m.meta.clarification_free_id)} />}
                </div>
              )}
              {m.role === 'assistant' && !isLive && i === messages.length - 1 && m.meta?.scope_remove && (
                <div className="clarification-options">
                  <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                    onClick={() => submit(m.meta.scope_remove.label, m.meta.scope_remove.id)}>{m.meta.scope_remove.label}</button>
                </div>
              )}
              {m.role === 'assistant' && !isLive && i === messages.length - 1 && m.meta?.source_alternative && (
                <div className="clarification-options">
                  <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                    onClick={() => submit(m.meta.source_alternative.question)}>{m.meta.source_alternative.label}</button>
                </div>
              )}
              {m.role === 'assistant' && !isLive && i === messages.length - 1 && Array.isArray(m.meta?.clarification_options) && (
                <div className="clarification-options" aria-label="گزینه‌های روشن‌سازی">
                  {m.meta.clarification_options.filter(v => m.meta?.execution_path || ['مشتری','مالک','نام رکورد'].includes(v)).map((value, index) => (
                    <button key={index} type="button" className="btn btn-secondary btn-sm" disabled={busy}
                      onClick={() => submit(value)}>{value}</button>
                  ))}
                </div>
              )}
              {m.role === 'assistant' && !isLive && i === messages.length - 1 && Array.isArray(m.meta?.name_options) && (
                <div className="clarification-options" aria-label="انتخاب نام کامل مالک">
                  {m.meta.name_options.filter(v => typeof v === 'string').slice(0, 3).map(value => (
                    <button key={value} type="button" className="btn btn-secondary btn-sm" disabled={busy}
                      onClick={() => submit(value)}>{value}</button>
                  ))}
                </div>
              )}
              {status === STATUS.STREAMING && <div className="demo-wait-text" role="status">
                در حال دریافت پاسخ · {waiting} ثانیه
              </div>}
              {m.role === 'assistant' && !isLive && i === messages.length - 1 && Array.isArray(m.meta?.confirmation_options) && (
                <div className="clarification-options" aria-label="تأیید معنای مهم">
                  {m.meta.confirmation_options.filter(v => ['بله','نه'].includes(v)).map(value => <button key={value} type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => submit(value)}>{value}</button>)}
                </div>
              )}
              {status === STATUS.CANCELLED && (
                <div className="usage">تولید متوقف شد{m.content ? ' — متن ناقص بالا، پاسخ موفق نیست' : ''}</div>
              )}
              {m.progress && status === STATUS.DONE && (
                <div className="usage">{m.progress}{m.elapsedMs ? ` | ${(m.elapsedMs / 1000).toFixed(1)}s` : ''}</div>
              )}
              {m.role === 'assistant' && !isLive && (
                <div className="answer-meta">
                  {m.meta?.execution_path ? (
                    <span className="answer-model">
                      {EXECUTION_LABEL[m.meta.execution_path]}
                      {m.meta.execution_path === 'pilot' && m.meta.understanding_model
                        ? <> · فهم: <bdi>{m.meta.understanding_model}</bdi></>
                        : m.meta.executed_model && m.meta.execution_path !== 'followup'
                          ? <> · <bdi>{m.meta.executed_model}</bdi></> : null}
                    </span>
                  ) : badge && badge.type !== 'unknown' && (
                    <span
                      className={`answer-model answer-model-${badge.type}`}
                      title={requested ? `درخواستی: ${requested} — مقدار واقعی همان نشان مجاور است` : 'Provider و Model واقعی استفاده‌شده (نه صرفاً درخواستی)'}
                    >
                      {m.meta?.source_type === 'general_chat' ? `پاسخ مدل؛ بدون داده CRM · اجراشده: ${m.meta.provider_service ? `${m.meta.provider_service} · ${m.model || 'مدل نامشخص'}` : badge.text}${m.meta?.fallback_model ? ` (انتخاب ${m.meta.requested_model || requested || 'مدل'}، اجرا ${m.meta.fallback_model})` : ''}`
                        : m.meta?.response_source === 'prepared_sql' && m.meta?.query_executed
                          ? m.meta?.fallback_model
                            ? `خواندن SQL؛ تفسیر با مدل (انتخاب ${m.meta.interpreter_model || requested || 'مدل'}، اجرا ${m.meta.fallback_model}) و اجرای پارامتری`
                            : m.meta?.interpretation_attempts
                              ? `خواندن SQL؛ تفسیر درخواست با مدل ${m.meta.interpreter_provider || ''} · ${m.meta.interpreter_model || ''} و اجرای پارامتری`
                              : m.meta?.conversation_agent && Number(m.meta?.llm_calls)>0
                                ? 'خواندن SQL؛ تفسیر مکالمه با مدل و اجرای ابزار پارامتری'
                                : 'خواندن SQL؛ مسیر آماده بدون فراخوانی مدل'
                        : Number(m.meta?.llm_calls) > 0 && !m.meta?.query_executed && badge.type === 'system'
                          ? m.meta?.status === 'generation_failed' ? 'تفسیر درخواست با مدل ناموفق بود'
                            : m.meta?.status === 'execution_failed' ? 'اجرای SQL ناموفق بود؛ ابهام معنایی نیست'
                            : m.meta?.status === 'permission_denied' ? 'مجوز خواندن این داده معتبر نیست'
                            : m.meta?.status === 'unsupported' ? 'تفسیر درخواست با مدل؛ درخواست پشتیبانی نمی‌شود'
                              : 'تفسیر درخواست با مدل؛ نیاز به روشن‌سازی'
                        : m.meta?.source_type === 'sql_agent' && m.meta?.query_executed ? `خواندن داده CRM با SQL مدل · ${badge.text}` : badge.text}
                    </span>
                  )}
                  {m.filterSnapshot && m.filterSnapshot.key !== 'all' && filtApp.state === 'applied' && (
                    <span className="answer-filter" title="snapshot فیلتر زمان ارسال این پیام (مستقل از تنظیم فعلی پنل)">
                      <Icon name="calendar" size={14} /> {m.filterSnapshot.label}
                    </span>
                  )}
                  {filtApp.state === 'applied' && (
                    <span className={`answer-range filter-${filtApp.state}`} title="وضعیت اعمال فیلتر طبق گزارش سرور؛ حدس UI نیست">
                      {filtApp.text}
                    </span>
                  )}
                  {!isError && !m.meta?.fluent_result && answer.text && <button type="button" className="demo-action" onClick={() => copy(answer.text, 'answer')}>
                    <Icon name={copiedId === 'answer:' + (m.id || i) ? 'check' : 'copy'} size={16} />
                    {copiedId === 'answer:' + (m.id || i) ? 'کپی شد' : 'کپی پاسخ'}
                  </button>}
                  <details
                    className={`answer-reason ${reason ? (reason.known ? '' : 'unknown') : 'answer-tech-details'}`}
                  >
                    <summary>جزئیات فنی پاسخ</summary>
                    <div className="tech-details-body">
                      {m.meta?.corrected_question && (
                        <div>سؤال اصلاح‌شده · {m.meta.corrected_question}</div>
                      )}
                      {reason && (
                        <div>{reason.known && <span>{reason.text} · </span>}<code className="ltr">{reason.code}</code></div>
                      )}
                      <div className="demo-trace"><span className="usage" data-testid="trace-id">کد پیگیری: <bdi>{trace || '—'}</bdi></span>
                        {trace && <button type="button" className="demo-action" onClick={() => copy(trace, 'trace')}>
                          <Icon name="copy" size={16} /> {copiedId === 'trace:' + (m.id || i) ? 'کپی شد' : 'کپی کد پیگیری'}
                        </button>}</div>
                      {answer.technical.length > 0 && <ul>{answer.technical.map(item => <li key={item}><bdi>{item}</bdi></li>)}</ul>}
                      {m.generation && <div className="usage gen-stats">
                        Generated {m.generation.tokens ?? '-'} tokens | {m.generation.tokens_per_sec ?? '-'} tok/s | {m.generation.duration_s ?? '-'}s
                      </div>}
                      {m.genTokens > 0 && <div className="usage">قطعه‌های دریافت‌شده: {m.genTokens}</div>}
                      <div><span className="usage" data-testid="response-runtime">نسخه: <span dir="ltr">{m.meta?.runtime_build_id || 'احرازنشده'}</span> · پورت: {m.meta?.service_port || 'احرازنشده'}</span></div>
                      {requested && badge.type === 'model' && requested !== badge.text && (
                        <div>
                          <span className="answer-requested" title="Provider/Model درخواستی این پیام (مقدار واقعی همان نشان مجاور است)">
                            {m.meta?.source_type === 'general_chat' ? 'نقش مدل — انتخاب بخش SQL: ' : 'درخواستی: '}{requested}
                          </span>
                        </div>
                      )}
                      {m.usage && (
                        <div className="usage">
                          In: {m.usage.input_tokens ?? '-'} | Out: {m.usage.output_tokens ?? '-'} | Total: {m.usage.total_tokens ?? '-'}
                          {m.usage.reasoning_tokens != null ? ' | Reasoning: ' + m.usage.reasoning_tokens : ''}
                          {m.cost ? ' | ' + m.cost : ''}
                        </div>
                      )}
                    </div>
                  </details>
                  {!m.meta?.fluent_result && Array.isArray(m.meta?.executed_sql) && m.meta.executed_sql.length > 0 && (
                    <details className="answer-reason">
                      <summary>SQL اجراشده</summary>
                      {m.meta.executed_sql.map((sql, index) => <pre dir="ltr" key={index}><code>{sql}</code></pre>)}
                    </details>
                  )}
                </div>
              )}
              {m.retrievedCount > 0 && (
                <div className="usage">بخش‌های بازیابی‌شده: {m.retrievedCount}</div>
              )}
              {status === STATUS.DONE && m.retrievedCount === 0 && filtApp.state === 'applied' && (
                <div className="usage">بازیابی: ۰ نتیجه در بازهٔ مؤثر سرور — در صورت نیاز بازه را تغییر دهید</div>
              )}
              {isError && (
                <div className="error-box" role="alert">
                  <div className="error-actions">
                    <button type="button" className="btn btn-primary"
                      disabled={busy || !m.requestSnapshot?.question || (m.meta?.reason === 'provider_temporary' && i !== messages.length - 1)}
                      onClick={() => retry(m)}>
                      <Icon name="refresh" size={17} /> تلاش دوباره
                    </button>
                    {m.requestId && (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => copy(m.requestId, 'request')}
                        title="کپی شناسهٔ پیگیری"
                      >
                        <Icon name="copy" size={17} /> {copiedId === 'request:' + (m.id || i) ? 'کپی شد' : 'کپی شناسهٔ پیگیری'}
                      </button>
                    )}
                  </div>
                  <details className="tech-details">
                    <summary>جزئیات فنی</summary>
                    <div className="tech-details-body">
                      {m.errorStatus && <div><strong>Status:</strong> <span className="ltr">{String(m.errorStatus)}</span></div>}
                      {m.requestId && <div><strong>Request ID:</strong> <span className="ltr">{m.requestId}</span></div>}
                      <div><strong>متن خام خطا:</strong> <pre className="ltr">{m.content || '-'}</pre></div>
                    </div>
                  </details>
                </div>
              )}
              {m.sources && m.sources.length > 0 && (
                <div className="sources">
                  <p className="sources-title">منابع این پاسخ ({m.sources.length}) — برای جزئیات کلیک کنید:</p>
                  <div className="source-list">
                    {m.sources.map((s, j) => {
                      // No table/database names in the public UI: the chip shows
                      // only the server-declared source type plus the business
                      // record id (or filename for files).
                      const isFile = !s.record_id && (s.filename || s.metadata?.filename)
                      const kind = sourceTypeLabel(isFile ? 'file' : (s.type || (s.record_id ? 'sql' : '')))
                      const icon = isFile ? 'file' : 'table'
                      const ref = isFile
                        ? `${s.filename || s.metadata?.filename || 'فایل'}${s.page ? ` · ص ${s.page}` : ''}`
                        : s.record_id && !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(s.record_id) ? s.record_id : ''
                      return (
                      <button
                        key={j}
                        type="button"
                        className="source-chip"
                        onClick={() => onSelectSource(s, j)}
                        title="نمایش جزئیات این منبع"
                      >
                        <Icon name={icon} size={16} /> {kind.text}{ref ? ` · ${ref}` : ''}
                      </button>
                      )
                    })}
                  </div>
                </div>
              )}
            </div>
            )
          })}
        </div>
        {showJumpButton && (
          <button
            type="button"
            className="jump-latest-btn"
            onClick={jumpToLatest}
            title="رفتن به آخرین پیام"
          >
            <Icon name="down" size={16} /> رفتن به آخرین پیام{hasNewBelow ? ' · پیام جدید' : ''}
          </button>
        )}
      </div>

      {imagePreview && (
        <div className="image-attach">
          <img src={imagePreview} alt="تصویر پیوست‌شده" />
          <button type="button" className="link-btn" onClick={() => { setImagePreview(null); setImageB64(null) }}>حذف تصویر</button>
        </div>
      )}

      {modelWarning && (
        <div className="model-warning-inline" role="alert">
          <span><Icon name="alert" size={17} /> {modelWarning}</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onOpenDetail('model')}>
            انتخاب مدل دیگر
          </button>
        </div>
      )}

      <div className="chat-input">
        <button type="button" className="icon-btn attach-btn" onClick={() => imageInputRef.current?.click()} disabled={busy || ownerPilot} title={ownerPilot ? 'تصویر و اسناد خارج از این پایلوت‌اند' : 'پیوست تصویر (مدل بینایی)'} aria-label="پیوست تصویر"><Icon name="image" /></button>
        <input ref={imageInputRef} type="file" accept="image/*" hidden onChange={onPickImage} aria-label="پیوست تصویر" />
        <textarea
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={handleKeyDown}
          rows={1}
          placeholder={selected.length ? 'سؤال خود را درباره فایل‌های انتخاب‌شده بنویسید… (Enter ارسال • Shift+Enter خط جدید)' : 'سؤال خود را بنویسید… (Enter ارسال • Shift+Enter خط جدید)'}
          disabled={busy}
          aria-label="متن سؤال"
        />
        {busy ? (
          canStop ? <button type="button" className="send-btn" onClick={onStop} aria-label="توقف پاسخ" title="توقف پاسخ">
            <Icon name="stop" />
          </button> : <span className="demo-send-wait" role="status" aria-label="در حال دریافت پاسخ"><span /></span>
        ) : (
          <button
            type="button"
            className="send-btn"
            onClick={() => submit()}
            disabled={(!question.trim() && !imageB64) || !!modelWarning}
            title={modelWarning ? 'ابتدا مدل معتبری انتخاب کنید' : 'ارسال'} aria-label="ارسال"
          >
            <Icon name="send" size={23} />
          </button>
        )}
      </div>
      {detailOpen && <span className="sr-only">پنل جزئیات باز است</span>}
    </div>
  )
}

function FreeClarification({ busy, onSubmit }) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  if (!open) return <button type="button" className="btn btn-secondary btn-sm"
    onClick={() => setOpen(true)} disabled={busy}>چیز دیگری…</button>
  return <form onSubmit={event => {
    event.preventDefault()
    if (text.trim() && !busy) onSubmit(text.trim())
  }}>
    <label>منظورتان را بنویسید
      <input autoFocus value={text} onChange={event => setText(event.target.value)} maxLength={500} />
    </label>
    <button type="submit" className="btn btn-secondary btn-sm" disabled={busy || !text.trim()}>ارسال توضیح</button>
  </form>
}

function useElapsed(busy) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    setSeconds(0)
    if (!busy) return
    const start = performance.now()
    const timer = setInterval(() => setSeconds(Math.floor((performance.now() - start) / 1000)), 250)
    return () => clearInterval(timer)
  }, [busy])
  return seconds
}

function TypingIndicator({ isLocal, elapsed }) {
  return (
    <span className="typing-indicator-wrap" role="status">
      <span className="typing-indicator" aria-hidden="true"><span /><span /><span /></span>
      <span>{isLocal ? 'مدل محلی در حال پردازش است' : 'در حال آماده‌سازی پاسخ'} · {elapsed} ثانیه</span>
    </span>
  )
}

function DataTable({ table, title, meta }) {
  const rows = table.rows || []
  const columns = visibleColumns(table)
  const internalColumns = (table.columns || []).filter(column => !columns.includes(column))
  const details = rows.flatMap((row, index) => {
    const fields = [
      ...internalColumns.filter(column => row[column] != null).map(column => [column, row[column]]),
      ...columns.map(column => [column, cellDisplay(table, column, row[column], row).code])
        .filter(([, code]) => code != null),
    ]
    return fields.length ? [{ index, fields }] : []
  })
  return (
    <section className="demo-result">
      {columns.length > 0 && <>
        <div className="demo-result-head"><strong><Icon name="table" size={18} /> {title || 'نتیجهٔ پرس‌وجو'}</strong></div>
        <div className="data-table-wrap" tabIndex={0} aria-label="جدول نتایج">
          <table className="data-table">
            <thead><tr>{columns.map(column => <th key={column} scope="col">{tableColumnLabel(table, column)}</th>)}</tr></thead>
            <tbody>{rows.map((row, index) => (
              <tr key={index}>{columns.map(column => (
                <td key={column}><ResultCell cell={cellDisplay(table, column, row[column], row)} /></td>
              ))}</tr>
            ))}</tbody>
          </table>
        </div>
        <div className="demo-result-foot">
          <span>{tableSummary(table, meta)}</span>
          <button type="button" className="demo-action" disabled={!rows.length} onClick={() => downloadTable(table)}>
            <Icon name="download" size={17} /> خروجی CSV
          </button>
        </div>
      </>}
      {(table.display_notes || []).map((note, index) => <p className="detail-note" key={index}>{note}</p>)}
      {table.footnote && <p className="table-footnote" dir="auto">{table.footnote}</p>}
      {details.length > 0 && <details className="tech-details demo-table-details">
        <summary>جزئیات فنی جدول</summary>
        <ol>{details.map(({ index, fields }) => <li key={index} value={index + 1}>
          {fields.map(([column, value]) => <div key={column}>{tableColumnLabel(table, column)} · <bdi>{String(value)}</bdi></div>)}
        </li>)}</ol>
      </details>}
    </section>
  )
}

function ResultCell({ cell: { text, status, amount } }) {
  if (status) return <span className={'demo-status-chip ' + status} dir="auto">{text}</span>
  if (text.length > 160) return <details className="cell-detail" dir="auto">
    <summary>{text.slice(0, 160)}… — متن کامل</summary><div>{text}</div>
  </details>
  return <span className={amount ? 'cell demo-amount' : 'cell'} dir="auto">{text}</span>
}
