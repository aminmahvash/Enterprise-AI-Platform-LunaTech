import { useState } from 'react'
import Icon from './Icon.jsx'
import { conversationUsage, formatTehranTime } from '../utils/demoDisplay.js'

const number = new Intl.NumberFormat('fa-IR', { maximumFractionDigits: 1 })

function Section({ id, icon, title, expanded, onToggle, children }) {
  return <section className="demo-nav-section">
    <button type="button" className="demo-nav-button" aria-expanded={expanded} aria-controls={'nav-' + id} onClick={onToggle}>
      <Icon name={icon} size={18} /><span>{title}</span><Icon name="chevron" size={15} />
    </button>
    <div id={'nav-' + id} className="demo-nav-content" hidden={!expanded}>{expanded && children}</div>
  </section>
}

function Flow() {
  const steps = [
    ['پرسش', 'سؤال را وارد می‌کنید'],
    ['تشخیص منظور', 'مدل درخواست را تفسیر می‌کند'],
    ['اعتبارسنجی طرح', 'کد، مجوز و جدول مجاز را می‌سنجد'],
    ['اجرای SQL', 'فقط‌خواندنی و پارامتری'],
    ['نتیجهٔ پایگاه داده', 'رکوردها مستقیم از CRM می‌آیند'],
  ]
  return <>
    <svg className="demo-flow" viewBox="0 0 234 291" role="img" aria-label="مسیر پرسش، تشخیص مدل، اعتبارسنجی، کوئری پارامتری و نتیجهٔ مستقیم">
      {steps.map(([title, description], index) => (
        <g key={title} transform={'translate(0 ' + (index * 60) + ')'}>
          <rect x="1" y="1" width="232" height="48" rx="9" />
          <circle cx="211" cy="24" r="12" />
          <text x="211" y="28" className="flow-step" textAnchor="middle">{number.format(index + 1)}</text>
          <text x="192" y="21" className="flow-title" direction="rtl">{title}</text>
          <text x="192" y="37" className="flow-description" direction="rtl">{description}</text>
          {index < steps.length - 1 && <path d="M117 50v8m-3-3 3 3 3-3" fill="none" stroke="currentColor" strokeWidth="1.5" />}
        </g>
      ))}
    </svg>
    <p>اعداد و جدول‌ها را LLM نمی‌سازد؛ مستقیم از SQL می‌آیند. LLM فقط توضیح و پیشنهاد می‌دهد.</p>
    <div className="demo-flow-general">سؤال عمومی <Icon name="arrow" size={15} /> پاسخ مدل بدون داده CRM</div>
  </>
}

function Usage({ messages, today }) {
  const [range, setRange] = useState('conversation')
  const data = range === 'conversation' ? conversationUsage(messages) : today
  const metric = value => value == null ? '—' : number.format(value)
  return <>
    <div className="demo-range" aria-label="بازهٔ مصرف">
      <button type="button" aria-pressed={range === 'conversation'} onClick={() => setRange('conversation')}>این گفتگو</button>
      <button type="button" aria-pressed={range === 'today'} onClick={() => setRange('today')}>امروز</button>
    </div>
    <p>{range === 'today' ? 'بر پایهٔ لاگ‌های موجود امروز به وقت تهران؛ پوشش توکن ممکن است ناقص باشد.' : 'بر پایهٔ پاسخ‌های دریافت‌شده در همین گفتگو.'}</p>
    {data == null ? <p>لاگ مصرف در دسترس نیست.</p>
      : data.length === 0 ? <p>مصرف قابل انتسابی ثبت نشده است.</p>
        : data.map(entry => (
          <div className="demo-usage-card" key={entry.provider + ':' + entry.model}>
            <strong dir="ltr">{entry.model}</strong>
            <small>{['local', 'ollama'].includes(entry.provider.toLowerCase()) ? 'لوکال، بدون هزینه' : 'ابری'}</small>
            <dl>
              <dt>درخواست</dt><dd>{metric(entry.requests)}</dd>
              <dt>توکن ورودی</dt><dd>{metric(entry.input_tokens)}</dd>
              <dt>توکن خروجی</dt><dd>{metric(entry.output_tokens)}</dd>
              <dt>مجموع توکن</dt><dd>{metric(entry.total_tokens)}</dd>
              <dt>میانگین پاسخ</dt><dd>{entry.timings ? metric(entry.elapsed_ms / entry.timings / 1000) + ' ثانیه' : '—'}</dd>
            </dl>
            {entry.usage_samples < entry.requests && <small>پوشش توکن: {metric(entry.usage_samples)} از {metric(entry.requests)} درخواست</small>}
          </div>
        ))}
  </>
}

