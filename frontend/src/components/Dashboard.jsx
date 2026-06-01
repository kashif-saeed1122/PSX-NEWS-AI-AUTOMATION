import { useState, useEffect } from 'react'
import { api } from '../api'
import PipelinePage    from '../pages/PipelinePage'
import NewsPage        from '../pages/NewsPage'
import PSXPage         from '../pages/PSXPage'
import ReportPage      from '../pages/ReportPage'
import PostsPage       from '../pages/PostsPage'
import LiveMarketPage  from '../pages/LiveMarketPage'
import NCCPLPage       from '../pages/NCCPLPage'
import PricingPage     from '../pages/PricingPage'
import StockDeepDivePage from '../pages/StockDeepDivePage'
import AdminPage       from '../pages/AdminPage'
import FavoritesPage   from '../pages/FavoritesPage'
import { useFavorites } from '../favorites'

function TierBadge({ me, onGoPricing }) {
  const [busy, setBusy] = useState(false)
  const tier = (me.tier || 'free').toLowerCase()

  const colors = {
    free:  { bg: 'transparent',     border: 'var(--smoke)',   text: 'var(--ghost)' },
    basic: { bg: 'var(--vine)',     border: 'var(--vine)',    text: 'var(--ivory)' },
    pro:   { bg: 'var(--ivory)',    border: 'var(--ivory)',   text: 'var(--ink)'   },
  }[tier] || { bg: 'transparent', border: 'var(--smoke)', text: 'var(--ghost)' }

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
        className="font-mono text-[10px] uppercase tracking-wider px-2 py-1 transition-opacity hover:opacity-80"
        style={{ background: colors.bg, border: `1px solid ${colors.border}`, color: colors.text }}
        title="View plans & billing"
      >
        {tier}{expiresShort ? ` · ${expiresShort}` : ''}
      </button>
      {tier === 'free' && (
        <button onClick={startTrial} disabled={busy} className="btn-ghost text-xs">
          {busy ? '…' : 'Start 7-day trial →'}
        </button>
      )}
      {tier !== 'pro' && (
        <button onClick={onGoPricing} className="btn-ghost text-xs">Upgrade →</button>
      )}
    </div>
  )
}

const NAV = [
  { id: 'live',     label: 'Live Desk',      blurb: 'Charts · prices · signals' },
  { id: 'favorites',label: 'Favorites',      blurb: 'Your starred stocks' },
  { id: 'pipeline', label: 'Run Pipeline',   blurb: 'Trigger full analysis' },
  { id: 'news',     label: 'Newsroom',       blurb: 'Stories across sources' },
  { id: 'psx',      label: 'PSX Universe',   blurb: 'Every listed stock' },
  { id: 'nccpl',    label: 'Insider Wire',   blurb: 'NCCPL · FIPI · blocks' },
  { id: 'report',   label: 'Today’s Brief', blurb: 'BUY / AVOID picks' },
  { id: 'deepdive', label: 'Deep Dive',      blurb: 'Stocks · charts · news · AI' },
  { id: 'posts',    label: 'Distribution',   blurb: 'Channel-ready content' },
  { id: 'pricing',  label: 'Subscription',   blurb: 'Upgrade · billing · payments' },
]

