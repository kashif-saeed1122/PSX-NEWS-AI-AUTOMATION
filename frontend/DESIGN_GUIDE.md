# PSX Trading Desk — Frontend Redesign Guide

**Owner:** Project Manager · **Audience:** Frontend developer
**Scope:** Visual redesign only — no backend, API, or page-logic changes.
**Two goals:** (1) a single, consistent **light theme** with a vibrant, trading-floor color system, (2) replace the horizontal tab strip with a **left sidebar** navigation.

---

## 1. Design Principles

1. **Light everywhere.** No dark surfaces anywhere — not the sidebar, not modals, not charts. The current near-black `ink`/`ash` backgrounds and the "editorial brutalism" styling are removed entirely. The app reads like a modern fintech terminal in daylight: white cards on a cool light-gray canvas.
2. **Colorful, but with rules.** "Trading vibes" means color carries *meaning*, not decoration sprayed at random. Green = gains, red = losses, blue = information, amber = caution, violet = AI/automation. Color appears as **tinted fills + strong text** (badge style), colored icons, and colored chart ink — never as walls of saturated background behind body text.
3. **Semantic tokens, not color names.** Components never reference a raw hex or a poetic name (`ash`, `smoke`, `vine`). They reference *roles*: `surface`, `border`, `text-secondary`, `accent`, `up`, `down`. One place to change, zero drift.
4. **Market signal colors are reserved.** `up`/`down` mean price direction and nothing else. A delete button is `danger`, a success toast is `accent` — even though all three involve red or green, the tokens stay separate so usage stays disciplined.
5. **Numbers are mono, always.** Keep JetBrains Mono + tabular numerals for every price, percentage, and ticker.

---

## 2. Color System

### 2.1 Palette (the only hex values allowed in the app)

| Token | Hex | Role |
|---|---|---|
| `bg-base` | `#F4F6FA` | App canvas (body background) |
| `bg-surface` | `#FFFFFF` | Cards, panels, sidebar, topbar |
| `bg-raised` | `#EEF2F7` | Hover states, table-row hover, pressed nav |
| `bg-inset` | `#F1F4F9` | Inputs, code blocks, chart wells |
| `border-subtle` | `#E3E8EF` | Default hairline borders, dividers |
| `border-strong` | `#C7D0DC` | Hovered/focused borders, table header rules |
| `text-primary` | `#0F1B2D` | Headlines, primary values |
| `text-secondary` | `#46566B` | Body copy, labels |
| `text-muted` | `#8A99AC` | Hints, placeholders, disabled, eyebrows |
| `accent` | `#059669` | Primary actions, active nav, links — the PSX emerald |
| `accent-strong` | `#047857` | Accent hover/pressed |
| `accent-tint` | `#D6F5E6` | Accent badge/active-nav fill |
| `up` | `#16A34A` | Gains, bullish — **market data only** |
| `up-tint` | `#DCFCE7` | Gain badge/cell fill |
| `down` | `#DC2626` | Losses, bearish — **market data only** |
| `down-tint` | `#FEE2E2` | Loss badge/cell fill |
| `warn` | `#D97706` | Caution, pending, neutral-leaning-risky |
| `warn-tint` | `#FEF3C7` | Caution badge fill |
| `info` | `#2563EB` | Informational badges, links-in-text, in-progress |
| `info-tint` | `#DBEAFE` | Info badge fill |
| `violet` | `#7C3AED` | AI / pipeline / automation identity |
| `violet-tint` | `#EDE9FE` | AI badge fill |
| `danger` | `#DC2626` | Destructive actions, errors (shares hex with `down`, separate token on purpose) |

**Rules:**
- Body text never sits on a saturated color. Colored *text* sits on its matching `*-tint`; white text sits only on solid `accent`/`danger` buttons.
- Tints are for badges, pills, active nav, delta cells, and status chips — not for whole page sections.
- Pure black `#000000` is never used; darkest ink is `text-primary` `#0F1B2D`.
- Every `up`/`down` number gets its color **plus** a sign or arrow (▲/▼ or +/−) — color is never the only signal.

### 2.2 Where the color shows up (the "trading vibes" recipe)

