import { useEffect, useMemo, useRef, useState } from 'react'
import { BrainCircuit, Hourglass, Loader2, Play, RefreshCw, RotateCcw } from 'lucide-react'
import { api, isAdmin } from '../../api'
import { tierAtLeast } from '../PaywallStub'
import VerdictDrawer from './VerdictDrawer'
import CostPanel from './CostPanel'
import TopPicks from './TopPicks'
import { Empty, ErrorNote, RUN_STATUS, STAGE_META, SignalBadge, ValidationBadge, int, num, when } from './ui'

const MODELS = ['', 'claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5', 'claude-fable-5-2']

function RunHeader({ run, onResume }) {
  const c = run.counts || {}
  const st = c.by_stage || {}
  const done = (st.validated || 0) + (st.failed || 0)
  const pct = c.total ? Math.round(done / c.total * 100) : 0
  return (
    <div className="panel panel-violet p-4 space-y-3">
      <div className="flex flex-wrap items-center gap-2 justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`chip ${RUN_STATUS[run.status] || 'chip-muted'}`}>
            {run.status === 'running' && <span className="dot bg-violet dot-pulse" />}{run.status}
          </span>
          <span className="font-mono text-xs text-secondary">
            universe v{run.universe_version_no} · {run.model} · effort {run.effort} · prompt {run.prompt_version} ({run.prompt_sha}) · features {run.feature_version}
            {run.mode === 'batch' && ' · batch'}
          </span>
        </div>
        <div className="flex items-center gap-2">
          {['partial', 'error', 'pending'].includes(run.status) && (
            <button className="btn" onClick={onResume}><RotateCcw className="w-4 h-4" /> Resume</button>
          )}
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-6 gap-3 text-xs font-mono">
        <div><div className="eyebrow">Data as of</div>{run.data_as_of || '—'}</div>
        <div><div className="eyebrow">Started</div>{when(run.started_at)}</div>
        <div><div className="eyebrow">Verdicts</div>
          <span className="text-up">{c.verdicts?.passed || 0}</span> ok · <span className="text-warn">{c.verdicts?.warn || 0}</span> notes · <span className="text-down">{(c.verdicts?.failed || 0) + (st.failed || 0)}</span> failed</div>
        <div><div className="eyebrow">Reused</div>{c.reused || 0}</div>
        <div><div className="eyebrow">Tokens in · cache W/R · out</div>{int(run.tokens_in)} · {int(run.tokens_cache_write)}/{int(run.tokens_cached)} · {int(run.tokens_out)}</div>
        <div><div className="eyebrow">Cost</div>{run.est_cost_usd != null ? `$${num(run.est_cost_usd, 3)}` : '—'}{run.cost?.batch_savings_usd > 0 && <span className="text-up"> (saved ${num(run.cost.batch_savings_usd, 2)})</span>}</div>
      </div>
      {run.status === 'running' && (
        <div className="h-1.5 bg-raised rounded-full overflow-hidden"><div className="h-full bg-violet transition-all" style={{ width: `${pct}%` }} /></div>
      )}
      {run.error && <div className="text-xs text-down">{run.error}</div>}
    </div>
  )
}

