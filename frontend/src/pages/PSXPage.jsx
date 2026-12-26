import { useState, useEffect, useMemo } from 'react'
import {
  BarChart2, RefreshCw, Search, TrendingUp, TrendingDown, Loader2,
  AlertCircle, ArrowUpDown, Zap
} from 'lucide-react'
import { api } from '../api'
import { StarButton } from '../favorites'

function pct(val) {
  if (!val) return 0
  return parseFloat(String(val).replace('%','').replace(',','')) || 0
}
function vol(val) {
  if (!val) return 0
  return parseInt(String(val).replace(/,/g,''), 10) || 0
}

const COLS = [
  { key: 'SYMBOL',    label: 'Symbol',   sort: a => a.SYMBOL || '' },
  { key: 'SECTOR',    label: 'Sector',   sort: a => a.SECTOR || '' },
  { key: 'LISTED IN', label: 'Index',    sort: a => a['LISTED IN'] || '' },
  { key: 'LDCP',      label: 'Prev',     sort: a => parseFloat(String(a.LDCP).replace(/,/g,''))||0 },
  { key: 'OPEN',      label: 'Open',     sort: a => parseFloat(String(a.OPEN).replace(/,/g,''))||0 },
  { key: 'HIGH',      label: 'High',     sort: a => parseFloat(String(a.HIGH).replace(/,/g,''))||0 },
  { key: 'LOW',       label: 'Low',      sort: a => parseFloat(String(a.LOW).replace(/,/g,''))||0 },
  { key: 'CURRENT',   label: 'Current',  sort: a => parseFloat(String(a.CURRENT).replace(/,/g,''))||0 },
  { key: 'CHANGE (%)', label: 'Chg %',  sort: a => pct(a['CHANGE (%)']) },
  { key: 'VOLUME',    label: 'Volume',   sort: a => vol(a.VOLUME) },
]

