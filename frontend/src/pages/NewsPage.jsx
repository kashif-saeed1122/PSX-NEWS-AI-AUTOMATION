import { useState, useEffect, useMemo } from 'react'
import {
  Newspaper, RefreshCw, ExternalLink, Calendar, Loader2, AlertCircle,
  ChevronDown, ChevronUp, Info
} from 'lucide-react'
import { api } from '../api'

const SOURCES = [
  { key: 'google_news',     label: 'Google News',   color: 'text-info',   dot: 'bg-info' },
  { key: 'dawn_business',   label: 'Dawn Business', color: 'text-warn',   dot: 'bg-warn' },
  { key: 'profit_pakistan', label: 'Profit.pk',     color: 'text-accent', dot: 'bg-accent' },
]

function extractArticles(data, key) {
  if (!data) return []
  const rssArticles = (key === 'google_news' ? data.articles : data?.rss?.articles) || []
  const headlines   = (data?.direct_scrape?.headlines || []).filter(Boolean).map(h => ({
    title: h, summary: '', date: '', link: '', source: data.source || key,
  }))
  return [
    ...rssArticles.map(a => ({
      title:   a.title   || '',
      summary: a.summary || '',
      date:    a.published || a.date || '',
      link:    a.link    || '',
      source:  data.source || key,
    })),
    ...headlines,
  ]
}

function parseDate(raw) {
  if (!raw) return null
  try {
    // RFC 2822 format (RSS)
    const d = new Date(raw)
    return isNaN(d.getTime()) ? null : d
  } catch { return null }
}

