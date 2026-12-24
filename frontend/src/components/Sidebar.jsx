import {
  Activity, Globe, SearchCheck, Star,
  Newspaper, Eye, FileText, Trophy,
  Play, Send, CreditCard, Shield,
  LogOut, X, ShieldCheck,
} from 'lucide-react'

/* Group identity colors — static class maps so Tailwind can see them. */
const COLOR = {
  accent: { icon: 'text-accent', active: 'bg-accent-tint text-accent-strong', bar: 'bg-accent' },
  info:   { icon: 'text-info',   active: 'bg-info-tint text-info',            bar: 'bg-info' },
  violet: { icon: 'text-violet', active: 'bg-violet-tint text-violet',        bar: 'bg-violet' },
  warn:   { icon: 'text-warn',   active: 'bg-warn-tint text-warn',            bar: 'bg-warn' },
}

const GROUPS = [
  {
    label: 'Market', color: 'accent',
    items: [
      { id: 'live',      label: 'Live Desk',    Icon: Activity },
      { id: 'psx',       label: 'PSX Universe', Icon: Globe },
      { id: 'deepdive',  label: 'Deep Dive',    Icon: SearchCheck },
      { id: 'favorites', label: 'Favorites',    Icon: Star },
    ],
  },
  {
    label: 'Intelligence', color: 'info',
    items: [
      { id: 'news',      label: 'Newsroom',      Icon: Newspaper },
      { id: 'nccpl',     label: 'Insider Wire',  Icon: Eye },
      { id: 'report',    label: 'Today’s Brief', Icon: FileText },
      { id: 'shariah',   label: 'Shariah KSE-100', Icon: ShieldCheck },
      { id: 'bestpicks', label: 'Best Picks',    Icon: Trophy, gated: 'bestpicks' },
    ],
  },
  {
    label: 'Automation', color: 'violet',
    items: [
      { id: 'pipeline', label: 'Run Pipeline', Icon: Play },
      { id: 'posts',    label: 'Distribution', Icon: Send },
    ],
  },
  {
    label: 'Account', color: 'warn',
    items: [
      { id: 'pricing', label: 'Subscription', Icon: CreditCard },
      { id: 'admin',   label: 'Admin',        Icon: Shield, gated: 'admin' },
    ],
  },
]

function TierPill({ me, onGoPricing }) {
  const tier = (me.tier || 'free').toLowerCase()
  const cls = {
    free:  'bg-raised text-muted',
    basic: 'bg-accent-tint text-accent-strong',
    pro:   'bg-accent text-white',
  }[tier] || 'bg-raised text-muted'
  return (
    <button
      onClick={onGoPricing}
      className={`font-mono text-[10px] uppercase tracking-wider px-2.5 py-1 rounded-full ${cls}`}
      title="View plans & billing"
    >
      {tier}
    </button>
  )
}

function NavItem({ item, color, active, onNavigate }) {
  const c = COLOR[color]
  return (
    <button
      onClick={() => onNavigate(item.id)}
      className={`relative w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium text-left transition-colors
        ${active ? c.active : 'text-secondary hover:bg-raised hover:text-primary'}`}
    >
      {active && <span className={`absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r ${c.bar}`} />}
      <item.Icon size={16} className={active ? '' : c.icon} />
      {item.label}
    </button>
  )
}

export default function Sidebar({ page, onNavigate, me, status, onLogout, onGoPricing, open, onClose }) {
  const visible = (item) => {
    if (item.gated === 'bestpicks') return me.is_admin || me.can_view_best_picks
    if (item.gated === 'admin')     return me.is_admin
    return true
  }
  const running = !!status?.pipeline_running

  const body = (
    <div className="h-full w-60 bg-surface border-r border-line flex flex-col">
      {/* Logo */}
      <div className="px-4 h-14 flex items-center justify-between border-b border-line shrink-0">
        <div className="masthead text-lg">
          PSX <span className="italic font-light text-secondary">Trading Desk</span>
        </div>
        <button onClick={onClose} className="lg:hidden text-secondary hover:text-primary" aria-label="Close menu">
          <X size={18} />
        </button>
      </div>

      {/* Nav groups */}
      <nav className="flex-1 overflow-y-auto px-2 pb-4">
        {GROUPS.map(group => {
          const items = group.items.filter(visible)
          if (!items.length) return null
          return (
            <div key={group.label}>
              <div className="text-muted text-[10px] uppercase tracking-[0.16em] font-semibold px-3 pt-5 pb-1.5">
                {group.label}
              </div>
              <div className="space-y-0.5">
                {items.map(item => (
                  <NavItem
                    key={item.id}
                    item={item}
                    color={group.color}
                    active={page === item.id}
                    onNavigate={onNavigate}
                  />
                ))}
              </div>
            </div>
          )
        })}
      </nav>

      {/* Footer — pinned */}
      <div className="px-4 py-4 border-t border-line space-y-3 shrink-0">
        <div className={`chip ${running ? 'chip-violet' : 'chip-muted'}`}>
          <span className={`dot ${running ? 'bg-violet dot-pulse' : 'bg-muted'}`} />
          {running ? 'Pipeline live' : 'Standing by'}
        </div>
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="text-secondary text-xs truncate">{me.name || me.email || 'Trader'}</div>
            {me.name && me.email && <div className="text-muted text-[11px] truncate">{me.email}</div>}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <TierPill me={me} onGoPricing={onGoPricing} />
            <button
              onClick={onLogout}
              className="text-secondary hover:text-primary p-1 rounded-lg hover:bg-raised"
              title="Sign out"
            >
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </div>
    </div>
  )

  return (
    <>
      {/* Desktop — fixed column */}
      <aside className="hidden lg:block shrink-0 h-full">{body}</aside>

      {/* Mobile — off-canvas drawer */}
      {open && (
        <div className="lg:hidden fixed inset-0 z-40">
          <div className="absolute inset-0 bg-black/40" onClick={onClose} />
          <div className="absolute inset-y-0 left-0 shadow-[0_8px_24px_rgba(15,27,45,0.12)]">{body}</div>
        </div>
      )}
    </>
  )
}

export { GROUPS }
