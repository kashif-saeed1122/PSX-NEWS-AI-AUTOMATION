import { useEffect, useRef, useState } from 'react'
import { Database, DownloadCloud, Loader2, RefreshCw } from 'lucide-react'
import { api, isAdmin } from '../../api'
import { Empty, ErrorNote, day } from './ui'

const FLAG_CLS = {
  NO_DATA: 'chip-down', STALE: 'chip-down', SHORT_HISTORY: 'chip-warn', GAPS: 'chip-warn',
  SPLIT_SUSPECT: 'chip-warn', ILLIQUID: 'chip-warn', ADJUSTED: 'chip-info',
}

export default function DataTab() {
  const admin = isAdmin()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const timer = useRef(null)

  function load() {
    return api.getShariahCoverage()
      .then(d => { setData(d); return d })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    load()
    return () => clearInterval(timer.current)
  }, [])

  // Poll while a backfill job is running.
  useEffect(() => {
    clearInterval(timer.current)
    if (data?.job?.running) timer.current = setInterval(load, 3000)
    return () => clearInterval(timer.current)
  }, [data?.job?.running])

  async function backfill() {
    setError('')
    try { await api.startShariahBackfill(null, 200); load() } catch (e) { setError(e.message) }
  }

  if (loading) return <div className="flex items-center gap-2 text-secondary text-sm p-6"><Loader2 className="w-4 h-4 animate-spin" /> Loading coverage…</div>
  if (!data?.version_id) return <Empty icon={Database} title="Finalize a universe first">Data readiness is tracked for the members of the active Shariah universe.</Empty>

  const job = data.job || {}
  const pct = job.total ? Math.round((job.done || 0) / job.total * 100) : 0
  return (
    <div className="space-y-5">
      <ErrorNote error={error || job.error} />
      <div className="panel p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="eyebrow-accent">Analysis readiness</div>
          <div className="flex items-baseline gap-2 mt-1">
            <span className="hero-num text-4xl">{data.ready}</span>
            <span className="text-secondary text-sm">of {data.total} stocks have ≥120 fresh sessions (target: latest 200)</span>
          </div>
          <div className="text-xs text-muted mt-1">
            Source: PSX's official daily market-summary files (every listed symbol). yfinance only tops up a symbol still short of
            history. Bonus / rights / split days are back-adjusted using the exchange's own LDCP.
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button className="btn" onClick={load}><RefreshCw className="w-4 h-4" /></button>
          {admin && (
            <button className="btn btn-primary" onClick={backfill} disabled={job.running}>
              {job.running ? <Loader2 className="w-4 h-4 animate-spin" /> : <DownloadCloud className="w-4 h-4" />}
              Backfill 200 sessions
            </button>
          )}
        </div>
        {job.running && (
          <div className="w-full">
            <div className="flex justify-between text-xs text-secondary mb-1 font-mono">
              <span>{job.current || 'Starting…'}</span>
              <span title="200 daily PSX files (whole market) + one quality check per Shariah stock">{job.done}/{job.total} total steps</span>
            </div>
            <div className="h-1.5 bg-raised rounded-full overflow-hidden"><div className="h-full bg-accent" style={{ width: `${pct}%` }} /></div>
          </div>
        )}
        {!job.running && job.errors?.length > 0 && (
          <div className="w-full text-xs text-warn">Some symbols failed: {job.errors.map(e => e.symbol).join(', ')}</div>
        )}
      </div>

      <div className="panel overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr><th>#</th><th>Symbol</th><th>Sector</th><th className="text-right">Sessions</th><th>Coverage</th><th>Last candle</th><th className="text-right">Gaps</th><th className="text-right">0-vol days</th><th>Flags</th></tr>
          </thead>
          <tbody>
            {data.rows.map(r => {
              const cov = Math.min(100, Math.round(r.n_candles / 200 * 100))
              return (
                <tr key={r.symbol}>
                  <td className="text-muted">{r.global_no}</td>
                  <td className="ticker">{r.symbol}</td>
                  <td className="font-sans text-xs text-secondary">{r.sector}</td>
                  <td className="text-right">{r.n_candles}/200</td>
                  <td className="w-32">
                    <div className="h-1.5 bg-raised rounded-full overflow-hidden">
                      <div className={`h-full ${cov >= 60 ? 'bg-up' : 'bg-warn'}`} style={{ width: `${cov}%` }} />
                    </div>
                  </td>
                  <td>{day(r.last_ts)}</td>
                  <td className="text-right">{r.gaps ?? '—'}</td>
                  <td className="text-right">{r.zero_vol_days ?? '—'}</td>
                  <td>
                    <div className="flex flex-wrap gap-1">
                      {(r.flags || []).length === 0 && <span className="chip chip-up">OK</span>}
                      {(r.flags || []).map(f => (
                        <span key={f} className={`chip ${FLAG_CLS[f] || 'chip-muted'}`}
                          title={f === 'ADJUSTED' ? (r.adjustments || []).map(a => `${a.date}: ×${a.factor}`).join(', ') : ''}>{f}</span>
                      ))}
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
