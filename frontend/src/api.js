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

  // ── Subscriptions + Payments ──────────────────────────────────
  getTiers()            { return fetch(BASE + '/subscriptions/tiers').then(r => r.json()) },
  getMySubscription()   { return request('/subscriptions/me') },
  startTrial()          { return request('/subscriptions/start-trial', { method: 'POST' }) },
  initiatePayment(tier, method, months = 1) {
    return request('/payments/initiate', {
      method: 'POST',
      body: JSON.stringify({ tier, method, months }),
    })
  },
  confirmPayment(txn_ref, tier, months = 1) {
    return request('/payments/confirm', {
      method: 'POST',
      body: JSON.stringify({ txn_ref, tier, months }),
    })
  },
  /** Admin — list pending payments from OTHER users. */
  getPendingPayments() { return request('/payments/pending') },

  // ── Favorites ─────────────────────────────────────────────────
  getFavorites()          { return request('/favorites') },
  addFavorite(symbol)     { return request(`/favorites/${symbol}`, { method: 'POST' }) },
  removeFavorite(symbol)  { return request(`/favorites/${symbol}`, { method: 'DELETE' }) },

  // ── Admin — user management ───────────────────────────────────
  getUsers()           { return request('/admin/users') },

  // ── Admin — LLM config ────────────────────────────────────────
  getLlmConfig()       { return request('/admin/llm') },
  setLlmDefault(provider, model, caps = {}) {
    return request('/admin/llm', {
      method: 'POST',
      body: JSON.stringify({ provider, model, ...caps }),
    })
  },
  setUserLlm(userId, provider, model) {
    return request(`/admin/users/${userId}/llm`, {
      method: 'POST',
      body: JSON.stringify({ provider: provider || null, model: model || null }),
    })
  },
  setUserTier(userId, tier) {
    return request(`/admin/users/${userId}/tier`, {
      method: 'POST',
      body: JSON.stringify({ tier }),
    })
  },
  setUserAdmin(userId, is_admin) {
    return request(`/admin/users/${userId}/admin`, {
      method: 'POST',
      body: JSON.stringify({ is_admin }),
    })
  },
  /** Grant/revoke a user's access to the best-stocks screener. */
  setUserBestPicks(userId, enabled) {
    return request(`/admin/users/${userId}/best-picks`, {
      method: 'POST',
      body: JSON.stringify({ enabled }),
    })
  },
  /** User's own payment history. */
  getMyPayments()      { return request('/payments/me') },
  /** Cancel one of your own pending payments. */
  cancelPayment(payment_id) {
    return request(`/payments/cancel/${payment_id}`, { method: 'POST' })
  },

  // ── Data ──────────────────────────────────────────────────────
  getStatus()          { return request('/data/status') },
  getNews()            { return request('/data/news') },
  getPSX()             { return request('/data/psx') },
  refreshPSX()         { return request('/data/psx/refresh', { method: 'POST' }) },
  getReport()          { return request('/data/report') },
  getReportsHistory()  { return request('/data/reports/history') },
  getPosts()           { return request('/data/posts') },

  // ── Pipeline ──────────────────────────────────────────────────
  getPipelineStatus()  { return request('/pipeline/status') },

  /** Returns an EventSource — caller must close it. mode = 'full' | 'data' | 'analyze' */
  openPipelineSSE(mode = 'full') {
    const token = getToken()
    return new EventSource(
      `${BASE}/pipeline/run?token=${encodeURIComponent(token)}&mode=${mode}`
    )
  },

  // ── Custom analysis ───────────────────────────────────────────
  runCustomAnalysis(articles, analysisDate, selectedSymbols = null) {
    return request('/analysis/custom', {
      method: 'POST',
      body: JSON.stringify({
        articles,
        analysis_date:    analysisDate,
        selected_symbols: selectedSymbols?.length ? selectedSymbols : null,
      }),
    })
  },

  // ── Live Market ───────────────────────────────────────────────
  /** Ticker strip: current prices for all watchlist stocks. */
  getLiveStocks()                   { return request('/stocks/live') },

  /** OHLCV + TA for a symbol. timeframe: 1D|1W|1M|3M|1Y */
  getHistorical(symbol, timeframe)  { return request(`/stocks/historical/${symbol}?timeframe=${timeframe}`) },

  /** Per-stock news split (no AI). `company` improves headline matching. */
  getStockNews(symbol, company = '') {
    const q = company ? `?company=${encodeURIComponent(company)}` : ''
    return request(`/stocks/${symbol}/news${q}`)
  },

  /** GPT trader-mindset analysis for a stock. */
  analyzeStock(symbol)              {
    return request('/stocks/analyze', {
      method: 'POST',
      body: JSON.stringify({ symbol }),
    })
  },

  /** GPT trader-mindset analysis for multiple stocks in parallel. */
  analyzeStockBatch(symbols) {
    return request('/stocks/analyze/batch', {
      method: 'POST',
      body: JSON.stringify({ symbols }),
    })
  },

  /** Generate a social post via GPT. */
  generatePost(symbol, tone, platform) {
    return request('/posts/generate', {
      method: 'POST',
      body: JSON.stringify({ symbol, tone, platform }),
    })
  },

  // ── Per-stock run config ──────────────────────────────────────
  /** A user's saved evaluation prefs for a stock (pre-fills the config drawer). */
  getStockConfig(symbol)            { return request(`/stocks/${symbol}/config`) },
  saveStockConfig(symbol, cfg)      {
    return request(`/stocks/${symbol}/config`, { method: 'PUT', body: JSON.stringify(cfg) })
  },
  /** Already-fetched articles (with ids) relevant to a stock, for the news picker. */
  getStockNewsOptions(symbol, company = '', days = 7) {
    const q = new URLSearchParams({ ...(company ? { company } : {}), days: String(days) }).toString()
    return request(`/stocks/${symbol}/news-options?${q}`)
  },

  // ── Selected-stocks evaluation run (≤20) + draft posts ─────────
  /** stocks: [{symbol, candle_months, include_nccpl, include_sector_peers, article_ids}] */
  runSelected(stocks, saveConfig = true) {
    return request('/runs/selected', {
      method: 'POST',
      body: JSON.stringify({ stocks, save_config: saveConfig }),
    })
  },
  getSelectedRun(runId)             { return request(`/runs/selected/${runId}`) },
  publishSelectedDrafts(runId, channels = null) {
    return request(`/runs/selected/${runId}/publish`, {
      method: 'POST',
      body: JSON.stringify({ channels }),
    })
  },

  // ── Best-stocks screener (admin / granted) ─────────────────────
  getBestPicks(topN = 15)           { return request(`/best-picks?top_n=${topN}`) },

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
