import { useState, useEffect, useRef } from 'react'
import { api } from '../api'
import { StarButton } from '../favorites'
import {
  PriceChart, RSIChart, VolumeChart, ChartLegend,
  WATCHLIST, TIMEFRAMES,
} from '../components/StockCharts'

// ── Constants ──────────────────────────────────────────────────────────────

const ALL_CHIPS = WATCHLIST

// ── News tag detector — editorial labels, no colour blocks ────────────────

function detectTag(title) {
  const t = title.toLowerCase()
  if (/result|earning|profit|revenue|dividend|quarter/.test(t))  return 'EARNINGS'
  if (/sbp|policy.rate|interest.rate|discount.rate/.test(t))      return 'SBP'
  if (/imf|programme|bailout|tranche/.test(t))                    return 'IMF'
  if (/pkr|rupee|dollar|currency|exchange.rate/.test(t))          return 'PKR · USD'
  if (/inflation|cpi|wpi|prices/.test(t))                         return 'MACRO'
  if (/ipo|listing|offer/.test(t))                                 return 'IPO'
  if (/halt|suspend|inquiry|secp|default/.test(t))                 return 'ALERT'
  if (/oil|crude|opec|petroleum|gas/.test(t))                      return 'OIL'
  if (/war|army|military|india|china|sanction|geopolit/.test(t))  return 'GEO'
  if (/budget|fiscal|tax|finance.minister/.test(t))               return 'BUDGET'
  return 'WIRE'
}

// ── Delta pill — sign + colour, never colour alone ────────────────────────

function DeltaPill({ pct, className = '' }) {
  const v  = pct ?? 0
  const up = v >= 0
  return (
    <span className={`delta ${up ? 'delta-up' : 'delta-down'} ${className}`}>
      {up ? '+' : '−'}{Math.abs(v).toFixed(2)}%
    </span>
  )
}

// ── Ticker Strip ───────────────────────────────────────────────────────────