function formatDate(raw) {
  const d = parseDate(raw)
  if (!d) return ''
  return d.toLocaleString('en-PK', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function getWindow(analysisDate, articleDate) {
  if (!articleDate) return 'secondary'
  const ad  = new Date(analysisDate)
  const art = parseDate(articleDate)
  if (!art) return 'secondary'
  const diffDays = (ad - art) / (1000 * 60 * 60 * 24)
  if (diffDays <= 2)  return 'primary'
  if (diffDays <= 5)  return 'secondary'
  return 'ignore'
}

const WINDOW_STYLE = {
  primary:   { label: 'PRIMARY',   cls: 'bg-surface border-accent',          badge: 'bg-accent-tint text-accent-strong' },
  secondary: { label: 'SECONDARY', cls: 'bg-surface border-line',            badge: 'bg-raised text-secondary' },
  ignore:    { label: 'OLD',       cls: 'bg-inset border-line opacity-50',   badge: 'bg-raised text-muted' },
}

function ArticleCard({ article, idx, analysisDate, showWindow }) {
  const win    = showWindow ? getWindow(analysisDate, article.date) : 'secondary'
  const style  = WINDOW_STYLE[win]
  const isIgn  = win === 'ignore'

  return (
    <div
      className={`rounded-lg border px-4 py-3 transition-all shadow-[0_1px_2px_rgba(15,27,45,0.06)] hover:border-line-strong ${style.cls}`}
    >
      <div className="flex items-start gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-center gap-2 flex-wrap mb-1">
              <span className={`text-xs font-bold px-1.5 py-0.5 rounded-full ${style.badge}`}>{style.label}</span>
              <span className="text-xs text-muted">#{idx + 1}</span>
            </div>
            {article.link && !isIgn && (
              <a href={article.link} target="_blank" rel="noopener noreferrer"
                className="flex-shrink-0 text-muted hover:text-accent transition-colors">
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            )}
          </div>
          <p className="text-sm font-medium text-primary leading-snug">{article.title}</p>
          {article.summary && (
            <p className="text-xs text-secondary mt-1 line-clamp-2">{article.summary}</p>
          )}
          {article.date && (
            <div className="flex items-center gap-1 mt-1.5 text-xs text-muted">
              <Calendar className="w-3 h-3" />
              {formatDate(article.date)}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default function NewsPage() {
  const [activeTab, setActiveTab]   = useState('google_news')
  const [data, setData]             = useState(null)
  const [loading, setLoading]       = useState(true)
  const [error, setError]           = useState('')
  const [analysisDate, setDate]     = useState(() => new Date().toISOString().split('T')[0])
  const [showIgnored, setShowIgnored] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [failed, setFailed]         = useState([])         // [{name, error}] from the last refresh

  function load() {
    setLoading(true); setError('')
    api.getNews()
      .then(setData)
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }
  useEffect(() => { load() }, [])

  // Fetch the feeds into the DB, then reload. One failing site doesn't stop the rest.
  async function refresh() {
    setRefreshing(true); setFailed([]); setError('')
    try {
      const res = await api.refreshNews()
      setFailed((res.sources || []).filter(s => !s.ok))
      load()
    } catch (e) {
      setError(`News refresh failed: ${e.message}`)
    } finally {
      setRefreshing(false)
    }
  }

  // All articles sorted newest first
  const allArticles = useMemo(() => {
    if (!data) return []
    return SOURCES.flatMap(src => extractArticles(data[src.key], src.key))
      .sort((a, b) => {
        const da = parseDate(a.date)?.getTime() || 0
        const db = parseDate(b.date)?.getTime() || 0
        return db - da
      })
  }, [data])

  // Per-tab articles sorted newest first
  const tabArticles = useMemo(() => {
    if (!data) return []
    return extractArticles(data[activeTab], activeTab)
      .sort((a, b) => {
        const da = parseDate(a.date)?.getTime() || 0
        const db = parseDate(b.date)?.getTime() || 0
        return db - da
      })
  }, [data, activeTab])

  const visibleArticles = showIgnored
    ? tabArticles
    : tabArticles.filter(a => getWindow(analysisDate, a.date) !== 'ignore')

  const primaryCount   = tabArticles.filter(a => getWindow(analysisDate, a.date) === 'primary').length
  const secondaryCount = tabArticles.filter(a => getWindow(analysisDate, a.date) === 'secondary').length
  const ignoredCount   = tabArticles.filter(a => getWindow(analysisDate, a.date) === 'ignore').length

  return (
    <div>
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div>
          <h1 className="text-2xl font-bold text-primary">News</h1>
          <p className="text-secondary text-sm mt-1">
            {allArticles.length} articles across all sources
          </p>
        </div>
        <button className="btn-ghost" onClick={refresh} disabled={refreshing || loading}>
          <RefreshCw className={`w-4 h-4 ${refreshing || loading ? 'animate-spin' : ''}`} />
          {refreshing ? 'Fetching news…' : 'Refresh'}
        </button>
      </div>

      {failed.length > 0 && (
        <div className="flex items-start gap-2 bg-down-tint border border-danger text-danger rounded-lg px-4 py-3 text-sm mb-4">
          <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
          <div>
            Some sources failed to refresh; the others were saved.
            {failed.map(f => <div key={f.name} className="text-xs mt-0.5"><b>{f.name}</b>: {f.error}</div>)}
          </div>
        </div>
      )}

      {/* View date (sets which articles count as recent) */}
      <div className="panel panel-info p-4 mb-4">
        <div className="flex flex-wrap items-center gap-4">
          <div>
            <label className="block text-xs text-muted mb-1">View date</label>
            <input
              type="date"
              value={analysisDate}
              onChange={e => setDate(e.target.value)}
              className="field w-auto text-sm py-1.5"
            />
          </div>
          <div className="flex items-center gap-3 text-xs text-secondary">
            <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-accent" /> {primaryCount} Primary (last 2d)</span>
            <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-line-strong" /> {secondaryCount} Secondary</span>
            <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-line" /> {ignoredCount} Too old</span>
          </div>
        </div>
      </div>

      {/* Date-window info banner */}
      <div className="flex items-start gap-2 bg-info-tint border border-info rounded-lg px-3 py-2 mb-4 text-xs text-info">
        <Info className="w-3.5 h-3.5 mt-0.5 flex-shrink-0" />
        <span>
          <strong>PRIMARY</strong> = articles from within 2 days of the view date.
          <strong className="ml-1">SECONDARY</strong> = older context. <strong className="ml-1">OLD</strong> = hidden unless you show them.
        </span>
      </div>

      {/* Source tabs */}
      <div className="flex gap-1 border-b border-line mb-4">
        {SOURCES.map(src => {
          const count = data ? extractArticles(data[src.key], src.key).length : 0
          return (
            <button key={src.key} onClick={() => setActiveTab(src.key)}
              className={`flex items-center gap-2 px-4 py-2.5 text-sm font-medium border-b-2 transition-all -mb-px ${
                activeTab === src.key ? `${src.color} border-current` : 'text-secondary border-transparent hover:text-primary'
              }`}>
              <span className={`w-2 h-2 rounded-full ${src.dot}`} />
              {src.label}
              {data && <span className="ml-1 px-1.5 py-0.5 rounded-full bg-raised text-secondary text-xs">{count}</span>}
            </button>
          )
        })}
      </div>

      {loading && (
        <div className="flex items-center justify-center py-16 gap-3 text-secondary">
          <Loader2 className="w-5 h-5 animate-spin" /> Loading news…
        </div>
      )}
      {error && !loading && (
        <div className="flex items-center gap-2 bg-down-tint border border-danger text-danger rounded-lg px-4 py-3 text-sm">
          <AlertCircle className="w-4 h-4" /> {error} — click Refresh to fetch news.
        </div>
      )}

      {!loading && !error && (
        <>
          <div className="space-y-2">
            {visibleArticles.map((a, i) => (
              <ArticleCard
                key={i} article={a} idx={i}
                analysisDate={analysisDate}
                showWindow
              />
            ))}
          </div>

          {ignoredCount > 0 && (
            <button
              className="btn-ghost w-full mt-3 text-xs text-muted justify-center"
              onClick={() => setShowIgnored(v => !v)}
            >
              {showIgnored ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
              {showIgnored ? 'Hide' : 'Show'} {ignoredCount} old articles
            </button>
          )}

          {visibleArticles.length === 0 && !loading && (
            <div className="text-center py-16">
              <Newspaper className="w-12 h-12 text-muted mx-auto mb-3" />
              <p className="text-secondary">No articles found.</p>
              <p className="text-muted text-sm mt-1">Click Refresh to fetch fresh news.</p>
            </div>
          )}
        </>
      )}
    </div>
  )
}
