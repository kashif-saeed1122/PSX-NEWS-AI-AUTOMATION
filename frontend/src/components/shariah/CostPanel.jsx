import { useEffect, useMemo, useState } from 'react'
import { Coins, Loader2, ArrowUpDown } from 'lucide-react'
import { api } from '../../api'
import { int } from './ui'

const usd = (v, d = 4) => (v === null || v === undefined ? '—' : `$${Number(v).toFixed(d)}`)
const METERS = [
  ['uncached_in', 'input', 'Input (uncached)'],
  ['cache_write', 'cache_write', 'Cache write'],
  ['cache_read', 'cache_read', 'Cache read'],
  ['output', 'output', 'Output (incl. thinking)'],
]

function Stat({ label, value, sub }) {
  return (
    <div className="bg-inset rounded-lg px-3 py-2">
      <div className="eyebrow">{label}</div>
      <div className="font-mono text-lg text-primary">{value}</div>
      {sub && <div className="text-[10px] text-muted font-mono">{sub}</div>}
    </div>
  )
}

function MeterTable({ title, rows }) {
  return (
    <div>
      <div className="eyebrow mb-1">{title}</div>
      <table className="data-table">
        <thead><tr><th /> <th className="text-right">Calls</th><th className="text-right">Input</th><th className="text-right">Cache W</th>
          <th className="text-right">Cache R</th><th className="text-right">Output</th><th className="text-right">USD</th></tr></thead>
        <tbody>
          {Object.entries(rows || {}).map(([k, r]) => (
            <tr key={k}><td>{k}</td><td className="text-right">{r.calls}</td><td className="text-right">{int(r.uncached_in)}</td>
              <td className="text-right">{int(r.cache_write)}</td><td className="text-right">{int(r.cache_read)}</td>
              <td className="text-right">{int(r.output)}</td><td className="text-right">{usd(r.cost_usd)}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const COLS = [
  ['symbol', 'Symbol'], ['sector', 'Sector'], ['calls', 'Calls'], ['uncached_in', 'Input'], ['cache_write', 'Cache W'],
  ['cache_read', 'Cache R'], ['output', 'Output'], ['repair_cost_usd', 'Repair $'], ['cost_usd', 'Total $'],
]

export default function CostPanel({ runId, refreshKey }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [sort, setSort] = useState(['cost_usd', -1])

  useEffect(() => {
    api.getShariahRunCosts(runId).then(setData).catch(e => setError(e.message))
  }, [runId, refreshKey])

  const stocks = useMemo(() => {
    const rows = [...(data?.stocks || [])]
    const [k, dir] = sort
    rows.sort((a, b) => (typeof a[k] === 'string' ? a[k].localeCompare(b[k]) : (a[k] || 0) - (b[k] || 0)) * dir)
    return rows
  }, [data, sort])

  if (error) return <div className="text-xs text-down">{error}</div>
  if (!data) return <div className="text-xs text-secondary flex gap-2"><Loader2 className="w-3.5 h-3.5 animate-spin" /> Loading costs…</div>

  const s = data.summary
  const t = s.totals
  const prompt = t.uncached_in + t.cache_write + t.cache_read
  return (
    <div className="panel p-4 space-y-4">
      <div className="flex items-center gap-2">
        <Coins className="w-4 h-4 text-warn" />
        <div className="font-semibold text-primary text-sm">Tokens & cost</div>
        <span className="text-[11px] text-muted">from the per-call log · output includes thinking tokens · batch = 50% off every meter</span>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-6 gap-2">
        <Stat label="Run cost" value={usd(t.cost_usd, 3)} sub={`${t.calls} model calls`} />
        <Stat label="At live prices" value={usd(s.live_equivalent_usd, 3)} sub={`batch saved ${usd(s.batch_savings_usd, 3)}`} />
        <Stat label="Per stock" value={usd(s.avg_cost_per_stock)} sub={`per valid verdict ${usd(s.avg_cost_per_valid_verdict)}`} />
        <Stat label="Tokens" value={int(prompt + t.output)} sub={`${int(prompt)} in · ${int(t.output)} out`} />
        <Stat label="Cache hit" value={`${Math.round((s.cache_hit_ratio || 0) * 100)}%`} sub={`${int(t.cache_read)} read · ${int(t.cache_write)} written`} />
        <Stat label="Reuse / waste" value={usd(s.saved_by_reuse_usd, 3)} sub={`failed tasks cost ${usd(s.wasted_on_failed_tasks?.cost_usd, 3)}`} />
      </div>

      <div className="grid md:grid-cols-2 gap-4">
        <div>
          <div className="eyebrow mb-1">By billing meter</div>
          <table className="data-table">
            <thead><tr><th>Meter</th><th className="text-right">Tokens</th><th className="text-right">USD</th><th className="text-right">Share</th></tr></thead>
            <tbody>
              {METERS.map(([tk, ck, label]) => (
                <tr key={tk}><td>{label}</td><td className="text-right">{int(t[tk])}</td>
                  <td className="text-right">{usd(s.cost_by_meter?.[ck])}</td>
                  <td className="text-right">{t.cost_usd ? `${Math.round((s.cost_by_meter?.[ck] || 0) / t.cost_usd * 100)}%` : '—'}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="space-y-3">
          <MeterTable title="By stage" rows={s.by_stage} />
          <MeterTable title="By billing mode" rows={s.by_billing} />
        </div>
      </div>

      <div>
        <div className="eyebrow mb-1">By PSX sector</div>
        <table className="data-table">
          <thead><tr><th>Sector</th><th className="text-right">Stocks</th><th className="text-right">Calls</th><th className="text-right">Tokens</th><th className="text-right">USD</th><th className="text-right">USD / stock</th></tr></thead>
          <tbody>
            {data.by_sector.map(r => (
              <tr key={r.sector}><td className="font-sans text-xs">{r.sector}</td><td className="text-right">{r.stocks}</td>
                <td className="text-right">{r.calls}</td><td className="text-right">{int(r.uncached_in + r.cache_write + r.cache_read + r.output)}</td>
                <td className="text-right">{usd(r.cost_usd)}</td><td className="text-right">{usd(r.cost_usd / r.stocks)}</td></tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="overflow-x-auto">
        <div className="eyebrow mb-1">Per stock (click a header to sort)</div>
        <table className="data-table">
          <thead>
            <tr>
              {COLS.map(([k, l]) => (
                <th key={k} className={`cursor-pointer select-none ${['symbol', 'sector'].includes(k) ? '' : 'text-right'}`}
                    onClick={() => setSort(([sk, d]) => [k, sk === k ? -d : -1])}>
                  {l} {sort[0] === k && <ArrowUpDown className="inline w-3 h-3" />}
                </th>
              ))}
              <th>Billing</th><th>Note</th>
            </tr>
          </thead>
          <tbody>
            {stocks.map(r => (
              <tr key={r.symbol}>
                <td className="ticker">{r.symbol}</td>
                <td className="font-sans text-xs text-secondary">{r.sector}</td>
                <td className="text-right">{r.calls}</td>
                <td className="text-right">{int(r.uncached_in)}</td>
                <td className="text-right">{int(r.cache_write)}</td>
                <td className="text-right">{int(r.cache_read)}</td>
                <td className="text-right">{int(r.output)}</td>
                <td className="text-right">{r.repair_cost_usd ? usd(r.repair_cost_usd) : '—'}</td>
                <td className="text-right font-semibold">{usd(r.cost_usd)}</td>
                <td className="text-[11px]">{r.billing || '—'}</td>
                <td className="text-[11px] text-secondary">
                  {r.reused ? `reused · saved ${usd(r.saved_by_reuse_usd)}` : r.stage === 'failed' ? `failed: ${(r.error || '').slice(0, 40)}` : (r.validation || r.stage)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
