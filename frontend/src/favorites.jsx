import { useState, useEffect, useCallback } from 'react'
import { Star } from 'lucide-react'
import { api } from './api'

const GOLD = '#F2B53B'

/**
 * Favorites are server-backed (reuses the watchlists table). This hook loads
 * them once and exposes an optimistic `toggle` that syncs to the backend.
 * Mount it high (Dashboard) and pass `favorites` + `toggle` down, or call it
 * wherever you need a self-contained star control.
 */
export function useFavorites() {
  const [favorites, setFavorites] = useState(() => new Set())
  const [loaded, setLoaded]       = useState(false)

  const reload = useCallback(() => {
    api.getFavorites()
      .then(d => setFavorites(new Set(d.symbols || [])))
      .catch(() => {})
      .finally(() => setLoaded(true))
  }, [])

  useEffect(() => { reload() }, [reload])

  const toggle = useCallback((symbol) => {
    const sym = (symbol || '').toUpperCase()
    if (!sym) return
    setFavorites(prev => {
      const next = new Set(prev)
      const had = next.has(sym)
      had ? next.delete(sym) : next.add(sym)
      // Fire-and-forget; revert on failure.
      const call = had ? api.removeFavorite(sym) : api.addFavorite(sym)
      call.catch(() => setFavorites(cur => {
        const r = new Set(cur)
        had ? r.add(sym) : r.delete(sym)
        return r
      }))
      return next
    })
  }, [])

  return { favorites, toggle, loaded, reload }
}

/**
 * Star toggle using the lucide Star icon — filled gold when active, a clearly
 * visible outline when not. Two looks:
 *   variant="icon"  (default) — bare icon button, for tight rows / chips
 *   variant="pill"            — bordered "Star / Saved" pill, for headers
 */
export function StarButton({ symbol, favorites, onToggle, size = 16, variant = 'icon', className = '' }) {
  const on = favorites?.has(symbol)

  if (variant === 'pill') {
    return (
      <button
        onClick={(e) => { e.stopPropagation(); onToggle(symbol) }}
        className={`inline-flex items-center gap-1.5 px-2.5 py-1 border font-mono text-[10px] uppercase tracking-wider transition-colors ${className}`}
        style={{
          color:       on ? GOLD : 'var(--ghost)',
          borderColor: on ? GOLD : 'var(--smoke)',
          background:  on ? 'rgba(242,181,59,0.08)' : 'transparent',
        }}
        title={on ? 'Remove from favorites' : 'Add to favorites'}
        aria-pressed={on}
      >
        <Star size={13} strokeWidth={2.25} fill={on ? GOLD : 'none'} />
        {on ? 'Saved' : 'Star'}
      </button>
    )
  }

  return (
    <button
      onClick={(e) => { e.stopPropagation(); onToggle(symbol) }}
      className={`inline-flex items-center justify-center transition-colors hover:opacity-80 ${className}`}
      style={{ color: on ? GOLD : 'var(--ghost)', lineHeight: 0 }}
      title={on ? 'Remove from favorites' : 'Add to favorites'}
      aria-pressed={on}
      aria-label={on ? 'Remove from favorites' : 'Add to favorites'}
    >
      <Star size={size} strokeWidth={2.25} fill={on ? GOLD : 'none'} />
    </button>
  )
}