export default function Dashboard({ onLogout }) {
  const [page, setPage]   = useState('live')
  const [status, setStatus] = useState(null)
  const [deepDive, setDeepDive] = useState({ symbols: [], articles: [] })
  const { favorites, toggle: toggleFavorite } = useFavorites()
  const [me, setMe]       = useState(() => ({
    tier:  localStorage.getItem('psx_tier')  || 'free',
    email: localStorage.getItem('psx_email') || '',
    name:  localStorage.getItem('psx_name')  || '',
    is_admin: localStorage.getItem('psx_is_admin') === 'true',
    subscription: null,
  }))

  useEffect(() => {
    api.getStatus().then(setStatus).catch(() => {})
    const iv = setInterval(() => api.getStatus().then(setStatus).catch(() => {}), 15000)
    return () => clearInterval(iv)
  }, [])

  // Re-fetch the user's tier/subscription on mount so masthead is fresh
  useEffect(() => {
    api.me().then(u => {
      setMe({
        tier:         u.tier  || 'free',
        email:        u.email || '',
        name:         u.name  || '',
        is_admin:     !!u.is_admin,
        subscription: u.subscription || null,
      })
      localStorage.setItem('psx_tier',  u.tier  || 'free')
      localStorage.setItem('psx_email', u.email || '')
      localStorage.setItem('psx_name',  u.name  || '')
      localStorage.setItem('psx_is_admin', String(!!u.is_admin))
    }).catch(() => {})
  }, [])

  // PaywallStub + child components can navigate to Pricing via a window event,
  // avoiding having to thread setPage through every page component.
  useEffect(() => {
    const onGoto = (e) => {
      // String form: just switch page (back-compat with PaywallStub).
      if (typeof e.detail === 'string') { setPage(e.detail); return }
      // Object form: switch page + carry a payload (e.g. deep-dive selection).
      if (e.detail && typeof e.detail === 'object' && e.detail.page) {
        if (e.detail.page === 'deepdive') {
          setDeepDive({
            symbols:  e.detail.symbols  || [],
            articles: e.detail.articles || [],
          })
        }
        setPage(e.detail.page)
      }
    }
    window.addEventListener('psx:goto', onGoto)
    return () => window.removeEventListener('psx:goto', onGoto)
  }, [])

  const Page = {
    live:     LiveMarketPage,
    favorites: FavoritesPage,
    pipeline: PipelinePage,
    news:     NewsPage,
    psx:      PSXPage,
    nccpl:    NCCPLPage,
    report:   ReportPage,
    deepdive: StockDeepDivePage,
    posts:    PostsPage,
    pricing:  PricingPage,
    admin:    AdminPage,
  }[page]

  // Admins get an extra section; everyone else sees the standard contents bar.
  const nav = me.is_admin
    ? [...NAV, { id: 'admin', label: 'Admin', blurb: 'Payments · users · access' }]
    : NAV

  const issue = new Date().toLocaleDateString('en-GB', {
    weekday: 'short', day: '2-digit', month: 'short', year: 'numeric',
  }).toUpperCase()

  const activeIndex = nav.findIndex(n => n.id === page)

  return (
    <div className="h-screen flex flex-col bg-ink text-ivory noise overflow-hidden">
      {/* ── MASTHEAD ────────────────────────────────────── */}
      <header className="px-6 lg:px-10 pt-5 pb-3 border-b border-smoke">
        <div className="flex items-end justify-between gap-6">
          <div className="flex items-baseline gap-4">
            <h1 className="masthead text-3xl lg:text-4xl">
              PSX <span className="italic font-light text-mute">Trading Desk</span>
            </h1>
            <span className="hidden md:inline eyebrow-vine pb-1">EDITION 01</span>
          </div>
          <div className="flex items-center gap-6 pb-1">
            <div className="hidden md:flex items-center gap-2 font-mono text-xs text-ghost uppercase tracking-wider">
              <span className="dot" style={{ background: status ? 'var(--leaf)' : 'var(--mute)' }} />
              {status?.pipeline_running ? 'PIPELINE LIVE' : 'STANDING BY'}
            </div>
            <div className="eyebrow">{issue}</div>

            {/* Tier badge — and upgrade CTA when free */}
            <TierBadge me={me} onGoPricing={() => setPage('pricing')} />

            <button onClick={onLogout} className="btn-ghost text-xs uppercase tracking-wider">Sign out</button>
          </div>
        </div>
        {/* Section index — like a newspaper's contents bar */}
        <nav className="mt-4 -mb-3 flex items-end gap-6 overflow-x-auto pb-2">
          {nav.map(({ id, label }, i) => (
            <button
              key={id}
              onClick={() => setPage(id)}
              className="group flex-shrink-0 text-left"
            >
              <div className="font-mono text-[10px] text-mute uppercase tracking-wider mb-0.5">
                §{String(i + 1).padStart(2, '0')}
              </div>
              <div
                className="font-display font-semibold text-base lg:text-lg pb-1 border-b-2 transition-colors"
                style={{
                  color:        page === id ? 'var(--ivory)' : 'var(--ghost)',
                  borderColor:  page === id ? 'var(--ivory)' : 'transparent',
                }}
              >
                {label}
              </div>
            </button>
          ))}
        </nav>
      </header>

      {/* ── MAIN CONTENT ────────────────────────────────── */}
      <main className="flex-1 overflow-auto">
        {/* Section header strip — every page gets the same chrome */}
        <div className="px-6 lg:px-10 pt-6 pb-2">
          <div className="flex items-baseline justify-between editorial-rule-thick pt-1">
            <div className="flex items-baseline gap-3">
              <span className="font-mono text-mute text-xs">§{String(activeIndex + 1).padStart(2, '0')}</span>
              <span className="eyebrow-ivory">{nav[activeIndex]?.blurb}</span>
            </div>
            {status && (
              <div className="flex items-center gap-3 font-mono text-[10px] uppercase tracking-wider text-mute">
                <span className="flex items-center gap-1.5">
                  <span className="dot" style={{ background: status.google_news?.exists     ? 'var(--leaf)' : 'var(--rust)' }} /> NEWS
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="dot" style={{ background: status.psx_data?.exists        ? 'var(--leaf)' : 'var(--rust)' }} /> PSX
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="dot" style={{ background: status.dawn_business?.exists   ? 'var(--leaf)' : 'var(--rust)' }} /> DAWN
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="dot" style={{ background: status.profit_pakistan?.exists ? 'var(--leaf)' : 'var(--rust)' }} /> PROFIT
                </span>
              </div>
            )}
          </div>
        </div>
        <div className="px-6 lg:px-10 pb-12">
          <Page
            status={status}
            onStatusRefresh={() => api.getStatus().then(setStatus).catch(() => {})}
            symbols={deepDive.symbols}
            articles={deepDive.articles}
            favorites={favorites}
            onToggleFavorite={toggleFavorite}
          />
        </div>
      </main>
    </div>
  )
}
