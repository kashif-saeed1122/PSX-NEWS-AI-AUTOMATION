import { useState, useRef, useCallback, useEffect } from 'react'
import {
  Play, Database, Brain, CheckCircle2, XCircle, AlertTriangle,
  Clock, Loader2, SkipForward, ChevronDown, ChevronRight,
  RefreshCw, Activity, Zap, Plus, X, Send, ListChecks, Newspaper,
} from 'lucide-react'
import { api } from '../api'
import { useFavorites } from '../favorites'
import PaywallStub, { tierAtLeast } from '../components/PaywallStub'

const STEP_LABELS = {
  full:    ['Fetch Data', 'Tier 0 Screen', 'News Analyst', 'Triage Scout', 'Picker + Writer', 'Facebook', 'WhatsApp'],
  data:    ['Fetch All Data'],
  analyze: ['Tier 0 Screen', 'News Analyst', 'Triage Scout', 'Picker + Writer'],
}

const STATUS_STYLE = {
  waiting: { icon: Clock,         cls: 'text-muted',     bg: 'bg-raised',      border: 'border-line' },
  running: { icon: Loader2,       cls: 'text-info',      bg: 'bg-info-tint',   border: 'border-info' },
  done:    { icon: CheckCircle2,  cls: 'text-accent',    bg: 'bg-accent-tint', border: 'border-accent' },
  warn:    { icon: AlertTriangle, cls: 'text-warn',      bg: 'bg-warn-tint',   border: 'border-warn' },
  skip:    { icon: SkipForward,   cls: 'text-secondary', bg: 'bg-raised',      border: 'border-line' },
  error:   { icon: XCircle,       cls: 'text-danger',    bg: 'bg-down-tint',   border: 'border-danger' },
}

const MONTHS = [1, 3, 6, 12]
const CHANNEL_LABELS = {
  facebook: 'Facebook', free_whatsapp: 'Free WhatsApp',
  paid_whatsapp: 'Paid WhatsApp', comprehensive: 'Comprehensive',
}

function initSteps(mode) {
  return (STEP_LABELS[mode] || STEP_LABELS.full).map((label, i) => ({
    id: i + 1, label, status: 'waiting', message: '', logs: [], extra: null,
  }))
}

function FreshnessBar({ status }) {
  if (!status) return null
  const files = [
    { key: 'google_news',     label: 'Google News' },
    { key: 'dawn_business',   label: 'Dawn Business' },
    { key: 'profit_pakistan', label: 'Profit.pk' },
    { key: 'psx_data',        label: 'PSX Data' },
  ]
  return (
    <div className="panel p-4 mb-5">
      <div className="flex items-center gap-2 mb-3 text-sm font-medium text-secondary">
        <Activity className="w-4 h-4 text-muted" />
        Data Freshness
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        {files.map(({ key, label }) => {
          const s = status[key]
          if (!s) return null
          const stale = s.stale || !s.exists
          return (
            <div key={key} className={`rounded-lg px-3 py-2 text-xs ${
              !s.exists ? 'bg-down-tint' :
              s.stale   ? 'bg-warn-tint' :
                          'bg-up-tint'
            }`}>
              <p className="font-medium text-primary">{label}</p>
              {!s.exists
                ? <p className="text-down mt-0.5">✕ No data — run fetch</p>
                : <p className={stale ? 'text-warn' : 'text-up'}>
                    {s.age_hours}h ago {stale ? '⚠ stale' : '✓ fresh'}
                  </p>}
            </div>
          )
        })}
      </div>
    </div>
  )
}

