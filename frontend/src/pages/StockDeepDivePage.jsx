import { useState, useEffect } from 'react'
import { api } from '../api'
import { tierAtLeast } from '../components/PaywallStub'
import { StarButton } from '../favorites'
import {
  PriceChart, RSIChart, VolumeChart, ChartLegend,
  TIMEFRAMES,
} from '../components/StockCharts'

// ── Helpers ──────────────────────────────────────────────────────────────

const signalTone = (sig) =>
  sig?.includes('BUY')  ? { text: 'text-up',   bg: 'bg-up' } :
  sig?.includes('SELL') ? { text: 'text-down', bg: 'bg-down' } :
  { text: 'text-warn', bg: 'bg-warn' }

function gotoPricing() {
  window.dispatchEvent(new CustomEvent('psx:goto', { detail: 'pricing' }))
}

function NewsList({ articles, emptyLabel }) {
  if (!articles?.length) {
    return <p className="text-muted text-sm font-mono py-3">› {emptyLabel}</p>
  }
  return (
    <div className="divide-y divide-line">
      {articles.map((a, i) => {
        const inner = (
          <div className="flex items-baseline gap-3 py-2.5">
            <span className="font-mono text-[10px] uppercase tracking-wider text-info flex-shrink-0 w-20 truncate">
              {a.source || 'WIRE'}
            </span>
            <p className="text-sm text-primary leading-snug min-w-0">{a.title}</p>
          </div>
        )
        return a.link
          ? <a key={i} href={a.link} target="_blank" rel="noopener noreferrer" className="block hover:opacity-80 transition-opacity">{inner}</a>
          : <div key={i}>{inner}</div>
      })}
    </div>
  )
}

// ── AI Verdict ─────────────────────────────────────────────────────────────

