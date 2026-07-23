import { useState, useEffect } from 'react'
import {
  FileText, RefreshCw, TrendingUp, TrendingDown, Minus,
  Loader2, AlertCircle, ShieldAlert, Star
} from 'lucide-react'
import { api } from '../api'
import PaywallStub, { tierAtLeast } from '../components/PaywallStub'

function sentimentBadge(bias) {
  const map = {
    BULLISH:  'bias bias-bull',
    BEARISH:  'bias bias-bear',
    NEUTRAL:  'bias bias-neutral',
    CAUTIOUS: 'bias bias-caution',
    MIXED:    'bias bias-caution',
  }
  return map[bias] || 'bias bias-neutral'
}

function confidenceDot(c) {
  return {
    HIGH:   'bg-up',
    MEDIUM: 'bg-warn',
    LOW:    'bg-down',
  }[c] || 'bg-muted'
}

function PickRow({ pick, action }) {
  const isBuy = action === 'BUY'

  return (
    <tr className="border-b border-line hover:bg-raised transition-colors align-top">
      <td className="px-3 py-3">
        <div className="flex items-center gap-2">
          <span className="font-mono font-bold text-primary text-sm">{pick.symbol}</span>
          {pick.shariah_compliant && <span className="text-warn text-xs" title="Shariah compliant">☪</span>}
          {pick.kmi_index && <span className="text-xs text-warn">{pick.kmi_index}</span>}
        </div>
        <p className="text-xs text-muted mt-0.5">{pick.company_name || pick.sector}</p>
      </td>
      <td className="px-3 py-3 text-right">
        <p className="font-mono text-primary text-sm">Rs {pick.current_price}</p>
      </td>
      {isBuy && (
        <>
          <td className="px-3 py-3 text-right">
            <p className="font-mono text-secondary text-sm">{pick.entry_range || '—'}</p>
          </td>
          <td className="px-3 py-3 text-right">
            <p className="font-mono text-up text-sm font-semibold">{pick.target_price || '—'}</p>
          </td>
          <td className="px-3 py-3 text-right">
            <p className="font-mono text-down text-sm">{pick.stop_loss || '—'}</p>
          </td>
        </>
      )}
      <td className="px-3 py-3">
        <div className="flex items-center gap-1.5">
          <span className={`w-2 h-2 rounded-full flex-shrink-0 ${confidenceDot(pick.confidence)}`} />
          <span className="text-xs text-secondary">{pick.confidence}</span>
        </div>
      </td>
      <td className="px-3 py-3 max-w-xs">
        <p className="text-xs text-secondary leading-relaxed line-clamp-3">{pick.reasoning || pick.reason}</p>
        {pick.risk && (
          <p className="text-xs text-warn mt-1">⚠ {pick.risk}</p>
        )}
      </td>
    </tr>
  )
}

