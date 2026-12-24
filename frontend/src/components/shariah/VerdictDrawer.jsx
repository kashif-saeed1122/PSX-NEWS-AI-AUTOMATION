import { useEffect, useState } from 'react'
import { ExternalLink, Loader2, X, AlertTriangle, Info } from 'lucide-react'
import { api, isAdmin } from '../../api'
import { SignalBadge, ValidationBadge, num, int, when } from './ui'

const KIND_CLS = {
  technical: 'bg-info-tint text-info', price: 'bg-info-tint text-info', news: 'bg-warn-tint text-warn',
  flows: 'bg-violet-tint text-violet', sector: 'bg-accent-tint text-accent-strong', history: 'bg-raised text-secondary',
  market: 'bg-accent-tint text-accent-strong', data: 'bg-raised text-secondary',
}

function EvidenceChip({ id, ev, active, onClick }) {
  const e = ev[id]
  return (
    <button onClick={onClick}
      className={`font-mono text-[10px] px-1.5 py-0.5 rounded ${e ? KIND_CLS[e.kind] : 'bg-down-tint text-down'} ${active ? 'ring-2 ring-violet' : ''}`}
      title={e ? e.label : 'Not in the evidence pack'}>
      {id}
    </button>
  )
}

function EvidenceDetail({ e }) {
  if (!e) return null
  const p = e.payload
  return (
    <div className="bg-inset rounded-lg p-3 text-xs space-y-1.5">
      <div className="flex items-center gap-2">
        <span className={`font-mono text-[10px] px-1.5 py-0.5 rounded ${KIND_CLS[e.kind]}`}>{e.ev_key}</span>
        <span className="font-semibold text-primary">{e.label}</span>
      </div>
      {e.kind === 'news' && p?.title ? (
        <div className="space-y-1">
          <div className="text-primary">{p.title}</div>
          <div className="text-secondary font-mono text-[11px]">
            {p.source} · {p.published} · weight {num(e.weight, 3)} · {num(e.age_days, 0)} trading days old
            {p.move_since_pct != null && <> · moved {p.move_since_pct > 0 ? '+' : ''}{p.move_since_pct}% since</>}
            {' · '}priced in: <b>{e.priced_in}</b>
          </div>
          {e.url && <a className="inline-flex items-center gap-1 text-info hover:underline" href={e.url} target="_blank" rel="noreferrer">Open article <ExternalLink className="w-3 h-3" /></a>}
        </div>
      ) : Array.isArray(p) ? (
        <div className="max-h-48 overflow-auto font-mono text-[11px] text-secondary">
          {p.map((row, i) => <div key={i}>{row.join('  ')}</div>)}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 font-mono text-[11px]">
          {Object.entries(p || {}).map(([k, v]) => (
            <div key={k} className="contents">
              <span className="text-muted">{k}</span>
              <span className="text-primary break-words">{typeof v === 'object' ? JSON.stringify(v) : String(v)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default function VerdictDrawer({ verdictId, onClose }) {
  const admin = isAdmin()
  const [v, setV] = useState(null)
  const [error, setError] = useState('')
  const [open, setOpen] = useState(null)

  useEffect(() => {
    setV(null); setOpen(null)
    api.getShariahVerdict(verdictId).then(setV).catch(e => setError(e.message))
  }, [verdictId])

  const ev = Object.fromEntries((v?.evidence || []).map(e => [e.ev_key, e]))
  const val = v?.validation || {}
  const mid = v?.entry_low && v?.entry_high ? (v.entry_low + v.entry_high) / 2 : null
  const rr = mid && v?.target1 && v?.stop_loss && mid > v.stop_loss ? ((v.target1 - mid) / (mid - v.stop_loss)).toFixed(2) : null

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex justify-end" onClick={onClose}>
      <div className="w-full max-w-2xl h-full bg-surface border-l border-line overflow-y-auto" onClick={e => e.stopPropagation()}>
        <div className="sticky top-0 bg-surface border-b border-line px-5 py-3 flex items-center justify-between z-10">
          <div className="flex items-center gap-3">
            <span className="ticker text-xl">{v?.symbol || '…'}</span>
            {v && <SignalBadge signal={v.signal} />}
            {v && <span className="font-mono text-sm text-primary">{v.confidence}<span className="text-muted">/100</span></span>}
            {v && <ValidationBadge status={val.status} />}
          </div>
          <button className="text-secondary hover:text-primary" onClick={onClose}><X className="w-5 h-5" /></button>
        </div>

        {error && <div className="p-5 text-down text-sm">{error}</div>}
        {!v && !error && <div className="p-5 flex items-center gap-2 text-secondary text-sm"><Loader2 className="w-4 h-4 animate-spin" /> Loading…</div>}

        {v && (
          <div className="p-5 space-y-5">
            <div className="text-xs text-secondary">{v.sector} · horizon {v.horizon || '—'}{v.reused_from && ' · reused from an identical earlier input'}</div>
            <p className="text-sm text-primary leading-relaxed">{v.thesis}</p>

            {(v.entry_low || v.target1) && (
              <div className="grid grid-cols-5 gap-2 text-center">
                {[['Entry', `${num(v.entry_low)}–${num(v.entry_high)}`, ''], ['Target 1', num(v.target1), 'text-up'],
                  ['Target 2', num(v.target2), 'text-up'], ['Stop', num(v.stop_loss), 'text-down'], ['R:R', rr || '—', '']].map(([l, val2, cls]) => (
                  <div key={l} className="bg-inset rounded-lg py-2">
                    <div className="eyebrow">{l}</div>
                    <div className={`font-mono text-sm ${cls}`}>{val2}</div>
                  </div>
                ))}
              </div>
            )}

            <div>
              <div className="eyebrow mb-2">Reasoning — every claim cites the evidence it rests on</div>
              <div className="space-y-2">
                {(v.reasoning || []).map((c, i) => (
                  <div key={i} className="border border-line rounded-lg p-3">
                    <div className="flex items-start gap-3">
                      <span className="font-mono text-[10px] text-violet font-semibold w-20 shrink-0 pt-0.5">{c.step}</span>
                      <div className="flex-1 space-y-2">
                        <div className="text-sm text-primary">{c.claim}</div>
                        <div className="flex flex-wrap gap-1">
                          {(c.evidence_ids || []).map(id => (
                            <EvidenceChip key={id} id={id} ev={ev} active={open === id} onClick={() => setOpen(open === id ? null : id)} />
                          ))}
                        </div>
                        {(c.evidence_ids || []).includes(open) && <EvidenceDetail e={ev[open]} />}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {v.key_risks?.length > 0 && (
              <div>
                <div className="eyebrow mb-2">Key risks</div>
                <ul className="space-y-1.5">
                  {v.key_risks.map((r, i) => (
                    <li key={i} className="text-sm text-secondary flex items-start gap-2">
                      <AlertTriangle className="w-3.5 h-3.5 text-warn mt-0.5 shrink-0" />
                      <span>{r.risk} <span className="font-mono text-[10px] text-muted">{(r.evidence_ids || []).join(' ')}</span></span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {v.data_gaps?.length > 0 && (
              <div>
                <div className="eyebrow mb-2">Data gaps the analyst flagged</div>
                <ul className="space-y-1">
                  {v.data_gaps.map((g, i) => <li key={i} className="text-sm text-secondary flex gap-2"><Info className="w-3.5 h-3.5 text-info mt-0.5 shrink-0" />{g}</li>)}
                </ul>
              </div>
            )}

            <div className="panel-bare border border-line rounded-lg p-3 space-y-2">
              <div className="flex items-center justify-between">
                <div className="eyebrow">Validation</div>
                <span className="font-mono text-xs text-secondary">score {val.score ?? '—'}{val.repaired ? ' · repaired once' : ''}</span>
              </div>
              {(val.violations || []).length === 0 && <div className="text-sm text-up">All checks passed: citations, numbers, price levels, risk:reward.</div>}
              {(val.violations || []).map((x, i) => (
                <div key={i} className={`text-xs ${x.severity === 'hard' ? 'text-down' : 'text-warn'}`}>
                  <span className="font-mono">[{x.code}]</span> {x.detail}
                </div>
              ))}
              {(val.caps || []).map((c, i) => <div key={i} className="text-xs text-warn">{c}</div>)}
              {val.model_confidence != null && val.model_confidence !== v.confidence && (
                <div className="text-xs text-secondary">Model said {val.model_confidence}; shown confidence is after data-quality caps.</div>
              )}
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <div className="eyebrow">Model calls</div>
                <span className="font-mono text-xs text-secondary">stock total ${(v.cost_usd ?? 0).toFixed(4)}{v.reused_from && ' · reused, $0 this run'}</span>
              </div>
              <div className="overflow-x-auto">
              <table className="data-table">
                <thead><tr><th>Stage</th><th>Model</th><th>Billing</th><th className="text-right">Input</th><th className="text-right">Cache W</th><th className="text-right">Cache R</th><th className="text-right">Output</th><th className="text-right">USD</th><th className="text-right">ms</th><th>When</th></tr></thead>
                <tbody>
                  {(v.llm_calls || []).map(c => (
                    <tr key={c.id} title={c.cost_breakdown ? `input $${c.cost_breakdown.input} · cache write $${c.cost_breakdown.cache_write} · cache read $${c.cost_breakdown.cache_read} · output $${c.cost_breakdown.output}` : (c.error || '')}>
                      <td>{c.stage} #{c.attempt}{c.error && <span className="text-down"> · error</span>}</td>
                      <td className="text-[11px]">{c.served_model && c.served_model !== c.model ? `${c.model} → ${c.served_model}` : c.model} · {c.effort}</td>
                      <td className="text-[11px]">{c.billing}</td>
                      <td className="text-right">{int(c.tokens_in)}</td>
                      <td className="text-right">{int(c.tokens_cache_write)}</td>
                      <td className="text-right">{int(c.tokens_cached)}</td>
                      <td className="text-right">{int(c.tokens_out)}</td>
                      <td className="text-right">{c.cost_usd != null ? `$${Number(c.cost_usd).toFixed(4)}` : '—'}</td>
                      <td className="text-right">{int(c.latency_ms)}</td>
                      <td className="text-[11px]">{when(c.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
              {admin && (v.llm_calls || []).some(c => c.request_text) && (
                <details className="mt-2">
                  <summary className="text-xs text-info cursor-pointer">Show the exact evidence pack sent to the model</summary>
                  <pre className="mt-2 bg-inset rounded-lg p-3 text-[10px] whitespace-pre-wrap max-h-96 overflow-auto">{v.llm_calls.find(c => c.request_text)?.request_text}</pre>
                </details>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
