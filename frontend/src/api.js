// In dev, BASE='' so requests hit the Vite proxy (see vite.config.js).
// In production (Cloudflare Pages), set VITE_API_BASE to your backend URL,
// e.g. VITE_API_BASE=https://psx-dashboard-api.fly.dev
const BASE = import.meta.env.VITE_API_BASE || ''

export function getToken() {
  return localStorage.getItem('psx_token')
}

/** True if the logged-in user is a platform admin (set from /auth/me + login). */
export function isAdmin() {
  return localStorage.getItem('psx_is_admin') === 'true'
}

async function request(path, options = {}) {
  const token = getToken()
  const res = await fetch(BASE + path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    },
  })
  if (res.status === 401) {
    localStorage.removeItem('psx_token')
    window.location.href = '/'
    throw new Error('Unauthorized')
  }
  const isJson = (res.headers.get('content-type') || '').includes('application/json')
  if (!res.ok) {
    const err = isJson ? await res.json().catch(() => ({})) : {}
    throw new Error(err.detail || `${res.status} ${res.statusText} — ${path}`)
  }
  if (!isJson) {
    // An HTML page instead of JSON means the request never reached the API
    // (dev: missing Vite proxy entry; prod: VITE_API_BASE not set).
    throw new Error(`API not reached for ${path} — got a web page instead of data. ` +
      `Check the Vite proxy (dev) or VITE_API_BASE (prod) and that the backend is running.`)
  }
  return res.json()
}

export const api = {
  // ── Auth ──────────────────────────────────────────────────────
  /** OAuth2 password flow — `username` accepts email OR phone. */
  login(identifier, password) {
    const body = new URLSearchParams({ username: identifier, password })
    return fetch(BASE + '/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body,
    }).then(async res => {
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || 'Login failed')
      }
      return res.json()
    })
  },

  signup({ email, password, name, phone }) {
    return fetch(BASE + '/auth/signup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password, name, phone }),
    }).then(async res => {
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || 'Signup failed')
      }
      return res.json()
    })
  },

  me()                  { return request('/auth/me') },

  // ── Favorites ─────────────────────────────────────────────────
  getFavorites()          { return request('/favorites') },
  addFavorite(symbol)     { return request(`/favorites/${symbol}`, { method: 'POST' }) },
  removeFavorite(symbol)  { return request(`/favorites/${symbol}`, { method: 'DELETE' }) },

  // ── Admin — user management ───────────────────────────────────
  getUsers()           { return request('/admin/users') },
  setUserAdmin(userId, is_admin) {
    return request(`/admin/users/${userId}/admin`, {
      method: 'POST',
      body: JSON.stringify({ is_admin }),
    })
  },

  // ── Data ──────────────────────────────────────────────────────
  getStatus()          { return request('/data/status') },
  getNews()            { return request('/data/news') },
  getPSX()             { return request('/data/psx') },
  refreshPSX()         { return request('/data/psx/refresh', { method: 'POST' }) },
  /** Fetch the news feeds into the DB; returns {ok, sources:[{name, ok, error}]}. */
  refreshNews()        { return request('/data/news/refresh', { method: 'POST' }) },

  // ── Live Market ───────────────────────────────────────────────
  /** Ticker strip: current prices for all watchlist stocks. */
  getLiveStocks()                   { return request('/stocks/live') },

  /** OHLCV + TA for a symbol. timeframe: 1D|1W|1M|3M|1Y */
  getHistorical(symbol, timeframe)  { return request(`/stocks/historical/${symbol}?timeframe=${timeframe}`) },

  // ── Shariah KSE-100 (universe · data · grounded analysis runs) ─
  getShariahUniverse(versionId = null) {
    return request(`/shariah/universe${versionId ? `?version_id=${versionId}` : ''}`)
  },
  getShariahVersions()              { return request('/shariah/universe/versions') },
  proposeShariahUniverse()          { return request('/shariah/universe/propose', { method: 'POST' }) },
  /** patch: {add:[{symbol,reason}], exclude:[{symbol,reason}], include:[symbol]} */
  editShariahMembers(versionId, patch) {
    return request(`/shariah/universe/${versionId}/members`, { method: 'PATCH', body: JSON.stringify(patch) })
  },
  finalizeShariahUniverse(versionId, notes = '') {
    return request(`/shariah/universe/${versionId}/finalize`, { method: 'POST', body: JSON.stringify({ notes }) })
  },
  getShariahCoverage()              { return request('/shariah/data/coverage') },
  startShariahBackfill(symbols = null, sessions = 200) {
    return request('/shariah/data/backfill', { method: 'POST', body: JSON.stringify({ symbols, sessions }) })
  },
  /** body: {universe_version_id?, symbols?, force_fresh?, mode?: 'live'|'batch', model?, effort?} */
  startShariahRun(body = {})        { return request('/shariah/runs', { method: 'POST', body: JSON.stringify(body) }) },
  resumeShariahRun(runId)           { return request(`/shariah/runs/${runId}/resume`, { method: 'POST' }) },
  pollShariahBatch(runId)           { return request(`/shariah/runs/${runId}/poll-batch`, { method: 'POST' }) },
  getShariahRuns(limit = 30)        { return request(`/shariah/runs?limit=${limit}`) },
  getShariahRun(runId)              { return request(`/shariah/runs/${runId}`) },
  /** Token + USD accounting: run totals per meter/stage/billing/model, per sector, per stock. */
  getShariahRunCosts(runId)         { return request(`/shariah/runs/${runId}/costs`) },
  /** Best N BUY/ACCUMULATE calls: entry, stop, target + chance of target before stop (from history). */
  getShariahTopPicks(runId, n = 10) { return request(`/shariah/runs/${runId}/top-picks?n=${n}`) },
  getShariahVerdict(verdictId)      { return request(`/shariah/verdicts/${verdictId}`) },
  compareShariahRuns(a, b)          { return request(`/shariah/compare?a=${a}&b=${b}`) },
  getLlmStages()                    { return request('/shariah/llm/stages') },
  setLlmStage(stage, model = null, effort = null) {
    return request('/shariah/llm/stages', { method: 'POST', body: JSON.stringify({ stage, model, effort }) })
  },

  // ── NCCPL Intelligence ────────────────────────────────────────
  getNccplInsiders()             { return request('/data/nccpl/insiders') },
  refreshNccplInsiders()         { return request('/data/nccpl/refresh', { method: 'POST' }) },
  getNccplShortSell(date = null) { return request(`/data/nccpl/short-sell${date ? `?date=${date}` : ''}`) },
  getNccplBlockTrades(date = null){ return request(`/data/nccpl/block-trades${date ? `?date=${date}` : ''}`) },
  getNccplFuturesOI(date = null) { return request(`/data/nccpl/futures-oi${date ? `?date=${date}` : ''}`) },
}
