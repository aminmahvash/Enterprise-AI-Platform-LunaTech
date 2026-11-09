import { useEffect, useState } from 'react'

// Single flight also survives React StrictMode's mount/effect replay. A
// bootstrap is never consumed twice and never saved to browser storage.
let initialLogin
function enter() {
  if (initialLogin) return initialLogin
  let bootstrap = new URLSearchParams(window.location.hash.slice(1)).get('owner-bootstrap')
  if (bootstrap) window.history.replaceState(null, '', window.location.pathname + window.location.search)
  initialLogin = (async () => {
    try {
      if (bootstrap) {
        const response = await fetch('/api/local-owner/bootstrap', { method: 'POST', credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ bootstrap }) })
        if (!response.ok) throw new Error('Local bootstrap rejected')
      }
      const response = await fetch('/api/local-owner/status', { credentials: 'same-origin' })
      if (response.status === 404) return { owner_session: false, authenticated: true }
      if (!response.ok) throw new Error('Local session unavailable')
      return await response.json()
    } finally { bootstrap = null }
  })()
  return initialLogin
}

export default function LocalOwnerGate({ children }) {
  const [state, setState] = useState(null)
  useEffect(() => {
    let alive = true
    enter().then(info => { if (alive) setState(info) }).catch(() => {
      if (alive) setState({ owner_session: true, authenticated: false })
    })
    const freshBootstrap = () => {
      if (!window.location.hash.startsWith('#owner-bootstrap=')) return
      setState(null)
      initialLogin = null
      enter().then(info => { if (alive) setState(info) }).catch(() => {
        if (alive) setState({ owner_session: true, authenticated: false })
      })
    }
    window.addEventListener('hashchange', freshBootstrap)
    return () => { alive = false; window.removeEventListener('hashchange', freshBootstrap) }
  }, [])
  useEffect(() => {
    if (!state?.owner_session || !state.authenticated) return
    const check = () => fetch('/api/local-owner/status', { credentials: 'same-origin' })
      .then(r => r.json()).then(info => { if (!info.authenticated) setState(info) }).catch(() => {})
    const timer = setInterval(check, 30000)
    window.addEventListener('focus', check)
    return () => { clearInterval(timer); window.removeEventListener('focus', check) }
  }, [state?.owner_session, state?.authenticated])
  if (!state) return <p role="status">در حال بررسی نشست محلی…</p>
  if (!state.authenticated) return <div role="alert" className="warn-note">
    ورود محلی انجام نشده یا نشست پایان یافته است. launcher مالک را دوباره اجرا کنید؛ لینک ورود یک‌بارمصرف است.
    {state.logout_failed && <p>ابطال نشست در سرور تأیید نشد؛ launcher را متوقف کنید.</p>}
  </div>
  const logout = async () => {
    try {
      const response = await fetch('/api/local-owner/logout', { method: 'POST', credentials: 'same-origin' })
      setState({ owner_session: true, authenticated: false, logout_failed: !response.ok })
    } catch { setState({ owner_session: true, authenticated: false, logout_failed: true }) }
  }
  return <>
    {state.fixture_mode ? <div className="owner-session-notice" role="note">
      پیش‌نمایش TEST · دادهٔ ساختگی و اجرای محلی
    </div> : state.owner_session && <details className="owner-session-notice">
      <summary>نشست مالک · نحوهٔ پردازش پیام عمومی</summary>
      <p>پایلوت محلی تک‌مالک: پیام عمومی جاری و حداکثر سه پرسش‌وپاسخ عمومی اخیر و پیوسته برای پاسخ‌گویی به Groq ارسال می‌شوند؛ پاسخ‌ها و داده‌های CRM ضمیمه نمی‌شوند.
      انتخاب مدل بخش SQL مستقل است؛ مسیر عمومی از Groq پیش‌فرض استفاده می‌کند. اطلاعات حساس وارد پیام عمومی نکنید؛ این توضیح تضمین پاک‌سازی خودکار نیست.</p>
      <button type="button" onClick={logout}>خروج از نشست محلی</button>
    </details>}
    {children}
  </>
}