- **Delta badges everywhere prices appear:** `+2.41%` in `up` text on `up-tint` pill; `−1.10%` in `down` on `down-tint`. This is the dominant color note of the app, exactly like a broker terminal.
- **Sidebar groups are color-coded** (§3.2): each group's icons render in the group color; the active item gets that color's tint as its background.
- **Cards may carry a 3px colored top border** keyed to their domain (market = accent, news = info, AI output = violet) — subtle identity without heavy fills.
- **Status chips:** pipeline running = violet pulse, data source fresh = up-tint chip, stale = warn-tint chip, failed = down-tint chip.
- **Hero numbers** (`.hero-num`) keep their huge size and go `up`/`down` colored with tinted underline rules.

### 2.3 CSS variables — `src/index.css`

Replace the current `:root` block. **Keep the old variable names as aliases during migration** so nothing breaks while pages are swept one by one (Phase 4 deletes the aliases):

```css
:root {
  /* ── Semantic tokens (the real system) ─────────────── */
  --bg-base:       #F4F6FA;
  --bg-surface:    #FFFFFF;
  --bg-raised:     #EEF2F7;
  --bg-inset:      #F1F4F9;
  --border-subtle: #E3E8EF;
  --border-strong: #C7D0DC;
  --text-primary:  #0F1B2D;
  --text-secondary:#46566B;
  --text-muted:    #8A99AC;
  --accent:        #059669;
  --accent-strong: #047857;
  --accent-tint:   #D6F5E6;
  --up:            #16A34A;
  --up-tint:       #DCFCE7;
  --down:          #DC2626;
  --down-tint:     #FEE2E2;
  --warn:          #D97706;
  --warn-tint:     #FEF3C7;
  --info:          #2563EB;
  --info-tint:     #DBEAFE;
  --violet:        #7C3AED;
  --violet-tint:   #EDE9FE;
  --danger:        #DC2626;

  /* ── LEGACY ALIASES — delete after Phase 4 sweep ───── */
  --ink:   var(--text-primary);   /* old "dark bg" now means dark TEXT */
  --ash:   var(--bg-raised);
  --smoke: var(--border-subtle);
  --mute:  var(--text-muted);
  --ghost: var(--text-secondary);
  --ivory: var(--text-primary);   /* old light-text-on-dark → dark text */
  --bone:  var(--bg-inset);
  --paper: var(--bg-surface);
  --vine:  var(--accent);
  --leaf:  var(--up);
  --rust:  var(--down);
  --ember: var(--warn);
}
```

Also in `index.css` base layer: `html, body { background: var(--bg-base); color: var(--text-primary); }` — replacing the current `var(--ink)` background.

> ⚠️ **The alias trick is weaker in this direction than it would be for dark→dark.** Flipping dark→light inverts figure/ground: anywhere a page hard-codes `color: var(--ivory)` *on its own* it now correctly renders dark text, but anywhere it pairs `--ivory` text *with* an explicit `--ink`/`--ash` background it ends up dark-on-light-gray — readable but muddy. The aliases above are chosen so nothing becomes invisible (no white-on-white / dark-on-dark pair is producible), making the app usable on day one. Expect it to look rough until the Phase 4 sweep — that's accepted.

### 2.4 Tailwind config — `tailwind.config.js`

Replace the `colors` block. Point Tailwind at the CSS variables so there is exactly one source of truth:

```js
colors: {
  base:    'var(--bg-base)',
  surface: 'var(--bg-surface)',
  raised:  'var(--bg-raised)',
  inset:   'var(--bg-inset)',
  line:           'var(--border-subtle)',
  'line-strong':  'var(--border-strong)',
  primary:   'var(--text-primary)',
  secondary: 'var(--text-secondary)',
  muted:     'var(--text-muted)',
  accent: { DEFAULT: 'var(--accent)', strong: 'var(--accent-strong)', tint: 'var(--accent-tint)' },
  up:     { DEFAULT: 'var(--up)',     tint: 'var(--up-tint)' },
  down:   { DEFAULT: 'var(--down)',   tint: 'var(--down-tint)' },
  warn:   { DEFAULT: 'var(--warn)',   tint: 'var(--warn-tint)' },
  info:   { DEFAULT: 'var(--info)',   tint: 'var(--info-tint)' },
  violet: { DEFAULT: 'var(--violet)', tint: 'var(--violet-tint)' },
  danger: 'var(--danger)',
},
```

