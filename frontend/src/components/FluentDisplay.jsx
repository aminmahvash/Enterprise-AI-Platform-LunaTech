import { useEffect, useRef, useState } from 'react'
import { explainDisplayResult } from '../services/api'
import { renderSafeText } from '../utils/markdown.jsx'

export default function FluentDisplay({ result }) {
  const [attempt, setAttempt] = useState(0)
  const [outcome, setOutcome] = useState({ status: 'pending' })
  const [stopping, setStopping] = useState(false)
  const requested = useRef(null)

  useEffect(() => {
    let active = true
    if (requested.current?.attempt !== attempt) {
      requested.current = { attempt, promise: explainDisplayResult(result) }
    }
    requested.current.promise.then(value => {
      if (active) setOutcome(value)
    }).catch(() => {
      if (active) setOutcome({ status: 'provider_error' })
    })
    return () => { active = false }
  }, [attempt, result])

  function retry() {
    setOutcome({ status: 'pending' })
    setStopping(false)
    setAttempt(current => current + 1)
  }

  async function stop() {
    setStopping(true)
    try {
      await explainDisplayResult(result, true)
    } catch {
      setStopping(false)
    }
  }

  if (outcome.status === 'accepted') return <div className="bubble">{renderSafeText(outcome.answer)}</div>
  if (outcome.status === 'pending') return <div className="usage" role="status">
    در حال آماده‌سازی توضیح
    {result.provider === 'local' && <button type="button" className="btn btn-secondary btn-sm"
      onClick={stop} disabled={stopping}>توقف توضیح</button>}
  </div>
  return <div className="warn-note" role="alert">
    {outcome.message || 'توضیح مدل آماده نشد.'}
    <button type="button" className="btn btn-secondary btn-sm" onClick={retry}>تلاش مجدد</button>
  </div>
}
