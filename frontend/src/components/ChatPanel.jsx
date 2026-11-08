import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { dateFilterLabel } from '../hooks/useChat.js'
import { renderSafeText } from '../utils/markdown.jsx'
import { STATUS, filterApplication, providerBadge, reasonLabel, sourceTypeLabel, showResultTable, answerText, resultRowSummary, tableColumnLabel, tableCellText, failureCategoryLabel } from '../utils/messageState.js'

// Vision path (existing capability, kept): an attached image forces the
// non-stream /api/chat engine with image_b64; text-only stays on stream.

// How close to the bottom (px) still counts as "the user is following the
// conversation". Within this band we keep auto-scrolling; outside it we never
// move the viewport on our own.
const NEAR_BOTTOM_PX = 100

const STARTERS = [
  'آخرین تیکت‌های ثبت‌شده را نشان بده',
  'این ماه چند تیکت ثبت شده؟',
  'بیشترین مبلغ فاکتور امسال برای کدام مشتری بوده؟',
  'سفارش‌های امسال چندتاست؟',
  'تعداد فرصت‌های باز چقدر است؟',
]

function copyText(text, onDone) {
  const t = String(text || '')
  if (!t) return
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(t).then(() => onDone?.(), () => onDone?.())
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

function extractErrorMessage(content) {
  if (!content) return 'خطایی در پردازش درخواست رخ داد.'
  const match = String(content).match(/Error:\s*([\s\S]+)$/)
  if (match && match[1]) {
    return match[1].trim()
  }
  return content
}

export default function ChatPanel({
  selected, allFileCount, busy, onAsk, onStop, messages, onClear,
  providerMode, model, onModelChange, modelWarning, dateFilter, onOpenDetail, detailOpen, onSelectSource, ownerPilot, starterQuestions,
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

  const submit = (text) => {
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
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      submit()
    }
  }

  const providerLabel = providerMode === 'gemini' ? 'Gemini · چت آزاد، فقط پیام جاری' : providerMode === 'local' ? 'محلی' : providerMode === 'cloud' ? 'ابری' : ({ custom: 'Custom', openai: 'OpenAI', anthropic: 'Anthropic' }[providerMode] || 'خودکار')
  const modelLabel = !model || model === 'auto' ? 'انتخاب خودکار' : model
  const fileScopeLabel = ownerPilot ? 'منابع مجاز CRM' : selected.length === 0
    ? 'بدون فایل: گفتگوی عمومی'
    : (allFileCount > 0 && selected.length === allFileCount ? 'همه فایل‌ها' : `${selected.length} فایل انتخاب شده`)

  return (
    <div className="chat-panel">
      <div className="chat-header">
        <div className="chat-title">
          <h2>گفت‌وگو</h2>
          <button
            type="button"
            className="model-badge-btn"
            onClick={() => onOpenDetail('model')}
            title="تغییر Provider و Model درخواستی"
          >
            <span className="model-badge">
              {providerLabel} · {modelLabel}
            </span>
          </button>
        </div>
        <div className="chat-header-actions">
          <button type="button" className="btn btn-ghost" onClick={() => onOpenDetail('env')} title="اطلاعات محیط و اتصال داده">
            🖥 محیط
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => onOpenDetail('filters')} title="بازکردن فیلترها">
            🗓 فیلترها
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => onOpenDetail('sources')} title="بازکردن منابع">
            📎 منابع
          </button>
          {messages.length > 0 && (
            <button type="button" className="link-btn" onClick={onClear}>پاک‌کردن گفتگو</button>
          )}
        </div>
      </div>

      <div className="chip-row" aria-label="فیلترهای فعال">
        <button type="button" className="chip" onClick={() => onOpenDetail('filters')} title="فیلتر زمان فعال — کلیک برای تغییر">
          🗓 {dateFilterLabel(dateFilter)}
        </button>
        <span className="chip chip-static" title={selected.map((f) => f.filename).join('، ')}>
          📁 {fileScopeLabel}
        </span>
        <span className="chip-hint">پیگیری، همین فیلتر را حفظ می‌کند</span>
      </div>

      <div className="chat-body-wrap">
        <div className="chat-body" ref={bodyRef} onScroll={onBodyScroll} tabIndex={0} aria-label="پیام‌ها">
          {messages.length === 0 && (
            <div className="starter">
              <h3 className="starter-title">از کجا شروع کنم؟</h3>
              <p className="starter-sub">سؤال‌های واقعی زیر مستقیم به داده‌های CRM وصل‌اند:</p>
              <div className="starter-grid">
                {(starterQuestions || STARTERS).map((s) => (
                  <button
                    key={s}
                    type="button"
                    className="starter-card"
                    disabled={busy}
                    onClick={() => submit(s)}
                  >
                    {s}
                  </button>
                ))}
              </div>
              <p className="starter-note">
                فیلتر فعال: <strong>{dateFilterLabel(dateFilter)}</strong> ·
                فایل انتخابی: <strong>{fileScopeLabel}</strong>
              </p>
            </div>
          )}
          {messages.map((m, i) => {
            const status = m.status || (m.kind === 'error' ? STATUS.ERROR : (m.streaming ? STATUS.STREAMING : (m.pending ? STATUS.PENDING : STATUS.DONE)))
            const isLive = status === STATUS.PENDING || status === STATUS.STREAMING
            const isError = status === STATUS.ERROR || m.kind === 'error'
            const badge = providerBadge({ provider: m.provider, model: m.model })
            const filtApp = filterApplication(m)
            const reason = reasonLabel(m.meta?.reason)
            const requested = m.requestSnapshot
              ? `${m.requestSnapshot.providerMode || 'auto'}${m.requestSnapshot.model && m.requestSnapshot.model !== 'auto' ? ` · ${m.requestSnapshot.model}` : ''}`
              : null
            return (
            <div key={m.id || i} className={`message ${m.role}`}>
              {m.role === 'user' && m.filterSnapshot && m.filterSnapshot.key !== 'all' && (
                <span className="msg-filter">🗓 {m.filterSnapshot.label}</span>
              )}
              {m.role === 'user' && m.image && (
                <div className="image-attach sent">
                  <img src={m.image} alt="تصویر پیوست‌شدهٔ شما" />
                </div>
              )}
              <div className="bubble">
                {status === STATUS.PENDING && !m.content
                  ? <TypingIndicator isLocal={Boolean(m.requestSnapshot?.providerMode === "local" || m.requestSnapshot?.model?.toLowerCase().includes("qwen") || m.meta?.provider === "local")} />
                  : isError
                    ? renderSafeText(extractErrorMessage(m.content || ''))
                    : renderSafeText(answerText(m))}
              </div>
              {status === STATUS.INCOMPLETE && <div className="warn-note" role="status">
                پاسخ ناتمام است؛ برای ادامهٔ همین پاسخ «ادامه بده» بنویسید. ادامه خودکار اجرا نمی‌شود.
              </div>}
              {showResultTable(m) && <DataTable table={m.table} />}
              {m.meta?.status === 'done' && m.meta?.query_executed === true && (m.meta?.related_tables || []).map((table, index) => (
                <div key={`${table.entity}-${index}`}>
                  <p>{table.title}{table.truncated ? ' — نتیجه محدود شده است' : table.limit_reached ? ' — به سقف رسید؛ کامل‌بودن احراز نشده' : ''}</p>
                  <DataTable table={table} />
                </div>
              ))}
              {resultRowSummary(m) && <div className="usage">{resultRowSummary(m)}</div>}
              {failureCategoryLabel(m.meta) && <div className="usage" role="status">{failureCategoryLabel(m.meta)}</div>}
              {m.role === 'assistant' && !isLive && i === messages.length - 1 && Array.isArray(m.meta?.clarification_options) && (
                <div className="clarification-options" aria-label="انتخاب نقش نام">
                  {m.meta.clarification_options.filter(v => ['مشتری','مالک','نام رکورد'].includes(v)).map(value => (
                    <button key={value} type="button" className="btn btn-secondary btn-sm" disabled={busy}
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
              {status === STATUS.STREAMING && (
                <div className="usage streaming-status">Generating{m.genTokens ? `... ${m.genTokens} tokens` : '...'}</div>
              )}
              {m.heartbeat && (status === STATUS.PENDING || status === STATUS.STREAMING) && (
                <div className="usage heartbeat-status" dir="auto" style={{ fontSize: '12px', color: '#64748b', marginTop: '4px' }}>
                  در حال پردازش با مدل {m.heartbeat.model} ({m.heartbeat.elapsedSeconds} ثانیه)…
                </div>
              )}
              {m.role === 'assistant' && !isLive && i === messages.length - 1 && Array.isArray(m.meta?.confirmation_options) && (
                <div className="clarification-options" aria-label="تأیید معنای مهم">
                  {m.meta.confirmation_options.filter(v => ['بله','نه'].includes(v)).map(value => <button key={value} type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => submit(value)}>{value}</button>)}
                </div>
              )}
              {status === STATUS.CANCELLED && (
                <div className="usage">تولید متوقف شد{m.content ? ' — متن ناقص بالا، پاسخ موفق نیست' : ''}</div>
              )}
              {m.generation && status === STATUS.DONE && (
                <div className="usage gen-stats">
                  Generated {m.generation.tokens ?? '-'} tokens | {m.generation.tokens_per_sec ?? '-'} tok/s | {m.generation.duration_s ?? '-'}s
                </div>
              )}
              {m.progress && status === STATUS.DONE && (
                <div className="usage">{m.progress}{m.elapsedMs ? ` | ${(m.elapsedMs / 1000).toFixed(1)}s` : ''}</div>
              )}
              {m.role === 'assistant' && !isLive && (
                <div className="answer-meta">
                  {badge && badge.type !== 'unknown' && (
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
                      🗓 {m.filterSnapshot.label}
                    </span>
                  )}
                  {filtApp.state === 'applied' && (
                    <span className={`answer-range filter-${filtApp.state}`} title="وضعیت اعمال فیلتر طبق گزارش سرور؛ حدس UI نیست">
                      {filtApp.text}
                    </span>
                  )}
                  <details
                    className={`answer-reason ${reason ? (reason.known ? '' : 'unknown') : 'answer-tech-details'}`}
                  >
                    <summary>جزئیات فنی پاسخ</summary>
                    <div className="tech-details-body">
                      {reason && (
                        <div>{reason.known && <span>{reason.text} · </span>}<code className="ltr">{reason.code}</code></div>
                      )}
                      <div><span className="usage" data-testid="trace-id">کد پیگیری: <span dir="ltr">{m.meta?.trace_id || m.requestId?.slice(0, 12) || '—'}</span></span></div>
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
                          {m.usage.reasoning_tokens != null ? ` | Reasoning: ${m.usage.reasoning_tokens}` : ''}
                          {m.cost ? ` | ${m.cost}` : ''}
                        </div>
                      )}
                    </div>
                  </details>
                </div>
              )}
              {m.usage && (
                <div className="usage">
                  In: {m.usage.input_tokens ?? '-'} | Out: {m.usage.output_tokens ?? '-'} | Total: {m.usage.total_tokens ?? '-'}
                  {m.usage.reasoning_tokens != null ? ` | Reasoning: ${m.usage.reasoning_tokens}` : ''}
                  {m.cost ? ` | ${m.cost}` : ''}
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
                    <button type="button" className="btn btn-primary" disabled={busy} onClick={() => retry(m)}>
                      تلاش مجدد
                    </button>
                    {m.requestId && (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => copyText(m.requestId, () => { setCopiedId(m.id); setTimeout(() => setCopiedId(null), 2000) })}
                        title="کپی شناسهٔ پیگیری"
                      >
                        {copiedId === m.id ? 'کپی شد ✓' : 'کپی شناسهٔ پیگیری'}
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
                      const icon = isFile ? '📄' : '🗄'
                      const ref = isFile
                        ? `${s.filename || s.metadata?.filename || 'فایل'}${s.page ? ` · ص ${s.page}` : ''}`
                        : `${s.record_id ? `${s.record_id}` : ''}`
                      return (
                      <button
                        key={j}
                        type="button"
                        className="source-chip"
                        onClick={() => onSelectSource(s, j)}
                        title="نمایش جزئیات این منبع"
                      >
                        {icon} {kind.text}{ref ? ` · ${ref}` : ''}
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
            ↓ رفتن به آخرین پیام{hasNewBelow ? ' · پیام جدید' : ''}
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
          <span>⚠️ {modelWarning}</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onOpenDetail('model')}>
            انتخاب مدل دیگر
          </button>
        </div>
      )}

      <div className="chat-input">
        <button type="button" className="icon-btn attach-btn" onClick={() => imageInputRef.current?.click()} disabled={busy || ownerPilot} title={ownerPilot ? 'تصویر و اسناد خارج از این پایلوت‌اند' : 'پیوست تصویر (مدل بینایی)'}>🖼</button>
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
          <button type="button" className="send-btn" onClick={onStop}>توقف</button>
        ) : (
          <button
            type="button"
            className="send-btn"
            onClick={() => submit()}
            disabled={(!question.trim() && !imageB64) || !!modelWarning}
            title={modelWarning ? 'ابتدا مدل معتبری انتخاب کنید' : 'ارسال'}
          >
            ارسال
          </button>
        )}
      </div>
      {detailOpen && <span className="sr-only">پنل جزئیات باز است</span>}
    </div>
  )
}

function TypingIndicator({ isLocal = false }) {
  return (
    <span className="typing-indicator-wrap">
      <span className="typing-indicator"><span></span><span></span><span></span></span>
      {isLocal && (
        <span className="local-processing-hint" style={{ marginRight: '8px', fontSize: '0.85em', color: 'var(--text-muted, #888)' }}>
          در حال پردازش با مدل محلی، ممکن است چند دقیقه طول بکشد
        </span>
      )}
    </span>
  )
}

function DataTable({ table }) {
  const allColumns = table?.columns || []
  const rows = table?.rows || []
  const isInternal = (c) => {
    const l = c.toLowerCase()
    if (l === 'ticketnumber' || l === 'invoicenumber' || l === 'ordernumber' || l === 'quotenumber') return false
    return l.endsWith('id') || l === 'objecttypecode' || l === 'customeridtype'
  }
  const columns = allColumns.length > 1 && allColumns.some(c => !isInternal(c)) ? allColumns.filter(c => !isInternal(c)) : allColumns
  if (!columns.length) return null
  return (
    <div className="data-table-wrap" tabIndex={0} aria-label="جدول نتایج">
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{tableColumnLabel(table, c)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {columns.map((c) => (
                <td key={c}><ResultCell table={table} column={c} value={row[c]} /></td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {(table.display_notes || []).map((note,i) => <p className="detail-note" key={i}>{note}</p>)}
      {table.footnote && <div className="table-footnote" dir="auto" style={{ marginTop: '6px', fontSize: '13px', color: '#64748b' }}>{table.footnote}</div>}
    </div>
  )
}

function ResultCell({ table, column, value }) {
  const text = value === null ? 'ثبت نشده' : tableCellText(table, column, value)
  if (typeof value === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)) {
    return <details className="cell-detail" dir="auto"><summary>شناسهٔ داخلی</summary><code>{text}</code></details>
  }
  if (text.length > 160) return <details className="cell-detail" dir="auto">
    <summary>{text.slice(0, 160)}… — متن کامل</summary>
    <div>{text}</div>
  </details>
  return <span className="cell" dir="auto">{text}</span>
}
