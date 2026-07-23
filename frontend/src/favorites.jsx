import { useState, useEffect, useCallback } from 'react'
import { Star } from 'lucide-react'
import { api } from './api'

/**
 * Favorites are server-backed (reuses the watchlists table). This hook loads
 * them once and exposes an optimistic `toggle` that syncs to the backend.
 * Mount it high (Dashboard) and pass `favorites` + `toggle` down, or call it
 * wherever you need a self-contained star control.
 */
export function useFavorites() {
  const [favorites, setFavorites] = useState(() => new Set())
  const [loaded, setLoaded]       = useState(false)
  const [error, setError]         = useState('')

  const reload = useCallback(() => {
    api.getFavorites()
      .then(d => { setFavorites(new Set(d.symbols || [])); setError('') })
      .catch(e => setError(`Couldn't load favorites: ${e.message || 'request failed'}`))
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
      // Optimistic; revert AND surface the error on failure (no more silent swallow —
      // a backend that returned a fake "ok" used to leave the star empty after reload).
      const call = had ? api.removeFavorite(sym) : api.addFavorite(sym)
      call
        .then(() => setError(''))
        .catch(e => {
          setError(`Couldn't ${had ? 'remove' : 'save'} ${sym}: ${e.message || 'request failed'}`)
          setFavorites(cur => {
            const r = new Set(cur)
            had ? r.add(sym) : r.delete(sym)
            return r
          })
        })
      return next
    })
  }, [])

  return { favorites, toggle, loaded, reload, error, clearError: () => setError('') }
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
        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full font-mono text-[10px] uppercase tracking-wider transition-colors ${
          on ? 'text-warn bg-warn-tint' : 'text-secondary border border-line-strong'
        } ${className}`}
        title={on ? 'Remove from favorites' : 'Add to favorites'}
        aria-pressed={on}
      >
        <Star size={13} strokeWidth={2.25} fill={on ? 'currentColor' : 'none'} />
        {on ? 'Saved' : 'Star'}
      </button>
    )
  }

  return (
    <button
      onClick={(e) => { e.stopPropagation(); onToggle(symbol) }}
      className={`inline-flex items-center justify-center transition-colors hover:opacity-80 ${
        on ? 'text-warn' : 'text-secondary'
      } ${className}`}
      style={{ lineHeight: 0 }}
      title={on ? 'Remove from favorites' : 'Add to favorites'}
      aria-pressed={on}
      aria-label={on ? 'Remove from favorites' : 'Add to favorites'}
    >
      <Star size={size} strokeWidth={2.25} fill={on ? 'currentColor' : 'none'} />
    </button>
  )
}
