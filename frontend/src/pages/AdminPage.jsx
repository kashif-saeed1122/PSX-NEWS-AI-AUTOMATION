import { useState, useEffect, useCallback } from 'react'
import { api, isAdmin } from '../api'

export default function AdminPage() {
  const myEmail = localStorage.getItem('psx_email') || ''
  const [users, setUsers] = useState([])
  const [error, setError] = useState('')
  const [busy,  setBusy]  = useState('')   // tracks the row currently mutating

  const refresh = useCallback(async () => {
    setError('')
    try {
      const u = await api.getUsers()
      setUsers(u.users || [])
    } catch (e) {
      setError(e.message || 'Failed to load users')
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  async function toggleAdmin(u) {
    const next = !u.is_admin
    if (!window.confirm(`${next ? 'Grant' : 'Revoke'} admin for ${u.email}?`)) return
    setBusy(u.id)
    try {
      await api.setUserAdmin(u.id, next)
      await refresh()
    } catch (e) {
      alert(e.message || 'Admin toggle failed')
    } finally { setBusy('') }
  }

  // Belt-and-braces: the nav already hides this for non-admins, but guard anyway.
  if (!isAdmin()) {
    return (
      <div className="max-w-xl mx-auto text-center py-20">
        <div className="eyebrow-accent mb-3">RESTRICTED</div>
        <h2 className="masthead text-3xl">Admins only.</h2>
        <p className="text-secondary text-sm mt-3">This desk is not part of your access.</p>
      </div>
    )
  }

  return (
    <div className="max-w-[1400px] mx-auto pb-12">
      <header className="border-b border-line pb-4 anim-rise">
        <div className="flex items-baseline justify-between mb-3">
          <div className="eyebrow text-primary">ADMIN DESK</div>
          <div className="eyebrow">{myEmail}</div>
        </div>
        <h1 className="masthead text-3xl lg:text-4xl">
          The back office.<span className="italic font-light text-secondary"> Users &amp; access.</span>
        </h1>
      </header>

      {error && (
        <p className="font-mono text-xs uppercase tracking-wider mt-4 text-danger">› {error}</p>
      )}

      {/* Users */}
      <section className="mt-10 anim-rise">
        <div className="border-b border-line-strong pb-3 flex items-baseline justify-between">
          <span className="eyebrow text-primary">USERS · {users.length}</span>
          <button onClick={refresh} className="btn-ghost text-xs">↻ Refresh</button>
        </div>
        <table className="data-table mt-3">
          <thead>
            <tr>
              <th>Email</th><th>Name</th><th>Joined</th><th>Admin</th>
            </tr>
          </thead>
          <tbody>
            {users.map(u => (
              <tr key={u.id} style={busy === u.id ? { opacity: 0.5 } : undefined}>
                <td className="text-primary">{u.email || '—'}</td>
                <td className="text-secondary">{u.name || '—'}</td>
                <td className="text-secondary">
                  {u.created_at ? new Date(u.created_at).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: '2-digit' }) : '—'}
                </td>
                <td>
                  <button
                    onClick={() => toggleAdmin(u)}
                    disabled={busy === u.id}
                    className={`font-mono text-[10px] uppercase tracking-wider px-2 py-1 rounded-full transition-colors ${
                      u.is_admin ? 'bg-accent-tint text-accent-strong' : 'bg-raised text-muted hover:text-secondary'
                    }`}
                    title={u.is_admin ? 'Click to revoke admin' : 'Click to grant admin'}
                  >
                    {u.is_admin ? '✓ admin' : 'grant'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  )
}
