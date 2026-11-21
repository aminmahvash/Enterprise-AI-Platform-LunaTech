import { useEffect, useRef, useState } from 'react'
import { buildKnowledgeBase, getKbProgress, ragStatus } from '../services/api'

function fmtElapsed(seconds) {
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

export default function KnowledgeBasePanel({ onFinished }) {
  const [progress, setProgress] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [embed, setEmbed] = useState(null)
  const timerRef = useRef(null)

  const loadEmbeddingInfo = () => {
    ragStatus()
      .then((s) => setEmbed(s?.embedding || null))
      .catch(() => {})
  }

  useEffect(() => {
    loadEmbeddingInfo()
  }, [])

  const poll = async () => {
    try {
      const data = await getKbProgress()
      setProgress(data)
      setError('')
      if (data.status === 'running') {
        timerRef.current = setTimeout(poll, 1000)
      } else if (data.status === 'idle' || data.status === 'success' || data.status === 'error') {
        if (timerRef.current) clearTimeout(timerRef.current)
        setBusy(false)
        if (data.status === 'success' || data.status === 'error') {
          onFinished?.()
        }
      }
    } catch (e) {
      setError(e.message || String(e))
      if (timerRef.current) clearTimeout(timerRef.current)
      setBusy(false)
    }
  }

  useEffect(() => () => clearTimeout(timerRef.current), [])

  const start = (force) => {
    setBusy(true)
    setError('')
    setProgress(null)
    buildKnowledgeBase({ force })
      .then(() => {
        timerRef.current = setTimeout(poll, 500)
      })
      .catch((e) => {
        setBusy(false)
        setError(e.message || String(e))
      })
  }

  const running = !!progress && progress.status === 'running'
  const isDone = !!progress && (progress.status === 'success' || progress.status === 'error')

  return (
    <section className="panel kb-panel">
      <h2 className="panel-title">پایگاه دانش (Knowledge Base)</h2>

      <div className="kb-actions">
        <button className="btn btn-primary" onClick={() => start(true)} disabled={busy}>
          🛠 ساخت پایگاه دانش
        </button>
        <button className="btn btn-secondary" onClick={() => start(false)} disabled={busy} title="فقط داده‌های جدید/تغییرکرده">
          🔄 به‌روزرسانی
        </button>
      </div>

      {embed && (
        <div className="kb-embed">
          <div className="kb-embed-title">Embedding</div>
          <div className="kb-embed-row"><span>Provider:</span><span className="ltr">{embed.device === 'cloud' ? 'OpenAI' : 'Local'}</span></div>
          <div className="kb-embed-row"><span>Model:</span><span className="ltr">{embed.model || '—'}</span></div>
          {embed.device !== 'cloud' && embed.device && (
            <div className="kb-embed-row"><span>Device:</span><span className="ltr">{embed.device}</span></div>
          )}
          {embed.dimension && (
            <div className="kb-embed-row"><span>Dimension:</span><span className="ltr">{embed.dimension}</span></div>
          )}
          <div className="kb-embed-row"><span>Status:</span><span className={embed.status === 'error' ? 'kb-embed-bad' : 'kb-embed-good'}>{embed.status === 'error' ? 'Error' : 'Ready'}</span></div>
        </div>
      )}

      {busy && (
        <div className="kb-progress">
          <div className="kb-line">در حال ساخت Knowledge Base…</div>
          {progress && (
            <>
              <div className="kb-phase">{progress.phase_label || progress.phase || '…'}</div>
              <div className="progress-bar">
                <div className="progress-fill" style={{ width: `${progress.percent || 0}%` }} />
              </div>
              <div className="kb-stats">
                <span className="ltr">{progress.percent || 0}%</span>
                <span className="ltr">Elapsed: {fmtElapsed(progress.elapsed_s || 0)}</span>
              </div>
              <div className="kb-stats">
                <span className="ltr">Records: {(progress.records_processed ?? 0).toLocaleString()} / {(progress.records_total ?? 0).toLocaleString()}</span>
              </div>
              <div className="kb-stats">
                <span className="ltr">Chunks: {(progress.chunks ?? 0).toLocaleString()}</span>
                <span className="ltr">Embeddings: {(progress.embeddings ?? 0).toLocaleString()}</span>
              </div>
            </>
          )}
        </div>
      )}

      {isDone && (
        <div className={`kb-result ${progress.status === 'success' ? 'success' : 'error'}`}>
          {progress.status === 'success' ? '✓ پایگاه دانش با موفقیت ساخته شد' : '✗ ساخت پایگاه دانش ناموفق بود'}
          {progress.status === 'success' ? (
            <div className="kb-result-grid">
              <span className="ltr">Records: {(progress.records_processed ?? 0).toLocaleString()}</span>
              <span className="ltr">Chunks: {(progress.chunks ?? 0).toLocaleString()}</span>
              <span className="ltr">Vectors: {(progress.embeddings ?? 0).toLocaleString()}</span>
              <span className="ltr">Build Time: {fmtElapsed(progress.elapsed_s || 0)}</span>
              <span className="ltr">Embedding Provider: {embed?.device === 'cloud' ? 'OpenAI' : 'Local'}</span>
              <span className="ltr">Model: {embed?.model || '—'}</span>
              <span>Last Sync: {progress.synced_at ? new Date(progress.synced_at).toLocaleString('fa-IR') : 'هنوز انجام نشده'}</span>
            </div>
          ) : (
            <div className="kb-error-text">{progress.error || 'خطای نامشخص'}</div>
          )}
        </div>
      )}

      {error && <div className="rag-error">{error}</div>}
    </section>
  )
}
