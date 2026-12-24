import { useEffect, useState } from 'react'
import { Trophy, Loader2, Info } from 'lucide-react'
import { api } from '../../api'
import { SignalBadge } from './ui'

const rs = v => (v === null || v === undefined ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 }))

function chanceCls(p) {
  if (p >= 55) return 'text-up'
  if (p >= 40) return 'text-warn'
  return 'text-down'
}

function PickCard({ p, onOpen }) {
  return (
    <button onClick={() => onOpen(p.verdict_id)}
      className="panel panel-accent p-4 text-left hover:bg-raised transition-colors flex flex-col gap-3">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <span className="font-mono text-xs text-muted">#{p.rank}</span>
            <span className="ticker text-xl">{p.symbol}</span>
            <SignalBadge signal={p.signal} />
          </div>
          <div className="text-[11px] text-secondary truncate max-w-[220px]">{p.company} · {p.sector}</div>
        </div>
        <div className="text-right">
          <div className={`font-mono text-2xl font-semibold ${chanceCls(p.chance_pct)}`}>{p.chance_pct}%</div>
          <div className="text-[10px] text-muted leading-tight">chance to hit target<br />before stop loss</div>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-2 text-center">
        <div className="bg-inset rounded-lg py-1.5">
          <div className="eyebrow">Entry</div>
          <div className="font-mono text-sm text-primary">{rs(p.entry)}</div>
          <div className="font-mono text-[10px] text-muted">{rs(p.entry_low)}–{rs(p.entry_high)}</div>
        </div>
        <div className="bg-inset rounded-lg py-1.5">
          <div className="eyebrow">Stop loss</div>
          <div className="font-mono text-sm text-down">{rs(p.stop_loss)}</div>
          <div className="font-mono text-[10px] text-down">−{p.risk_pct}%</div>
        </div>
        <div className="bg-inset rounded-lg py-1.5">
          <div className="eyebrow">Target</div>
          <div className="font-mono text-sm text-up">{rs(p.target)}</div>
          <div className="font-mono text-[10px] text-up">+{p.upside_pct}%</div>
        </div>
      </div>

      <div className="text-[11px] text-secondary font-mono leading-relaxed">
        within {p.horizon} ({p.horizon_sessions} sessions) · stop hit first {p.stop_chance_pct}% · reward:risk {p.reward_risk}
        <br />expected per trade {p.expected_return_pct > 0 ? '+' : ''}{p.expected_return_pct}% · past {p.hist_samples} sessions {p.chance_hist_pct}% · {p.sim_paths?.toLocaleString()} simulations {p.chance_sim_pct}%
      </div>
    </button>
  )
}

export default function TopPicks({ runId, refreshKey, onOpen }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    setError('')
    api.getShariahTopPicks(runId, 10).then(setData).catch(e => setError(e.message))
  }, [runId, refreshKey])

  if (error) return <div className="text-xs text-down">{error}</div>
  if (!data) return <div className="text-xs text-secondary flex gap-2"><Loader2 className="w-3.5 h-3.5 animate-spin" /> Picking the best shares…</div>

  const partial = data.analysed < data.universe_size
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <div className="flex items-center gap-2"><Trophy className="w-4 h-4 text-warn" />
          <span className="font-semibold text-primary">Top {data.picks.length} shares to buy</span></div>
        <span className="text-xs text-secondary">
          from {data.analysed} of {data.universe_size} analysed Shariah KSE-100 stocks · {data.candidates} BUY/ACCUMULATE calls ·
          only trades with a positive expected profit are listed
        </span>
      </div>

      {partial && (
        <div className="text-xs text-warn">The run has analysed {data.analysed} of {data.universe_size} stocks — resume or finish it for the full list.</div>
      )}

      {data.picks.length === 0 ? (
        <div className="panel p-5 text-sm text-secondary">
          No stock currently offers a positive expected profit at its suggested entry, stop and target. That is a real
          signal (weak market), not an error — sitting out is a valid position.
        </div>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
          {data.picks.map(p => <PickCard key={p.symbol} p={p} onOpen={onOpen} />)}
        </div>
      )}

      {data.rejected_negative_ev?.length > 0 && (
        <div className="text-[11px] text-muted">
          Left out (negative expected profit): {data.rejected_negative_ev.map(r => `${r.symbol} ${r.chance_pct}%`).join(', ')}
        </div>
      )}
      <div className="text-[11px] text-muted flex gap-1.5"><Info className="w-3.5 h-3.5 shrink-0 mt-0.5" />
        <span>{data.method} {data.disclaimer}</span></div>
    </div>
  )
}
