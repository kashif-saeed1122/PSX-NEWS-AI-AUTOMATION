import { useEffect, useRef } from 'react'
import { createChart, CrosshairMode } from 'lightweight-charts'

// ── Shared constants ─────────────────────────────────────────────────────────

export const WATCHLIST = [
  'OGDC','PPL','ENGRO','HBL','MCB','UBL','LUCK',
  'PSO','MARI','POL','EFERT','FFC','MLCF','DGKC',
  'HUBC','KAPCO','NBP','BAHL','MEBL','NESPL',
]
export const TIMEFRAMES = ['1D','1W','1M','3M','1Y']

// Chart theme — light fintech palette. The ONLY place raw hex is allowed.
export const CHART_THEME = {
  background:  { type: 'solid', color: '#FFFFFF' },   // --bg-surface
  textColor:   '#8A99AC',                              // --text-muted
  borderColor: '#E3E8EF',                              // --border-subtle
  grid:        { vertLines: { color: '#E3E8EF' }, horzLines: { color: '#E3E8EF' } },
}
export const UP        = '#16A34A'   // --up
export const DOWN      = '#DC2626'   // --down
export const CROSSHAIR = '#46566B'   // --text-secondary
const MUTED = '#8A99AC'              // --text-muted
const GRID  = '#E3E8EF'              // --border-subtle

const CROSSHAIR_OPTS = {
  mode: CrosshairMode.Normal,
  vertLine: { color: CROSSHAIR, labelBackgroundColor: CROSSHAIR },
  horzLine: { color: CROSSHAIR, labelBackgroundColor: CROSSHAIR },
}

// ── Price Chart ───────────────────────────────────────────────────────────

export function PriceChart({ ohlcv, ta }) {
  const containerRef = useRef()

  useEffect(() => {
    if (!containerRef.current || !ohlcv?.length) return

    const chart = createChart(containerRef.current, {
      layout:      CHART_THEME,
      grid:        CHART_THEME.grid,
      crosshair:   CROSSHAIR_OPTS,
      rightPriceScale: { borderColor: CHART_THEME.borderColor },
      timeScale:   {
        borderColor:     CHART_THEME.borderColor,
        timeVisible:     true,
        secondsVisible:  false,
      },
      width:  containerRef.current.clientWidth,
      height: 340,
    })

    const candle = chart.addCandlestickSeries({
      upColor: UP, downColor: DOWN,
      borderUpColor: UP, borderDownColor: DOWN,
      wickUpColor: UP, wickDownColor: DOWN,
    })
    candle.setData(ohlcv.map(d => ({ time: d.time, open: d.open, high: d.high, low: d.low, close: d.close })))

    const smaColors = { sma20: CROSSHAIR, sma50: MUTED, sma200: UP }
    for (const [key, color] of Object.entries(smaColors)) {
      if (ta?.[key]?.length) {
        const s = chart.addLineSeries({ color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false })
        s.setData(ta[key])
      }
    }

    if (ta?.bb_upper?.length && ta?.bb_lower?.length) {
      const bbOpts = { lineWidth: 1, priceLineVisible: false, lastValueVisible: false, lineStyle: 2, color: GRID }
      chart.addLineSeries(bbOpts).setData(ta.bb_upper)
      chart.addLineSeries(bbOpts).setData(ta.bb_lower)
    }

    chart.timeScale().fitContent()
    const resize = () => containerRef.current && chart.applyOptions({ width: containerRef.current.clientWidth })
    window.addEventListener('resize', resize)
    return () => { window.removeEventListener('resize', resize); chart.remove() }
  }, [ohlcv, ta])

  return <div ref={containerRef} className="w-full" />
}

// ── RSI Chart ─────────────────────────────────────────────────────────────

export function RSIChart({ rsiData }) {
  const ref = useRef()

  useEffect(() => {
    if (!ref.current || !rsiData?.length) return

    const chart = createChart(ref.current, {
      layout:   CHART_THEME,
      grid:     CHART_THEME.grid,
      crosshair: CROSSHAIR_OPTS,
      rightPriceScale: {
        borderColor: CHART_THEME.borderColor,
        scaleMargins: { top: 0.1, bottom: 0.1 },
        autoScale: false,
      },
      timeScale: { borderColor: CHART_THEME.borderColor, timeVisible: true, secondsVisible: false },
      width:  ref.current.clientWidth,
      height: 110,
    })

    const line = chart.addLineSeries({ color: CROSSHAIR, lineWidth: 1.5, priceLineVisible: false })
    line.setData(rsiData)
    chart.priceScale('right').applyOptions({ autoScale: false, minimum: 0, maximum: 100 })

    const times = rsiData.map(d => d.time)
    chart.addLineSeries({ color: DOWN, lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false })
        .setData(times.map(t => ({ time: t, value: 70 })))
    chart.addLineSeries({ color: UP, lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false })
        .setData(times.map(t => ({ time: t, value: 30 })))

    chart.timeScale().fitContent()
    const resize = () => ref.current && chart.applyOptions({ width: ref.current.clientWidth })
    window.addEventListener('resize', resize)
    return () => { window.removeEventListener('resize', resize); chart.remove() }
  }, [rsiData])

  return <div ref={ref} className="w-full" />
}

// ── Volume Chart ──────────────────────────────────────────────────────────

export function VolumeChart({ ohlcv, volSma20 }) {
  const ref = useRef()

  useEffect(() => {
    if (!ref.current || !ohlcv?.length) return

    const chart = createChart(ref.current, {
      layout:   CHART_THEME,
      grid:     CHART_THEME.grid,
      crosshair: CROSSHAIR_OPTS,
      rightPriceScale: { borderColor: CHART_THEME.borderColor },
      timeScale: { borderColor: CHART_THEME.borderColor, timeVisible: true, secondsVisible: false },
      width:  ref.current.clientWidth,
      height: 92,
    })

    chart.addHistogramSeries({
      priceFormat:  { type: 'volume' },
      priceScaleId: 'vol',
      scaleMargins: { top: 0.1, bottom: 0 },
    }).setData(ohlcv.map(d => ({
      time:  d.time,
      value: d.volume,
      color: d.close >= d.open ? 'rgba(22, 163, 74, 0.45)' : 'rgba(220, 38, 38, 0.45)',
    })))

    if (volSma20?.length) {
      chart.addLineSeries({ color: CROSSHAIR, lineWidth: 1, priceLineVisible: false, lastValueVisible: false }).setData(volSma20)
    }

    chart.timeScale().fitContent()
    const resize = () => ref.current && chart.applyOptions({ width: ref.current.clientWidth })
    window.addEventListener('resize', resize)
    return () => { window.removeEventListener('resize', resize); chart.remove() }
  }, [ohlcv, volSma20])

  return <div ref={ref} className="w-full" />
}

// ── Chart Legend ──────────────────────────────────────────────────────────

export function ChartLegend() {
  return (
    <div className="flex flex-wrap gap-4 pb-2 pt-1 px-1">
      {[
        { color: CROSSHAIR, label: 'SMA 20' },
        { color: MUTED,     label: 'SMA 50' },
        { color: UP,        label: 'SMA 200' },
        { color: GRID,      label: 'BB BANDS', dashed: true },
      ].map(({ color, label, dashed }) => (
        <div key={label} className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-muted">
          <div className="w-4 h-px" style={{ background: color, borderTop: dashed ? '1px dashed' : 'none' }} />
          {label}
        </div>
      ))}
    </div>
  )
}
