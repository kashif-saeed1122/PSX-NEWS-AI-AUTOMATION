/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        // Display serif — variable Fraunces. Use for HUGE editorial headlines.
        display: ['"Fraunces"', 'ui-serif', 'Georgia', 'serif'],
        // UI sans — Instrument Sans. Distinctive grotesk, NOT Inter/Roboto/Arial.
        sans:    ['"Instrument Sans"', 'ui-sans-serif', 'system-ui'],
        // Mono for every number, ticker, percentage.
        mono:    ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      colors: {
        ink:    '#0B0A08',   // warm near-black background
        ash:    '#1A1916',   // elevated surface
        smoke:  '#2A2825',   // borders
        mute:   '#6B6960',   // secondary text
        ghost:  '#A8A398',   // tertiary text
        bone:   '#E8E2D3',   // secondary paper
        paper:  '#F5F0E1',   // warm cream surface
        ivory:  '#F8F4E8',   // primary text on dark
        vine:   '#0E5A3A',   // PSX/Pakistan green — the accent
        leaf:   '#2E8B57',   // UP (gains)
        rust:   '#B8412C',   // DOWN (losses) — burnt, not screaming
        ember:  '#D97706',   // caution / amber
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
