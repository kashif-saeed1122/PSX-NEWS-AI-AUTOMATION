/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        // Display serif — Fraunces. Demoted: page titles + sidebar logo only.
        display: ['"Fraunces"', 'ui-serif', 'Georgia', 'serif'],
        // UI sans — Instrument Sans.
        sans:    ['"Instrument Sans"', 'ui-sans-serif', 'system-ui'],
        // Mono for every number, ticker, percentage.
        mono:    ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      colors: {
        // ── Semantic tokens — single source of truth in index.css :root ──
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
      letterSpacing: {
        masthead: '-0.04em',
        tight:    '-0.02em',
        wide:     '0.08em',
        wider:    '0.16em',
      },
      fontVariantNumeric: {
        tabular: 'tabular-nums',
      },
    },
  },
  plugins: [],
}
