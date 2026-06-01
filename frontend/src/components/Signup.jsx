import { useState, useEffect } from 'react'
import { api } from '../api'

export default function Signup({ onSignup, onSwitchToLogin }) {
  const [email,    setEmail]    = useState('')
  const [password, setPassword] = useState('')
  const [name,     setName]     = useState('')
  const [phone,    setPhone]    = useState('')
  const [loading,  setLoading]  = useState(false)
  const [error,    setError]    = useState('')
  const [tiers,    setTiers]    = useState([])

  useEffect(() => {
    api.getTiers().then(d => setTiers(d.tiers || [])).catch(() => {})
  }, [])

  async function handleSubmit(e) {
    e.preventDefault()
    if (!email || !password) return
    setLoading(true); setError('')
    try {
      const data = await api.signup({ email, password, name, phone })
      onSignup(data)
    } catch (err) {
      setError(err.message || 'Sign up failed')
    } finally {
      setLoading(false)
    }
  }

  const issue = new Date().toLocaleDateString('en-GB', {
    day: '2-digit', month: 'long', year: 'numeric',
  })

  return (
    <div className="min-h-screen bg-ink text-ivory noise grid grid-cols-1 lg:grid-cols-[1.3fr_1fr]">
      {/* ─── LEFT — Tier ladder as editorial ─────────────────── */}
      <section className="relative px-8 lg:px-20 py-12 lg:py-16 flex flex-col justify-between border-b lg:border-b-0 lg:border-r border-smoke">
        <header className="flex items-end justify-between editorial-rule-double anim-rise">
          <div className="eyebrow-ivory">VOL · I &nbsp;/&nbsp; SIGN UP</div>
          <div className="eyebrow">{issue}</div>
        </header>

        <div className="py-8 lg:py-12 max-w-3xl">
          <div className="eyebrow-vine mb-6 anim-rise delay-1">PSX TRADING DESK</div>
          <h1 className="masthead anim-press">
            Start free.
            <span className="block mt-3 italic font-display font-light" style={{ color: 'var(--ghost)' }}>
              Upgrade when the picks pay for themselves.
            </span>
          </h1>

          <div className="mt-10 space-y-6 anim-rise delay-3">
            {tiers.map((t, i) => (
              <div key={t.id} className="editorial-rule pt-4">
                <div className="flex items-baseline justify-between gap-4 mb-2">
                  <div className="flex items-baseline gap-3">
                    <span className="font-mono text-mute text-xs">§{String(i + 1).padStart(2, '0')}</span>
                    <span className="font-display font-bold text-2xl tracking-tight uppercase">
                      {t.name}
                    </span>
                  </div>
                  <div className="font-mono text-lg num text-ivory">
                    {t.price_pkr === 0
                      ? 'Free'
                      : <>Rs {t.price_pkr.toLocaleString()}<span className="text-mute text-sm">/mo</span></>}
                  </div>
                </div>
                <div className="text-mute text-sm italic mb-2">{t.tagline}</div>
                <ul className="space-y-1">
                  {t.features.map((f, j) => (
                    <li key={j} className="flex items-baseline gap-2 text-sm text-ghost">
                      <span style={{ color: 'var(--vine)' }}>—</span>
                      <span>{f}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>

        <footer className="anim-rise delay-4">
          <div className="editorial-rule mb-3" />
          <p className="font-mono text-[10px] uppercase tracking-wider text-mute">
            7-day PRO trial available after signup. No card required.
          </p>
        </footer>
      </section>

      {/* ─── RIGHT — Signup form ─────────────────────────────── */}
      <section className="px-8 lg:px-14 py-12 lg:py-16 flex flex-col justify-center">
        <div className="max-w-sm w-full mx-auto">
          <div className="eyebrow-vine mb-3 anim-rise">CREATE ACCOUNT</div>
          <h2 className="font-display font-bold text-3xl tracking-tight mb-1 anim-rise delay-1">
            Join the desk.
          </h2>
          <p className="text-mute text-sm mb-10 anim-rise delay-2">
            Free tier, no card. Upgrade anytime.
          </p>

          <form onSubmit={handleSubmit} className="space-y-7 anim-rise delay-3">
            <div>
              <label className="field-label">Email</label>
              <input
                type="email"
                value={email}
                onChange={e => setEmail(e.target.value)}
                className="field"
                placeholder="you@desk.pk"
                autoComplete="email"
                autoFocus
              />
            </div>

            <div>
              <label className="field-label">Name (optional)</label>
              <input
                type="text"
                value={name}
                onChange={e => setName(e.target.value)}
                className="field"
                placeholder="As you'd like to be addressed"
                autoComplete="name"
              />
            </div>

            <div>
              <label className="field-label">Phone (optional, for alerts)</label>
              <input
                type="tel"
                value={phone}
                onChange={e => setPhone(e.target.value)}
                className="field"
                placeholder="03XX-XXXXXXX"
                autoComplete="tel"
              />
            </div>

            <div>
              <label className="field-label">Password (min 8 chars)</label>
              <input
                type="password"
                value={password}
                onChange={e => setPassword(e.target.value)}
                className="field"
                placeholder="••••••••"
                autoComplete="new-password"
              />
            </div>

            {error && (
              <div className="font-mono text-xs uppercase tracking-wider" style={{ color: 'var(--rust)' }}>
                &gt; {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading || !email || !password}
              className="btn btn-primary w-full justify-center"
            >
              {loading ? 'Creating…' : 'Create account →'}
            </button>
          </form>

          <div className="mt-8 anim-rise delay-4 flex items-baseline justify-between">
            <span className="font-mono text-[10px] uppercase tracking-wider text-mute">Already a member?</span>
            <button onClick={onSwitchToLogin} className="btn-ghost text-xs">Sign in →</button>
          </div>

          <p className="font-mono text-[10px] uppercase tracking-wider text-mute mt-12 anim-rise delay-5">
            By signing up you accept our terms. Not financial advice.
          </p>
        </div>
      </section>
    </div>
  )
}
