import { useId } from 'react'

export const faNumber = new Intl.NumberFormat('fa-IR', { maximumFractionDigits: 20 })
export const faDigits = value => String(value).replace(/[0-9]/g, digit => '۰۱۲۳۴۵۶۷۸۹'[digit])

export function LineChart({ points, label }) {
  const title = useId()
  if (!points.length) return null
  const low = Math.min(0, ...points.map(([, value]) => value))
  const high = Math.max(0, ...points.map(([, value]) => value))
  const span = high - low || 1
  const x = index => 358 - index * 327 / Math.max(1, points.length - 1)
  const y = value => 88 - (value - low) * 65 / span
  const ticks = [...new Set([0, Math.floor((points.length - 1) / 2), points.length - 1])]
  return <svg className="metric-line" viewBox="0 0 390 119" role="img" aria-labelledby={title}>
    <title id={title}>{label}</title>
    {[23, 55, 88].map(grid => <path key={grid} className="metric-gridline" d={'M31 ' + grid + 'H358'} />)}
    <polyline className="metric-path" points={points.map(([, value], i) => [x(i), y(value)].join(',')).join(' ')} />
    {points.map(([name, value], i) => <circle key={i} className="metric-dot" cx={x(i)} cy={y(value)} r="3">
      <title>{faDigits(name)}، {faNumber.format(value)}</title>
    </circle>)}
    <text x="378" y="26" textAnchor="middle">{faNumber.format(high)}</text>
    <text x="378" y="92" textAnchor="middle">{faNumber.format(low)}</text>
    {ticks.map(i => <text key={i} x={x(i)} y="111" textAnchor="middle" direction="ltr">
      {faDigits(points[i][0])}
    </text>)}
  </svg>
}

export function BarChart({ points, label }) {
  const low = Math.min(0, ...points.map(([, value]) => value))
  const high = Math.max(0, ...points.map(([, value]) => value))
  const scale = (high - low || 1)
  const x = value => 180 - (value - low) * 180 / scale
  return <ul className="metric-bars" aria-label={label}>
    {points.map(([name, value], index) => <li key={index}>
      <span dir="auto">{faDigits(name)}</span>
      <svg viewBox="0 0 180 10" preserveAspectRatio="none" aria-hidden="true">
        <rect x="0" y="0" width="180" height="10" rx="3" className="metric-bar-track" />
        <rect x={Math.min(x(value), x(0))} y="0" width={Math.abs(x(0) - x(value))} height="10" rx="3" className="metric-bar" />
      </svg>
      <bdi className="metric-bar-value">{faNumber.format(value)}</bdi>
    </li>)}
  </ul>
}