Keep the legacy names (`ink`, `ash`, `smoke`, …) in the config until Phase 4, mapped to the same variables, so existing `text-ivory` / `bg-ink` classes keep compiling.

### 2.5 Typography & shape

- **Instrument Sans** — all UI text. Unchanged.
- **JetBrains Mono** — all numerals, tickers, tables. Unchanged.
- **Fraunces** — demote: page titles and the sidebar logo only, regular weight, no `WONK`/`SOFT` variation drama. (Optional follow-up: drop it entirely; not required.)
- Border radius: cards/buttons/inputs `8px` (`rounded-lg`), badges/pills `9999px` (full pill — light fintech idiom). The brutalist `border-radius: 0` is gone.
- Shadows arrive (they read on light, unlike dark): cards `0 1px 2px rgba(15,27,45,.06)`, dropdowns/modals `0 8px 24px rgba(15,27,45,.12)`.
- Remove the `.noise` overlay and the heavy `editorial-rule-*` classes.

---

## 3. Layout — Sidebar Shell

### 3.1 Structure

```
┌──────────────┬──────────────────────────────────────────────┐
│  SIDEBAR     │  TOPBAR (h-14, white): page title · status   │
│  (w-60,      │  chips · date · tier badge · sign out        │
│   white)     ├──────────────────────────────────────────────┤
│  logo        │                                              │
│  ────────    │   PAGE CONTENT on #F4F6FA canvas             │
│  MARKET      │   (p-6 lg:p-8, max-w-screen-2xl, scrolls     │
│   Live Desk  │    independently; white cards)               │
│   PSX Univ.  │                                              │
│   Deep Dive  │                                              │
│   Favorites  │                                              │
│  INTEL       │                                              │
│   ...        │                                              │
│  ────────    │                                              │
│  status chip │                                              │
│  user / tier │                                              │
└──────────────┴──────────────────────────────────────────────┘
```

- Sidebar: fixed, `w-60` (240px), **`bg-surface` (white)**, right border `border-line`, full height, own scroll if needed.
- Content column: `bg-base` canvas; cards are white `bg-surface` with the §2.5 card shadow.
- Topbar: `h-14`, white, bottom border `border-line`. Carries what the old masthead carried: data-source status chips (NEWS/PSX/DAWN/PROFIT), date, `TierBadge`, sign-out.
- **Mobile (< 1024px):** sidebar becomes an off-canvas drawer; topbar gains a hamburger (`Menu` icon). Drawer overlays with `bg-black/40` scrim, closes on nav click or scrim click. No icon-collapse mode in this pass — drawer only.

### 3.2 Navigation groups — color-coded

Same page ids as today (`Dashboard.jsx` `NAV` array), reorganized into labeled groups. Icons from **lucide-react** (already a dependency). Each group has an identity color used for its icons and active-item tint:

| Group | Color | Page id | Label | Icon |
|---|---|---|---|---|
| MARKET | `accent` (emerald) | `live` | Live Desk | `Activity` |
| | | `psx` | PSX Universe | `Globe` |
| | | `deepdive` | Deep Dive | `SearchCheck` |
| | | `favorites` | Favorites | `Star` |
| INTELLIGENCE | `info` (blue) | `news` | Newsroom | `Newspaper` |
| | | `nccpl` | Insider Wire | `Eye` |
| | | `report` | Today's Brief | `FileText` |
| | | `bestpicks`* | Best Picks | `Trophy` |
| AUTOMATION | `violet` | `pipeline` | Run Pipeline | `Play` |
| | | `posts` | Distribution | `Send` |
| ACCOUNT | `warn` (amber) | `pricing` | Subscription | `CreditCard` |
| | | `admin`* | Admin | `Shield` |

\* Conditional, same logic as today: `bestpicks` if `me.is_admin || me.can_view_best_picks`; `admin` if `me.is_admin`.

### 3.3 Nav item states

