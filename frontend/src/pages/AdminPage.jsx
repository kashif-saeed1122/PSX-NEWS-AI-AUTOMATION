import { useState, useEffect, useCallback } from 'react'
import { api, isAdmin } from '../api'

const TIERS = ['free', 'basic', 'pro']

// Payment rows don't store the intended tier — infer it from the amount.
function tierGuess(amount) {
  if (amount >= 4000) return 'pro'
  return 'basic'
}
function monthsGuess(amount) {
  const base = amount >= 4000 ? 4000 : 1500
  return Math.max(1, Math.round(amount / base))
}

export default function AdminPage() {
  const myEmail = localStorage.getItem('psx_email') || ''
  const [pending, setPending] = useState([])
  const [users,   setUsers]   = useState([])
  const [error,   setError]   = useState('')
  const [busy,    setBusy]    = useState('')   // tracks the row currently mutating

  const [llmCfg,  setLlmCfg]  = useState(null) // { catalog, default, caps }
  const [draft,   setDraft]   = useState(null) // editable default { provider, model, deep, selected }
  const [savingLlm, setSavingLlm] = useState(false)

  const refresh = useCallback(async () => {
    setError('')
    try {
      const [p, u, l] = await Promise.all([
        api.getPendingPayments().catch(() => ({ pending: [] })),
        api.getUsers().catch(() => ({ users: [] })),
        api.getLlmConfig().catch(() => null),
      ])
      setPending(p.pending || [])
      setUsers(u.users || [])
      if (l) {
        setLlmCfg(l)
        setDraft({ provider: l.default.provider, model: l.default.model, deep: l.caps.deep, selected: l.caps.selected })
      }
    } catch (e) {
      setError(e.message || 'Failed to load admin data')
    }
  }, [])

  async function saveLlm() {
    if (!draft) return
    setSavingLlm(true)
    try {
      await api.setLlmDefault(draft.provider, draft.model, { deep: Number(draft.deep), selected: Number(draft.selected) })
      await refresh()
    } catch (e) {
      alert(e.message || 'Could not save model settings')
    } finally { setSavingLlm(false) }
  }

  async function changeUserModel(u, value) {
    // value is "" (use default) or "provider:model"
    const [provider, model] = value ? value.split(':') : [null, null]
    setBusy(u.id)
    try {
      await api.setUserLlm(u.id, provider, model)
      await refresh()
    } catch (e) {
      alert(e.message || 'Could not set user model')
    } finally { setBusy('') }
  }

  useEffect(() => { refresh() }, [refresh])

  async function confirm(p) {
    const tier = tierGuess(p.amount_pkr)
    if (!window.confirm(`Confirm ${p.txn_ref} for ${p.user.email} → upgrade to ${tier.toUpperCase()}?`)) return
    setBusy(p.payment_id)
    try {
      await api.confirmPayment(p.txn_ref, tier, monthsGuess(p.amount_pkr))
      await refresh()
    } catch (e) {
      alert(e.message || 'Confirm failed')
    } finally { setBusy('') }
  }

  async function changeTier(u, tier) {
    if (tier === u.tier) return
    setBusy(u.id)
    try {
      await api.setUserTier(u.id, tier)
      await refresh()
    } catch (e) {
      alert(e.message || 'Tier change failed')
    } finally { setBusy('') }
  }

  async function toggleAdmin(u) {
    const next = !u.is_admin
    if (!window.confirm(`${next ? 'Grant' : 'Revoke'} admin for ${u.email}?`)) return
    setBusy(u.id)
    try {
      await api.setUserAdmin(u.id, next)
      await refresh()
    } catch (e) {
      alert(e.message || 'Admin toggle failed')
    } finally { setBusy('') }
  }

  async function toggleBestPicks(u) {
    const next = !u.can_view_best_picks
    setBusy(u.id)
    try {
      await api.setUserBestPicks(u.id, next)
      await refresh()
    } catch (e) {
      alert(e.message || 'Best-picks toggle failed')
    } finally { setBusy('') }
  }

  // Belt-and-braces: the nav already hides this for non-admins, but guard anyway.
  if (!isAdmin()) {
    return (
      <div className="max-w-xl mx-auto text-center py-20">
        <div className="eyebrow-accent mb-3">RESTRICTED</div>
        <h2 className="masthead text-3xl">Admins only.</h2>
        <p className="text-secondary text-sm mt-3">This desk is not part of your access.</p>
      </div>
    )
  }

  return (
    <div className="max-w-[1400px] mx-auto pb-12">
      <header className="border-b border-line pb-4 anim-rise">
        <div className="flex items-baseline justify-between mb-3">
          <div className="eyebrow text-primary">ADMIN DESK</div>
          <div className="eyebrow">{myEmail}</div>
        </div>
        <h1 className="masthead text-3xl lg:text-4xl">
          The back office.<span className="italic font-light text-secondary"> Payments &amp; access.</span>
        </h1>
      </header>

      {error && (
        <p className="font-mono text-xs uppercase tracking-wider mt-4 text-danger">› {error}</p>
      )}

      {/* AI models */}
      {llmCfg && draft && (
        <section className="mt-10 anim-rise panel panel-violet p-5">
          <div className="flex items-baseline justify-between mb-4">
            <span className="eyebrow text-violet">AI MODELS · GLOBAL DEFAULT</span>
            <button onClick={saveLlm} disabled={savingLlm} className="btn btn-primary">
              {savingLlm ? 'Saving…' : 'Save →'}
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-5">
            <div>
              <div className="field-label mb-1">Provider</div>
              <select
                value={draft.provider}
                onChange={e => {
                  const provider = e.target.value
                  const model = (llmCfg.catalog[provider] || [])[0] || ''
                  setDraft(d => ({ ...d, provider, model }))
                }}
                className="field font-mono text-xs uppercase tracking-wider"
              >
                {Object.keys(llmCfg.catalog).map(p => <option key={p} value={p}>{p}</option>)}
              </select>
              {draft.provider === 'anthropic' && (
                <p className="text-[10px] font-mono uppercase tracking-wider mt-1 text-warn">
                  ⚠ needs ANTHROPIC_API_KEY
                </p>
              )}
            </div>
            <div>
              <div className="field-label mb-1">Model</div>
              <select
                value={draft.model}
                onChange={e => setDraft(d => ({ ...d, model: e.target.value }))}
                className="field font-mono text-xs"
              >
                {(llmCfg.catalog[draft.provider] || []).map(m => <option key={m} value={m}>{m}</option>)}
              </select>
            </div>
            <div>
              <div className="field-label mb-1">Deep cap / mo</div>
              <input type="number" min="0" value={draft.deep}
                onChange={e => setDraft(d => ({ ...d, deep: e.target.value }))}
                className="field font-mono text-sm num" />
            </div>
            <div>
              <div className="field-label mb-1">Selected cap / mo</div>
              <input type="number" min="0" value={draft.selected}
                onChange={e => setDraft(d => ({ ...d, selected: e.target.value }))}
                className="field font-mono text-sm num" />
            </div>
          </div>
          <p className="text-muted text-xs mt-3 font-mono">
            Applies to all users without a per-user override (set those in the Users table). Admins are exempt from caps.
          </p>
        </section>
      )}

      {/* Pending payments */}
      <section className="mt-10 anim-rise">
        <div className="border-b border-line-strong pb-3 flex items-baseline justify-between">
          <span className="eyebrow text-primary">PENDING CONFIRMATIONS · {pending.length}</span>
          <button onClick={refresh} className="btn-ghost text-xs">↻ Refresh</button>
        </div>
        {pending.length === 0 ? (
          <p className="text-muted font-mono text-xs uppercase tracking-wider mt-3">› No pending payments.</p>
        ) : (
          <table className="data-table mt-3">
            <thead>
              <tr>
                <th>Reference</th><th>User</th><th>Phone</th><th>Method</th>
                <th className="text-right">Amount</th><th></th>
              </tr>
            </thead>
            <tbody>
              {pending.map(p => (
                <tr key={p.payment_id}>
                  <td className="ticker">{p.txn_ref}</td>
                  <td className="text-primary">{p.user.name || p.user.email}</td>
                  <td className="text-secondary">{p.user.phone || '—'}</td>
                  <td className="uppercase">{p.method}</td>
                  <td className="text-right num">Rs {p.amount_pkr.toLocaleString()}</td>
                  <td className="text-right">
                    <button onClick={() => confirm(p)} disabled={busy === p.payment_id} className="btn btn-primary">
                      {busy === p.payment_id ? '…' : 'Confirm →'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {/* Users */}
      <section className="mt-12 anim-rise">
        <div className="border-b border-line-strong pb-3 flex items-baseline justify-between">
          <span className="eyebrow text-primary">USERS · {users.length}</span>
        </div>
        <table className="data-table mt-3">
          <thead>
            <tr>
              <th>Email</th><th>Tier</th><th>Model</th><th>Usage (mo)</th>
              <th>Expires</th><th>Admin</th><th>Best Picks</th>
            </tr>
          </thead>
          <tbody>
            {users.map(u => (
              <tr key={u.id} style={busy === u.id ? { opacity: 0.5 } : undefined}>
                <td className="text-primary">{u.email || u.name || '—'}</td>
                <td>
                  <select
                    value={u.tier}
                    onChange={e => changeTier(u, e.target.value)}
                    disabled={busy === u.id}
                    className="bg-surface border border-line-strong rounded-lg px-2 py-1 font-mono text-xs uppercase tracking-wider text-primary focus:outline-none focus:border-accent"
                  >
                    {TIERS.map(t => <option key={t} value={t}>{t}</option>)}
                  </select>
                </td>
                <td>
                  <select
                    value={u.llm_provider && u.llm_model ? `${u.llm_provider}:${u.llm_model}` : ''}
                    onChange={e => changeUserModel(u, e.target.value)}
                    disabled={busy === u.id || !llmCfg}
                    className="bg-surface border border-line-strong rounded-lg px-2 py-1 font-mono text-[11px] text-primary focus:outline-none focus:border-accent max-w-[180px]"
                  >
                    <option value="">default</option>
                    {llmCfg && Object.entries(llmCfg.catalog).flatMap(([prov, models]) =>
                      models.map(m => <option key={`${prov}:${m}`} value={`${prov}:${m}`}>{prov}:{m}</option>)
                    )}
                  </select>
                </td>
                <td className="font-mono text-xs text-secondary num">
                  {u.is_admin ? '∞' : `${u.usage?.deep ?? 0}/${draft?.deep ?? '–'} · ${u.usage?.selected ?? 0}/${draft?.selected ?? '–'}`}
                </td>
                <td className="text-secondary">
                  {u.expires_at ? new Date(u.expires_at).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: '2-digit' }) : '—'}
                </td>
                <td>
                  <button
                    onClick={() => toggleAdmin(u)}
                    disabled={busy === u.id}
                    className={`font-mono text-[10px] uppercase tracking-wider px-2 py-1 rounded-full transition-colors ${
                      u.is_admin ? 'bg-accent-tint text-accent-strong' : 'bg-raised text-muted hover:text-secondary'
                    }`}
                    title={u.is_admin ? 'Click to revoke admin' : 'Click to grant admin'}
                  >
                    {u.is_admin ? '✓ admin' : 'grant'}
                  </button>
                </td>
                <td>
                  <button
                    onClick={() => toggleBestPicks(u)}
                    disabled={busy === u.id || u.is_admin}
                    className={`font-mono text-[10px] uppercase tracking-wider px-2 py-1 rounded-full transition-colors disabled:opacity-50 ${
                      (u.is_admin || u.can_view_best_picks) ? 'bg-accent-tint text-accent-strong' : 'bg-raised text-muted hover:text-secondary'
                    }`}
                    title={u.is_admin ? 'Admins always have access' : (u.can_view_best_picks ? 'Click to revoke best-picks access' : 'Click to grant best-picks access')}
                  >
                    {u.is_admin ? '✓ (admin)' : (u.can_view_best_picks ? '✓ granted' : 'grant')}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  )
}
