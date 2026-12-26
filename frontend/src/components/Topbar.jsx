import { Menu } from 'lucide-react'

function SourceChip({ ok, label }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={`dot ${ok ? 'bg-up' : 'bg-down'}`} />
      {label}
    </span>
  )
}

export default function Topbar({ title, status, onLogout, onOpenMenu }) {
  const issue = new Date().toLocaleDateString('en-GB', {
    weekday: 'short', day: '2-digit', month: 'short', year: 'numeric',
  }).toUpperCase()

  return (
    <header className="h-14 shrink-0 bg-surface border-b border-line flex items-center gap-4 px-4 lg:px-6">
      <button
        onClick={onOpenMenu}
        className="lg:hidden text-secondary hover:text-primary p-1 rounded-lg hover:bg-raised"
        aria-label="Open menu"
      >
        <Menu size={20} />
      </button>

      <h1 className="font-display font-semibold text-lg text-primary truncate">{title}</h1>

      <div className="ml-auto flex items-center gap-5">
        {status && (
          <div className="hidden xl:flex items-center gap-3 font-mono text-[10px] uppercase tracking-wider text-muted">
            <SourceChip ok={status.google_news?.exists}     label="NEWS" />
            <SourceChip ok={status.psx_data?.exists}        label="PSX" />
            <SourceChip ok={status.dawn_business?.exists}   label="DAWN" />
            <SourceChip ok={status.profit_pakistan?.exists} label="PROFIT" />
          </div>
        )}
        <div className="eyebrow hidden md:block">{issue}</div>
        <button onClick={onLogout} className="btn-ghost text-xs hidden sm:inline-flex">Sign out</button>
      </div>
    </header>
  )
}
