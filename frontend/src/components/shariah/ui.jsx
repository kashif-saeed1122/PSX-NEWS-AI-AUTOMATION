/* Shared bits for the Shariah KSE-100 page. Colours follow DESIGN_GUIDE:
   up/down only for market direction, violet for AI, warn for caution. */

export const SIGNAL_CLS = {
  BUY:        'text-up bg-up-tint',
  ACCUMULATE: 'text-accent-strong bg-accent-tint',
  HOLD:       'text-secondary bg-raised',
  REDUCE:     'text-warn bg-warn-tint',
  AVOID:      'text-down bg-down-tint',
}

export function SignalBadge({ signal }) {
  if (!signal) return <span className="text-muted">—</span>
  return (
    <span className={`font-mono text-[10px] font-semibold px-2 py-0.5 rounded-full whitespace-nowrap ${SIGNAL_CLS[signal] || 'bg-raised text-secondary'}`}>
      {signal}
    </span>
  )
}

const VAL = {
  passed: { cls: 'chip-up',   label: 'Validated' },
  warn:   { cls: 'chip-warn', label: 'Validated · notes' },
  failed: { cls: 'chip-down', label: 'Failed checks' },
}

export function ValidationBadge({ status, title }) {
  const v = VAL[status]
  if (!v) return <span className="chip chip-muted">—</span>
  return <span className={`chip ${v.cls}`} title={title}>{v.label}</span>
}

export const STAGE_META = {
  pending:        { label: 'Queued',    cls: 'bg-raised text-muted',          step: 0 },
  data_ready:     { label: 'Data',      cls: 'bg-info-tint text-info',        step: 1 },
  features_ready: { label: 'Features',  cls: 'bg-info-tint text-info',        step: 2 },
  evidence_ready: { label: 'Evidence',  cls: 'bg-violet-tint text-violet',    step: 3 },
  llm_done:       { label: 'Analysed',  cls: 'bg-violet-tint text-violet',    step: 4 },
  validated:      { label: 'Done',      cls: 'bg-up-tint text-up',            step: 5 },
  failed:         { label: 'Failed',    cls: 'bg-down-tint text-down',        step: 5 },
  skipped:        { label: 'Skipped',   cls: 'bg-raised text-muted',          step: 5 },
}

export const RUN_STATUS = {
  pending: 'chip-muted', running: 'chip-violet', ok: 'chip-up', partial: 'chip-warn',
  error: 'chip-down', cancelled: 'chip-muted',
}

export function Delta({ value }) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return <span className="text-muted">—</span>
  const v = Number(value)
  const cls = v > 0 ? 'delta-up' : v < 0 ? 'delta-down' : 'delta-flat'
  return <span className={`delta text-[10px] ${cls}`}>{v > 0 ? '+' : v < 0 ? '−' : ''}{Math.abs(v).toFixed(2)}%</span>
}

export const num = (v, d = 2) => (v === null || v === undefined || v === '' ? '—' : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }))
export const int = v => (v === null || v === undefined ? '—' : Number(v).toLocaleString())
export const when = iso => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—')
export const day = iso => (iso ? new Date(iso).toLocaleDateString(undefined, { dateStyle: 'medium' }) : '—')

export function Empty({ icon: Icon, title, children }) {
  return (
    <div className="panel p-10 text-center">
      {Icon && <Icon className="w-8 h-8 text-muted mx-auto mb-3" />}
      <div className="font-semibold text-primary">{title}</div>
      {children && <div className="text-sm text-secondary mt-1.5 max-w-xl mx-auto">{children}</div>}
    </div>
  )
}

export function ErrorNote({ error }) {
  if (!error) return null
  return <div className="px-4 py-3 rounded-lg border border-down bg-down-tint text-down text-sm">{error}</div>
}
