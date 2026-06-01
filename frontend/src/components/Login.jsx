import { useState } from 'react'
import { api } from '../api'

export default function Login({ onLogin, onSwitchToSignup }) {
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword]     = useState('')
  const [loading, setLoading]       = useState(false)
  const [error, setError]           = useState('')

  async function handleSubmit(e) {
    e.preventDefault()
    if (!identifier || !password) return
    setLoading(true)
    setError('')
    try {
      const data = await api.login(identifier, password)
      onLogin(data)
    } catch (err) {
      setError(err.message || 'Access denied')
    } finally {
      setLoading(false)
    }
  }

  const issue = new Date().toLocaleDateString('en-GB', {
    day: '2-digit', month: 'long', year: 'numeric',
  })

  return (
    <div className="min-h-screen bg-ink text-ivory noise grid grid-cols-1 lg:grid-cols-[1.3fr_1fr]">
      {/* ─── LEFT — Editorial masthead ─────────────────────── */}
      <section className="relative px-8 lg:px-20 py-12 lg:py-16 flex flex-col justify-between border-b lg:border-b-0 lg:border-r border-smoke">
        {/* Header strip */}
        <header className="flex items-end justify-between editorial-rule-double anim-rise">
          <div className="eyebrow-ivory">VOL · I &nbsp;/&nbsp; ISSUE 01</div>
          <div className="eyebrow">{issue}</div>
        </header>

        {/* The headline */}
        <div className="py-8 lg:py-12 max-w-3xl">
          <div className="eyebrow-vine mb-6 anim-rise delay-1">PSX TRADING DESK</div>
          <h1 className="masthead anim-press">
            Most tipsters won't show you their losers.
            <span className="block mt-3 italic font-display font-light" style={{ color: 'var(--ghost)' }}>
              We do.
            </span>
          </h1>
          <p className="mt-8 max-w-xl text-ghost text-base leading-relaxed anim-rise delay-3">
            Daily Conventional <span className="text-ivory">·</span> Shariah picks. Built for the Pakistan
            Stock Exchange. Reasoning chains on every call. Insider &amp; foreign flows tracked from NCCPL.
            Track record visible — every call, every day.
          </p>
        </div>

        {/* Bottom stat strip */}
        <footer className="anim-rise delay-4">
          <div className="editorial-rule mb-4" />
          <div className="grid grid-cols-3 gap-6 font-mono text-ivory">
            <div>
              <div className="eyebrow mb-1">UNIVERSE</div>
              <div className="text-2xl tracking-tight">480<span className="text-mute text-sm">/PSX</span></div>
            </div>
            <div>
              <div className="eyebrow mb-1">PICKS · DAILY</div>
              <div className="text-2xl tracking-tight">10<span className="text-mute text-sm"> + 10</span></div>
            </div>
            <div>
              <div className="eyebrow mb-1">PORTFOLIOS</div>
              <div className="text-2xl tracking-tight">CONV<span className="text-mute text-sm"> · SHR</span></div>
            </div>
          </div>
        </footer>
      </section>

      {/* ─── RIGHT — Form panel ─────────────────────────── */}
      <section className="px-8 lg:px-14 py-12 lg:py-16 flex flex-col justify-center">
        <div className="max-w-sm w-full mx-auto">
          <div className="eyebrow-vine mb-3 anim-rise">ACCESS</div>
          <h2 className="font-display font-bold text-3xl tracking-tight mb-1 anim-rise delay-1">
            Enter the trading desk.
          </h2>
          <p className="text-mute text-sm mb-10 anim-rise delay-2">
            Internal access only · admin / admin123 by default.
          </p>

          <form onSubmit={handleSubmit} className="space-y-7 anim-rise delay-3">
            <div>
              <label className="field-label">Email or phone</label>
              <input
                type="text"
                value={identifier}
                onChange={e => setIdentifier(e.target.value)}
                className="field"
                placeholder="you@desk.pk"
                autoComplete="username"
                autoFocus
              />
            </div>

            <div>
              <label className="field-label">Password</label>
              <input
                type="password"
                value={password}
                onChange={e => setPassword(e.target.value)}
                className="field"
                placeholder="••••••••"
                autoComplete="current-password"
              />
            </div>

            {error && (
              <div className="font-mono text-xs uppercase tracking-wider" style={{ color: 'var(--rust)' }}>
                &gt; {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading || !identifier || !password}
              className="btn btn-primary w-full justify-center"
            >
              {loading ? 'Authenticating…' : 'Sign in →'}
            </button>
          </form>

          <div className="mt-8 anim-rise delay-4 flex items-baseline justify-between">
            <span className="font-mono text-[10px] uppercase tracking-wider text-mute">No account?</span>
            <button onClick={onSwitchToSignup} className="btn-ghost text-xs">Sign up →</button>
          </div>

          <p className="font-mono text-[10px] uppercase tracking-wider text-mute mt-12 anim-rise delay-5">
            Disclosure · For educational purposes only. Not financial advice.
          </p>
        </div>
      </section>
    </div>
  )
}