export default function PSXPage({ favorites, onToggleFavorite }) {
  const [data, setData]           = useState(null)
  const [loading, setLoading]     = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError]         = useState('')
  const [search, setSearch]       = useState('')
  const [sortKey, setSortKey]     = useState('VOLUME')
  const [sortDir, setSortDir]     = useState('desc')
  const [sectorFilter, setSector] = useState('')
  const [page, setPage]           = useState(0)
  const [refreshMsg, setRefreshMsg] = useState('')
  const PAGE_SIZE = 50

  function loadFromFile() {
    setLoading(true); setError('')
    api.getPSX().then(setData).catch(e => setError(e.message)).finally(() => setLoading(false))
  }
  useEffect(() => { loadFromFile() }, [])

  async function liveRefresh() {
    setRefreshing(true); setRefreshMsg(''); setError('')
    try {
      const res = await api.refreshPSX()
      setRefreshMsg(res.message)
      // reload the file after refresh
      const fresh = await api.getPSX()
      setData(fresh)
    } catch (e) {
      setError(`Live refresh failed: ${e.message}`)
    } finally {
      setRefreshing(false)
    }
  }

  const stocks  = useMemo(() => data?.all_stocks || [], [data])
  const sectors = useMemo(() => [...new Set(stocks.map(s=>s.SECTOR).filter(Boolean))].sort(), [stocks])

  const filtered = useMemo(() => {
    let list = stocks
    if (search) {
      const q = search.toLowerCase()
      list = list.filter(s => (s.SYMBOL||'').toLowerCase().includes(q) || (s.SECTOR||'').toLowerCase().includes(q))
    }
    if (sectorFilter) list = list.filter(s => s.SECTOR === sectorFilter)
    const col = COLS.find(c => c.key === sortKey)
    if (col) list = [...list].sort((a,b) => {
      const va = col.sort(a), vb = col.sort(b)
      return va < vb ? (sortDir==='asc'?-1:1) : va > vb ? (sortDir==='asc'?1:-1) : 0
    })
    return list
  }, [stocks, search, sectorFilter, sortKey, sortDir])

  const paged      = filtered.slice(page*PAGE_SIZE, (page+1)*PAGE_SIZE)
  const totalPages = Math.ceil(filtered.length / PAGE_SIZE)

  function toggleSort(key) {
    if (sortKey===key) setSortDir(d=>d==='asc'?'desc':'asc')
    else { setSortKey(key); setSortDir('desc') }
    setPage(0)
  }

  // Use computed index stats (derived from stock data — always reliable)
  const indicesComputed = data?.indices_computed || {}
  const INDEX_ORDER = ['KSE100', 'KSE100PR', 'KMI30', 'KMIALLSHR']

  return (
    <div>

      {/* Header */}
      <div className="flex items-center justify-between mb-5">
        <div>
          <h1 className="text-2xl font-bold text-primary">PSX Table</h1>
          <p className="text-secondary text-sm mt-1">
            {stocks.length > 0 ? `${stocks.length} stocks` : 'Live market data'}
            {data?.fetched_at && <span className="ml-2 text-muted">· fetched {data.fetched_at}</span>}
          </p>
        </div>
        <div className="flex gap-2">
          <button className="btn-ghost" onClick={loadFromFile} disabled={loading||refreshing}>
            <RefreshCw className={`w-4 h-4 ${loading?'animate-spin':''}`} />
            Reload
          </button>
          <button className="btn btn-primary" onClick={liveRefresh} disabled={loading||refreshing}>
            {refreshing
              ? <><Loader2 className="w-4 h-4 animate-spin" /> Fetching…</>
              : <><Zap className="w-4 h-4" /> Fetch Live PSX</>
            }
          </button>
        </div>
      </div>

      {refreshMsg && (
        <div className="flex items-center gap-2 bg-accent-tint border border-accent text-accent-strong rounded-lg px-3 py-2 mb-4 text-xs">
          ✓ {refreshMsg}
        </div>
      )}

      {/* Index cards — computed from stock data (reliable) */}
      {Object.keys(indicesComputed).length > 0 && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-5">
          {INDEX_ORDER.filter(k => indicesComputed[k]).map(key => {
            const idx      = indicesComputed[key]
            const chgN     = idx.change_pct ?? idx.avg_chg ?? 0  // prefer official index change_pct
            const up       = chgN >= 0
            const hasLevel = idx.level != null
            return (
              <div key={key} className="panel panel-accent px-4 py-3">
                {/* Index name + stock count */}
                <div className="flex items-center justify-between mb-1">
                  <p className="text-xs font-bold text-secondary">{idx.name}</p>
                  <p className="text-[10px] text-muted">{idx.stocks != null ? `${idx.stocks} stocks` : ''}</p>
                </div>

                {/* Actual index level or avg change */}
                {hasLevel ? (
                  <p className="text-lg font-bold text-primary font-mono num">
                    {Number(idx.level).toLocaleString('en-PK', { maximumFractionDigits: 0 })}
                  </p>
                ) : (
                  <p className={`text-lg font-bold font-mono num ${up ? 'text-up' : 'text-down'}`}>
                    {up ? '+' : '−'}{Math.abs(Number(chgN)).toFixed(2)}%
                  </p>
                )}

                {/* Change % row — tinted delta pill */}
                <span className={`delta text-[11px] mt-1 ${up ? 'delta-up' : 'delta-down'}`}>
                  {up ? <TrendingUp className="w-3 h-3"/> : <TrendingDown className="w-3 h-3"/>}
                  {up ? '+' : '−'}{Math.abs(Number(chgN)).toFixed(2)}%
                </span>
                {idx.change_pct != null && idx.avg_chg != null && (
                  <span className="text-muted text-[10px] ml-1">(avg {idx.avg_chg >= 0 ? '+' : ''}{Number(idx.avg_chg).toFixed(2)}%)</span>
                )}

                {/* Breadth: advancing / declining */}
                {(idx.advancing != null) && (
                  <div className="flex gap-2 mt-1.5 text-[10px] font-mono">
                    <span className="text-up">▲ {idx.advancing}</span>
                    <span className="text-down">▼ {idx.declining}</span>
                    {idx.unchanged > 0 && <span className="text-muted">= {idx.unchanged}</span>}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {/* Loading / error */}
      {loading && (
        <div className="flex items-center justify-center py-16 gap-3 text-secondary">
          <Loader2 className="w-5 h-5 animate-spin"/> Loading PSX data…
        </div>
      )}
      {error && !loading && (
        <div className="flex items-center gap-2 bg-down-tint border border-danger text-danger rounded-lg px-4 py-3 text-sm mb-4">
          <AlertCircle className="w-4 h-4"/> {error}
        </div>
      )}

      {!loading && stocks.length > 0 && (
        <>
          {/* Filters */}
          <div className="flex flex-wrap gap-3 mb-4">
            <div className="relative flex-1 min-w-48">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted"/>
              <input type="text" value={search} onChange={e=>{setSearch(e.target.value);setPage(0)}}
                placeholder="Search symbol or sector…"
                className="field pl-9"/>
            </div>
            <select value={sectorFilter} onChange={e=>{setSector(e.target.value);setPage(0)}}
              className="field w-auto">
              <option value="">All sectors</option>
              {sectors.map(s=><option key={s} value={s}>{s}</option>)}
            </select>
            <span className="self-center text-sm text-secondary">{filtered.length} results</span>
          </div>

          {/* Table */}
          <div className="panel overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-line-strong bg-inset">
                    <th className="px-2 py-2.5 w-8" title="Favorite">★</th>
                    {COLS.map(col => (
                      <th key={col.key}
                        className="px-3 py-2.5 text-left text-xs font-medium text-muted whitespace-nowrap cursor-pointer hover:text-primary select-none"
                        onClick={() => toggleSort(col.key)}>
                        <span className="flex items-center gap-1">
                          {col.label}
                          <ArrowUpDown className={`w-3 h-3 ${sortKey===col.key?'text-accent opacity-100':'opacity-25'}`}/>
                        </span>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {paged.map((stock, i) => {
                    const chgNum = pct(stock['CHANGE (%)'])
                    const isKMI  = (stock['LISTED IN']||'').toLowerCase().includes('kmi')
                    return (
                      <tr key={i} className="hover:bg-raised transition-colors">
                        <td className="px-2 py-2 text-center">
                          {onToggleFavorite && (
                            <StarButton symbol={stock.SYMBOL} favorites={favorites} onToggle={onToggleFavorite} size={15} />
                          )}
                        </td>
                        <td className="px-3 py-2 font-mono font-semibold text-primary whitespace-nowrap">
                          {stock.SYMBOL}
                          {isKMI && <span className="ml-1 text-warn text-xs">☪</span>}
                        </td>
                        <td className="px-3 py-2 text-secondary text-xs max-w-32 truncate">{stock.SECTOR}</td>
                        <td className="px-3 py-2 text-muted text-xs whitespace-nowrap">{stock['LISTED IN']}</td>
                        <td className="px-3 py-2 text-secondary text-right font-mono">{stock.LDCP}</td>
                        <td className="px-3 py-2 text-secondary text-right font-mono">{stock.OPEN}</td>
                        <td className="px-3 py-2 text-up text-right font-mono">{stock.HIGH}</td>
                        <td className="px-3 py-2 text-down text-right font-mono">{stock.LOW}</td>
                        <td className="px-3 py-2 text-primary text-right font-mono font-semibold">{stock.CURRENT}</td>
                        <td className="px-3 py-2 text-right whitespace-nowrap">
                          <span className={`delta text-[11px] ${chgNum>0?'delta-up':chgNum<0?'delta-down':'delta-flat'}`}>
                            {chgNum>0?'+':chgNum<0?'−':''}{String(stock['CHANGE (%)']).replace('-','')}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-secondary text-right font-mono text-xs">{stock.VOLUME}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {totalPages > 1 && (
            <div className="flex items-center justify-between mt-4 text-sm text-secondary">
              <span>Page {page+1} of {totalPages}</span>
              <div className="flex gap-2">
                <button className="btn-ghost" onClick={()=>setPage(p=>Math.max(0,p-1))} disabled={page===0}>Prev</button>
                <button className="btn-ghost" onClick={()=>setPage(p=>Math.min(totalPages-1,p+1))} disabled={page===totalPages-1}>Next</button>
              </div>
            </div>
          )}
        </>
      )}

      {!loading && !error && stocks.length === 0 && (
        <div className="text-center py-16">
          <BarChart2 className="w-12 h-12 text-muted mx-auto mb-3"/>
          <p className="text-secondary">No PSX data found.</p>
          <p className="text-muted text-sm mt-1">Click "Fetch Live PSX" to load stock data.</p>
        </div>
      )}
    </div>
  )
}
