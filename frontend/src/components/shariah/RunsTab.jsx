import { useEffect, useState } from 'react'
import { GitCompare, Loader2, RefreshCw, Cpu } from 'lucide-react'
import { api, isAdmin } from '../../api'
import { ErrorNote, RUN_STATUS, SignalBadge, num, when } from './ui'

function StageModels() {
  const [cfg, setCfg] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { api.getLlmStages().then(setCfg).catch(e => setError(e.message)) }, [])
  async function set(stage, model, effort) {
    try { setCfg({ ...cfg, ...(await api.setLlmStage(stage, model, effort)) }) } catch (e) { setError(e.message) }
  }
  if (!cfg) return error ? <ErrorNote error={error} /> : null
  return (
    <div className="panel p-4">
      <div className="flex items-center gap-2 mb-1"><Cpu className="w-4 h-4 text-violet" /><div className="font-semibold text-primary text-sm">Claude model per stage</div></div>
      <div className="text-xs text-secondary mb-3">Strongest model where a wrong call costs money; cheap models for volume work. Changes apply to the next call.</div>
      <ErrorNote error={error} />
      <table className="data-table">
        <thead><tr><th>Stage</th><th>Model</th><th>Effort</th><th>$/M in · out</th><th /></tr></thead>
        <tbody>
          {Object.entries(cfg.stages).map(([stage, c]) => {
            const d = cfg.defaults[stage] || {}
            const p = cfg.pricing[c.model] || {}
            const changed = c.model !== d.model || c.effort !== d.effort
            return (
              <tr key={stage}>
                <td>{stage}</td>
                <td>
                  <select className="field py-1" value={c.model} onChange={e => set(stage, e.target.value, c.effort)}>
                    {cfg.models.map(m => <option key={m}>{m}</option>)}
                  </select>
                </td>
                <td>
                  <select className="field py-1" value={c.effort} onChange={e => set(stage, c.model, e.target.value)}>
                    {cfg.efforts.map(x => <option key={x}>{x}</option>)}
                  </select>
                </td>
                <td className="text-[11px]">${p.input} · ${p.output}</td>
                <td>{changed && <button className="text-xs text-info hover:underline" onClick={() => set(stage, null, null)}>reset</button>}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export default function RunsTab({ onOpenRun }) {
  const admin = isAdmin()
  const [runs, setRuns] = useState([])
  const [sel, setSel] = useState([])
  const [cmp, setCmp] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  function load() {
    setLoading(true)
    api.getShariahRuns(50).then(r => setRuns(r.runs || [])).catch(e => setError(e.message)).finally(() => setLoading(false))
  }
  useEffect(load, [])

  function toggle(id) {
    setCmp(null)
    setSel(s => s.includes(id) ? s.filter(x => x !== id) : [...s.slice(-1), id])
  }
  async function compare() {
    setError('')
    try { setCmp(await api.compareShariahRuns(sel[0], sel[1])) } catch (e) { setError(e.message) }
  }

  return (
    <div className="space-y-5">
      <ErrorNote error={error} />
      <div className="panel overflow-x-auto">
        <div className="px-4 py-3 flex items-center justify-between border-b border-line">
          <div className="text-xs text-secondary">Each run is pinned by universe version · prompt version · feature version · model · data date. Tick two runs to compare.</div>
          <div className="flex items-center gap-2">
            <button className="btn" onClick={load}><RefreshCw className="w-4 h-4" /></button>
            <button className="btn btn-primary" disabled={sel.length !== 2} onClick={compare}><GitCompare className="w-4 h-4" /> Compare</button>
          </div>
        </div>
        {loading ? <div className="p-4 text-sm text-secondary flex gap-2"><Loader2 className="w-4 h-4 animate-spin" /> Loading…</div> : (
          <table className="data-table">
            <thead>
              <tr><th /><th>Started</th><th>Status</th><th>Universe</th><th>Model · effort</th><th>Prompt</th><th>Features</th><th>Data as of</th><th className="text-right">Verdicts</th><th className="text-right">Cost</th><th /></tr>
            </thead>
            <tbody>
              {runs.map(r => {
                const v = r.counts?.verdicts || {}
                return (
                  <tr key={r.id}>
                    <td><input type="checkbox" checked={sel.includes(r.id)} onChange={() => toggle(r.id)} /></td>
                    <td className="text-[11px]">{when(r.started_at)}</td>
                    <td><span className={`chip ${RUN_STATUS[r.status] || 'chip-muted'}`}>{r.status}</span></td>
                    <td>v{r.universe_version_no}</td>
                    <td className="text-[11px]">{r.model} · {r.effort}{r.mode === 'batch' ? ' · batch' : ''}</td>
                    <td className="text-[11px]">{r.prompt_version} <span className="text-muted">{r.prompt_sha}</span></td>
                    <td>{r.feature_version}</td>
                    <td>{r.data_as_of || '—'}</td>
                    <td className="text-right text-[11px]">{(v.passed || 0) + (v.warn || 0)}/{r.counts?.total || 0}</td>
                    <td className="text-right" title={r.cost?.live_equivalent_usd != null ? `at live prices $${num(r.cost.live_equivalent_usd, 3)} · per stock $${num(r.cost.avg_cost_per_stock, 4)} · cache hit ${Math.round((r.cost.cache_hit_ratio || 0) * 100)}%` : ''}>
                      {r.est_cost_usd != null ? `$${num(r.est_cost_usd, 3)}` : '—'}
                      {r.cost?.batch_savings_usd > 0 && <div className="text-[10px] text-up">saved ${num(r.cost.batch_savings_usd, 2)}</div>}
                    </td>
                    <td><button className="text-xs text-info hover:underline" onClick={() => onOpenRun(r.id)}>Open</button></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>

      {cmp && (
        <div className="panel overflow-x-auto">
          <div className="px-4 py-3 border-b border-line text-sm">
            <span className="font-semibold text-primary">{cmp.changed} signal change{cmp.changed === 1 ? '' : 's'}</span>
            <span className="text-xs text-secondary ml-2">
              A: {cmp.a?.model} · prompt {cmp.a?.prompt_version} · {cmp.a?.data_as_of} — B: {cmp.b?.model} · prompt {cmp.b?.prompt_version} · {cmp.b?.data_as_of}
            </span>
          </div>
          <table className="data-table">
            <thead><tr><th>Symbol</th><th>Sector</th><th>A signal</th><th className="text-right">A conf</th><th className="text-right">A rank</th><th>B signal</th><th className="text-right">B conf</th><th className="text-right">B rank</th><th className="text-right">Rank Δ</th></tr></thead>
            <tbody>
              {cmp.rows.map(r => (
                <tr key={r.symbol} className={r.signal_changed ? 'bg-warn-tint' : ''}>
                  <td className="ticker">{r.symbol}</td>
                  <td className="font-sans text-xs text-secondary">{r.sector}</td>
                  <td><SignalBadge signal={r.a?.signal} /></td><td className="text-right">{r.a?.confidence ?? '—'}</td><td className="text-right">{r.a?.rank ?? '—'}</td>
                  <td><SignalBadge signal={r.b?.signal} /></td><td className="text-right">{r.b?.confidence ?? '—'}</td><td className="text-right">{r.b?.rank ?? '—'}</td>
                  <td className="text-right">{r.rank_delta == null ? '—' : r.rank_delta > 0 ? `▲ ${r.rank_delta}` : r.rank_delta < 0 ? `▼ ${-r.rank_delta}` : '0'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {admin && <StageModels />}
    </div>
  )
}
