import { useEffect, useMemo, useState } from 'react'
import { Layers, Loader2, RefreshCw, Search, ShieldCheck, Plus, X, CheckCircle2, Undo2 } from 'lucide-react'
import { api, isAdmin } from '../../api'
import { Delta, Empty, ErrorNote, day, int, num } from './ui'

function SectorCard({ group, editable, onExclude, filter }) {
  const rows = group.members.filter(m =>
    !filter || m.symbol.includes(filter) || (m.company || '').toUpperCase().includes(filter))
  if (!rows.length) return null
  return (
    <div className="panel panel-accent overflow-hidden">
      <div className="px-4 py-2.5 flex items-center justify-between border-b border-line">
        <div className="font-semibold text-primary text-sm truncate">{group.sector}</div>
        <span className="chip chip-up font-mono">{group.count}</span>
      </div>
      <table className="data-table">
        <tbody>
          {rows.map(m => (
            <tr key={m.symbol}>
              <td className="w-10 text-muted text-right">{m.global_no}</td>
              <td className="w-8 text-muted text-[10px]">{group.sector.slice(0, 3).toUpperCase()}-{m.sector_no}</td>
              <td>
                <div className="flex items-center gap-1.5">
                  <span className="ticker">{m.symbol}</span>
                  {m.in_kmi30 && <span className="font-mono text-[9px] px-1.5 py-0.5 rounded-full text-accent-strong bg-accent-tint">KMI30</span>}
                  {m.origin === 'manual' && <span className="font-mono text-[9px] px-1.5 py-0.5 rounded-full text-warn bg-warn-tint" title={m.reason || ''}>MANUAL</span>}
                </div>
                <div className="font-sans text-[11px] text-secondary truncate max-w-[220px]">{m.company}</div>
              </td>
              <td className="text-right">{num(m.price)}</td>
              <td className="text-right"><Delta value={m.change_pct} /></td>
              {editable && (
                <td className="w-8 text-right">
                  <button className="text-muted hover:text-down" title="Exclude from this draft" onClick={() => onExclude(m.symbol)}>
                    <X className="w-3.5 h-3.5" />
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Diff({ diff }) {
  if (!diff) return null
  const { added = [], removed = [], sector_changed = [] } = diff
  if (!added.length && !removed.length && !sector_changed.length) {
    return <div className="text-sm text-secondary">No membership changes versus the active version.</div>
  }
  return (
    <div className="flex flex-wrap gap-4 text-xs">
      {added.length > 0 && (
        <div><span className="eyebrow">Added {added.length}</span>
          <div className="flex flex-wrap gap-1 mt-1">{added.map(s => <span key={s} className="delta delta-up">+ {s}</span>)}</div></div>
      )}
      {removed.length > 0 && (
        <div><span className="eyebrow">Removed {removed.length}</span>
          <div className="flex flex-wrap gap-1 mt-1">{removed.map(s => <span key={s} className="delta delta-down">− {s}</span>)}</div></div>
      )}
      {sector_changed.length > 0 && (
        <div><span className="eyebrow">Sector changed {sector_changed.length}</span>
          <div className="flex flex-wrap gap-1 mt-1">{sector_changed.map(c => (
            <span key={c.symbol} className="chip chip-warn">{c.symbol}: {c.from} → {c.to}</span>))}</div></div>
      )}
    </div>
  )
}

export default function UniverseTab() {
  const admin = isAdmin()
  const [data, setData] = useState(null)      // active (or draft being edited)
  const [draft, setDraft] = useState(null)
  const [versions, setVersions] = useState([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('')
  const [addSym, setAddSym] = useState('')
  const [addReason, setAddReason] = useState('')

  function load() {
    setLoading(true); setError('')
    Promise.all([api.getShariahUniverse(), api.getShariahVersions()])
      .then(([u, v]) => {
        setData(u); setVersions(v.versions || [])
        const d = (v.versions || []).find(x => x.status === 'draft')
        if (d && admin) api.getShariahUniverse(d.id).then(setDraft).catch(() => {})
        else setDraft(null)
      })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }
  useEffect(load, [])

  async function act(label, fn) {
    setBusy(label); setError('')
    try { await fn() } catch (e) { setError(e.message) } finally { setBusy('') }
  }

  const propose = () => act('propose', async () => setDraft(await api.proposeShariahUniverse()))
  const exclude = sym => {
    const reason = window.prompt(`Why exclude ${sym}? (recorded in the version history)`)
    if (!reason) return
    act('edit', async () => setDraft(await api.editShariahMembers(draft.version.id, { exclude: [{ symbol: sym, reason }] })))
  }
  const include = sym => act('edit', async () => setDraft(await api.editShariahMembers(draft.version.id, { include: [sym] })))
  const add = () => {
    if (!addSym.trim() || !addReason.trim()) { setError('Manual additions need a symbol and a reason.'); return }
    act('edit', async () => {
      setDraft(await api.editShariahMembers(draft.version.id, { add: [{ symbol: addSym.trim().toUpperCase(), reason: addReason.trim() }] }))
      setAddSym(''); setAddReason('')
    })
  }
  const finalize = () => {
    if (!window.confirm(`Finalize v${draft.version.version_no} with ${draft.version.member_count} stocks? It becomes the active universe and can no longer be edited.`)) return
    act('finalize', async () => { await api.finalizeShariahUniverse(draft.version.id, ''); setDraft(null); load() })
  }

  const shown = draft || data
  const sectors = shown?.sectors || []
  const kmi30 = useMemo(() => (shown?.members || []).filter(m => m.in_kmi30).length, [shown])

  if (loading) return <div className="flex items-center gap-2 text-secondary text-sm p-6"><Loader2 className="w-4 h-4 animate-spin" /> Loading universe…</div>

  return (
    <div className="space-y-5">
      <ErrorNote error={error} />

      {/* Header stats */}
      {shown?.version ? (
        <div className={`panel p-5 ${draft ? 'border-warn' : ''}`}>
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="eyebrow-accent">{draft ? `Draft v${draft.version.version_no} — not yet active` : 'Active universe'}</div>
              <div className="flex items-baseline gap-3 mt-1">
                <span className="hero-num text-5xl">{shown.version.member_count}</span>
                <span className="text-secondary text-sm">Shariah-compliant stocks in the KSE-100</span>
              </div>
              <div className="text-xs text-secondary mt-2 font-mono">
                {shown.version.sector_count} PSX sectors · {kmi30} in KMI-30 · rule: {shown.version.rule}
                {' · '}PSX data as of {day(shown.version.source_as_of)}
              </div>
              {shown.version.notes && <div className="text-xs text-info mt-1">{shown.version.notes}</div>}
              {!draft && shown.version.finalized_at && (
                <div className="text-xs text-muted mt-1">
                  v{shown.version.version_no} finalized {day(shown.version.finalized_at)} by {shown.version.finalized_by || '—'}
                </div>
              )}
            </div>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-muted absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input className="field pl-8 w-44" placeholder="Filter symbol…" value={filter}
                       onChange={e => setFilter(e.target.value.toUpperCase())} />
              </div>
              <button className="btn" onClick={load} title="Reload"><RefreshCw className="w-4 h-4" /></button>
              {admin && !draft && (
                <button className="btn btn-primary" onClick={propose} disabled={!!busy}>
                  {busy === 'propose' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Layers className="w-4 h-4" />}
                  Propose update
                </button>
              )}
            </div>
          </div>

          {draft && (
            <div className="mt-5 pt-4 border-t border-line space-y-4">
              <Diff diff={draft.version.diff} />
              <div className="flex flex-wrap items-end gap-2">
                <div>
                  <label className="field-label">Add symbol manually</label>
                  <input className="field w-28" placeholder="SYMBOL" value={addSym} onChange={e => setAddSym(e.target.value.toUpperCase())} />
                </div>
                <div className="flex-1 min-w-[220px]">
                  <label className="field-label">Reason (required)</label>
                  <input className="field w-full" placeholder="e.g. added to KMI All Share in the latest recomposition" value={addReason} onChange={e => setAddReason(e.target.value)} />
                </div>
                <button className="btn" onClick={add} disabled={!!busy}><Plus className="w-4 h-4" /> Add</button>
                <div className="flex-1" />
                <button className="btn" onClick={() => setDraft(null)} disabled={!!busy}>Close draft</button>
                <button className="btn btn-primary" onClick={finalize} disabled={!!busy}>
                  {busy === 'finalize' ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                  Finalize v{draft.version.version_no}
                </button>
              </div>
              {draft.excluded?.length > 0 && (
                <div>
                  <div className="eyebrow mb-1">Excluded in this draft</div>
                  <div className="flex flex-wrap gap-1.5">
                    {draft.excluded.map(m => (
                      <button key={m.symbol} className="chip chip-muted hover:bg-raised" title={m.reason || ''} onClick={() => include(m.symbol)}>
                        <Undo2 className="w-3 h-3" /> {m.symbol}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <Empty icon={ShieldCheck} title="No Shariah universe finalized yet">
          The universe is proposed from PSX's own index membership (KSE100 ∩ KMIALLSHR), reviewed by an admin and then
          finalized as a versioned list.
          {admin && (
            <div className="mt-4">
              <button className="btn btn-primary" onClick={propose} disabled={!!busy}>
                {busy === 'propose' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Layers className="w-4 h-4" />} Propose universe
              </button>
            </div>
          )}
        </Empty>
      )}

      {/* Sector groups */}
      {sectors.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3 items-start">
          {sectors.map(g => (
            <SectorCard key={g.sector} group={g} filter={filter} editable={!!draft} onExclude={exclude} />
          ))}
        </div>
      )}

      {versions.length > 0 && (
        <div className="panel p-4">
          <div className="eyebrow mb-2">Version history</div>
          <table className="data-table">
            <thead><tr><th>Version</th><th>Status</th><th className="text-right">Stocks</th><th className="text-right">Sectors</th><th>Changes</th><th>Finalized</th></tr></thead>
            <tbody>
              {versions.map(v => (
                <tr key={v.id}>
                  <td>v{v.version_no}{v.is_active && <span className="chip chip-up ml-2">active</span>}</td>
                  <td>{v.status}</td>
                  <td className="text-right">{int(v.member_count)}</td>
                  <td className="text-right">{int(v.sector_count)}</td>
                  <td className="text-[11px]">+{v.diff?.added?.length || 0} / −{v.diff?.removed?.length || 0}</td>
                  <td className="text-[11px]">{v.finalized_at ? `${day(v.finalized_at)} · ${v.finalized_by || ''}` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
