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

  return (
    <div className="min-h-screen bg-base text-primary flex flex-col items-center justify-center px-4 py-12">
      <div className="masthead text-2xl mb-2 anim-rise">
        PSX <span className="italic font-light text-secondary">Trading Desk</span>
      </div>
      <p className="text-muted text-sm mb-8 anim-rise delay-1">
        Daily Conventional &amp; Shariah picks for the Pakistan Stock Exchange.
      </p>

      <div className="w-full max-w-sm bg-surface border border-line rounded-xl shadow-[0_8px_24px_rgba(15,27,45,0.12)] p-8 anim-rise delay-2">
        <div className="eyebrow-accent mb-2">ACCESS</div>
        <h2 className="font-display font-semibold text-2xl tracking-tight mb-1">
          Enter the trading desk.
        </h2>
        <p className="text-muted text-sm mb-8">
          Internal access only · use the admin login from your .env.
        </p>

        <form onSubmit={handleSubmit} className="space-y-5">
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
            <div className="font-mono text-xs uppercase tracking-wider text-danger">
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

        <div className="mt-6 flex items-baseline justify-between">
          <span className="font-mono text-[10px] uppercase tracking-wider text-muted">No account?</span>
          <button onClick={onSwitchToSignup} className="btn-ghost text-xs text-accent">Sign up →</button>
        </div>
      </div>

      <p className="font-mono text-[10px] uppercase tracking-wider text-muted mt-8 anim-rise delay-3">
        Disclosure · For educational purposes only. Not financial advice.
      </p>
    </div>
  )
}