function Knowledge({ status }) {
  return <>
    <div className="demo-kb-action"><button type="button" disabled>ساخت پایگاه دانش</button><small>یک‌بار همهٔ رکوردها را امبد می‌کند.</small></div>
    <div className="demo-kb-action"><button type="button" disabled>به‌روزرسانی پایگاه دانش</button><small>رکوردهای جدید یا امبدنشده را اضافه می‌کند.</small></div>
    <p>در این نسخه فعال نیست</p>
    <dl className="demo-kb-stats">
      <dt>امبدشده</dt><dd>{status?.embedded ?? '—'}</dd>
      <dt>باقی‌مانده</dt><dd>{status?.remaining ?? '—'}</dd>
      <dt>آخرین اجرا</dt><dd>{formatTehranTime(status?.last_run_at) ?? '—'}</dd>
    </dl>
    <div className="demo-kb-track" role="progressbar" aria-label="پیشرفت پایگاه دانش" aria-valuetext="در دسترس نیست" />
  </>
}

export default function AppSidebar({
  catalogAdmin, schemaBuilder, collapsed, onToggleCollapse, sessions = [], activeSessionId, onNewChat,
  onSwitchChat, onDeleteChat, onOpenDetail, onSample, busy, modelPanel, modelLabel,
  groups = [], info, messages = [], openSection, onSectionChange,
}) {
  const section = (id, icon, title, children) => <Section id={id} icon={icon} title={title}
    expanded={openSection === id} onToggle={() => onSectionChange?.(openSection === id ? null : id)}>{children}</Section>
  return (
    <aside className={'app-sidebar ' + (collapsed ? 'collapsed' : '')} aria-label="نوار کناری">
      <div className="sidebar-top">
        {!collapsed && <div className="demo-brand"><span className="demo-brand-icon"><Icon name="brand" /></span>
          <div><strong>دستیار CRM</strong><small>لوناتک · پایلوت Dynamics</small></div></div>}
        <button type="button" className="sidebar-toggle" onClick={onToggleCollapse} aria-expanded={!collapsed}
          aria-label={collapsed ? 'باز کردن نوار کناری' : 'جمع کردن نوار کناری'}>
          <Icon name="panel" />
        </button>
      </div>

      {!collapsed && <>
        <button type="button" className="new-chat-full" disabled={busy} onClick={onNewChat}><Icon name="plus" size={18} /> گفتگوی جدید</button>
        <div className="demo-sidebar-label">گفتگو</div>
        {sessions.length ? <ul className="history-list">
          {sessions.map(session => <li key={session.id} className={'history-item ' + (session.id === activeSessionId ? 'active' : '')}>
            <button type="button" className="history-btn" disabled={busy} onClick={() => onSwitchChat(session.id)}
              aria-current={session.id === activeSessionId ? 'true' : undefined}>{session.title}</button>
            <button type="button" className="icon-btn" disabled={busy} onClick={() => onDeleteChat(session.id)}
              aria-label={'حذف ' + session.title}><Icon name="close" size={15} /></button>
          </li>)}
        </ul> : <p className="demo-sidebar-note">گفتگو پس از دریافت شناسهٔ نشست در این فهرست می‌آید.</p>}

        <div className="demo-sidebar-label">راهنمای پایلوت</div>
        <nav aria-label="بخش‌های پایلوت">
          {section('model', 'model', 'مدل', <div className="demo-model-panel">{modelPanel}</div>)}
          {section('samples', 'file', 'سؤال‌های نمونه', groups.map(group => <div className="demo-question-group" key={group.label}>
            <strong>{group.label}</strong>
            {group.questions.map(question => <button type="button" key={question} disabled={busy}
              onClick={() => onSample(question)}>{question}<Icon name="arrow" size={14} /></button>)}
          </div>))}
          {section('tables', 'table', 'جدول‌های این پایلوت', info?.tables ? <>
            <p><strong>{number.format(info.tables.length)} جدول یا نما</strong> در کاتالوگ و فهرست مجاز</p>
            <ul className="demo-table-list">{info.tables.map(table => <li key={table.name}>{table.label}<bdi>{table.name}</bdi>
              <small>{table.status}</small><details><summary>جزئیات فنی</summary><bdi>{table.technical_id || table.name}</bdi></details>
            </li>)}</ul>
          </> : <p>فهرست مجاز در دسترس نیست.</p>)}
          {section('flow', 'flow', 'نحوهٔ کار', <Flow />)}
          {section('usage', 'meter', 'مصرف', <Usage messages={messages} today={info?.today} />)}
          {section('knowledge', 'book', 'پایگاه دانش', <Knowledge status={info?.knowledge} />)}
          {schemaBuilder && <button className="demo-nav-button" type="button" onClick={() => onOpenDetail('schema')}>
            <Icon name="table" size={18} /><span>مدیریت اسکیما</span>
          </button>}
          {catalogAdmin && <button className="demo-nav-button" type="button" onClick={() => onOpenDetail('catalog')}>
            <Icon name="table" size={18} /><span>کاتالوگ · ادمین</span>
          </button>}
        </nav>
        <div className="demo-sidebar-footer">
          <Icon name="info" size={16} /><span>مدل فعال</span><bdi>{modelLabel}</bdi>
        </div>
      </>}
    </aside>
  )
}
