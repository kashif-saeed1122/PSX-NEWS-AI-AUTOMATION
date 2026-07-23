import { useState, useEffect } from 'react'
import { api } from '../api'
import { StarButton } from '../favorites'

function openDeepDive(symbols) {
  window.dispatchEvent(new CustomEvent('psx:goto', { detail: { page: 'deepdive', symbols } }))
}

export default function FavoritesPage({ favorites, onToggleFavorite }) {
  const [live, setLive] = useState([])
  const syms = [...(favorites || [])]

  useEffect(() => {
    api.getLiveStocks().then(r => setLive(r.stocks || [])).catch(() => {})
  }, [])

  const priceMap = Object.fromEntries(live.map(s => [s.symbol, s]))

  if (!syms.length) {
    return (
      <div className="max-w-2xl mx-auto text-center py-20 anim-rise">
        <div className="eyebrow-accent mb-3">FAVORITES</div>
        <h2 className="masthead text-3xl mb-4">No favorites yet.</h2>
        <p className="text-secondary text-sm leading-relaxed">
          Tap the <span className="text-warn">★</span> on any stock — in the Live Desk
          watchlist or a Deep-Dive header — and it lands here and pins to the top of your Live Desk.
        </p>
      </div>
    )
  }

  return (
    <div className="max-w-[1400px] mx-auto anim-rise">
      <div className="flex items-baseline justify-between border-b border-line pb-3">
        <div>
          <div className="eyebrow-accent mb-1">FAVORITES</div>
          <h2 className="masthead text-2xl lg:text-3xl">{syms.length} starred</h2>
        </div>
        <button onClick={() => openDeepDive(syms)} className="btn btn-primary">Deep Dive all →</button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 pt-6">
        {syms.map(sym => {
          const s  = priceMap[sym]
          const up = s ? s.change_pct >= 0 : true
          return (
            <div key={sym} className="panel panel-accent p-4 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <StarButton symbol={sym} favorites={favorites} onToggle={onToggleFavorite} size={18} />
                  <span className="ticker text-lg">{sym}</span>
                </div>
                {s && (
                  <div className="flex items-center gap-2 mt-1.5">
                    <span className="font-mono text-sm num text-primary">Rs {s.price?.toFixed(2)}</span>
                    <span className={`delta text-[11px] ${up ? 'delta-up' : 'delta-down'}`}>
                      {up ? '+' : '−'}{Math.abs(s.change_pct ?? 0).toFixed(2)}%
                    </span>
                  </div>
                )}
              </div>
              <button onClick={() => openDeepDive([sym])} className="btn-ghost text-xs whitespace-nowrap">
                Deep Dive →
              </button>
            </div>
          )
        })}
      </div>
    </div>
  )
}
