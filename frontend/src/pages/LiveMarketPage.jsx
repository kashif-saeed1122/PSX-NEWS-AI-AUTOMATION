import { useState, useEffect, useRef, useCallback } from 'react'
import { api } from '../api'
import { StarButton } from '../favorites'
import {
  PriceChart, RSIChart, VolumeChart, ChartLegend,
  WATCHLIST, TIMEFRAMES, UP, DOWN, IVORY, VINE,
} from '../components/StockCharts'

// ── Constants ──────────────────────────────────────────────────────────────

const ALL_CHIPS = WATCHLIST
const TONES = ['Bullish','Bearish','Neutral','Breaking','Weekly']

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
    <div className="border-y border-smoke bg-ash h-9 flex items-center overflow-hidden">
      <div className="flex-shrink-0 px-4 h-full flex items-center gap-2 border-r border-smoke">
        <span className="dot" style={{ background: stocks.length ? UP : 'var(--mute)' }} />
        <span className="font-mono text-[10px] tracking-wider text-ivory uppercase">LIVE TAPE</span>
      </div>
      <div ref={trackRef} className="flex items-center overflow-hidden whitespace-nowrap flex-1">
        {doubled.map((s, i) => {
          const up = s.change_pct >= 0
          return (
            <button
              key={i}
              onClick={() => onSelect(s.symbol)}
              className="inline-flex items-center gap-2.5 px-4 h-9 text-xs border-r border-smoke font-mono flex-shrink-0 transition-colors hover:bg-ink"
              style={selected === s.symbol ? { background: 'var(--ink)', color: IVORY } : { color: 'var(--ghost)' }}
            >
              <span className="ticker text-ivory">{s.symbol}</span>
              <span className="num">{s.price?.toFixed(2) ?? '—'}</span>
              <span style={{ color: up ? UP : DOWN }} className="num">
                {up ? '+' : ''}{(s.change_pct ?? 0).toFixed(2)}%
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

  const Item = ({ label, value, color = 'var(--ivory)' }) => (
    <div className="flex items-baseline gap-1.5">
      <span className="eyebrow text-mute">{label}</span>
      <span className="font-mono text-sm num" style={{ color }}>{value}</span>
    </div>
  )

  return (
    <div className="flex flex-wrap gap-x-6 gap-y-2 py-3">
      <Item label="O" value={last.open.toFixed(2)} />
      <Item label="H" value={last.high.toFixed(2)} color={UP} />
      <Item label="L" value={last.low.toFixed(2)}  color={DOWN} />
      <Item label="C" value={last.close.toFixed(2)} color={up ? UP : DOWN} />
      <div className="flex items-baseline gap-1.5">
        <span className="font-mono text-base num font-semibold" style={{ color: up ? UP : DOWN }}>
          {up ? '+' : ''}{chgp.toFixed(2)}%
        </span>
      </div>
      <div className="ml-auto flex flex-wrap gap-x-5 gap-y-2">
        {info?.['52w_high'] && <Item label="52W H" value={Number(info['52w_high']).toFixed(2)} />}
        {info?.['52w_low']  && <Item label="52W L" value={Number(info['52w_low']).toFixed(2)} />}
        {sum.rsi && (
          <Item
            label="RSI"
            value={sum.rsi.toFixed(1)}
            color={sum.rsi > 70 ? DOWN : sum.rsi < 30 ? UP : 'var(--ivory)'}
          />
        )}
        {sum.trend && <Item label="TREND" value={sum.trend.replace(/_/g, ' ')} />}
      </div>
    </div>
  )
}

// ── AI Predictions Panel ──────────────────────────────────────────────────

function AIPredictions({ symbol }) {
  const [state,    setState]    = useState('idle')
  const [result,   setResult]   = useState(null)
  const [errorMsg, setErrorMsg] = useState('')

  useEffect(() => {
    setState('idle')
    setResult(null)
    setErrorMsg('')
  }, [symbol])

  const run = useCallback(async () => {
    setState('loading')
    setResult(null)
    try {
      const data = await api.analyzeStock(symbol)
      setResult(data)
      setState('done')
    } catch (e) {
      setErrorMsg(e.message)
      setState('error')
    }
  }, [symbol])

  const p = result?.prediction
  const signalColor = (sig) =>
    sig?.includes('BUY')  ? UP :
    sig?.includes('SELL') ? DOWN :
    'var(--ember)'

  return (
    <div className="panel">
      <div className="flex items-baseline justify-between px-4 pt-3 pb-2 border-b border-smoke">
        <div className="eyebrow-ivory">AI Trader Brief</div>
        <div className="flex items-baseline gap-3">
          <button
            onClick={() => window.dispatchEvent(new CustomEvent('psx:goto', {
              detail: { page: 'deepdive', symbols: [symbol] },
            }))}
            className="btn-ghost text-xs"
            title="Open the full deep-dive page for this stock"
          >
            Full deep-dive →
          </button>
          <button
            onClick={run}
            disabled={state === 'loading'}
            className="btn btn-vine"
          >
            {state === 'loading' ? 'Running…' : `Analyse ${symbol} →`}
          </button>
        </div>
      </div>

      <div className="p-4 space-y-4">
        {state === 'idle' && (
          <p className="text-mute text-sm py-6 text-center font-mono">
            <span className="text-ghost">›</span> Tap analyse to brief the desk on {symbol}.
          </p>
        )}

        {state === 'error' && (
          <div className="font-mono text-xs uppercase tracking-wider" style={{ color: DOWN }}>
            &gt; {errorMsg}
          </div>
        )}

        {state === 'loading' && (
          <div className="space-y-2 animate-pulse">
            {[90, 70, 80, 60].map((w, i) => (
              <div key={i} className="h-3 bg-smoke" style={{ width: `${w}%` }} />
            ))}
          </div>
        )}

        {state === 'done' && p && (
          <>
            {/* Headline signal */}
            <div>
              <div className="eyebrow mb-1">VERDICT</div>
              <div className="flex items-baseline justify-between gap-4">
                <div className="font-display font-bold text-3xl tracking-tight" style={{ color: signalColor(p.signal) }}>
                  {p.signal?.replace('_', ' ')}
                </div>
                <div className="text-right">
                  <div className="eyebrow">CONFIDENCE</div>
                  <div className="font-mono text-2xl num font-semibold" style={{ color: signalColor(p.signal) }}>
                    {p.confidence}<span className="text-mute text-sm"> /100</span>
                  </div>
                </div>
              </div>
              <div className="h-px bg-smoke mt-2 relative">
                <div
                  className="absolute inset-y-0 left-0"
                  style={{ width: `${p.confidence}%`, background: signalColor(p.signal), height: '2px', top: '-1px' }}
                />
              </div>
            </div>

            {/* Entry / Targets / SL — clean monospaced grid */}
            <div className="grid grid-cols-2 gap-x-6 gap-y-3 font-mono">
              <div>
                <div className="eyebrow mb-0.5">ENTRY</div>
                <div className="text-ivory num text-sm">{p.entry_low} <span className="text-mute">·</span> {p.entry_high}</div>
              </div>
              <div>
                <div className="eyebrow mb-0.5">TARGET 1</div>
                <div className="num text-sm" style={{ color: UP }}>{p.target1 ?? '—'}</div>
              </div>
              <div>
                <div className="eyebrow mb-0.5">TARGET 2</div>
                <div className="num text-sm" style={{ color: UP }}>{p.target2 ?? '—'}</div>
              </div>
              <div>
                <div className="eyebrow mb-0.5">STOP LOSS</div>
                <div className="num text-sm" style={{ color: DOWN }}>{p.stop_loss ?? '—'}</div>
              </div>
            </div>

            {p.time_horizon && (
              <div className="editorial-rule pt-2 flex items-baseline gap-2">
                <span className="eyebrow">HORIZON</span>
                <span className="font-mono text-sm text-ivory">{p.time_horizon}</span>
              </div>
            )}

            {p.reasoning && (
              <div className="text-sm text-ivory leading-relaxed font-sans border-l-2 border-ivory pl-3">
                {p.reasoning}
              </div>
            )}

            {(p.trend_assessment || p.momentum_assessment) && (
              <div className="grid grid-cols-2 gap-4">
                {p.trend_assessment && (
                  <div>
                    <div className="eyebrow mb-1">TREND</div>
                    <div className="text-ghost text-sm leading-snug">{p.trend_assessment}</div>
                  </div>
                )}
                {p.momentum_assessment && (
                  <div>
                    <div className="eyebrow mb-1">MOMENTUM</div>
                    <div className="text-ghost text-sm leading-snug">{p.momentum_assessment}</div>
                  </div>
                )}
              </div>
            )}

            {p.risk_factors?.length > 0 && (
              <div>
                <div className="eyebrow mb-1.5">RISK</div>
                <ul className="space-y-1">
                  {p.risk_factors.map((r, i) => (
                    <li key={i} className="flex items-start gap-2 text-sm" style={{ color: 'var(--ghost)' }}>
                      <span style={{ color: DOWN }}>—</span>
                      <span>{r}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <p className="font-mono text-[10px] uppercase tracking-wider text-mute pt-2 border-t border-smoke">
              Not financial advice. Do your own research.
            </p>
          </>
        )}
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
    <div className="panel">
      <div className="px-4 pt-3 pb-2 border-b border-smoke flex items-baseline justify-between">
        <div className="eyebrow-ivory">The Wire</div>
        <div className="eyebrow">{articles.length} stories</div>
      </div>
      <div className="max-h-80 overflow-y-auto">
        {loading && <div className="p-4 text-center text-mute text-sm font-mono">› loading wire…</div>}
        {!loading && articles.length === 0 && (
          <div className="p-4 text-center text-mute text-sm">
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
              className="block px-4 py-3 hover:bg-ink border-b border-smoke last:border-b-0 group"
            >
              <div className="flex items-baseline gap-3">
                <span className="font-mono text-[10px] uppercase tracking-wider text-vine flex-shrink-0 w-16">
                  {tag}
                </span>
                <div className="min-w-0">
                  <p className="text-sm text-ivory group-hover:text-ivory leading-snug">
                    {a.title}
                  </p>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-mute mt-1">{a._source}</p>
                </div>
              </div>
            </a>
          )
        })}
      </div>
    </div>
  )
}

// ── Post Generator ────────────────────────────────────────────────────────

function PostGenerator({ symbol }) {
  const [tone,     setTone]     = useState('Bullish')
  const [platform, setPlatform] = useState('facebook')
  const [post,     setPost]     = useState('')
  const [loading,  setLoading]  = useState(false)
  const [copied,   setCopied]   = useState(false)
  const [error,    setError]    = useState('')

  const generate = async () => {
    setLoading(true); setPost(''); setError('')
    try {
      const res = await api.generatePost(symbol, tone, platform)
      setPost(res.post)
    } catch (e) { setError(e.message) } finally { setLoading(false) }
  }

  const copy = () => {
    if (!post) return
    navigator.clipboard.writeText(post)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="panel">
      <div className="px-4 pt-3 pb-2 border-b border-smoke">
        <div className="eyebrow-ivory">Compose · Channel Post</div>
      </div>

      <div className="p-4 space-y-3">
        {/* Platform toggle — segmented bar */}
        <div className="flex border border-smoke">
          {['facebook', 'whatsapp'].map(p => (
            <button
              key={p}
              onClick={() => setPlatform(p)}
              className="flex-1 py-2 font-mono text-xs uppercase tracking-wider transition-colors"
              style={platform === p
                ? { background: IVORY, color: 'var(--ink)' }
                : { color: 'var(--ghost)' }}
            >
              {p}
            </button>
          ))}
        </div>

        {/* Tone */}
        <div className="flex flex-wrap gap-x-3 gap-y-1.5">
          {TONES.map(t => (
            <button
              key={t}
              onClick={() => setTone(t)}
              className="font-mono text-xs uppercase tracking-wider transition-colors"
              style={tone === t
                ? { color: IVORY, borderBottom: '1px solid currentColor', paddingBottom: 2 }
                : { color: 'var(--mute)', paddingBottom: 3 }}
            >
              {t}
            </button>
          ))}
        </div>

        {/* Stock + generate */}
        <div className="flex gap-2 items-end pt-2">
          <div className="flex-1">
            <div className="eyebrow mb-1">SYMBOL</div>
            <div className="font-mono text-ivory text-sm border-b border-smoke pb-1">{symbol}</div>
          </div>
          <button onClick={generate} disabled={loading} className="btn btn-primary">
            {loading ? 'Generating…' : 'Generate →'}
          </button>
        </div>

        {error && <p className="font-mono text-xs uppercase tracking-wider" style={{ color: DOWN }}>› {error}</p>}

        {post && (
          <div className="relative">
            <pre className="whitespace-pre-wrap text-xs text-ivory bg-ink border border-smoke p-3 max-h-48 overflow-y-auto leading-relaxed font-sans">
              {post}
            </pre>
            <button
              onClick={copy}
              className="absolute top-2 right-2 font-mono text-[10px] uppercase tracking-wider text-mute hover:text-ivory transition-colors"
            >
              {copied ? '✓ COPIED' : 'COPY'}
            </button>
          </div>
        )}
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
          const fav  = favorites?.has(sym)
          return (
            <span key={sym} className="inline-flex items-center gap-1.5">
              {onToggleFavorite && (
                <StarButton symbol={sym} favorites={favorites} onToggle={onToggleFavorite} size={14} />
              )}
              <button
                onClick={() => onSelect(sym)}
                className="font-mono text-xs uppercase tracking-wider transition-colors flex items-baseline gap-2 pb-1"
                style={active
                  ? { color: IVORY, borderBottom: '2px solid currentColor' }
                  : { color: 'var(--ghost)', borderBottom: '2px solid transparent' }}
              >
                <span>{sym}</span>
                {live && (
                  <span className="num" style={{ color: up ? UP : DOWN, fontSize: '10px' }}>
                    {up ? '+' : ''}{live.change_pct?.toFixed(1)}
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
        <button type="submit" className="btn btn-vine">Load →</button>
      </form>
    </div>
  )
}

// ── Stock Screener ────────────────────────────────────────────────────────

function StockScreener({ liveStocks, onSelectSymbol }) {
  const [selected,  setSelected]  = useState(new Set())
  const [customSym, setCustomSym] = useState('')
  const [status,    setStatus]    = useState('idle')
  const [results,   setResults]   = useState([])
  const [errors,    setErrors]    = useState([])

  const priceMap = Object.fromEntries((liveStocks || []).map(s => [s.symbol, s]))

  const toggle = sym => setSelected(prev => {
    const n = new Set(prev)
    n.has(sym) ? n.delete(sym) : n.add(sym)
    return n
  })

  const addCustom = e => {
    e.preventDefault()
    const sym = customSym.trim().toUpperCase()
    if (sym) { toggle(sym); setCustomSym('') }
  }

  const run = async () => {
    if (!selected.size) return
    setStatus('loading'); setResults([]); setErrors([])
    try {
      const data = await api.analyzeStockBatch([...selected])
      setResults(data.results || [])
      setErrors(data.errors  || [])
      setStatus('done')
    } catch { setStatus('error') }
  }

  return (
    <div className="panel p-4 space-y-4">
      <div className="flex items-baseline justify-between gap-4">
        <div className="eyebrow-ivory">Multi-Stock Screener {selected.size > 0 && <span className="text-mute">· {selected.size}</span>}</div>
        <div className="flex items-baseline gap-4">
          <button onClick={() => setSelected(new Set(WATCHLIST))} className="btn-ghost text-xs">All</button>
          <button onClick={() => setSelected(new Set())} className="btn-ghost text-xs">Clear</button>
          <button
            onClick={() => selected.size && window.dispatchEvent(new CustomEvent('psx:goto', {
              detail: { page: 'deepdive', symbols: [...selected] },
            }))}
            disabled={!selected.size}
            className="btn btn-vine"
            title="Open full deep-dive page for the selected stocks"
          >
            Deep Dive → {selected.size || ''}
          </button>
          <button onClick={run} disabled={!selected.size || status === 'loading'} className="btn btn-primary">
            {status === 'loading' ? 'Screening…' : `Screen → ${selected.size || ''}`}
          </button>
        </div>
      </div>

      <div className="flex flex-wrap gap-x-4 gap-y-2">
        {WATCHLIST.map(sym => {
          const on   = selected.has(sym)
          const live = priceMap[sym]
          const up   = live ? live.change_pct >= 0 : true
          return (
            <button
              key={sym}
              onClick={() => toggle(sym)}
              className="font-mono text-xs uppercase tracking-wider transition-colors flex items-baseline gap-1.5 pb-1"
              style={on
                ? { color: IVORY, borderBottom: '2px solid currentColor' }
                : { color: 'var(--mute)', borderBottom: '2px solid transparent' }}
            >
              <span>{on ? '✓' : '·'}</span>
              <span>{sym}</span>
              {live && (
                <span className="num" style={{ color: up ? UP : DOWN, fontSize: '10px' }}>
                  {up ? '+' : ''}{live.change_pct?.toFixed(1)}
                </span>
              )}
            </button>
          )
        })}
      </div>

      <form onSubmit={addCustom} className="flex gap-3 items-end">
        <div className="flex-1">
          <label className="field-label">Add symbol</label>
          <input
            value={customSym}
            onChange={e => setCustomSym(e.target.value.toUpperCase())}
            placeholder="e.g. UNITY, SNGP, MARI"
            className="field"
          />
        </div>
        <button type="submit" className="btn btn-vine">Add</button>
      </form>

      {status === 'loading' && (
        <div className="space-y-1.5 animate-pulse pt-1">
          {Array.from({ length: Math.min(selected.size, 6) }, (_, i) => (
            <div key={i} className="h-8 bg-smoke" />
          ))}
          <p className="text-xs text-mute text-center pt-1 font-mono uppercase tracking-wider">
            › Briefing {selected.size} symbols in parallel…
          </p>
        </div>
      )}

      {status === 'done' && results.length > 0 && (
        <div className="overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Verdict</th>
                <th className="text-right">Conf</th>
                <th className="text-right">Entry</th>
                <th className="text-right">T1</th>
                <th className="text-right">SL</th>
                <th>Horizon</th>
              </tr>
            </thead>
            <tbody>
              {results.map(r => {
                const p   = r.prediction
                const c   = p.signal?.includes('BUY')  ? UP :
                            p.signal?.includes('SELL') ? DOWN : 'var(--ember)'
                return (
                  <tr key={r.symbol} onClick={() => onSelectSymbol(r.symbol)} className="cursor-pointer">
                    <td className="ticker">{r.symbol}</td>
                    <td style={{ color: c }} className="font-semibold whitespace-nowrap">{p.signal?.replace('_', ' ')}</td>
                    <td className="text-right">
                      <div className="flex items-baseline justify-end gap-2">
                        <span style={{ color: c }}>{p.confidence}</span>
                        <span className="text-mute">/100</span>
                      </div>
                    </td>
                    <td className="text-right">{p.entry_low}–{p.entry_high}</td>
                    <td className="text-right" style={{ color: UP }}>{p.target1}</td>
                    <td className="text-right" style={{ color: DOWN }}>{p.stop_loss}</td>
                    <td className="whitespace-nowrap text-ghost">{p.time_horizon}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {status === 'done' && errors.length > 0 && (
        <p className="font-mono text-[10px] uppercase tracking-wider text-mute">
          › No data: {errors.map(e => e.symbol).join(', ')}
        </p>
      )}

      {status === 'error' && (
        <p className="font-mono text-xs uppercase tracking-wider" style={{ color: DOWN }}>
          › Screening failed. Check API key &amp; server.
        </p>
      )}
    </div>
  )
}

// ══════════════════════════════════════════════════════════════════════════
//   MAIN PAGE
// ══════════════════════════════════════════════════════════════════════════

export default function LiveMarketPage({ favorites, onToggleFavorite }) {
  const [symbol,       setSymbol]       = useState('OGDC')
  const [timeframe,    setTimeframe]    = useState('1M')
  const [chartData,    setChartData]    = useState(null)
  const [chartLoading, setChartLoading] = useState(false)
  const [chartError,   setChartError]   = useState('')
  const [liveStocks,   setLiveStocks]   = useState([])
  const [screenerOpen, setScreenerOpen] = useState(false)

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
    <div className="-mx-6 lg:-mx-10">
      {/* Ticker tape — runs full-bleed */}
      <TickerStrip stocks={liveStocks} onSelect={setSymbol} selected={symbol} />

      <div className="px-6 lg:px-10 pt-6">
        <div className="grid grid-cols-12 gap-6 max-w-[1700px] mx-auto">

          {/* ── LEFT COLUMN ──────────────────────────────────── */}
          <div className="col-span-12 xl:col-span-8 space-y-5 min-w-0">

            {/* Selector + timeframe + screener toggle */}
            <div className="space-y-4 anim-rise">
              <div className="flex items-end gap-6 flex-wrap">
                <div className="flex-1 min-w-[280px]">
                  <div className="eyebrow mb-3">Watchlist <span className="text-mute normal-case tracking-normal">· tap ☆ to favorite</span></div>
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
                          className="font-mono text-xs uppercase tracking-wider pb-1 transition-colors"
                          style={timeframe === tf
                            ? { color: IVORY, borderBottom: '2px solid currentColor' }
                            : { color: 'var(--mute)', borderBottom: '2px solid transparent' }}
                        >
                          {tf}
                        </button>
                      ))}
                    </div>
                  </div>
                  <button onClick={() => setScreenerOpen(o => !o)} className="btn btn-vine">
                    {screenerOpen ? 'Hide Screener' : 'Screener →'}
                  </button>
                </div>
              </div>
              {screenerOpen && (
                <StockScreener liveStocks={liveStocks} onSelectSymbol={sym => { setSymbol(sym); setScreenerOpen(false) }} />
              )}
            </div>

            {/* ── HERO HEADLINE — the editorial moment ─────── */}
            {ohlcv.length > 0 && (() => {
              const last = ohlcv[ohlcv.length - 1]
              const prev = ohlcv.length > 1 ? ohlcv[ohlcv.length - 2] : last
              const chg  = last.close - prev.close
              const chgp = prev.close ? (chg / prev.close * 100) : 0
              const up   = chg >= 0
              return (
                <div className="anim-rise delay-1">
                  <div className="flex items-baseline justify-between gap-6 editorial-rule-double pb-3">
                    <div className="eyebrow-ivory">Spotlight</div>
                    <div className="eyebrow">{info.sector || 'PSX'}</div>
                  </div>
                  <div className="flex items-end gap-8 pt-4 pb-4 border-b border-smoke">
                    <div>
                      <div className="flex items-center gap-3">
                        <div className="ticker text-2xl text-ivory">{symbol}</div>
                        {onToggleFavorite && (
                          <StarButton symbol={symbol} favorites={favorites} onToggle={onToggleFavorite} variant="pill" />
                        )}
                      </div>
                      {info.name && <div className="text-mute text-sm mt-1">{info.name}</div>}
                    </div>
                    <div className="ml-auto text-right">
                      <div className={`hero-num ${up ? 'hero-num-up' : 'hero-num-down'}`}>
                        {up ? '▲' : '▼'}{Math.abs(chgp).toFixed(2)}<span className="text-2xl">%</span>
                      </div>
                      <div className="font-mono text-ghost text-sm mt-2 num">
                        Rs {last.close.toFixed(2)}
                        <span className="text-mute"> · </span>
                        {up ? '+' : ''}{chg.toFixed(2)}
                      </div>
                    </div>
                  </div>
                </div>
              )
            })()}

            {/* Chart panel */}
            <div className="panel anim-rise delay-2">
              {ohlcv.length > 0 && (
                <div className="px-4 border-b border-smoke">
                  <StatsBar ohlcv={ohlcv} info={info} ta={ta} />
                </div>
              )}

              {chartError && (
                <div className="p-8 text-center">
                  <div className="eyebrow mb-2" style={{ color: DOWN }}>ERROR</div>
                  <p className="text-ghost text-sm">{chartError}</p>
                  <p className="text-mute text-xs mt-1">Check that yfinance is installed and the symbol is valid (.KA suffix).</p>
                </div>
              )}

              {chartLoading && !chartError && (
                <div className="h-80 flex items-center justify-center">
                  <div className="font-mono text-xs uppercase tracking-wider text-mute animate-pulse">› loading market data…</div>
                </div>
              )}

              {!chartLoading && ohlcv.length > 0 && (
                <div className="px-3 pt-3">
                  <PriceChart ohlcv={ohlcv} ta={ta} />
                  <ChartLegend />
                </div>
              )}

              {!chartLoading && ta?.rsi?.length > 0 && (
                <div className="border-t border-smoke px-3 pt-2">
                  <div className="eyebrow px-1 mb-1">RSI · 14</div>
                  <RSIChart rsiData={ta.rsi} />
                </div>
              )}

              {!chartLoading && ohlcv.length > 0 && (
                <div className="border-t border-smoke px-3 pt-2 pb-1">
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
                    <div className="font-mono text-ivory text-base num">{value}</div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* ── RIGHT COLUMN ─────────────────────────────────── */}
          <div className="col-span-12 xl:col-span-4 space-y-5">
            <div className="anim-rise delay-2"><AIPredictions symbol={symbol} /></div>
            <div className="anim-rise delay-3"><NewsFeed /></div>
            <div className="anim-rise delay-4"><PostGenerator symbol={symbol} /></div>
          </div>
        </div>
      </div>
    </div>
  )
}
