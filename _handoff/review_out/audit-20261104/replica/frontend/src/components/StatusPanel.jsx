import { useEffect, useState } from 'react'
import { ragStatus } from '../services/api'

function Dot({ ok }) {
  return <span className={`dot ${ok ? 'ok' : 'bad'}`} />
}

function LTR({ children }) {
  return <span className="ltr">{children}</span>
}

export default function StatusPanel({ refreshKey }) {
  const [status, setStatus] = useState(null)
  const [error, setError] = useState('')

  const load = () => {
    ragStatus()
      .then((data) => {
        setStatus(data)
        setError('')
      })
      .catch((e) => setError(e.message || String(e)))
  }

  useEffect(() => {
    load()
    // Refresh every 15s so the panel stays live without being intrusive.
    const id = setInterval(load, 15000)
    return () => clearInterval(id)
  }, [])

  useEffect(() => {
    if (refreshKey) load()
    // refreshKey is used by the chat page after a KB build finishes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshKey])

  const sql = status?.sql_server?.status === 'ok'
  const vector = status?.vector_db?.status === 'ok'
  const sqlDetail = status?.sql_server?.detail || status?.sql_server?.database
  const embedding = status?.embedding || {}

  return (
    <section className="panel status-panel">
      <h2 className="panel-title">System Status</h2>
      <div className="status-scroll">
        {error && <div className="rag-error">{error}</div>}
        {!status && !error && <p className="empty-note">در حال بررسی وضعیت…</p>}

        {status && (
          <>
            <div className="status-row">
              <span className="status-key">SQL Server</span>
              <span className="status-val">
                <Dot ok={sql} /> {sql ? 'Connected' : 'Disconnected'}
              </span>
            </div>
            {sqlDetail && <div className="status-sub">Base: <LTR>{status.sql_server?.database || '—'}</LTR></div>}
            {status.vector_db?.table && (
              <div className="status-sub">Table: <LTR>{status.vector_db.table}</LTR></div>
            )}
            {status.sql_server?.auth_mode && (
              <div className="status-sub">Auth: <LTR>{status.sql_server.auth_mode}</LTR></div>
            )}

            <div className="status-row">
              <span className="status-key">ChromaDB</span>
              <span className="status-val">
                <Dot ok={vector} /> {vector ? 'Ready' : 'Error'}
              </span>
            </div>
            {status.vector_db?.collection && (
              <div className="status-sub">Collection: <LTR>{status.vector_db.collection}</LTR></div>
            )}
            <div className="status-row">
              <span className="status-key">Vectors / Chunks</span>
              <span className="status-val"><LTR>{status.vector_count ?? status.vector_db?.chunks ?? 0}</LTR></span>
            </div>

            {status.tables_indexed && Object.keys(status.tables_indexed).length > 0 && (
              <div className="status-row">
                <span className="status-key">Indexed Tables</span>
                <span className="status-val"><LTR>{Object.keys(status.tables_indexed).join(', ')}</LTR></span>
              </div>
            )}

            <div className="status-row">
              <span className="status-key">Embedding</span>
              <span className="status-val">
                <Dot ok={embedding.status !== 'error'} />
                {embedding.status === 'error' ? 'Error' : (embedding.device === 'cloud' ? 'API' : (embedding.provider || 'Ready'))}
              </span>
            </div>
            {embedding.model && (
              <div className="status-sub">Model: <LTR>{embedding.model}</LTR></div>
            )}
            {embedding.device && (
              <div className="status-sub">Device: <LTR>{embedding.device}</LTR></div>
            )}
            {embedding.dimension && (
              <div className="status-sub">Dimension: <LTR>{embedding.dimension}</LTR></div>
            )}
            <div className="status-row">
              <span className="status-key">LLM</span>
              <span className="status-val"><Dot ok={!error} /> Ready (auto)</span>
            </div>
            <div className="status-row">
              <span className="status-key">Last Sync</span>
              <span className="status-val">{status.last_sync ? <LTR>{new Date(status.last_sync).toLocaleString('fa-IR')}</LTR> : <span>هنوز انجام نشده</span>}</span>
            </div>
          </>
        )}
      </div>
    </section>
  )
}
