import { useState } from 'react'
import Login from './components/Login'
import Signup from './components/Signup'
import Dashboard from './components/Dashboard'

export default function App() {
  const [token,   setToken]   = useState(() => localStorage.getItem('psx_token'))
  const [authView, setAuthView] = useState('login')   // 'login' | 'signup'

  function handleAuth(data) {
    // Both /auth/login and /auth/signup return the same shape:
    // { access_token, token_type, user_id, email, name, tier }
    localStorage.setItem('psx_token', data.access_token)
    localStorage.setItem('psx_tier',  data.tier  || 'free')
    localStorage.setItem('psx_email', data.email || '')
    localStorage.setItem('psx_name',  data.name  || '')
    localStorage.setItem('psx_is_admin', String(!!data.is_admin))
    setToken(data.access_token)
  }

  function handleLogout() {
    localStorage.removeItem('psx_token')
    localStorage.removeItem('psx_tier')
    localStorage.removeItem('psx_email')
    localStorage.removeItem('psx_name')
    localStorage.removeItem('psx_is_admin')
    setToken(null)
    setAuthView('login')
  }

  if (!token) {
    return authView === 'signup'
      ? <Signup onSignup={handleAuth} onSwitchToLogin={() => setAuthView('login')} />
      : <Login  onLogin={handleAuth}  onSwitchToSignup={() => setAuthView('signup')} />
  }
  return <Dashboard onLogout={handleLogout} />
}
