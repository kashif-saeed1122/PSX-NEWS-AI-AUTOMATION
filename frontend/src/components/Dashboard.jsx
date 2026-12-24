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
import BestPicksPage   from '../pages/BestPicksPage'
import ShariahPage     from '../pages/ShariahPage'
import Sidebar         from './Sidebar'
import Topbar          from './Topbar'
import { useFavorites } from '../favorites'

const TITLES = {
  live:      'Live Desk',
  psx:       'PSX Universe',
  deepdive:  'Deep Dive',
  favorites: 'Favorites',
  news:      'Newsroom',
  nccpl:     'Insider Wire',
  report:    'Today’s Brief',
  bestpicks: 'Best Picks',
  shariah:   'Shariah KSE-100',
  pipeline:  'Run Pipeline',
  posts:     'Distribution',
  pricing:   'Subscription',
  admin:     'Admin',
}

export default function Dashboard({ onLogout }) {
  const [page, setPage]   = useState('live')
  const [status, setStatus] = useState(null)
  const [deepDive, setDeepDive] = useState({ symbols: [], articles: [] })
  const [menuOpen, setMenuOpen] = useState(false)
  const { favorites, toggle: toggleFavorite, error: favError, clearError } = useFavorites()
  const [me, setMe]       = useState(() => ({
    tier:  localStorage.getItem('psx_tier')  || 'free',
    email: localStorage.getItem('psx_email') || '',
    name:  localStorage.getItem('psx_name')  || '',
    is_admin: localStorage.getItem('psx_is_admin') === 'true',
    can_view_best_picks: localStorage.getItem('psx_best_picks') === 'true',
    subscription: null,
  }))

  useEffect(() => {
    api.getStatus().then(setStatus).catch(() => {})
    const iv = setInterval(() => api.getStatus().then(setStatus).catch(() => {}), 15000)
    return () => clearInterval(iv)
  }, [])

  // Re-fetch the user's tier/subscription on mount so the topbar is fresh
  useEffect(() => {
    api.me().then(u => {
      setMe({
        tier:         u.tier  || 'free',
        email:        u.email || '',
        name:         u.name  || '',
        is_admin:     !!u.is_admin,
        can_view_best_picks: !!u.can_view_best_picks,
        subscription: u.subscription || null,
      })
      localStorage.setItem('psx_tier',  u.tier  || 'free')
      localStorage.setItem('psx_email', u.email || '')
      localStorage.setItem('psx_name',  u.name  || '')
      localStorage.setItem('psx_is_admin', String(!!u.is_admin))
      localStorage.setItem('psx_best_picks', String(!!u.can_view_best_picks))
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
    bestpicks: BestPicksPage,
    shariah:  ShariahPage,
    admin:    AdminPage,
  }[page]

  function navigate(id) {
    setPage(id)
    setMenuOpen(false)
  }

  return (
    <div className="h-screen flex bg-base text-primary overflow-hidden">
      {/* Favorites error toast — surfaces failures the hook used to swallow. */}
      {favError && (
        <div
          className="fixed top-4 right-4 z-50 max-w-sm px-4 py-3 rounded-lg border border-down bg-down-tint text-down text-sm shadow-[0_8px_24px_rgba(15,27,45,0.12)] cursor-pointer"
          onClick={clearError}
          title="Dismiss"
        >
          {favError}
        </div>
      )}

      <Sidebar
        page={page}
        onNavigate={navigate}
        me={me}
        status={status}
        onLogout={onLogout}
        onGoPricing={() => navigate('pricing')}
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        <Topbar
          title={TITLES[page] || ''}
          status={status}
          me={me}
          onGoPricing={() => navigate('pricing')}
          onLogout={onLogout}
          onOpenMenu={() => setMenuOpen(true)}
        />

        <main className="flex-1 overflow-auto bg-base">
          <div className="p-6 lg:p-8 max-w-screen-2xl mx-auto">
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
    </div>
  )
}
