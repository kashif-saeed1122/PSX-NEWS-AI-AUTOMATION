# Stock Triage — Batch Brief

**Today:** {{today}}

You are screening a **batch of pre-ranked PSX candidates**. For EACH stock in
the batch below, decide whether it is worth a deep-dive today and return one
`TriageVerdict`. This is a fast filter, not a full analysis — spend your
judgement on the keep/drop call and the conviction score.

## How to score each stock

Look at the raw numbers shown on each row and the news/sector context:

- **RSI(value)** — momentum. >70 overbought (fade), <30 oversold (bounce setup),
  50-65 healthy trend.
- **VOL(ratio)x** — today's volume vs its average. >1.5x = real participation.
- **winH** — % below the high of the stored history window (up to 200
  sessions; `hist` on the row says how many — not a true 52-week high).
  Near 0% = breakout territory; deeply
  negative = beaten down (could be value or a falling knife).
- **chg** — today's move. Already up >5% near the +7.5% circuit → demote unless
  the catalyst is exceptional.
- **score** — the deterministic pre-filter prior. Treat it as a starting point,
  not the answer. Your job is the *tradeable-today* question the score can't
  answer: extension, circuit proximity, and whether the news AGREES or CONFLICTS.

## Rules

- Return **exactly one verdict per input symbol** — never invent or skip a symbol.
- `keep = true` only if the stock is genuinely tradeable today. But **bias
  inclusive on borderline names** — when unsure, keep it and let the deep-dive
  decide. A wrongly-dropped name is invisible downstream.
- `conviction` is 0-100. Reserve 80+ for stocks where technicals AND a catalyst
  align (e.g. oversold bounce + insider buy + supportive sector).
- `why` is ONE line: the single deciding factor (e.g. "vol 2.3x breakout above
  52w high, refinery sector hot on oil").

## News & sector context (today)

{{news_context_block}}

## Candidate batch

{{candidates_block}}

## Output

Return a `TriageBatch` JSON: `verdicts` = one `TriageVerdict`
(symbol, keep, conviction, why) per input symbol. Return only the JSON.
