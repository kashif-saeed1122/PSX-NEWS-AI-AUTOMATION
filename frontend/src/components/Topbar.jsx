import { useState } from 'react'
import { Menu } from 'lucide-react'
import { api } from '../api'

function TierBadge({ me, onGoPricing }) {
  const [busy, setBusy] = useState(false)
  const tier = (me.tier || 'free').toLowerCase()

  const cls = {
    free:  'bg-raised text-muted',
    basic: 'bg-accent-tint text-accent-strong',
    pro:   'bg-accent text-white',
  }[tier] || 'bg-raised text-muted'

  const expiresShort = me.subscription?.expires_at
    ? new Date(me.subscription.expires_at).toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })
    : null

  async function startTrial() {
    if (busy) return
    setBusy(true)
    try {
      await api.startTrial()
      const u = await api.me()
      localStorage.setItem('psx_tier', u.tier || 'free')
      window.location.reload()
    } catch (e) {
      alert(e.message || 'Could not start trial')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex items-center gap-3">
      <button
        onClick={onGoPricing}
        className={`font-mono text-[10px] uppercase tracking-wider px-2.5 py-1 rounded-full transition-opacity hover:opacity-80 ${cls}`}
        title="View plans & billing"
      >
        {tier}{expiresShort ? ` · ${expiresShort}` : ''}
      </button>
      {tier === 'free' && (
        <button onClick={startTrial} disabled={busy} className="btn-ghost text-xs hidden md:inline-flex">
          {busy ? '…' : 'Start 7-day trial →'}
        </button>
      )}
      {tier !== 'pro' && (
        <button onClick={onGoPricing} className="btn-ghost text-xs hidden md:inline-flex">Upgrade →</button>
      )}
    </div>
  )
}

function SourceChip({ ok, label }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={`dot ${ok ? 'bg-up' : 'bg-down'}`} />
      {label}
    </span>
  )
}

export default function Topbar({ title, status, me, onGoPricing, onLogout, onOpenMenu }) {
  const issue = new Date().toLocaleDateString('en-GB', {
    weekday: 'short', day: '2-digit', month: 'short', year: 'numeric',
  }).toUpperCase()

  return (
    <header className="h-14 shrink-0 bg-surface border-b border-line flex items-center gap-4 px-4 lg:px-6">
      <button
        onClick={onOpenMenu}
        className="lg:hidden text-secondary hover:text-primary p-1 rounded-lg hover:bg-raised"
        aria-label="Open menu"
      >
        <Menu size={20} />
      </button>

      <h1 className="font-display font-semibold text-lg text-primary truncate">{title}</h1>

      <div className="ml-auto flex items-center gap-5">
        {status && (
          <div className="hidden xl:flex items-center gap-3 font-mono text-[10px] uppercase tracking-wider text-muted">
            <SourceChip ok={status.google_news?.exists}     label="NEWS" />
            <SourceChip ok={status.psx_data?.exists}        label="PSX" />
            <SourceChip ok={status.dawn_business?.exists}   label="DAWN" />
            <SourceChip ok={status.profit_pakistan?.exists} label="PROFIT" />
          </div>
        )}
        <div className="eyebrow hidden md:block">{issue}</div>
        <TierBadge me={me} onGoPricing={onGoPricing} />
        <button onClick={onLogout} className="btn-ghost text-xs hidden sm:inline-flex">Sign out</button>
      </div>
    </header>
  )
}