| State | Spec |
|---|---|
| Default | `text-secondary` label, icon `16px` in the **group color**, `px-3 py-2 rounded-lg gap-3 text-sm font-medium` |
| Hover | `bg-raised`, label `text-primary` |
| **Active** | background = group color's tint (e.g. `bg-info-tint`), label + icon in the group color's strong shade, plus a `3px` group-color bar on the left edge (`rounded-r`) |
| Group label | `text-muted text-[10px] uppercase tracking-[0.16em] font-semibold px-3 pt-5 pb-1.5` |

### 3.4 Sidebar footer (bottom-pinned)

1. **Pipeline status chip:** `violet-tint` pill with pulsing violet dot + "PIPELINE LIVE" when `status.pipeline_running`; `bg-raised` pill with `text-muted` dot + "STANDING BY" otherwise. Mono 10px uppercase.
2. **User block:** name/email (truncated, `text-secondary text-xs`) + `TierBadge` restyled as pills — free = `bg-raised`/`text-muted`, basic = `accent-tint`/`accent-strong`, pro = solid `accent` with white text — + sign-out icon button (`LogOut`, 16px).

### 3.5 Component skeleton

New file `src/components/Sidebar.jsx` — props only, no new state management:

```jsx
// Receives: nav (grouped array), page, onNavigate(id), me, status,
//           onLogout, onGoPricing, open, onClose (mobile drawer)
const GROUPS = [
  { label: 'Market',       color: 'accent', items: [/* live, psx, deepdive, favorites */] },
  { label: 'Intelligence', color: 'info',   items: [/* news, nccpl, report, bestpicks */] },
  { label: 'Automation',   color: 'violet', items: [/* pipeline, posts */] },
  { label: 'Account',      color: 'warn',   items: [/* pricing, admin */] },
]
```

`Dashboard.jsx` keeps **all** of its current state and effects (`page`, `status` polling, `me` fetch, `psx:goto` listener, favorites) — only its render section changes: masthead + tab `<nav>` are replaced by `<Sidebar>` + `<Topbar>` flanking the existing `<main>`. The `Page` lookup map, `NAV` ids, and the props passed to each page **do not change**.

---

## 4. Component Restyle Specs (`index.css` `@layer components`)

Class names stay the same — pages don't need edits for these to take effect:

| Class | Change |
|---|---|
| `.panel` | White `bg-surface`, border `border-subtle`, radius 8px, card shadow |
| `.panel-paper` | Alias to `.panel` during migration; delete usages in Phase 4 |
| `.btn` | Outline: white bg, border `border-strong`, `text-primary`; hover `bg-raised`; radius 8px |
| `.btn-primary` | Solid `accent` bg, **white** text; hover `accent-strong`; shadow `0 1px 2px rgba(5,150,105,.3)` |
| `.btn-vine` | Alias to `.btn-primary`; delete in Phase 4 |
| `.btn-danger` | Outline `danger` text/border on white; hover fills `danger` with white text |
| `.btn-ghost` | `text-secondary` → hover `text-primary`; underline accent on hover |
| `.field` | Boxed input: `bg-surface`, 1px `border-strong`, radius 8px, focus border `accent` + `box-shadow: 0 0 0 3px var(--accent-tint)` |
| `.eyebrow` | `text-muted`; `.eyebrow-vine` → `.eyebrow-accent` (`color: var(--accent)`), keep old name as alias |
| `.data-table` | Header `bg-inset` with `text-muted` uppercase labels, border-bottom `border-strong`; row borders `border-subtle`; row hover `bg-raised`; delta columns use tinted pills |
| `.bias-*` | Become tinted pills: `bull` = `up` on `up-tint`, `bear` = `down` on `down-tint`, `caution` = `warn` on `warn-tint`, `neutral` = `text-secondary` on `bg-raised`; radius full |
| `.dot` | Round (`border-radius: 9999px`); add `.dot-pulse` keyframe for live states |
| `.hero-num` | Keep size; `text-primary` by default, `up`/`down` variants colored |
| `.masthead` | Shrinks: sidebar logo (`text-lg`) and login screen only; color `text-primary` |
| `.noise::after`, `.editorial-rule-*` | **Delete** |
| Scrollbar | thumb `border-strong`, track transparent, radius 3px |

