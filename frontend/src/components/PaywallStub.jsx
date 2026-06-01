import { useEffect, useState } from 'react'
import { api } from '../api'

export const TIER_RANK = { free: 0, basic: 1, pro: 2 }

/** Returns true if the current user's tier is >= required. */
export function tierAtLeast(required) {
  const mine = (localStorage.getItem('psx_tier') || 'free').toLowerCase()
  return (TIER_RANK[mine] ?? 0) >= (TIER_RANK[required.toLowerCase()] ?? 99)
}

/**
 * Renders a paywall message in the editorial-brutalism language with a
 * preview of what the user is missing and an Upgrade CTA. Used to wrap
 * pages and components gated by tier.
 *
 * Props:
 *   required   - 'basic' | 'pro'
 *   pageLabel  - short header, e.g. "Today's Brief"
 *   reason     - 1-2 sentence pitch for why this is locked
 *   bullets    - array of strings — what they unlock
 *   onGoPricing- callback to navigate to the Pricing page
 */
function gotoPricing() {
  window.dispatchEvent(new CustomEvent('psx:goto', { detail: 'pricing' }))
}

export default function PaywallStub({ required = 'basic', pageLabel = 'This section', reason, bullets = [], onGoPricing = gotoPricing }) {
  const [busy, setBusy] = useState(false)
  const [tiers, setTiers] = useState([])

  useEffect(() => {
    api.getTiers().then(d => setTiers(d.tiers || [])).catch(() => {})
  }, [])

  const reqTier = tiers.find(t => t.id === required.toLowerCase())
  const myTier  = (localStorage.getItem('psx_tier') || 'free').toLowerCase()

  async function startTrial() {
    if (busy) return
    setBusy(true)
    try {
      await api.startTrial()
      window.location.reload()
    } catch (e) {
      alert(e.message || 'Could not start trial')
    } finally {
      setBusy(false)
    }
  }

  const defaultReason = required === 'pro'
    ? 'This is part of the Pro desk — the full 4-agent AI crew, on-demand trader briefs, and the comprehensive long-form report.'
    : 'This is part of the Basic desk — every BUY / AVOID pick with entry, target, stop-loss, and the news catalyst behind it.'

  return (
    <div className="max-w-[1100px] mx-auto pt-2 pb-12 anim-rise">
      {/* Hero */}
      <header className="editorial-rule-double pb-3">
        <div className="flex items-baseline justify-between mb-3">
          <div className="eyebrow-vine">LOCKED · REQUIRES {required.toUpperCase()}</div>
          <div className="eyebrow">{pageLabel}</div>
        </div>
        <h1 className="masthead">
          You're seeing the teaser.
          <span className="block mt-3 italic font-light" style={{ color: 'var(--ghost)' }}>
            The desk is upstairs.
          </span>
        </h1>
        <p className="text-ghost text-sm mt-4 max-w-2xl">{reason || defaultReason}</p>
      </header>

      {/* What you unlock */}
      <section className="mt-8 panel p-6 lg:p-8" style={{ background: 'var(--ash)' }}>
        <div className="flex items-baseline justify-between mb-4">
          <div className="eyebrow-ivory">WHAT THE {required.toUpperCase()} DESK GIVES YOU</div>
          {reqTier && (
            <div className="font-mono text-ivory text-base num">
              Rs {reqTier.price_pkr.toLocaleString()}<span className="text-mute text-sm">/mo</span>
            </div>
          )}
        </div>

        <ul className="space-y-2.5">
          {(bullets.length ? bullets : (reqTier?.features || [])).map((b, i) => (
            <li key={i} className="flex items-baseline gap-3 text-ivory text-sm leading-relaxed">
              {b.startsWith('──') ? (
                <span className="eyebrow w-full pt-3 pb-1 block border-t border-smoke">{b.replace(/─/g, '').trim()}</span>
              ) : (
                <>
                  <span style={{ color: 'var(--vine)' }}>—</span>
                  <span>{b}</span>
                </>
              )}
            </li>
          ))}
        </ul>

        {/* CTAs */}
        <div className="flex flex-wrap items-center gap-4 mt-8 pt-6 border-t border-smoke">
          {myTier === 'free' && (
            <button onClick={startTrial} disabled={busy} className="btn btn-primary">
              {busy ? 'Starting…' : 'Start 7-day Pro trial — no card →'}
            </button>
          )}
          <button onClick={onGoPricing} className="btn btn-vine">
            View plans &amp; pay →
          </button>
          <span className="font-mono text-[10px] uppercase tracking-wider text-mute">
            JazzCash · EasyPaisa · Bank · Manual confirm
          </span>
        </div>
      </section>

      {/* Quote-style proof line */}
      <section className="mt-10 max-w-2xl">
        <div className="editorial-rule pt-4">
          <p className="font-display italic text-xl leading-snug" style={{ color: 'var(--ghost)' }}>
            "We don't sell tips — we sell the reasoning behind them. Every BUY pick walks through six checks before it lands on your screen."
          </p>
          <div className="font-mono text-[10px] uppercase tracking-wider text-mute mt-3">
            — PSX Trading Desk · Pro feature spec
          </div>
        </div>
      </section>
    </div>
  )
}