function PortfolioSection({ title, portfolio, isKMI = false }) {
  if (!portfolio) return null
  const buys   = portfolio.buy_picks   || []
  const avoids = portfolio.avoid_picks || []
  const note   = portfolio.note || ''

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <h3 className="text-lg font-bold text-primary">{title}</h3>
        {isKMI && <span className="bias bias-caution">☪ Shariah Only</span>}
        {note && <p className="text-xs text-muted">{note}</p>}
      </div>

      {/* BUY table */}
      {buys.length > 0 && (
        <div>
          <div className="flex items-center gap-2 mb-2">
            <TrendingUp className="w-4 h-4 text-up" />
            <h4 className="text-sm font-semibold text-up">BUY Picks ({buys.length})</h4>
          </div>
          <div className="panel overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-line-strong bg-inset">
                    <th className="px-3 py-2 text-left text-xs text-muted">Stock</th>
                    <th className="px-3 py-2 text-right text-xs text-muted">Price</th>
                    <th className="px-3 py-2 text-right text-xs text-muted">Entry</th>
                    <th className="px-3 py-2 text-right text-xs text-up">Target</th>
                    <th className="px-3 py-2 text-right text-xs text-down">Stop Loss</th>
                    <th className="px-3 py-2 text-left text-xs text-muted">Conf.</th>
                    <th className="px-3 py-2 text-left text-xs text-muted">Reasoning</th>
                  </tr>
                </thead>
                <tbody>
                  {buys.map((pick, i) => (
                    <PickRow key={i} pick={pick} action="BUY" />
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* AVOID table */}
      {avoids.length > 0 && (
        <div>
          <div className="flex items-center gap-2 mb-2">
            <ShieldAlert className="w-4 h-4 text-down" />
            <h4 className="text-sm font-semibold text-down">AVOID ({avoids.length})</h4>
          </div>
          <div className="panel overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-line-strong bg-inset">
                    <th className="px-3 py-2 text-left text-xs text-muted">Stock</th>
                    <th className="px-3 py-2 text-right text-xs text-muted">Price</th>
                    <th className="px-3 py-2 text-left text-xs text-muted">Conf.</th>
                    <th className="px-3 py-2 text-left text-xs text-muted">Reasoning</th>
                  </tr>
                </thead>
                <tbody>
                  {avoids.map((pick, i) => (
                    <PickRow key={i} pick={pick} action="AVOID" />
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default function ReportPage() {
  const [data, setData]       = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError]     = useState('')
  const [tab, setTab]         = useState('conventional')

  // BASIC-tier required: this page reveals every BUY/AVOID pick.
  if (!tierAtLeast('basic')) {
    return (
      <PaywallStub
        required="basic"
        pageLabel="Today's Brief"
        reason="Today's Brief is where the AI crew's 10 BUY + 10 AVOID picks live — with entry zones, targets, stop-losses, and the news catalyst behind every call."
      />
    )
  }

  function load() {
    setLoading(true)
    setError('')
    api.getReport()
      .then(setData)
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => { load() }, [])

  const report     = data?.trading_report || data
  const newsBrief  = data?.news_briefing
  const overview   = report?.market_overview || {}
  const conv       = report?.conventional_portfolio
  const shariah    = report?.shariah_portfolio
  const topStories = newsBrief?.top_stories || []
  const macro      = newsBrief?.macro_factors

  const biasIcon = {
    BULLISH: <TrendingUp className="w-4 h-4 text-up" />,
    BEARISH: <TrendingDown className="w-4 h-4 text-down" />,
    NEUTRAL: <Minus className="w-4 h-4 text-secondary" />,
    CAUTIOUS: <AlertCircle className="w-4 h-4 text-warn" />,
  }[overview.session_bias || newsBrief?.overall_sentiment] || <Minus className="w-4 h-4 text-secondary" />

  return (
    <div className="max-w-6xl mx-auto">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-primary">Report</h1>
          <p className="text-secondary text-sm mt-1">Latest AI-generated trading recommendations</p>
        </div>
        <button className="btn-ghost" onClick={load} disabled={loading}>
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {loading && (
        <div className="flex items-center justify-center py-16 gap-3 text-secondary">
          <Loader2 className="w-5 h-5 animate-spin" />
          Loading report…
        </div>
      )}
      {error && !loading && (
        <div className="flex items-center gap-2 bg-down-tint border border-down text-down rounded-lg px-4 py-3 text-sm mb-4">
          <AlertCircle className="w-4 h-4" />
          {error} — run the pipeline first to generate a report.
        </div>
      )}

      {!loading && report && (
        <div className="space-y-6">
          {/* Market overview */}
          <div className="panel panel-violet p-5">
            <div className="flex items-center gap-2 mb-4">
              {biasIcon}
              <h2 className="font-bold text-primary">Market Overview</h2>
              <span className={sentimentBadge(overview.session_bias || newsBrief?.overall_sentiment)}>
                {overview.session_bias || newsBrief?.overall_sentiment || 'N/A'}
              </span>
              {report.report_date && (
                <span className="ml-auto text-xs text-muted">{report.report_date}</span>
              )}
            </div>

            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
              {[
                ['KSE-100', overview.kse100_level, overview.kse100_change_pct],
                ['KSE-100PR', overview.kse100pr_level, null],
                ['KMI-30', overview.kmi30_level, null],
                ['Breadth', overview.market_breadth?.split(',')[0], null],
              ].map(([lbl, val, chg]) => (
                <div key={lbl} className="bg-inset rounded-lg px-3 py-2.5">
                  <p className="text-xs text-muted">{lbl}</p>
                  <p className="text-sm font-bold text-primary font-mono num mt-0.5">{val || '—'}</p>
                  {chg && (
                    <span className={`delta text-[11px] mt-1 ${String(chg).trim().startsWith('-') ? 'delta-down' : 'delta-up'}`}>
                      {String(chg).trim().startsWith('-') || String(chg).trim().startsWith('+') ? chg : `+${chg}`}
                    </span>
                  )}
                </div>
              ))}
            </div>

            {overview.summary && (
              <p className="text-sm text-secondary leading-relaxed">{overview.summary}</p>
            )}
          </div>

          {/* News briefing summary */}
          {topStories.length > 0 && (
            <div className="panel panel-info p-5">
              <h2 className="font-bold text-primary mb-3 flex items-center gap-2">
                <Star className="w-4 h-4 text-warn" />
                Key News Drivers ({topStories.length})
              </h2>
              <div className="space-y-3">
                {topStories.slice(0, 5).map((s, i) => {
                  const impactChip = {POSITIVE:'chip-up', NEGATIVE:'chip-down', NEUTRAL:'chip-muted'}[s.impact] || 'chip-muted'
                  return (
                    <div key={i} className="border-l-2 border-line-strong pl-3 py-1">
                      <div className="flex items-center gap-2">
                        <span className={`chip ${impactChip}`}>{s.impact}</span>
                        {s.impact_score && <span className="text-xs text-muted">score {s.impact_score}/10</span>}
                      </div>
                      <p className="text-sm text-primary mt-1">{s.headline}</p>
                      {s.trader_action && (
                        <p className="text-xs text-warn mt-1">→ {s.trader_action}</p>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {/* Portfolio tabs */}
          {(conv || shariah) && (
            <div>
              <div className="flex gap-1 mb-4 border-b border-line">
                <button
                  onClick={() => setTab('conventional')}
                  className={`px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-all ${
                    tab === 'conventional'
                      ? 'text-accent border-accent'
                      : 'text-secondary border-transparent hover:text-primary'
                  }`}
                >
                  Conventional Portfolio
                  {conv?.buy_picks && (
                    <span className="ml-2 px-1.5 py-0.5 rounded-full bg-raised text-xs text-secondary">
                      {conv.buy_picks.length} BUY
                    </span>
                  )}
                </button>
                <button
                  onClick={() => setTab('shariah')}
                  className={`px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-all ${
                    tab === 'shariah'
                      ? 'text-warn border-warn'
                      : 'text-secondary border-transparent hover:text-primary'
                  }`}
                >
                  ☪ Shariah Portfolio
                  {shariah?.buy_picks && (
                    <span className="ml-2 px-1.5 py-0.5 rounded-full bg-raised text-xs text-secondary">
                      {shariah.buy_picks.length} BUY
                    </span>
                  )}
                </button>
              </div>

              {tab === 'conventional' && (
                <PortfolioSection title="Conventional Portfolio" portfolio={conv} />
              )}
              {tab === 'shariah' && (
                <PortfolioSection title="Shariah Portfolio (KMI)" portfolio={shariah} isKMI />
              )}
            </div>
          )}

          {/* Macro note */}
          {macro && (
            <div className="panel p-5">
              <h2 className="font-bold text-primary mb-3">Macro Factors</h2>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-sm">
                {[
                  ['PKR/USD',       macro.pkr_usd],
                  ['SBP Policy',    macro.sbp_policy_rate],
                  ['IMF Status',    macro.imf_status],
                  ['Inflation',     macro.inflation],
                  ['Oil Prices',    macro.oil_prices],
                ].filter(([, v]) => v).map(([lbl, val]) => (
                  <div key={lbl} className="bg-inset rounded-lg px-3 py-2">
                    <p className="text-xs text-muted">{lbl}</p>
                    <p className="text-secondary mt-0.5">{val}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Disclaimer */}
          <p className="text-xs text-muted text-center">
            {report.disclaimer || 'For educational purposes only. Not financial advice. Always do your own research.'}
          </p>
        </div>
      )}

      {!loading && !error && !report && (
        <div className="text-center py-16">
          <FileText className="w-12 h-12 text-muted mx-auto mb-3" />
          <p className="text-secondary">No report found.</p>
          <p className="text-muted text-sm mt-1">Run the pipeline to generate a trading report.</p>
        </div>
      )}
    </div>
  )
}
