import { useState, useEffect } from 'react'
import { api } from '../api'
import NewsPage        from '../pages/NewsPage'
import PSXPage         from '../pages/PSXPage'
import LiveMarketPage  from '../pages/LiveMarketPage'
import NCCPLPage       from '../pages/NCCPLPage'
import AdminPage       from '../pages/AdminPage'
import FavoritesPage   from '../pages/FavoritesPage'
import ShariahPage     from '../pages/ShariahPage'
import Sidebar         from './Sidebar'
import Topbar          from './Topbar'
import { useFavorites } from '../favorites'

const TITLES = {
  live:      'Live Desk',
  psx:       'PSX Universe',
  favorites: 'Favorites',
  news:      'Newsroom',
  nccpl:     'Insider Wire',
  shariah:   'Shariah KSE-100',
  admin:     'Admin',
}

const PAGES = {
  live:      LiveMarketPage,
  psx:       PSXPage,
  favorites: FavoritesPage,
  news:      NewsPage,
  nccpl:     NCCPLPage,
  shariah:   ShariahPage,
  admin:     AdminPage,
}

export default function Dashboard({ onLogout }) {
  const [page, setPage]   = useState('live')
  const [status, setStatus] = useState(null)
  const [menuOpen, setMenuOpen] = useState(false)
  const { favorites, toggle: toggleFavorite, error: favError, clearError } = useFavorites()
  const [me, setMe]       = useState(() => ({
    email: localStorage.getItem('psx_email') || '',
    name:  localStorage.getItem('psx_name')  || '',
    is_admin: localStorage.getItem('psx_is_admin') === 'true',
  }))

  useEffect(() => {
    api.getStatus().then(setStatus).catch(() => {})
    const iv = setInterval(() => api.getStatus().then(setStatus).catch(() => {}), 15000)
    return () => clearInterval(iv)
  }, [])

  // Re-fetch the user on mount so the sidebar and admin gate are fresh
  useEffect(() => {
    api.me().then(u => {
      setMe({
        email:    u.email || '',
        name:     u.name  || '',
        is_admin: !!u.is_admin,
      })
      localStorage.setItem('psx_email', u.email || '')
      localStorage.setItem('psx_name',  u.name  || '')
      localStorage.setItem('psx_is_admin', String(!!u.is_admin))
    }).catch(() => {})
  }, [])

  // Pages can switch page via a window event ('psx:goto', detail = page id).
  useEffect(() => {
    const onGoto = (e) => {
      const id = typeof e.detail === 'string' ? e.detail : e.detail?.page
      if (id) setPage(id)
    }
    window.addEventListener('psx:goto', onGoto)
    return () => window.removeEventListener('psx:goto', onGoto)
  }, [])

  // Unknown or retired page ids fall back to the Live Desk instead of a blank screen.
  const Page = PAGES[page] || LiveMarketPage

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
        onLogout={onLogout}
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        <Topbar
          title={TITLES[page] || ''}
          status={status}
          onLogout={onLogout}
          onOpenMenu={() => setMenuOpen(true)}
        />

        <main className="flex-1 overflow-auto bg-base">
          <div className="p-6 lg:p-8 max-w-screen-2xl mx-auto">
            <Page
              status={status}
              onStatusRefresh={() => api.getStatus().then(setStatus).catch(() => {})}
              favorites={favorites}
              onToggleFavorite={toggleFavorite}
            />
          </div>
        </main>
      </div>
    </div>
  )
}
