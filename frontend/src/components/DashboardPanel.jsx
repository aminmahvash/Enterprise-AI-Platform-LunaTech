import { useEffect, useId, useState } from 'react'
import { readOwnerDashboard } from '../services/api.js'
import { BarChart, faNumber, LineChart } from './MetricCharts.jsx'
import '../styles/ownerDashboard.css'

const tehranClock = new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
  timeZone: 'Asia/Tehran', dateStyle: 'medium', timeStyle: 'short',
})

const tehranDay = new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
  timeZone: 'Asia/Tehran', month: 'long', day: 'numeric',
})

function PersonCounts({ detail, trace, resultCharts }) {
  if (detail.error) return <p className="dashboard-error">{detail.error} · کد پیگیری <bdi>{trace}</bdi></p>
  const { people, people_total: total } = detail
  return <>
    {people.length === 0 ? <p className="dashboard-note">موردی ثبت نشده است.</p>
      : resultCharts ? <BarChart points={people} label="تعداد به تفکیک افراد" />
      : <ul className="dashboard-count-list">{people.map(([name, count], i) =>
        <li key={i}><span>{name}</span><strong>{faNumber.format(count)}</strong></li>)}</ul>}
    {total > people.length && <p className="dashboard-note">نمایش {faNumber.format(people.length)} از {faNumber.format(total)}</p>}
  </>
}

function PeopleDetail({ detail, trace, resultCharts }) {
  if (!detail) return null
  return <section className="dashboard-detail">
    <h3>{detail.previous && detail.day
      ? 'آخرین روز کاری ' + tehranDay.format(new Date(detail.day)) + ' به تفکیک افراد'
      : 'امروز به تفکیک افراد'}</h3>
    <PersonCounts detail={detail} trace={trace} resultCharts={resultCharts} />
  </section>
}

function RecentRecords({ recent, trace }) {
  if (!recent) return null
  return <details className="dashboard-detail dashboard-recent">
    <summary>آخرین رکوردها{recent.day && ' · ' + tehranDay.format(new Date(recent.day))}</summary>
    {recent.error ? <p className="dashboard-error">{recent.error} · کد پیگیری <bdi>{trace}</bdi></p>
      : recent.rows.length ? <div className="dashboard-table-wrap">
        <table>
          <thead><tr>{recent.columns.map((heading, i) => <th key={i} scope="col">{heading}</th>)}</tr></thead>
          <tbody>{recent.rows.map((row, i) => <tr key={i}>
            {row.map((cell, j) => <td key={j}>{j === 0 && cell
              ? <bdi>{String(cell).replace(/[0-9]/g, digit => '۰۱۲۳۴۵۶۷۸۹'[digit])}</bdi> : cell ?? '—'}</td>)}
          </tr>)}</tbody>
        </table>
      </div> : <p className="dashboard-note">موردی ثبت نشده است.</p>}
  </details>
}

const periodLabels = { today: 'امروز', month: 'این ماه' }

function Card({ card, resultCharts }) {
  const [period, setPeriod] = useState(null)
  const breakdownId = useId()
  return <article className="dashboard-card">
    <h2>{card.title}</h2>
    {card.error ? <p className="dashboard-error">{card.error} · کد پیگیری <bdi>{card.trace}</bdi></p> : <>
      <dl className="dashboard-totals">
        {Object.entries(periodLabels).map(([key, label]) => <div key={key}>
          <dt>{label}</dt>
          <dd>{card.period_people?.[key]
            ? <button type="button" className="dashboard-count-trigger" aria-controls={breakdownId}
                aria-expanded={period === key} aria-label={label + ' به تفکیک افراد'}
                onClick={() => setPeriod(open => open === key ? null : key)}>{faNumber.format(card[key])}</button>
            : faNumber.format(card[key])}</dd>
        </div>)}
      </dl>
      {period && card.period_people?.[period] && <section className="dashboard-detail dashboard-selected-period" id={breakdownId}>
        <h3>{periodLabels[period]} به تفکیک افراد</h3>
        <PersonCounts detail={card.period_people[period]} trace={card.trace} resultCharts={resultCharts} />
      </section>}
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
      <PeopleDetail detail={card.detail} trace={card.trace} resultCharts={resultCharts} />
      <RecentRecords recent={card.recent} trace={card.trace} />
      {card.filters?.length > 0 && <p className="dashboard-note">خارج از شمارش · {card.filters.join('، ')}</p>}
      {card.notes?.map(note => <p key={note} className="dashboard-note">{note}</p>)}
    </>}
  </article>
}

export default function DashboardPanel({ resultCharts }) {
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
    <div className="dashboard-grid">{data?.cards.map(card => <Card key={card.trace} card={card} resultCharts={resultCharts} />)}</div>
  </section>
}
