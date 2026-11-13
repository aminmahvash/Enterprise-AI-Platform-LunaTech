import { useEffect, useRef, useState } from 'react'
import { explainSqlResult } from '../services/api'
import { renderSafeText } from '../utils/markdown.jsx'

export default function FluentAnswer({ resultId, local }) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState({ status: 'pending' })
  const [stopping, setStopping] = useState(false)

  const inFlight = useRef(null)

  useEffect(() => {
    let mounted = true
    if (inFlight.current?.attempt !== attempt) {
      inFlight.current = { attempt, promise: explainSqlResult(resultId) }
    }
    inFlight.current.promise
      .then(value => { if (mounted) setResult(value) })
      .catch(() => { if (mounted) setResult({ status: 'unavailable' }) })
    return () => { mounted = false }
  }, [resultId, attempt])

  if (result.status === 'accepted') return <div className="bubble">{renderSafeText(result.answer)}</div>
  if (result.status === 'pending') return <div className="usage" role="status">
    در حال آماده‌سازی توضیح
    {local && <button type="button" className="btn btn-secondary btn-sm" disabled={stopping} onClick={async () => {
      setStopping(true)
      try { await explainSqlResult(resultId, true) } catch { setStopping(false) }
    }}>توقف توضیح</button>}
  </div>
  return <div className="warn-note" role="alert">
    {result.message || 'توضیح مدل آماده نشد.'}
    <button type="button" className="btn btn-secondary btn-sm" onClick={() => {
      setStopping(false)
      setResult({ status: 'pending' })
      setAttempt(current => current + 1)
    }}>تلاش مجدد</button>
  </div>
}