function Verdict({ state, verdict }) {
  if (state === 'locked') {
    return (
      <div className="panel panel-violet p-5 space-y-3">
        <div className="eyebrow text-violet">AI Trader Brief · LOCKED</div>
        <p className="text-secondary text-sm leading-relaxed">
          The deep 10-step AI verdict (entry · targets · stop-loss · reasoning, plus NCCPL
          insider and sector-rotation reads) is part of the <strong className="text-primary">Pro</strong> desk.
          Charts and news above are open to everyone.
        </p>
        <button onClick={gotoPricing} className="btn btn-primary">Upgrade to Pro →</button>
      </div>
    )
  }
  if (state === 'loading') {
    return (
      <div className="panel panel-violet p-5 space-y-2 animate-pulse">
        <div className="eyebrow text-violet mb-3">AI Trader Brief · running…</div>
        {[90, 70, 80, 60].map((w, i) => <div key={i} className="h-3 bg-raised rounded" style={{ width: `${w}%` }} />)}
      </div>
    )
  }
  if (state === 'error' || verdict?.error) {
    return (
      <div className="panel panel-violet p-5">
        <div className="eyebrow text-violet mb-2">AI Trader Brief</div>
        <p className="font-mono text-xs uppercase tracking-wider text-danger">
          › {verdict?.error || 'Analysis failed. Check API key & server.'}
        </p>
      </div>
    )
  }

  const p = verdict?.prediction
  if (!p) return null

  return (
    <div className="panel panel-violet p-5 space-y-4">
      <div className="eyebrow text-violet">AI Trader Brief · 10-step</div>

      {/* Headline signal */}
      <div>
        <div className="eyebrow mb-1">VERDICT</div>
        <div className="flex items-baseline justify-between gap-4">
          <div className={`font-display font-bold text-3xl tracking-tight ${signalTone(p.signal).text}`}>
            {p.signal?.replace('_', ' ')}
          </div>
          <div className="text-right">
            <div className="eyebrow">CONFIDENCE</div>
            <div className={`font-mono text-2xl num font-semibold ${signalTone(p.signal).text}`}>
              {p.confidence}<span className="text-muted text-sm"> /100</span>
            </div>
          </div>
        </div>
        <div className="h-px bg-line mt-2 relative">
          <div className={`absolute inset-y-0 left-0 ${signalTone(p.signal).bg}`}
            style={{ width: `${p.confidence}%`, height: '2px', top: '-1px' }} />
        </div>
      </div>

      {/* Entry / Targets / SL */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-x-6 gap-y-3 font-mono">
        <div><div className="eyebrow mb-0.5">ENTRY</div><div className="text-primary num text-sm">{p.entry_low} <span className="text-muted">·</span> {p.entry_high}</div></div>
        <div><div className="eyebrow mb-0.5">TARGET 1</div><div className="num text-sm text-up">{p.target1 ?? '—'}</div></div>
        <div><div className="eyebrow mb-0.5">TARGET 2</div><div className="num text-sm text-up">{p.target2 ?? '—'}</div></div>
        <div><div className="eyebrow mb-0.5">STOP LOSS</div><div className="num text-sm text-down">{p.stop_loss ?? '—'}</div></div>
      </div>

      {p.time_horizon && (
        <div className="border-t border-line pt-2 flex items-baseline gap-2">
          <span className="eyebrow">HORIZON</span>
          <span className="font-mono text-sm text-primary">{p.time_horizon}</span>
        </div>
      )}

      {p.key_catalyst && (
        <div className="flex items-baseline gap-2">
          <span className="eyebrow">CATALYST</span>
          <span className="text-secondary text-sm">{p.key_catalyst}</span>
        </div>
      )}

      {p.reasoning && (
        <div className="text-sm text-primary leading-relaxed font-sans border-l-2 border-violet pl-3">
          {p.reasoning}
        </div>
      )}

      {/* Assessments grid — the richer fields the deep path fills in */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {[
          ['TREND',    p.trend_assessment],
          ['MOMENTUM', p.momentum_assessment],
          ['NCCPL · INSIDER / FOREIGN', p.nccpl_assessment],
          ['SECTOR',   p.sector_assessment],
        ].filter(([, v]) => v).map(([label, v]) => (
          <div key={label}>
            <div className="eyebrow mb-1">{label}</div>
            <div className="text-secondary text-sm leading-snug">{v}</div>
          </div>
        ))}
      </div>

      {p.risk_factors?.length > 0 && (
        <div>
          <div className="eyebrow mb-1.5">RISK</div>
          <ul className="space-y-1">
            {p.risk_factors.map((r, i) => (
              <li key={i} className="flex items-start gap-2 text-sm text-secondary">
                <span className="text-warn">—</span><span>{r}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <p className="font-mono text-[10px] uppercase tracking-wider text-muted pt-2 border-t border-line">
        Not financial advice. Do your own research.
      </p>
    </div>
  )
}

// ── Evidence the AI reasoned over ──────────────────────────────────────────

function Evidence({ verdict }) {
  const ev = verdict?.evidence
  if (!ev) return null
  const stockN  = ev.stock_news?.length  || 0
  const marketN = ev.market_news?.length || 0
  const candles = ev.candles?.length     || 0
  const nccpl   = (ev.nccpl || []).filter(l => l && !l.startsWith('No NCCPL'))

  return (
    <details className="panel p-4" open>
      <summary className="eyebrow text-primary cursor-pointer select-none">
        What the AI considered
      </summary>
      <div className="mt-3 space-y-3 text-sm">
        <div className="flex flex-wrap gap-2 font-mono text-[10px] uppercase tracking-wider">
          <span className="px-2 py-0.5 rounded-full bg-raised text-secondary">{candles} candles · 6mo</span>
          <span className="px-2 py-0.5 rounded-full bg-raised text-secondary">{stockN} stock news</span>
          <span className="px-2 py-0.5 rounded-full bg-raised text-secondary">{marketN} macro news</span>
          <span className="px-2 py-0.5 rounded-full bg-raised text-secondary">{nccpl.length} NCCPL signal{nccpl.length === 1 ? '' : 's'}</span>
        </div>

        {ev.ph_signals && (
          <div>
            <div className="eyebrow mb-1">TECHNICAL SIGNALS (rolling store)</div>
            <pre className="text-secondary text-xs whitespace-pre-wrap font-mono leading-snug bg-inset rounded-lg p-2">{ev.ph_signals}</pre>
          </div>
        )}

        {nccpl.length > 0 && (
          <div>
            <div className="eyebrow mb-1">NCCPL · INSIDER / FOREIGN</div>
            <ul className="space-y-0.5">
              {nccpl.map((l, i) => <li key={i} className="text-secondary text-xs font-mono">‣ {l}</li>)}
            </ul>
          </div>
        )}

        {ev.sector_text && (
          <div>
            <div className="eyebrow mb-1">SECTOR PEERS</div>
            <pre className="text-secondary text-xs whitespace-pre-wrap font-mono leading-snug max-h-48 overflow-y-auto bg-inset rounded-lg p-2">{ev.sector_text}</pre>
          </div>
        )}
      </div>
    </details>
  )
}

// ── Per-stock section ────────────────────────────────────────────────────

function StockSection({ symbol, verdict, verdictState, index, favorites, onToggleFavorite }) {
  const [timeframe, setTimeframe]       = useState('3M')
  const [chartData, setChartData]       = useState(null)
  const [chartLoading, setChartLoading] = useState(true)
  const [chartError, setChartError]     = useState('')
  const [news, setNews]                 = useState(null)

  // Chart — refetch when symbol or timeframe changes
  useEffect(() => {
    let alive = true
    setChartLoading(true); setChartError('')
    api.getHistorical(symbol, timeframe)
      .then(d => { if (!alive) return; d.error ? setChartError(d.error) : setChartData(d) })
      .catch(e => alive && setChartError(e.message))
      .finally(() => alive && setChartLoading(false))
    return () => { alive = false }
  }, [symbol, timeframe])

  // News — instant fetch on mount (ticker-matched); company name refines matching once known
  useEffect(() => {
    let alive = true
    api.getStockNews(symbol).then(d => alive && setNews(d)).catch(() => {})
    return () => { alive = false }
  }, [symbol])

  const ohlcv = chartData?.ohlcv || []
  const ta    = chartData?.ta    || {}
  const info  = chartData?.info  || {}

  // Prefer the company-matched news the AI reasoned over; fall back to the quick endpoint
  const stockNews  = verdict?.evidence?.stock_news?.length  ? verdict.evidence.stock_news  : (news?.stock_news  || [])
  const marketNews = verdict?.evidence?.market_news?.length ? verdict.evidence.market_news : (news?.market_news || [])

  // Hero header numbers
  let chg = 0, chgp = 0, last = null
  if (ohlcv.length) {
    last = ohlcv[ohlcv.length - 1]
    const prev = ohlcv.length > 1 ? ohlcv[ohlcv.length - 2] : last
    chg  = last.close - prev.close
    chgp = prev.close ? (chg / prev.close * 100) : 0
  }
  const up = chg >= 0

  return (
    <section className="anim-rise" style={{ animationDelay: `${Math.min(index, 5) * 60}ms` }}>
      {/* Section masthead */}
      <div className="flex items-baseline justify-between gap-6 border-b border-line pb-3">
        <div className="flex items-baseline gap-3">
          <span className="font-mono text-muted text-xs">{String(index + 1).padStart(2, '0')}</span>
          <span className="ticker text-2xl">{symbol}</span>
          {onToggleFavorite && (
            <StarButton symbol={symbol} favorites={favorites} onToggle={onToggleFavorite} variant="pill" />
          )}
          {info.name && <span className="text-muted text-sm hidden md:inline">{info.name}</span>}
        </div>
        <div className="eyebrow">{info.sector || 'PSX'}</div>
      </div>

      <div className="grid grid-cols-12 gap-6 pt-5">
        {/* LEFT — chart + fundamentals */}
        <div className="col-span-12 xl:col-span-7 space-y-4 min-w-0">
          {/* Hero price + timeframe */}
          <div className="flex items-end justify-between gap-6 flex-wrap">
            <div>
              {last ? (
                <>
                  <div className={`hero-num ${up ? 'hero-num-up' : 'hero-num-down'}`}>
                    {up ? '▲' : '▼'}{Math.abs(chgp).toFixed(2)}<span className="text-2xl">%</span>
                  </div>
                  <div className="font-mono text-secondary text-sm mt-1 num">
                    Rs {last.close.toFixed(2)}<span className="text-muted"> · </span>{up ? '+' : '−'}{Math.abs(chg).toFixed(2)}
                  </div>
                </>
              ) : <div className="text-muted text-sm font-mono">› no price data</div>}
            </div>
            <div className="flex gap-4">
              {TIMEFRAMES.map(tf => (
                <button key={tf} onClick={() => setTimeframe(tf)}
                  className={`font-mono text-xs uppercase tracking-wider pb-1 transition-colors border-b-2 ${
                    timeframe === tf ? 'text-primary border-accent' : 'text-muted border-transparent'
                  }`}>
                  {tf}
                </button>
              ))}
            </div>
          </div>

          {/* Charts */}
          <div className="panel panel-accent">
            {chartError && (
              <div className="p-8 text-center">
                <div className="eyebrow mb-2 text-danger">ERROR</div>
                <p className="text-secondary text-sm">{chartError}</p>
              </div>
            )}
            {chartLoading && !chartError && (
              <div className="h-80 flex items-center justify-center">
                <div className="font-mono text-xs uppercase tracking-wider text-muted animate-pulse">› loading market data…</div>
              </div>
            )}
            {!chartLoading && ohlcv.length > 0 && (
              <>
                <div className="px-3 pt-3"><PriceChart ohlcv={ohlcv} ta={ta} /><ChartLegend /></div>
                {ta?.rsi?.length > 0 && (
                  <div className="border-t border-line px-3 pt-2">
                    <div className="eyebrow px-1 mb-1">RSI · 14</div>
                    <RSIChart rsiData={ta.rsi} />
                  </div>
                )}
                <div className="border-t border-line px-3 pt-2 pb-1">
                  <div className="eyebrow px-1 mb-1">Volume</div>
                  <VolumeChart ohlcv={ohlcv} volSma20={ta?.vol_sma20} />
                </div>
              </>
            )}
          </div>

          {/* Fundamentals */}
          {info.pe_ratio && (
            <div className="grid grid-cols-2 md:grid-cols-5 gap-x-6 gap-y-3 panel-bare pt-4">
              {[
                { label: 'P/E',       value: Number(info.pe_ratio).toFixed(1) },
                { label: 'P/B',       value: Number(info.pb_ratio).toFixed(2) },
                { label: 'DIV YIELD', value: info.div_yield ? `${(info.div_yield * 100).toFixed(2)}%` : '—' },
                { label: 'AVG VOL',   value: info.avg_volume ? `${(info.avg_volume / 1e6).toFixed(1)}M` : '—' },
                { label: 'MKT CAP',   value: info.market_cap ? `Rs ${(info.market_cap / 1e9).toFixed(1)}B` : '—' },
              ].map(({ label, value }) => (
                <div key={label}>
                  <div className="eyebrow mb-1">{label}</div>
                  <div className="font-mono text-primary text-base num">{value}</div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* RIGHT — verdict + news */}
        <div className="col-span-12 xl:col-span-5 space-y-4">
          <Verdict state={verdictState} verdict={verdict} />
          {verdictState === 'done' && <Evidence verdict={verdict} />}

          <div className="panel panel-info">
            <div className="px-4 pt-3 pb-2 border-b border-line flex items-baseline justify-between">
              <div className="eyebrow text-info">News · {symbol}</div>
              <div className="eyebrow">{stockNews.length} stories</div>
            </div>
            <div className="px-4 max-h-72 overflow-y-auto">
              <NewsList articles={stockNews} emptyLabel={`No ${symbol}-specific stories in the last 2 days.`} />
            </div>
          </div>

          {marketNews.length > 0 && (
            <div className="panel panel-info">
              <div className="px-4 pt-3 pb-2 border-b border-line flex items-baseline justify-between">
                <div className="eyebrow text-info">Macro · market-wide</div>
                <div className="eyebrow">{marketNews.length}</div>
              </div>
              <div className="px-4 max-h-56 overflow-y-auto">
                <NewsList articles={marketNews} emptyLabel="No macro news." />
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

// ══════════════════════════════════════════════════════════════════════════
//   MAIN PAGE
// ══════════════════════════════════════════════════════════════════════════

export default function StockDeepDivePage({ symbols = [], articles = [], favorites, onToggleFavorite }) {
  const [verdicts, setVerdicts]   = useState({})       // symbol -> {prediction,...} | {error}
  const [state, setState]         = useState('idle')   // idle | loading | done | locked | error
  const [errMsg, setErrMsg]       = useState('')
  const isPro = tierAtLeast('pro')

  useEffect(() => {
    if (!symbols.length) { setState('idle'); return }
    if (!isPro)          { setState('locked'); return }

    let alive = true
    setState('loading'); setVerdicts({}); setErrMsg('')
    api.analyzeStockBatch(symbols)
      .then(data => {
        if (!alive) return
        const map = {}
        ;(data.results || []).forEach(r => { map[r.symbol] = r })
        ;(data.errors  || []).forEach(r => { map[r.symbol] = r })
        setVerdicts(map)
        setState('done')
      })
      .catch(e => { if (alive) { setErrMsg(e.message || 'Analysis failed'); setState('error') } })
    return () => { alive = false }
  }, [symbols.join(','), isPro])

  // Empty state — no stocks selected
  if (!symbols.length) {
    return (
      <div className="max-w-2xl mx-auto text-center py-20 anim-rise">
        <div className="eyebrow-accent mb-3">DEEP DIVE</div>
        <h2 className="masthead text-3xl mb-4">Nothing selected yet.</h2>
        <p className="text-secondary text-sm leading-relaxed">
          Pick one or more stocks from the <strong className="text-primary">Live Desk</strong> (chips or the
          Multi-Stock Screener) or the <strong className="text-primary">Newsroom</strong>, then hit
          <span className="font-mono text-primary"> Deep Dive →</span>. Each stock opens here with its chart,
          candles, the AI 10-step verdict, and the news specific to it.
        </p>
      </div>
    )
  }

  // The verdict state passed to each section
  const sectionVerdictState = state === 'locked' ? 'locked'
    : state === 'loading' ? 'loading'
    : state === 'error'   ? 'error'
    : 'done'

  return (
    <div className="max-w-[1700px] mx-auto space-y-12">
      {/* Page header */}
      <div className="flex items-baseline justify-between gap-6">
        <div>
          <div className="eyebrow-accent mb-1">DEEP DIVE</div>
          <h2 className="masthead text-2xl lg:text-3xl">
            {symbols.length} stock{symbols.length > 1 ? 's' : ''} · full briefing
          </h2>
        </div>
        <div className="font-mono text-[10px] uppercase tracking-wider text-muted hidden md:flex items-center gap-2">
          <span className={`dot ${state === 'done' ? 'bg-up' : state === 'locked' ? 'bg-down' : 'bg-muted'}`} />
          {state === 'loading' ? 'AI ANALYSING…' : state === 'locked' ? 'VERDICTS LOCKED · PRO' : state === 'done' ? 'AI COMPLETE' : ''}
        </div>
      </div>

      {/* Analysis error (e.g. monthly limit reached, or Anthropic not configured) */}
      {state === 'error' && errMsg && (
        <div className="panel p-4 border-l-2 border-l-danger">
          <div className="eyebrow mb-1 text-danger">ANALYSIS UNAVAILABLE</div>
          <p className="text-primary text-sm">{errMsg}</p>
          <p className="text-muted text-xs mt-1 font-mono">Charts and news below still load normally.</p>
        </div>
      )}

      {/* Selected-news strip (from Newsroom) */}
      {articles?.length > 0 && (
        <div className="panel p-4">
          <div className="eyebrow text-primary mb-2">Your selected news · {articles.length}</div>
          <NewsList
            articles={articles.slice(0, 12).map(a => ({ title: a.title, source: a.source, link: a.link }))}
            emptyLabel="No articles."
          />
        </div>
      )}

      {/* One full section per stock — stacked */}
      {symbols.map((sym, i) => (
        <StockSection
          key={sym}
          symbol={sym}
          index={i}
          verdict={verdicts[sym]}
          verdictState={verdicts[sym]?.error ? 'error' : sectionVerdictState}
          favorites={favorites}
          onToggleFavorite={onToggleFavorite}
        />
      ))}
    </div>
  )
}