Focus rings everywhere: `outline: 2px solid var(--accent); outline-offset: 2px`.

---

## 5. Implementation Plan (phased, each phase ships independently)

### Phase 1 — Token foundation (~half day)
1. Replace `:root` in `src/index.css` with §2.3 (semantic tokens + legacy aliases) and flip `html/body` to light.
2. Update `tailwind.config.js` per §2.4 (new names + legacy names both mapped to vars).
3. Apply the §4 component restyles in `index.css`.
4. **Checkpoint:** app runs fully light — nothing invisible, no dark page sections. It will look rough where pages hard-code old var pairs (expected until Phase 4); every screen must remain *readable*.

### Phase 2 — Sidebar shell (~1 day)
1. Build `src/components/Sidebar.jsx` (§3.2–3.5) and `src/components/Topbar.jsx`.
2. Refactor `Dashboard.jsx` render: `flex h-screen` → `<Sidebar>` + right column (`<Topbar>` + scrolling `<main>` on `bg-base`). Delete masthead tab nav and the per-page "§01" section strip (the topbar title replaces it).
3. Mobile drawer behavior (§3.1).
4. **Checkpoint:** all 12 pages reachable, conditional items gated correctly, `psx:goto` event navigation still works (PaywallStub → pricing, deep-dive handoff), status chips live in topbar, sign-out works, usable at 375px width.

### Phase 3 — Auth screens (~half day)
- `Login.jsx` / `Signup.jsx`: centered white card (max-w-sm, radius 12px, border `border-subtle`, dropdown shadow) on the `bg-base` canvas; boxed `.field` inputs; `.btn-primary` submit; accent link to switch login/signup.

### Phase 4 — Page sweep + cleanup (~1.5–2 days)
1. Sweep each page file, replacing legacy classes/vars with semantic ones and adding the §2.2 color recipe (delta pills, status chips, card top-borders). Grep targets: `panel-paper`, `bg-ink`, `bg-ash`, `text-ivory`, `btn-vine`, `eyebrow-vine`, `var(--ink|--ash|--smoke|--mute|--ghost|--ivory|--bone|--paper|--vine|--leaf|--rust|--ember)`.
   Order (most-visible first): `LiveMarketPage`, `ReportPage`, `PipelinePage`, `PSXPage`, `StockDeepDivePage`, `NewsPage`, `NCCPLPage`, `FavoritesPage`, `BestPicksPage`, `PostsPage`, `PricingPage`, `AdminPage`, `StockCharts`, `PostsViewer`, `PaywallStub`.
2. `StockCharts.jsx` (lightweight-charts): light chart theme — background `#FFFFFF`, grid `#E3E8EF`, axis text `#8A99AC`, up candles/area `#16A34A`, down candles `#DC2626`, crosshair `#46566B`.
3. Delete the legacy alias blocks from `index.css` and `tailwind.config.js`. Build must pass with zero references to old names (`grep -rE "ivory|smoke|vine|rust|ember|ghost|bone|--paper|--ink|--ash" src/` returns nothing).

### Acceptance criteria (final QA)
- [ ] No dark surface anywhere — sidebar, topbar, cards, modals, toasts, charts, auth screens are all light.
- [ ] Only the §2.1 palette appears; no stray hex in JSX (`grep -E "#[0-9A-Fa-f]{3,6}" src/**/*.jsx` — allowed only in chart-config code referencing the documented chart hexes).
- [ ] Every price delta renders as a tinted pill with sign/arrow + color (color never the only signal).
- [ ] `up`/`down` colors appear only on market data; destructive UI uses `danger` styling.
- [ ] Sidebar: 4 color-coded groups, icons, tinted active state with left bar, conditional admin/bestpicks items, footer status chip + user block.
- [ ] Mobile: drawer opens/closes; content readable at 375px.
- [ ] Contrast: `text-secondary` `#46566B` on white ≥ 4.5:1 (passes, 7.4:1); tinted pill pairs (e.g. `#16A34A` on `#DCFCE7`) ≥ 3:1 for large/bold mono text — verify with a contrast checker during QA.
- [ ] Keyboard: every nav item and button shows the accent focus ring.
