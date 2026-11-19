import { useEffect, useState } from 'react'
import { readOwnerDashboard } from '../services/api.js'
import { BarChart, faNumber, LineChart } from './MetricCharts.jsx'
import '../styles/ownerDashboard.css'

const tehranClock = new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
  timeZone: 'Asia/Tehran', dateStyle: 'medium', timeStyle: 'short',
})

function Card({ card }) {
  return <article className="dashboard-card">
    <h2>{card.title}</h2>
    {card.error ? <p className="dashboard-error">{card.error} · کد پیگیری <bdi>{card.trace}</bdi></p> : <>
      <dl className="dashboard-totals">
        <div><dt>امروز</dt><dd>{faNumber.format(card.today)}</dd></div>
        <div><dt>این ماه</dt><dd>{faNumber.format(card.month)}</dd></div>
      </dl>
      <h3>روند روزانه · {faNumber.format(card.daily.length)} روز</h3>
      <LineChart points={card.daily} label={'روند روزانهٔ ' + card.title} />
      {card.people?.length > 0 && <>
        <h3>ثبت‌کنندگان برتر</h3>
        <BarChart points={card.people} label={'ثبت‌کنندگان برتر ' + card.title} />
      </>}
      {card.breakdown?.length > 0 && <>
        <h3>تفکیک این ماه</h3>
        <BarChart points={card.breakdown} label={'تفکیک ' + card.title} />
      </>}
      {card.filters?.length > 0 && <p className="dashboard-note">خارج از شمارش · {card.filters.join('، ')}</p>}
      {card.notes?.map(note => <p key={note} className="dashboard-note">{note}</p>)}
    </>}
  </article>
}

export default function DashboardPanel() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [sending, setSending] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    const request = () => readOwnerDashboard(false, controller.signal).then(result => {
      if (!controller.signal.aborted) { setData(result); setError(null) }
    }).catch(failure => { if (!controller.signal.aborted) setError(failure) })
    const pendingDelay = data?.refreshing ? 1200 : 30000
    if (!data) request()
    const timer = setInterval(request, pendingDelay)
    return () => { clearInterval(timer); controller.abort() }
  }, [Boolean(data), Boolean(data?.refreshing)])

  async function refresh() {
    setSending(true)
    try {
      setData(await readOwnerDashboard(true))
      setError(null)
    } catch (failure) {
      setError(failure)
    } finally {
      setSending(false)
    }
  }

  return <section className="owner-dashboard" dir="rtl" aria-labelledby="dashboard-heading">
    <header className="dashboard-heading">
      <div>
        <h1 id="dashboard-heading">داشبورد</h1>
        <p>بر اساس زمان ثبت در CRM</p>
      </div>
      <div className="dashboard-refresh">
        <button type="button" className="btn btn-primary" disabled={sending || data?.refreshing || data?.retry_after > 0}
          onClick={refresh}>به‌روزرسانی</button>
        {data?.updated_at && <p>آخرین به‌روزرسانی {tehranClock.format(new Date(data.updated_at))} · تهران</p>}
      </div>
    </header>
    {error && <p role="alert" className="dashboard-error">
      {error.status === 429 ? 'برای به‌روزرسانی دوباره کمی صبر کنید.' : 'داشبورد فعلاً در دسترس نیست.'}
      {error.traceId && <> · کد پیگیری <bdi>{error.traceId}</bdi></>}
    </p>}
    {(!data || data.refreshing) && <p className="dashboard-note" role="status">در حال به‌روزرسانی داده‌ها…</p>}
    {data?.updated_at && !data.cards.length && <p className="dashboard-note">منبع قابل گزارش در نسخهٔ فعال وجود ندارد.</p>}
    <div className="dashboard-grid">{data?.cards.map(card => <Card key={card.trace} card={card} />)}</div>
  </section>
}