function StageGrid({ tasks }) {
  const bySector = useMemo(() => {
    const m = {}
    tasks.forEach(t => { (m[t.sector || 'UNKNOWN'] ||= []).push(t) })
    return Object.entries(m).sort((a, b) => b[1].length - a[1].length)
  }, [tasks])
  return (
    <div className="panel p-4 space-y-3">
      <div className="flex flex-wrap gap-2 text-[10px]">
        {Object.entries(STAGE_META).map(([k, s]) => <span key={k} className={`px-1.5 py-0.5 rounded ${s.cls}`}>{s.label}</span>)}
      </div>
      {bySector.map(([sec, ts]) => (
        <div key={sec}>
          <div className="eyebrow mb-1">{sec} · {ts.length}</div>
          <div className="flex flex-wrap gap-1.5">
            {ts.map(t => {
              const s = STAGE_META[t.stage] || STAGE_META.pending
              return (
                <span key={t.symbol} className={`font-mono text-[11px] px-2 py-1 rounded ${s.cls}`} title={`${t.symbol}: ${s.label}${t.error ? ' — ' + t.error : ''}`}>
                  {t.symbol}
                </span>
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )
}

function RankTable({ rows, verdicts, onOpen, showSector = true }) {
  return (
    <div className="overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>#</th><th>Symbol</th>{showSector && <th>Sector</th>}<th>Signal</th><th className="text-right">Conf</th>
            <th className="text-right">Entry</th><th className="text-right">T1</th><th className="text-right">Stop</th>
            <th className="text-right">R:R</th><th>Horizon</th><th>Checks</th><th className="text-right">Score</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => {
            const v = verdicts[r.symbol] || {}
            return (
              <tr key={r.symbol} className="cursor-pointer" onClick={() => v.id && onOpen(v.id)}>
                <td className="text-muted">{r.rank}</td>
                <td className="ticker">{r.symbol}</td>
                {showSector && <td className="font-sans text-xs text-secondary">{v.sector}</td>}
                <td><SignalBadge signal={v.signal} /></td>
                <td className="text-right">{v.confidence}</td>
                <td className="text-right">{v.entry_low ? `${num(v.entry_low)}–${num(v.entry_high)}` : '—'}</td>
                <td className="text-right text-up">{num(v.target1)}</td>
                <td className="text-right text-down">{num(v.stop_loss)}</td>
                <td className="text-right">{v.rr ?? '—'}</td>
                <td className="text-[11px]">{v.horizon}</td>
                <td><ValidationBadge status={v.validation_status} title={(v.caps || []).join('; ')} /></td>
                <td className="text-right" title={JSON.stringify(r.factors)}>{num(r.composite, 1)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export default function AnalysisTab({ runId, onRunChange }) {
  const admin = isAdmin()
  const canRun = admin || tierAtLeast('pro')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [view, setView] = useState('overall')
  const [openVerdict, setOpenVerdict] = useState(null)
  const [opts, setOpts] = useState({ mode: 'batch', force_fresh: false, model: '' })
  const [starting, setStarting] = useState(false)
  const timer = useRef(null)

  function load(id = runId) {
    if (!id) {
      return api.getShariahRuns(1).then(r => {
        const latest = r.runs?.[0]
        if (latest) onRunChange(latest.id)
        else setLoading(false)
      }).catch(e => { setError(e.message); setLoading(false) })
    }
    return api.getShariahRun(id).then(setData).catch(e => setError(e.message)).finally(() => setLoading(false))
  }

  useEffect(() => { setLoading(true); load(); return () => clearInterval(timer.current) }, [runId])

  useEffect(() => {
    clearInterval(timer.current)
    if (data?.run?.status === 'running' || data?.run?.status === 'pending') {
      const waitingOnBatch = data?.run?.mode === 'batch' && !data?.run?.batch?.batch_collected
      timer.current = setInterval(() => load(), waitingOnBatch ? 20000 : 2500)
    }
    return () => clearInterval(timer.current)
  }, [data?.run?.status, runId])

  async function start() {
    setStarting(true); setError('')
    try {
      const body = { mode: opts.mode, force_fresh: opts.force_fresh }
      if (admin && opts.model) body.model = opts.model
      const r = await api.startShariahRun(body)
      onRunChange(r.run_id)
    } catch (e) { setError(e.message) } finally { setStarting(false) }
  }
  async function checkBatch() {
    try { await api.pollShariahBatch(runId); load() } catch (e) { setError(e.message) }
  }
  async function resume() {
    try { await api.resumeShariahRun(runId); load() } catch (e) { setError(e.message) }
  }

  const run = data?.run
  const sectorNames = Object.keys(data?.rankings?.by_sector || {}).sort(
    (a, b) => (data.rankings.by_sector[b].length - data.rankings.by_sector[a].length) || a.localeCompare(b))
  const failedTasks = (data?.tasks || []).filter(t => t.stage === 'failed')
  const failedChecks = Object.values(data?.verdicts || {}).filter(v => v.validation_status === 'failed')

  return (
    <div className="space-y-5">
      <ErrorNote error={error} />

      {canRun && (
        <div className="panel p-4 flex flex-wrap items-end gap-3">
          <div>
            <div className="eyebrow-accent">New analysis run</div>
            <div className="text-xs text-secondary mt-0.5">Every stock in the active universe gets a grounded verdict, then deterministic rankings.</div>
          </div>
          <div className="flex-1" />
          <div>
            <label className="field-label">Mode</label>
            <select className="field" value={opts.mode} onChange={e => setOpts({ ...opts, mode: e.target.value })}>
              <option value="batch">Batch — 50% cheaper (usually under 1 hour, max 24h)</option>
              <option value="live">Live — full price, results in minutes</option>
            </select>
          </div>
          {admin && (
            <div>
              <label className="field-label">Model (A/B)</label>
              <select className="field" value={opts.model} onChange={e => setOpts({ ...opts, model: e.target.value })}>
                {MODELS.map(m => <option key={m} value={m}>{m || 'Stage default'}</option>)}
              </select>
            </div>
          )}
          <label className="flex items-center gap-2 text-xs text-secondary pb-2">
            <input type="checkbox" checked={opts.force_fresh} onChange={e => setOpts({ ...opts, force_fresh: e.target.checked })} />
            Don't reuse identical-input verdicts
          </label>
          <button className="btn btn-primary" onClick={start} disabled={starting || run?.status === 'running'}>
            {starting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />} Run analysis
          </button>
        </div>
      )}

      {loading && <div className="flex items-center gap-2 text-secondary text-sm"><Loader2 className="w-4 h-4 animate-spin" /> Loading run…</div>}
      {!loading && !run && (
        <Empty icon={BrainCircuit} title="No analysis runs yet">
          Finalize a universe and backfill its price history, then start a run.
        </Empty>
      )}

      {run && (
        <>
          <RunHeader run={run} onResume={resume} />
          {run.mode === 'batch' && run.batch && !run.batch.batch_collected && run.status === 'running' && (
            <div className="panel p-4 flex flex-wrap items-center gap-3 border-l-4 border-violet">
              <Hourglass className="w-4 h-4 text-violet" />
              <div className="text-sm text-primary">
                Submitted {run.batch.batch_requests ?? ''} stock analyses to the Claude Message Batches API (50% off).
                <span className="text-secondary"> Status: <b>{run.batch.batch_status || 'in_progress'}</b>
                {run.batch.batch_counts && <> · {run.batch.batch_counts.succeeded || 0} done · {run.batch.batch_counts.processing || 0} processing{run.batch.batch_counts.errored ? ` · ${run.batch.batch_counts.errored} errored` : ''}</>}
                {run.batch.batch_checked_at && <> · checked {when(run.batch.batch_checked_at)}</>}</span>
                <div className="text-xs text-muted">Results are collected automatically (checked every minute); validation, ranking and any repairs then run.</div>
              </div>
              <div className="flex-1" />
              <button className="btn" onClick={checkBatch}><RefreshCw className="w-4 h-4" /> Check now</button>
            </div>
          )}
          {(run.status === 'running' || run.status === 'pending') && <StageGrid tasks={data.tasks} />}

          {Object.keys(data.verdicts || {}).length > 0 && (
            <TopPicks runId={run.id} refreshKey={`${run.status}-${Object.keys(data.verdicts).length}`} onOpen={setOpenVerdict} />
          )}

          {data.rankings.overall.length > 0 && (
            <div className="panel">
              <div className="px-4 pt-3 flex items-center gap-1 border-b border-line">
                {[['overall', 'Overall ranking'], ['sectors', 'By sector']].map(([k, l]) => (
                  <button key={k} onClick={() => setView(k)}
                    className={`px-3 py-1.5 text-sm font-medium rounded-t-lg ${view === k ? 'bg-violet-tint text-violet' : 'text-secondary hover:text-primary'}`}>{l}</button>
                ))}
                <div className="flex-1" />
                <button className="text-muted hover:text-primary p-1" onClick={() => load()}><RefreshCw className="w-3.5 h-3.5" /></button>
              </div>
              {view === 'overall' ? (
                <RankTable rows={data.rankings.overall} verdicts={data.verdicts} onOpen={setOpenVerdict} />
              ) : (
                <div className="p-4 space-y-5">
                  {sectorNames.map(sec => {
                    const rows = data.rankings.by_sector[sec]
                    const mix = rows.reduce((m, r) => { const s = data.verdicts[r.symbol]?.signal; m[s] = (m[s] || 0) + 1; return m }, {})
                    return (
                      <div key={sec} className="border border-line rounded-lg overflow-hidden">
                        <div className="px-3 py-2 bg-inset flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-sm text-primary">{sec}</span>
                          <span className="chip chip-muted font-mono">{rows.length}</span>
                          {Object.entries(mix).map(([s, n]) => <span key={s} className="flex items-center gap-1"><SignalBadge signal={s} /><span className="font-mono text-[10px] text-muted">×{n}</span></span>)}
                        </div>
                        <RankTable rows={rows} verdicts={data.verdicts} onOpen={setOpenVerdict} showSector={false} />
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          )}

          {(run.tokens_in + run.tokens_out > 0 || run.status !== 'running') && (
            <CostPanel runId={run.id} refreshKey={`${run.status}-${run.tokens_out}`} />
          )}

          {(failedTasks.length > 0 || failedChecks.length > 0) && (
            <div className="panel p-4 space-y-2">
              <div className="eyebrow">Not ranked</div>
              {failedChecks.map(v => (
                <button key={v.symbol} className="flex items-center gap-2 text-sm hover:bg-raised rounded px-1" onClick={() => setOpenVerdict(v.id)}>
                  <span className="ticker">{v.symbol}</span><ValidationBadge status="failed" />
                  <span className="text-xs text-secondary">verdict failed validation after one repair attempt — open to see why</span>
                </button>
              ))}
              {failedTasks.map(t => (
                <div key={t.symbol} className="flex items-center gap-2 text-sm px-1">
                  <span className="ticker">{t.symbol}</span><span className="chip chip-down">error</span>
                  <span className="text-xs text-secondary truncate">{t.error}</span>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {openVerdict && <VerdictDrawer verdictId={openVerdict} onClose={() => setOpenVerdict(null)} />}
    </div>
  )
}