function TickerStrip({ stocks, onSelect, selected }) {
  const trackRef = useRef()

  useEffect(() => {
    if (!trackRef.current || !stocks.length) return
    const el  = trackRef.current
    let start = null
    let id

    function step(ts) {
      if (!start) start = ts
      const elapsed = ts - start
      el.scrollLeft = (elapsed * 0.04) % (el.scrollWidth / 2)
      id = requestAnimationFrame(step)
    }
    id = requestAnimationFrame(step)
    return () => cancelAnimationFrame(id)
  }, [stocks])

  const doubled = [...stocks, ...stocks]

  return (
    <div className="border-y border-line bg-surface h-9 flex items-center overflow-hidden">
      <div className="flex-shrink-0 px-4 h-full flex items-center gap-2 border-r border-line">
        <span className={`dot ${stocks.length ? 'bg-up dot-pulse' : 'bg-muted'}`} />
        <span className="font-mono text-[10px] tracking-wider text-primary uppercase">LIVE TAPE</span>
      </div>
      <div ref={trackRef} className="flex items-center overflow-hidden whitespace-nowrap flex-1">
        {doubled.map((s, i) => {
          const up = s.change_pct >= 0
          return (
            <button
              key={i}
              onClick={() => onSelect(s.symbol)}
              className={`inline-flex items-center gap-2.5 px-4 h-9 text-xs border-r border-line font-mono flex-shrink-0 transition-colors hover:bg-raised ${
                selected === s.symbol ? 'bg-raised text-primary' : 'text-secondary'
              }`}
            >
              <span className="ticker">{s.symbol}</span>
              <span className="num">{s.price?.toFixed(2) ?? '—'}</span>
              <span className={`num ${up ? 'text-up' : 'text-down'}`}>
                {up ? '+' : '−'}{Math.abs(s.change_pct ?? 0).toFixed(2)}%
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}

// ── OHLC Stats Strip ──────────────────────────────────────────────────────

function StatsBar({ ohlcv, info, ta }) {
  if (!ohlcv?.length) return null
  const last = ohlcv[ohlcv.length - 1]
  const prev = ohlcv.length > 1 ? ohlcv[ohlcv.length - 2] : last
  const chg  = last.close - prev.close
  const chgp = prev.close ? (chg / prev.close * 100) : 0
  const up   = chg >= 0
  const sum = ta?.summary || {}

  const Item = ({ label, value, tone = 'text-primary' }) => (
    <div className="flex items-baseline gap-1.5">
      <span className="eyebrow">{label}</span>
      <span className={`font-mono text-sm num ${tone}`}>{value}</span>
    </div>
  )

  return (
    <div className="flex flex-wrap gap-x-6 gap-y-2 py-3 items-center">
      <Item label="O" value={last.open.toFixed(2)} />
      <Item label="H" value={last.high.toFixed(2)} tone="text-up" />
      <Item label="L" value={last.low.toFixed(2)}  tone="text-down" />
      <Item label="C" value={last.close.toFixed(2)} tone={up ? 'text-up' : 'text-down'} />
      <DeltaPill pct={chgp} />
      <div className="ml-auto flex flex-wrap gap-x-5 gap-y-2">
        {info?.['52w_high'] && <Item label="52W H" value={Number(info['52w_high']).toFixed(2)} />}
        {info?.['52w_low']  && <Item label="52W L" value={Number(info['52w_low']).toFixed(2)} />}
        {sum.rsi && (
          <Item
            label="RSI"
            value={sum.rsi.toFixed(1)}
            tone={sum.rsi > 70 ? 'text-down' : sum.rsi < 30 ? 'text-up' : 'text-primary'}
          />
        )}
        {sum.trend && <Item label="TREND" value={sum.trend.replace(/_/g, ' ')} />}
      </div>
    </div>
  )
}

// ── News Feed ─────────────────────────────────────────────────────────────

function NewsFeed() {
  const [articles, setArticles] = useState([])
  const [loading,  setLoading]  = useState(true)

  useEffect(() => {
    api.getNews().then(data => {
      const all = []
      const addArticles = (source, arr) =>
        arr?.forEach(a => { if (a.title) all.push({ ...a, _source: source }) })

      addArticles('Google News',   data?.google_news?.articles)
      addArticles('Dawn Business', data?.dawn_business?.rss?.articles)
      addArticles('Profit.pk',     data?.profit_pakistan?.rss?.articles)
      addArticles('General News',  data?.general_news?.articles)

      const seen = new Set()
      const deduped = all.filter(a => {
        const key = a.title.slice(0, 40)
        if (seen.has(key)) return false
        seen.add(key)
        return true
      })

      setArticles(deduped.slice(0, 40))
    }).catch(() => {}).finally(() => setLoading(false))
  }, [])

  return (
    <div className="panel panel-info">
      <div className="px-4 pt-3 pb-2 border-b border-line flex items-baseline justify-between">
        <div className="eyebrow text-info">The Wire</div>
        <div className="eyebrow">{articles.length} stories</div>
      </div>
      <div className="max-h-80 overflow-y-auto">
        {loading && <div className="p-4 text-center text-muted text-sm font-mono">› loading wire…</div>}
        {!loading && articles.length === 0 && (
          <div className="p-4 text-center text-muted text-sm">
            No wire yet — run the pipeline to fetch.
          </div>
        )}
        {articles.map((a, i) => {
          const tag = detectTag(a.title)
          return (
            <a
              key={i}
              href={a.link}
              target="_blank"
              rel="noopener noreferrer"
              className="block px-4 py-3 hover:bg-raised border-b border-line last:border-b-0 group"
            >
              <div className="flex items-baseline gap-3">
                <span className="font-mono text-[10px] uppercase tracking-wider text-info flex-shrink-0 w-16">
                  {tag}
                </span>
                <div className="min-w-0">
                  <p className="text-sm text-primary leading-snug">
                    {a.title}
                  </p>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-muted mt-1">{a._source}</p>
                </div>
              </div>
            </a>
          )
        })}
      </div>
    </div>
  )
}

// ── Stock Chips ───────────────────────────────────────────────────────────

function StockChips({ selected, onSelect, liveStocks, favorites, onToggleFavorite }) {
  const [customSym, setCustomSym] = useState('')
  const priceMap = Object.fromEntries((liveStocks || []).map(s => [s.symbol, s]))

  const submitCustom = (e) => {
    e.preventDefault()
    const sym = customSym.trim().toUpperCase()
    if (sym) { onSelect(sym); setCustomSym('') }
  }

  // Favorites pin to the front; the rest of the watchlist follows (deduped).
  const favs = [...(favorites || [])]
  const chips = [...favs, ...ALL_CHIPS.filter(s => !favorites?.has(s))]

  return (
    <div className="space-y-3 flex-1">
      <div className="flex flex-wrap gap-x-4 gap-y-2">
        {chips.map(sym => {
          const live = priceMap[sym]
          const up   = live ? live.change_pct >= 0 : true
          const active = selected === sym
          return (
            <span key={sym} className="inline-flex items-center gap-1.5">
              {onToggleFavorite && (
                <StarButton symbol={sym} favorites={favorites} onToggle={onToggleFavorite} size={14} />
              )}
              <button
                onClick={() => onSelect(sym)}
                className={`font-mono text-xs uppercase tracking-wider transition-colors flex items-baseline gap-2 pb-1 border-b-2 ${
                  active ? 'text-primary border-accent' : 'text-secondary border-transparent'
                }`}
              >
                <span>{sym}</span>
                {live && (
                  <span className={`num text-[10px] ${up ? 'text-up' : 'text-down'}`}>
                    {up ? '+' : '−'}{Math.abs(live.change_pct ?? 0).toFixed(1)}
                  </span>
                )}
              </button>
            </span>
          )
        })}
      </div>

      <form onSubmit={submitCustom} className="flex gap-3 items-end">
        <div className="flex-1">
          <label className="field-label">Custom symbol</label>
          <input
            value={customSym}
            onChange={e => setCustomSym(e.target.value.toUpperCase())}
            placeholder="e.g. UNITY, SNGP, MARI"
            className="field"
          />
        </div>
        <button type="submit" className="btn btn-primary">Load →</button>
      </form>
    </div>
  )
}

export default function LiveMarketPage({ favorites, onToggleFavorite }) {
  const [symbol,       setSymbol]       = useState('OGDC')
  const [timeframe,    setTimeframe]    = useState('1M')
  const [chartData,    setChartData]    = useState(null)
  const [chartLoading, setChartLoading] = useState(false)
  const [chartError,   setChartError]   = useState('')
  const [liveStocks,   setLiveStocks]   = useState([])

  useEffect(() => {
    const load = () => api.getLiveStocks().then(r => setLiveStocks(r.stocks || [])).catch(() => {})
    load()
    const iv = setInterval(load, 30_000)
    return () => clearInterval(iv)
  }, [])

  useEffect(() => {
    setChartLoading(true); setChartError('')
    api.getHistorical(symbol, timeframe)
      .then(data => {
        if (data.error) { setChartError(data.error); setChartData(null) }
        else setChartData(data)
      })
      .catch(e => setChartError(e.message))
      .finally(() => setChartLoading(false))
  }, [symbol, timeframe])

  const ohlcv = chartData?.ohlcv || []
  const ta    = chartData?.ta    || {}
  const info  = chartData?.info  || {}

  return (
    <div className="-mx-6 lg:-mx-8 -mt-6 lg:-mt-8">
      {/* Ticker tape — runs full-bleed */}
      <TickerStrip stocks={liveStocks} onSelect={setSymbol} selected={symbol} />

      <div className="px-6 lg:px-8 pt-6">
        <div className="grid grid-cols-12 gap-6 max-w-[1700px] mx-auto">

          {/* ── LEFT COLUMN ──────────────────────────────────── */}
          <div className="col-span-12 xl:col-span-8 space-y-5 min-w-0">

            {/* Selector + timeframe */}
            <div className="space-y-4 anim-rise">
              <div className="flex items-end gap-6 flex-wrap">
                <div className="flex-1 min-w-[280px]">
                  <div className="eyebrow mb-3">Watchlist <span className="text-muted normal-case tracking-normal">· tap ☆ to favorite</span></div>
                  <StockChips selected={symbol} onSelect={setSymbol} liveStocks={liveStocks}
                    favorites={favorites} onToggleFavorite={onToggleFavorite} />
                </div>
                <div className="flex items-end gap-4">
                  <div>
                    <div className="eyebrow mb-2">Timeframe</div>
                    <div className="flex gap-4">
                      {TIMEFRAMES.map(tf => (
                        <button
                          key={tf}
                          onClick={() => setTimeframe(tf)}
                          className={`font-mono text-xs uppercase tracking-wider pb-1 transition-colors border-b-2 ${
                            timeframe === tf ? 'text-primary border-accent' : 'text-muted border-transparent'
                          }`}
                        >
                          {tf}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {/* ── HERO HEADLINE — the spotlight moment ─────── */}
            {ohlcv.length > 0 && (() => {
              const last = ohlcv[ohlcv.length - 1]
              const prev = ohlcv.length > 1 ? ohlcv[ohlcv.length - 2] : last
              const chg  = last.close - prev.close
              const chgp = prev.close ? (chg / prev.close * 100) : 0
              const up   = chg >= 0
              return (
                <div className="anim-rise delay-1">
                  <div className="flex items-baseline justify-between gap-6 border-b border-line pb-3">
                    <div className="eyebrow text-primary">Spotlight</div>
                    <div className="eyebrow">{info.sector || 'PSX'}</div>
                  </div>
                  <div className="flex items-end gap-8 pt-4 pb-4 border-b border-line">
                    <div>
                      <div className="flex items-center gap-3">
                        <div className="ticker text-2xl">{symbol}</div>
                        {onToggleFavorite && (
                          <StarButton symbol={symbol} favorites={favorites} onToggle={onToggleFavorite} variant="pill" />
                        )}
                      </div>
                      {info.name && <div className="text-muted text-sm mt-1">{info.name}</div>}
                    </div>
                    <div className="ml-auto text-right">
                      <div className={`hero-num ${up ? 'hero-num-up' : 'hero-num-down'}`}>
                        {up ? '▲' : '▼'}{Math.abs(chgp).toFixed(2)}<span className="text-2xl">%</span>
                      </div>
                      <div className="font-mono text-secondary text-sm mt-2 num">
                        Rs {last.close.toFixed(2)}
                        <span className="text-muted"> · </span>
                        {up ? '+' : '−'}{Math.abs(chg).toFixed(2)}
                      </div>
                    </div>
                  </div>
                </div>
              )
            })()}

            {/* Chart panel */}
            <div className="panel panel-accent anim-rise delay-2">
              {ohlcv.length > 0 && (
                <div className="px-4 border-b border-line">
                  <StatsBar ohlcv={ohlcv} info={info} ta={ta} />
                </div>
              )}

              {chartError && (
                <div className="p-8 text-center">
                  <div className="eyebrow mb-2 text-danger">ERROR</div>
                  <p className="text-secondary text-sm">{chartError}</p>
                  <p className="text-muted text-xs mt-1">Check that yfinance is installed and the symbol is valid (.KA suffix).</p>
                </div>
              )}

              {chartLoading && !chartError && (
                <div className="h-80 flex items-center justify-center">
                  <div className="font-mono text-xs uppercase tracking-wider text-muted animate-pulse">› loading market data…</div>
                </div>
              )}

              {!chartLoading && ohlcv.length > 0 && (
                <div className="px-3 pt-3">
                  <PriceChart ohlcv={ohlcv} ta={ta} />
                  <ChartLegend />
                </div>
              )}

              {!chartLoading && ta?.rsi?.length > 0 && (
                <div className="border-t border-line px-3 pt-2">
                  <div className="eyebrow px-1 mb-1">RSI · 14</div>
                  <RSIChart rsiData={ta.rsi} />
                </div>
              )}

              {!chartLoading && ohlcv.length > 0 && (
                <div className="border-t border-line px-3 pt-2 pb-1">
                  <div className="eyebrow px-1 mb-1">Volume</div>
                  <VolumeChart ohlcv={ohlcv} volSma20={ta?.vol_sma20} />
                </div>
              )}
            </div>

            {/* Fundamentals row */}
            {info.pe_ratio && (
              <div className="grid grid-cols-2 md:grid-cols-5 gap-x-6 gap-y-3 panel-bare pt-4 anim-rise delay-3">
                {[
                  { label: 'P/E',         value: Number(info.pe_ratio).toFixed(1)  },
                  { label: 'P/B',         value: Number(info.pb_ratio).toFixed(2)  },
                  { label: 'DIV YIELD',   value: info.div_yield ? `${(info.div_yield * 100).toFixed(2)}%` : '—' },
                  { label: 'AVG VOL',     value: info.avg_volume ? `${(info.avg_volume / 1e6).toFixed(1)}M` : '—' },
                  { label: 'MKT CAP',     value: info.market_cap ? `Rs ${(info.market_cap / 1e9).toFixed(1)}B` : '—' },
                ].map(({ label, value }) => (
                  <div key={label}>
                    <div className="eyebrow mb-1">{label}</div>
                    <div className="font-mono text-primary text-base num">{value}</div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* ── RIGHT COLUMN ─────────────────────────────────── */}
          <div className="col-span-12 xl:col-span-4 space-y-5">
            <div className="anim-rise delay-2"><NewsFeed /></div>
          </div>
        </div>
      </div>
    </div>
  )
}