function StepCard({ step, expanded, onToggle }) {
  const { icon: Icon, cls, bg, border } = STATUS_STYLE[step.status] || STATUS_STYLE.waiting
  return (
    <div className={`rounded-lg border transition-colors ${bg} ${border}`}>
      <button className="w-full flex items-center gap-3 px-4 py-3 text-left" onClick={onToggle}>
        <div className={`flex-shrink-0 w-8 h-8 rounded-full flex items-center justify-center border bg-surface ${border}`}>
          <Icon className={`w-4 h-4 ${cls} ${step.status === 'running' ? 'animate-spin' : ''}`} />
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted">Step {step.id}</span>
            <span className={`text-xs font-semibold uppercase tracking-wide ${cls}`}>{step.status}</span>
          </div>
          <p className="text-sm font-medium text-primary truncate">{step.message || step.label}</p>
        </div>
        {(step.logs.length > 0 || step.extra) && (
          <span className="text-muted flex-shrink-0">
            {expanded ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
          </span>
        )}
      </button>
      {expanded && (step.logs.length > 0 || step.extra) && (
        <div className="px-4 pb-3 pt-2 border-t border-line space-y-1.5">
          {step.logs.map((log, i) => <p key={i} className="text-xs text-secondary font-mono">» {log}</p>)}
          {step.extra && (
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs font-mono text-secondary">
              {Object.entries(step.extra).filter(([k, v]) => k !== 'usage' && v !== null && typeof v !== 'object').map(([k, v]) => (
                <span key={k}>{k}: <span className="text-primary">{String(v)}</span></span>
              ))}
            </div>
          )}
          {step.extra?.usage?.stages && (
            <table className="data-table mt-2">
              <thead><tr><th>Stage</th><th>Model</th><th className="text-right">Calls</th><th className="text-right">Input</th>
                <th className="text-right">Cache W</th><th className="text-right">Cache R</th><th className="text-right">Output</th><th className="text-right">USD</th></tr></thead>
              <tbody>
                {Object.entries(step.extra.usage.stages).map(([st, u]) => (
                  <tr key={st}><td>{st}</td><td className="text-[11px]">{u.model} · {u.effort}</td><td className="text-right">{u.calls}</td>
                    <td className="text-right">{u.uncached_in.toLocaleString()}</td><td className="text-right">{u.cache_write.toLocaleString()}</td>
                    <td className="text-right">{u.cache_read.toLocaleString()}</td><td className="text-right">{u.output.toLocaleString()}</td>
                    <td className="text-right">${u.cost_usd.toFixed(4)}</td></tr>
                ))}
                <tr className="font-semibold"><td>Total</td><td /><td className="text-right">{step.extra.usage.totals.calls}</td><td colSpan={4} />
                  <td className="text-right">${step.extra.usage.totals.cost_usd.toFixed(4)}</td></tr>
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}

// ── Selected-stocks run: per-stock config drawer ────────────────────
function StockConfigCard({ pick, onChange, onRemove }) {
  const [open, setOpen]             = useState(false)
  const [news, setNews]             = useState(null)
  const [loadingNews, setLoadingNews] = useState(false)
  const loadedCfg = useRef(false)

  // Pre-fill the user's saved prefs for this stock (once).
  useEffect(() => {
    if (loadedCfg.current) return
    loadedCfg.current = true
    api.getStockConfig(pick.symbol).then(c => onChange({
      candle_months:        c.candle_months ?? 3,
      include_nccpl:        c.include_nccpl ?? true,
      include_sector_peers: c.include_sector_peers ?? true,
    })).catch(() => {})
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps

  function expand() {
    const next = !open
    setOpen(next)
    if (next && news === null && !loadingNews) {
      setLoadingNews(true)
      api.getStockNewsOptions(pick.symbol)
        .then(r => setNews(r.articles || []))
        .catch(() => setNews([]))
        .finally(() => setLoadingNews(false))
    }
  }

  function toggleArticle(id) {
    const cur = pick.article_ids || []
    onChange({ article_ids: cur.includes(id) ? cur.filter(x => x !== id) : [...cur, id] })
  }

  const pickedCount = (pick.article_ids || []).length
  return (
    <div className="panel p-3">
      <div className="flex items-center justify-between gap-2">
        <button onClick={expand} className="flex items-center gap-2 min-w-0 text-left">
          {open ? <ChevronDown className="w-4 h-4 text-muted" /> : <ChevronRight className="w-4 h-4 text-muted" />}
          <span className="ticker text-base">{pick.symbol}</span>
          <span className="font-mono text-[10px] text-muted">
            {pick.candle_months}M{pick.include_nccpl ? ' · NCCPL' : ''}{pick.include_sector_peers ? ' · SECTOR' : ''}
            {pickedCount ? ` · ${pickedCount} news` : ''}
          </span>
        </button>
        <button onClick={() => onRemove(pick.symbol)} className="text-secondary hover:text-danger" title="Remove">
          <X className="w-4 h-4" />
        </button>
      </div>

      {open && (
        <div className="mt-3 pt-3 border-t border-line space-y-3">
          {/* Candle months */}
          <div>
            <div className="font-mono text-[10px] uppercase tracking-wider text-muted mb-1">Candle lookback</div>
            <div className="flex gap-1.5">
              {MONTHS.map(m => (
                <button key={m} onClick={() => onChange({ candle_months: m })}
                  className={`px-2.5 py-1 font-mono text-xs border rounded-lg transition-colors ${
                    pick.candle_months === m
                      ? 'bg-accent text-white border-accent'
                      : 'text-secondary border-line-strong hover:bg-raised'
                  }`}>
                  {m}M
                </button>
              ))}
              <span className="text-[10px] text-muted self-center ml-1">
                ~{pick.candle_months * 22} candles{pick.candle_months >= 12 ? ' (heavier prompt)' : ''}
              </span>
            </div>
          </div>

          {/* Toggles */}
          <div className="flex gap-4">
            {[['include_nccpl', 'NCCPL insider & FIPI'], ['include_sector_peers', 'Sector peers']].map(([k, label]) => (
              <label key={k} className="flex items-center gap-2 text-xs text-secondary cursor-pointer">
                <input type="checkbox" checked={!!pick[k]} onChange={e => onChange({ [k]: e.target.checked })} />
                {label}
              </label>
            ))}
          </div>

          {/* News picker */}
          <div>
            <div className="font-mono text-[10px] uppercase tracking-wider text-muted mb-1 flex items-center gap-1">
              <Newspaper className="w-3 h-3" /> News to consider {loadingNews && <Loader2 className="w-3 h-3 animate-spin" />}
            </div>
            {news !== null && news.length === 0 && (
              <p className="text-[11px] text-muted">No matching fetched news. The model will auto-match headlines.</p>
            )}
            {news && news.length > 0 && (
              <div className="max-h-40 overflow-auto space-y-1 pr-1">
                {news.map(a => (
                  <label key={a.id} className="flex items-start gap-2 text-[11px] text-secondary cursor-pointer">
                    <input type="checkbox" className="mt-0.5"
                           checked={(pick.article_ids || []).includes(a.id)}
                           onChange={() => toggleArticle(a.id)} />
                    <span><span className="text-muted">[{a.source}]</span> {a.title}</span>
                  </label>
                ))}
                <p className="text-[10px] text-muted pt-1">None checked = auto-match headlines for this stock.</p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function VerdictCard({ v }) {
  const p = v.prediction || {}
  if (v.error) {
    return (
      <div className="panel p-3 border-l-2 border-l-danger">
        <span className="ticker">{v.symbol}</span>
        <span className="text-xs text-danger ml-2">failed: {v.error}</span>
      </div>
    )
  }
  const sig = (p.signal || '').toUpperCase()
  const sigChip = sig.includes('BUY')  ? 'text-up bg-up-tint' :
                  sig.includes('SELL') || sig.includes('AVOID') ? 'text-down bg-down-tint' :
                  'text-secondary bg-raised'
  return (
    <div className="panel p-3">
      <div className="flex items-center justify-between">
        <span className="ticker text-base">{v.symbol}</span>
        <span className={`font-mono text-xs px-2 py-0.5 rounded-full font-semibold ${sigChip}`}>
          {sig || '—'} {p.confidence != null ? `· ${p.confidence}` : ''}
        </span>
      </div>
      <div className="font-mono text-[11px] text-secondary mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5">
        {(p.entry_low || p.entry_high) && <span>entry {p.entry_low}–{p.entry_high}</span>}
        {p.target1 && <span className="text-up">T1 {p.target1}</span>}
        {p.stop_loss && <span className="text-down">SL {p.stop_loss}</span>}
        {v.sector && <span className="text-muted">{v.sector}</span>}
      </div>
      {(p.thesis || p.summary || p.reason) && (
        <p className="text-xs text-secondary mt-1.5">{p.thesis || p.summary || p.reason}</p>
      )}
    </div>
  )
}

export default function PipelinePage({ status, onStatusRefresh }) {
  const { favorites } = useFavorites()

  // ── Selected-stocks run state ──
  const [picks, setPicks]       = useState([])     // [{symbol, candle_months, include_nccpl, include_sector_peers, article_ids}]
  const [symInput, setSymInput] = useState('')
  const [selRunning, setSelRunning] = useState(false)
  const [selErr, setSelErr]     = useState('')
  const [selResult, setSelResult] = useState(null)
  const [publishMsg, setPublishMsg] = useState('')

  // ── Full pipeline (SSE) state ──
  const [mode, setMode]           = useState('full')
  const [steps, setSteps]         = useState(() => initSteps('full'))
  const [running, setRunning]     = useState(false)
  const [done, setDone]           = useState(false)
  const [pipelineErr, setPipeErr] = useState('')
  const [expanded, setExpanded]   = useState({})
  const [daily, setDaily]         = useState(null)
  const esRef                     = useRef(null)

  const refreshDaily = useCallback(() => {
    api.me().then(u => setDaily(u.daily_usage || null)).catch(() => {})
  }, [])
  useEffect(() => { refreshDaily() }, [refreshDaily])

  const updateStep = useCallback((id, patch) => {
    setSteps(prev => prev.map(s => s.id === id ? { ...s, ...patch } : s))
  }, [])

  // Reset the step list whenever the pipeline mode changes (while idle).
  useEffect(() => { if (!running) setSteps(initSteps(mode)) }, [mode]) // eslint-disable-line react-hooks/exhaustive-deps

  // PRO-tier required. (All hooks are declared above this guard so hook order
  // stays consistent across renders.)
  if (!tierAtLeast('pro')) {
    return (
      <PaywallStub
        required="pro"
        pageLabel="Run Pipeline"
        reason="Running analysis spins up Claude tokens — restricted to PRO subscribers. Selected-stock runs and the full pipeline are both metered per user."
      />
    )
  }

  // ── Selected run helpers ──
  function addSymbol(raw) {
    const sym = (raw || '').toUpperCase().trim().replace(/[^A-Z0-9]/g, '')
    if (!sym) return
    if (picks.length >= 20) { setSelErr('Max 20 stocks per run.'); return }
    if (picks.some(p => p.symbol === sym)) return
    setSelErr('')
    setPicks(prev => [...prev, {
      symbol: sym, candle_months: 3, include_nccpl: true, include_sector_peers: true, article_ids: [],
    }])
  }
  function updatePick(symbol, patch) {
    setPicks(prev => prev.map(p => p.symbol === symbol ? { ...p, ...patch } : p))
  }
  function removePick(symbol) { setPicks(prev => prev.filter(p => p.symbol !== symbol)) }

  async function runSelected() {
    if (!picks.length) { setSelErr('Add at least one stock.'); return }
    setSelRunning(true); setSelErr(''); setSelResult(null); setPublishMsg('')
    try {
      const res = await api.runSelected(picks.map(p => ({
        symbol: p.symbol,
        candle_months: p.candle_months,
        include_nccpl: p.include_nccpl,
        include_sector_peers: p.include_sector_peers,
        article_ids: p.article_ids?.length ? p.article_ids : null,
      })))
      setSelResult(res)
    } catch (e) {
      setSelErr(e.message || 'Run failed')
    } finally {
      setSelRunning(false)
    }
  }

  async function publishDraft(channel) {
    if (!selResult?.run_id) return
    setPublishMsg('')
    try {
      await api.publishSelectedDrafts(selResult.run_id, [channel])
      setPublishMsg(`Published ${CHANNEL_LABELS[channel]} → Distribution.`)
      onStatusRefresh?.()
    } catch (e) {
      setPublishMsg(`Publish failed: ${e.message}`)
    }
  }

  // ── Full pipeline (SSE) helpers ──
  function reset() {
    esRef.current?.close(); esRef.current = null
    setSteps(initSteps(mode)); setRunning(false); setDone(false); setPipeErr(''); setExpanded({})
  }

  function runPipeline() {
    reset(); setRunning(true)
    const es = api.openPipelineSSE(mode)
    esRef.current = es
    es.onmessage = e => {
      let msg; try { msg = JSON.parse(e.data) } catch { return }
      if (msg.type === 'step_start') {
        updateStep(msg.step, { status: 'running', message: msg.label })
        setExpanded(p => ({ ...p, [msg.step]: true }))
      } else if (msg.type === 'step_done') {
        updateStep(msg.step, { status: 'done', message: msg.label, extra: msg.extra || null })
      } else if (msg.type === 'step_warn') {
        updateStep(msg.step, { status: 'warn', message: msg.label })
      } else if (msg.type === 'step_skip') {
        updateStep(msg.step, { status: 'skip', message: msg.label })
      } else if (msg.type === 'step_log') {
        setSteps(prev => prev.map(s => s.id === msg.step ? { ...s, logs: [...s.logs, msg.message] } : s))
      } else if (msg.type === 'done') {
        setDone(true); setRunning(false); es.close(); onStatusRefresh?.(); refreshDaily()
      } else if (msg.type === 'error') {
        setPipeErr(msg.message); setRunning(false); es.close(); onStatusRefresh?.(); refreshDaily()
      }
    }
    es.onerror = () => {
      setPipeErr('Connection lost — is the backend running?'); setRunning(false); es.close()
    }
  }

  const completed = steps.filter(s => ['done', 'skip', 'warn'].includes(s.status)).length
  const total     = steps.length

  const MODES = [
    { id: 'full',    label: 'Full Run',     icon: Zap,      desc: 'Fetch + Analyze + Format + Publish', kind: 'full_run' },
    { id: 'data',    label: 'Refresh Data', icon: Database, desc: 'Fetch news & PSX only (no AI)',       kind: 'data_fetch' },
    { id: 'analyze', label: 'Re-Analyze',   icon: Brain,    desc: 'AI analysis on existing data',        kind: 'full_run' },
  ]
  function remaining(kind) {
    const d = daily?.[kind]
    if (!d || d.cap == null) return null            // admin / unknown = unlimited
    return Math.max(0, d.cap - d.used)
  }
  const curKind = MODES.find(m => m.id === mode)?.kind
  const curRemaining = remaining(curKind)
  const blocked = curRemaining === 0

  const drafts = selResult?.drafts || {}
  const draftChannels = Object.keys(CHANNEL_LABELS).filter(c => drafts[c])

  return (
    <div className="max-w-3xl mx-auto">
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-primary">Run Analysis</h1>
        <p className="text-secondary text-sm mt-1">Pick stocks to evaluate, or trigger the full pipeline (rate-limited).</p>
      </div>

      <FreshnessBar status={status} />

      {/* ════ SELECTED-STOCKS RUN (primary) ════ */}
      <div className="panel panel-violet p-4 mb-6">
        <div className="flex items-center gap-2 mb-3">
          <ListChecks className="w-4 h-4 text-violet" />
          <h2 className="text-sm font-semibold text-primary">Evaluate selected stocks</h2>
          <span className="text-xs text-muted">({picks.length}/20)</span>
        </div>

        {/* Add stock */}
        <div className="flex gap-2 mb-3">
          <input
            value={symInput}
            onChange={e => setSymInput(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') { addSymbol(symInput); setSymInput('') } }}
            placeholder="Add ticker e.g. OGDC"
            className="field flex-1"
          />
          <button onClick={() => { addSymbol(symInput); setSymInput('') }} className="btn-ghost text-sm">
            <Plus className="w-4 h-4" /> Add
          </button>
        </div>

        {/* Quick-add from favorites */}
        {favorites && favorites.size > 0 && (
          <div className="flex flex-wrap gap-1.5 mb-3">
            <span className="text-[10px] uppercase tracking-wider text-muted self-center">Favorites:</span>
            {[...favorites].slice(0, 24).map(sym => (
              <button key={sym} onClick={() => addSymbol(sym)}
                disabled={picks.some(p => p.symbol === sym)}
                className="px-2 py-0.5 font-mono text-[11px] border border-line-strong rounded-full text-secondary hover:border-accent hover:text-accent disabled:opacity-40">
                {sym}
              </button>
            ))}
          </div>
        )}

        {/* Selected stock config cards */}
        {picks.length > 0 && (
          <div className="space-y-2 mb-3">
            {picks.map(p => (
              <StockConfigCard key={p.symbol} pick={p}
                onChange={patch => updatePick(p.symbol, patch)} onRemove={removePick} />
            ))}
          </div>
        )}

        {selErr && <p className="text-sm text-danger mb-2">{selErr}</p>}

        <button className="btn btn-primary" onClick={runSelected} disabled={selRunning || picks.length === 0}>
          {selRunning
            ? <><Loader2 className="w-4 h-4 animate-spin" /> Evaluating {picks.length}…</>
            : <><Play className="w-4 h-4" /> Evaluate {picks.length || ''} {picks.length === 1 ? 'stock' : 'stocks'}</>}
        </button>

        {/* Results */}
        {selResult && (
          <div className="mt-5 space-y-4">
            <div className="text-xs text-secondary">
              {selResult.ok} evaluated{selResult.errored ? `, ${selResult.errored} failed` : ''}.
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {(selResult.verdicts || []).map(v => <VerdictCard key={v.symbol} v={v} />)}
            </div>

            {draftChannels.length > 0 && (
              <div>
                <h3 className="text-sm font-semibold text-primary mb-2">Draft posts — review &amp; publish</h3>
                {publishMsg && <p className="text-xs text-accent mb-2">{publishMsg}</p>}
                <div className="space-y-3">
                  {draftChannels.map(ch => (
                    <div key={ch} className="rounded-lg border border-line bg-inset p-3">
                      <div className="flex items-center justify-between mb-2">
                        <span className="text-xs font-semibold uppercase tracking-wider text-secondary">{CHANNEL_LABELS[ch]}</span>
                        <button onClick={() => publishDraft(ch)} className="btn-ghost text-xs">
                          <Send className="w-3.5 h-3.5" /> Publish
                        </button>
                      </div>
                      <pre className="text-xs text-secondary whitespace-pre-wrap font-sans leading-relaxed">{drafts[ch]}</pre>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* ════ FULL PIPELINE (rate-limited) ════ */}
      <div className="panel p-4">
        <div className="flex items-center gap-2 mb-3">
          <Zap className="w-4 h-4 text-warn" />
          <h2 className="text-sm font-semibold text-primary">Full pipeline</h2>
          <span className="text-xs text-muted">metered per user, per day</span>
        </div>

        <div className="grid grid-cols-3 gap-3 mb-4">
          {MODES.map(m => {
            const rem = remaining(m.kind)
            return (
              <button key={m.id} onClick={() => !running && setMode(m.id)} disabled={running}
                className={`panel p-3 text-left transition-all disabled:opacity-50 ${mode === m.id ? 'border-2 border-violet' : 'hover:border-line-strong'}`}>
                <div className="flex items-center gap-1.5 mb-1">
                  <m.icon className={`w-4 h-4 ${mode === m.id ? 'text-violet' : 'text-muted'}`} />
                  <span className={`text-sm font-semibold ${mode === m.id ? 'text-violet' : 'text-primary'}`}>{m.label}</span>
                </div>
                <p className="text-xs text-muted leading-tight">{m.desc}</p>
                <p className="text-[10px] font-mono mt-1.5 text-secondary">
                  {rem == null ? 'unlimited' : `${rem}/${daily?.[m.kind]?.cap} left today`}
                </p>
              </button>
            )
          })}
        </div>

        <div className="flex items-center gap-3 mb-4">
          <button className="btn btn-primary" onClick={runPipeline} disabled={running || blocked}>
            {running
              ? <><Loader2 className="w-4 h-4 animate-spin" /> Running…</>
              : <><Play className="w-4 h-4" /> {MODES.find(m => m.id === mode)?.label}</>}
          </button>
          {(done || pipelineErr) && (
            <button className="btn-ghost" onClick={reset}><RefreshCw className="w-4 h-4" /> Reset</button>
          )}
          {blocked && <span className="text-sm text-warn">Daily limit reached — resets at midnight.</span>}
          {running && <span className="text-sm text-secondary">Step {completed + 1} / {total}</span>}
        </div>

        {(running || done) && (
          <div className="mb-4">
            <div className="flex justify-between text-xs text-secondary mb-1.5">
              <span>{completed} of {total} steps</span>
              <span>{Math.round((completed / total) * 100)}%</span>
            </div>
            <div className="h-2 bg-raised rounded-full overflow-hidden">
              <div className="h-full bg-violet rounded-full transition-all duration-500" style={{ width: `${(completed / total) * 100}%` }} />
            </div>
          </div>
        )}

        {pipelineErr && (
          <div className="flex items-start gap-2 bg-down-tint border border-danger text-danger rounded-lg px-4 py-3 mb-4 text-sm">
            <XCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
            <span><strong>Error:</strong> {pipelineErr}</span>
          </div>
        )}
        {done && !pipelineErr && (
          <div className="flex items-center gap-2 bg-accent-tint border border-accent text-accent-strong rounded-lg px-4 py-3 mb-4 text-sm">
            <CheckCircle2 className="w-4 h-4" /> Done! See News, PSX, Report or Distribution for results.
          </div>
        )}

        <div className="space-y-2">
          {steps.map(step => (
            <StepCard key={step.id} step={step}
              expanded={!!expanded[step.id]}
              onToggle={() => setExpanded(p => ({ ...p, [step.id]: !p[step.id] }))} />
          ))}
        </div>
      </div>
    </div>
  )
}
