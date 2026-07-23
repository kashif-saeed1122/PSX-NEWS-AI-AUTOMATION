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

  return (
    <div className="min-h-screen bg-base text-primary flex flex-col items-center justify-center px-4 py-12">
      <div className="masthead text-2xl mb-2 anim-rise">
        PSX <span className="italic font-light text-secondary">Trading Desk</span>
      </div>
      <p className="text-muted text-sm mb-8 anim-rise delay-1">
        Start free. Upgrade when the picks pay for themselves.
      </p>

      <div className="w-full max-w-sm bg-surface border border-line rounded-xl shadow-[0_8px_24px_rgba(15,27,45,0.12)] p-8 anim-rise delay-2">
        <div className="eyebrow-accent mb-2">CREATE ACCOUNT</div>
        <h2 className="font-display font-semibold text-2xl tracking-tight mb-1">
          Join the desk.
        </h2>
        <p className="text-muted text-sm mb-8">
          Free tier, no card. Upgrade anytime.
        </p>

        <form onSubmit={handleSubmit} className="space-y-5">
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
            <div className="font-mono text-xs uppercase tracking-wider text-danger">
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

        <div className="mt-6 flex items-baseline justify-between">
          <span className="font-mono text-[10px] uppercase tracking-wider text-muted">Already a member?</span>
          <button onClick={onSwitchToLogin} className="btn-ghost text-xs text-accent">Sign in →</button>
        </div>
      </div>

      {/* Tier ladder — compact, below the card */}
      {tiers.length > 0 && (
        <div className="w-full max-w-sm mt-6 space-y-3 anim-rise delay-3">
          {tiers.map(t => (
            <div key={t.id} className="bg-surface border border-line rounded-lg px-4 py-3 shadow-[0_1px_2px_rgba(15,27,45,0.06)]">
              <div className="flex items-baseline justify-between gap-3">
                <span className="font-semibold text-sm uppercase tracking-wide">{t.name}</span>
                <span className="font-mono text-sm num">
                  {t.price_pkr === 0
                    ? 'Free'
                    : <>Rs {t.price_pkr.toLocaleString()}<span className="text-muted text-xs">/mo</span></>}
                </span>
              </div>
              <div className="text-muted text-xs mt-0.5">{t.tagline}</div>
            </div>
          ))}
          <p className="font-mono text-[10px] uppercase tracking-wider text-muted text-center pt-1">
            7-day PRO trial available after signup. No card required.
          </p>
        </div>
      )}

      <p className="font-mono text-[10px] uppercase tracking-wider text-muted mt-8">
        By signing up you accept our terms. Not financial advice.
      </p>
    </div>
  )
}
