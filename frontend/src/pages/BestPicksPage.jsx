import { useState, useEffect } from 'react'
import { AlertTriangle, TrendingUp, Loader2, RefreshCw } from 'lucide-react'
import { api } from '../api'

const SENTIMENT_CLS = {
  BULLISH: 'text-up', BEARISH: 'text-down',
  NEUTRAL: 'text-secondary', MIXED: 'text-warn',
}

function FactorBadge({ label, value }) {
  if (!value) return null
  const pos = value > 0
  return (
    <span
      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full font-mono text-[10px] ${
        pos ? 'text-up bg-up-tint' : 'text-down bg-down-tint'
      }`}
      title={`${label} contribution`}
    >
      {label} {pos ? '+' : ''}{value}
    </span>
  )
}

function PickRow({ pick, rank }) {
  const chg = Number(String(pick.change_pct ?? '0').replace(/[%,]/g, '')) || 0
  const up = chg >= 0
  const f = pick.factors || {}
  return (
    <div className="panel panel-violet p-3 flex flex-col gap-2">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <span className="font-mono text-xs text-muted w-6 text-right">#{rank}</span>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="ticker text-lg">{pick.symbol}</span>
              {pick.shariah_compliant && (
                <span className="font-mono text-[9px] px-1.5 py-0.5 rounded-full text-accent-strong bg-accent-tint">
                  {pick.kmi_index || 'SHARIAH'}
                </span>
              )}
            </div>
            <div className="text-xs text-secondary truncate">{pick.sector || 'Unknown sector'}</div>
          </div>
        </div>
        <div className="text-right">
          <div className={`font-mono text-xl num ${pick.composite_score >= 0 ? 'text-up' : 'text-down'}`}>
            {pick.composite_score > 0 ? '+' : ''}{pick.composite_score}
          </div>
          <div className="font-mono text-[10px] text-muted">score</div>
        </div>
      </div>

      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-1.5 flex-wrap">
          <FactorBadge label="TECH" value={f.technical} />
          <FactorBadge label="SECT" value={f.sector} />
          <FactorBadge label="NCCPL" value={f.nccpl} />
          <FactorBadge label="NEWS" value={f.news} />
          {pick.insider_signal && (
            <span className="font-mono text-[10px] px-1.5 py-0.5 rounded-full bg-raised text-secondary">{pick.insider_signal}</span>
          )}
          {pick.fipi_signal && (
            <span className="font-mono text-[10px] px-1.5 py-0.5 rounded-full bg-raised text-secondary">{pick.fipi_signal}</span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <span className="font-mono text-xs num text-primary">Rs {pick.current_price || '—'}</span>
          <span className={`delta text-[10px] ${up ? 'delta-up' : 'delta-down'}`}>
            {up ? '+' : '−'}{Math.abs(chg).toFixed(2)}%
          </span>
        </div>
      </div>

      {pick.rationale && pick.rationale !== 'no notable signal' && (
        <div className="text-xs text-secondary">{pick.rationale}</div>
      )}
    </div>
  )
}

export default function BestPicksPage() {
  const [data, setData]       = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError]     = useState('')
  const [tab, setTab]         = useState('conventional')

  function load() {
    setLoading(true); setError('')
    api.getBestPicks(15)
      .then(setData)
      .catch(e => setError(e.message || 'Failed to load best picks'))
      .finally(() => setLoading(false))
  }
  useEffect(() => { load() }, [])

  if (loading) {
    return (
      <div className="max-w-2xl mx-auto text-center py-24 text-secondary">
        <Loader2 className="w-6 h-6 animate-spin inline" /> <span className="ml-2">Ranking the universe…</span>
      </div>
    )
  }
  if (error) {
    return (
      <div className="max-w-2xl mx-auto text-center py-20 anim-rise">
        <div className="eyebrow-accent mb-3">BEST PICKS</div>
        <h2 className="masthead text-2xl mb-4">Couldn’t load best picks.</h2>
        <p className="text-secondary text-sm">{error}</p>
        <button onClick={load} className="btn-ghost text-xs mt-4"><RefreshCw className="w-3.5 h-3.5" /> Retry</button>
      </div>
    )
  }

  const side = data?.[tab] || { picks: [], concentration: {} }
  const picks = side.picks || []
  const conc  = side.concentration || {}
  const overall = (data?.news_overall || '').toUpperCase()

  return (
    <div className="max-w-[1100px] mx-auto anim-rise">
      <div className="flex items-baseline justify-between border-b border-line pb-3">
        <div>
          <div className="eyebrow-accent mb-1">BEST PICKS · ADMIN</div>
          <h2 className="masthead text-2xl lg:text-3xl flex items-center gap-2">
            <TrendingUp className="w-6 h-6 text-up" />
            Best stocks to invest
          </h2>
          <p className="text-xs text-secondary mt-1">
            Composite rank over technicals · sector momentum · NCCPL flows · news.
            Universe: {data?.universe_size ?? 0} liquid stocks.
            {data?.as_of ? ` · As of ${String(data.as_of).slice(0, 16).replace('T', ' ')}` : ''}
          </p>
        </div>
        <div className="flex items-center gap-3">
          {overall && (
            <span className={`font-mono text-[10px] uppercase tracking-wider px-2 py-1 rounded-full bg-raised ${SENTIMENT_CLS[overall] || 'text-secondary'}`}>
              News: {overall}{data?.news_stale ? ' (stale)' : ''}
            </span>
          )}
          <button onClick={load} className="btn-ghost text-xs"><RefreshCw className="w-3.5 h-3.5" /> Refresh</button>
        </div>
      </div>

      {/* Conventional / Shariah tabs */}
      <div className="flex gap-2 pt-4">
        {[['conventional', 'Conventional'], ['shariah', 'Shariah']].map(([id, label]) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={`px-3 py-1.5 font-mono text-xs uppercase tracking-wider border rounded-lg transition-colors ${
              tab === id
                ? 'bg-accent text-white border-accent'
                : 'text-secondary border-line-strong hover:bg-raised'
            }`}
          >
            {label} ({(data?.[id]?.picks || []).length})
          </button>
        ))}
      </div>

      {/* Concentration flag */}
      {conc.flagged && (
        <div className="flex items-start gap-2 mt-4 px-4 py-3 rounded-lg text-sm bg-warn-tint text-warn">
          <AlertTriangle className="w-4 h-4 mt-0.5 flex-shrink-0" />
          <span>{conc.note}</span>
        </div>
      )}

      {/* Ranked list */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 pt-5">
        {picks.length === 0
          ? <p className="text-secondary text-sm col-span-2">No qualifying stocks — run a data fetch first so the screener has prices &amp; signals.</p>
          : picks.map((p, i) => <PickRow key={p.symbol} pick={p} rank={i + 1} />)
        }
      </div>

      <p className="text-[11px] text-muted mt-6">
        Deterministic ranking — no AI. For research only; not financial advice.
      </p>
    </div>
  )
}
