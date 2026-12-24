# Shariah Trader Agent: requirements for the redesign (2026-12-25)

This is the owner's brief for redesigning the PSX system. It says **what** the new system must do, not **how** to build it. The how comes out of the brainstorm, which turns this into a design doc under `docs/superpowers/specs/`.

Read alongside:

- `docs/audit/2026-12-25-system-audit.md`: what is wrong with the current system, with evidence.
- `docs/SYSTEM_DESIGN.md` §13: the Shariah engine this builds on.

Labels used below:

- **Owner's decision:** the owner said it; don't reopen it without a strong reason.
- **Proposal:** filled in by Claude from the audit; the brainstorm should challenge or confirm it.
- **Open:** needs the owner's answer.

---

## 1. Intent

**Owner's decision.** Build an AI system the owner works in every day that gives **deep analysis of Shariah-compliant PSX stocks only**. The system must:

- **think and work like a real, experienced trader**, not a one-shot prompt;
- **look back at its own past claims**, see what was right and wrong, and get better over time;
- always analyse the **latest prices and candles**;
- use the **original sources** that actually move a stock, not just news headlines;
- be **efficient**, and give the **best results** it can, measured rather than assumed.

The current codebase also gets **cleaned of unimportant and irrelevant files**.

Why: the current system "is not working well". The audit backs this up: its track record is unreliable, its inputs are often stale or wrong, it runs four engines with uneven quality, and it is forced to invent picks.

## 2. Scope

**Owner's decision.**
- Shariah-compliant stocks only.
- The conventional portfolio and the "10 BUY + 10 AVOID × 2 portfolios" daily report are retired.

**Open: which Shariah universe?**
- **KMI-30:** 30 liquid names. Deepest analysis per stock, lowest cost.
- **KSE-100 ∩ KMI All Share** (what the current engine uses): about 50–60 names, a balance of breadth and liquidity.
- **KMI All Share:** about 200+ names. Widest coverage, but many illiquid stocks and much higher cost.

**Proposal:** keep the existing versioned, admin-finalised universe mechanism, and refresh membership on each official KMI recomposition. A stock that leaves the index keeps its history but stops getting new analysis.

**Proposed non-goals:**
- conventional (non-Shariah) stocks;
- placing real orders or auto-trading;
- fine-tuning or training the models themselves;
- intraday scalping (see open question §9.4).

## 3. Thinks and works like an experienced trader

**Owner's decision:** trader-like reasoning. **Proposal:** what that means concretely.

Experienced traders do not run a fixed checklist with equal weights. They do four things:

- work out **what is driving the market right now**;
- look for setups where the **upside clearly outweighs the downside**;
- **manage risk** relentlessly;
- **learn from their journal**.

The system needs all four. The inputs (3.1) are the raw material. The process (3.2) and risk management (3.3) are where the edge comes from.

### 3.1 What the trader looks at

Data column:

- **Have:** the system ingests it today, possibly unreliably (see the audit).
- **Can get:** a public source exists.
- **Hard:** needs a paid or broker feed. Leave it out at first.

| # | Area | What to check | PSX source | Data |
|---|---|---|---|---|
| 1 | Market regime and breadth | KMI-30 / KSE-100 trend, advancers vs decliners, volumes, new highs vs new lows | PSX market summary, indices | Have |
| 2 | Macro and policy | SBP policy rate and MPS dates, PKR/USD, T-bill and sukuk yields, CPI, reserves, IMF review milestones, the budget | SBP, PBS, Finance Ministry, IMF | Can get |
| 3 | Politics and geopolitics | Elections, government stability, India and Afghanistan tensions, major court rulings. On PSX these can outweigh everything else | News (secondary) | Have (news) |
| 4 | Global and other markets | Brent oil, the dollar, EM/FM indices, regional peers, MSCI classification decisions | Public market data | Can get |
| 5 | Money flow | Net buying and selling by foreigners, mutual funds, insurers, banks, individuals and brokers. Islamic fund AUM flows. Block trades | NCCPL FIPI/LIPI, MUFAP, PSX block trades | FIPI is blocked today (audit B7). MUFAP and blocks: can get |
| 6 | Leverage and positioning | Margin financing (MTS) levels, futures open interest and **rollover week**, short-selling | NCCPL leveraged-product statistics, PSX futures OI and short-sell files | Partly have |
| 7 | Sector drivers | Each sector's own drivers: coal and dispatches (cement), OGRA prices (OMCs), oil and circular debt (E&P), gas pricing (fertiliser), NEPRA tariffs (power), the rate cycle (Islamic banks) | OGRA, NEPRA, industry associations, commodity prices | Can get |
| 8 | Price action and volume | Trend and structure on daily and weekly candles, support and resistance, volume confirmation, relative strength against the KMI-30 and the sector | Canonical candle service (§5) | Have |
| 9 | Liquidity and execution | Daily traded value, free float, risk of being trapped by a circuit lock, position size against average daily volume | Market summary, free-float data | Have / can get |
| 10 | Catalysts and calendar | Results, payouts, book closures, AGMs, MPS dates, budget, IMF reviews, KMI recomposition, rollover week, quarter-end window dressing, Ramadan | PSX announcements, SBP calendar | Have (flaky) / can get |
| 11 | Fundamentals and valuation | Earnings trend and revisions, P/E and P/B against the sector and the stock's own history, dividend yield and whether it can be sustained, cash flow, receivables stuck in circular debt, leverage | Financial statements, PSX announcements | Can get |
| 12 | Sponsors and governance | Sponsor and director buying or selling, related-party deals, auditor opinions, governance red flags | PSX insider disclosures, annual reports | Have (OCR, flaky) |
| 13 | Shariah-specific | Risk of losing compliance at the next KMI recomposition (forced selling by Islamic funds, or forced buying on inclusion), screening ratios near the limits, purification percentage, Islamic fund flows | PSX/KMI recomposition notices, MUFAP | Can get |
| 14 | Crowd and manipulation | Retail euphoria or fear, rumours, whether news is already priced in. On small caps, "operator" signs: volume spikes with no news, repeated upper locks, thin float | Price and volume patterns, news | Have (derived) |
| 15 | Opportunity cost | Expected return against halal risk-free alternatives (Islamic income funds, GoP Ijara sukuk yields) | SBP auction results, MUFAP | Can get |
| — | Order-book depth | Bid/ask depth beyond the best quote | Broker terminal feed | Hard. Out of scope at first |

### 3.2 How the trader decides

1. **Name the dominant driver.**
   - Each run starts by stating what is moving the market now: a rate cycle, political risk, foreign flows, results season, and so on.
   - The weight given to each input depends on that regime, not on a fixed formula.
   - Over time the learning loop (§4) should show which inputs mattered in which regimes.
2. **Top-down order:** market → sector → stock. A great chart in a falling market and a weak sector is a weaker trade.
3. **Confluence:** a trade needs several *independent* signals agreeing, for example structure + volume + catalyst + flows. One signal alone is a watch-list item, not a trade.
4. **Scenarios:**
   - base, bull and bear cases, each with rough odds and a price;
   - trade only when the expected value is positive and the upside is clearly bigger than the downside.
5. **A trade plan, not an opinion:**
   - setup type, entry zone, stop based on structure or ATR, targets, reward-to-risk, holding period;
   - an explicit **invalidation** ("this view is wrong if…");
   - flag event risk inside the holding period (results, MPS, book closure) and gap or circuit-lock risk.
6. **Self-challenge:**
   - a critic step argues the strongest case against the trade;
   - the final call must answer it;
   - **"No trade / wait"** is valid and often correct. There is no quota of picks.
7. **Timing:** say whether to act now, wait for confirmation (a breakout close, volume, a retest), or set an alert level.

### 3.3 Risk and portfolio management

Most of a real trader's edge is here, not in prediction.

- **Position size** comes from the stop distance and a fixed risk per trade (a percentage of capital), capped by liquidity (a maximum percentage of average daily traded value).
- **Correlation and concentration:**
  - warn when open ideas pile into one sector or one driver (for example, five cement names are effectively one trade);
  - cap total open risk ("portfolio heat").
- **Cash level depends on the regime:** in a risk-off market, fewer and smaller positions.
- **Exits:** scale in and out, trailing stops, time stops (exit if the thesis hasn't played out within the horizon).
- **Drawdown discipline:** reduce size after a losing streak, using the track record from §4.
- **PSX realities:** circuit breakers, T+2 settlement, thin liquidity, book-closure ex-dates, corporate actions, rollover-week swings.

### 3.4 Agentic behaviour

- The analyst can **investigate** within a bounded step and token budget, instead of answering from one prompt. For example, it can:
  - pull more candles;
  - open the actual PSX announcement;
  - compare sector peers;
  - check flows;
  - read its own past calls and lessons on the stock.
- **Every factual claim cites an evidence ID**, and a code validator checks the output, as the current Shariah engine already does.
- Numbers are computed in code, never by the model.

### Acceptance criteria

- Each analysis states the dominant driver and the regime, the sector view, the stock thesis with its confluence, the counter-thesis, scenarios, and a numeric trade plan with position size, or an explicit "no trade".
- 100% of claims cite evidence that exists.
- No number appears that is not in the evidence pack.
- Concentration and total-risk warnings appear whenever open ideas overlap.

## 4. Re-thinking and learning from past claims

**Owner's decision:** the system must re-think its previous claims and learn from them ("reinforcement learning").

**Honest scoping (proposal):** the Claude models can't be retrained from this system, so literal reinforcement learning on the model is not available. What is feasible, and what experienced traders actually do, is an **outcome-driven feedback loop**: keep a trading journal, grade it honestly, review it, and change behaviour only when the evidence is strong. Concretely:

1. **Every claim is a record.** Each call stores, as numbers with a timestamp:
   - direction, entry, stop, targets, horizon and confidence;
   - the evidence IDs it relied on;
   - tags for the setup type and thesis.
2. **Honest automatic grading:**
   - only against price data **strictly after** the claim's data date;
   - at fixed horizons (for example 5 and 20 sessions) and at the claim's own horizon;
   - the outcome is target hit, stop hit, or timed out;
   - measured **against the KMI-30 benchmark**, so a rising market doesn't count as skill.
   - This replaces the current grader, which has look-ahead bias (audit A1).
3. **Re-think step (reflection):**
   - On a schedule, a review agent reads the graded calls and writes a post-mortem: what was right, what was wrong, which evidence types were actually predictive, and which setups keep failing.
   - It records **lessons**, each with its supporting evidence and sample size.
4. **Memory used at analysis time:** relevant lessons for the same stock, sector or setup are fed into new analyses. For example: "breakout calls on low volume in this sector failed 7 of 9 times".
5. **Calibration:** stated confidence is mapped to the hit rate actually achieved, so "70%" really means about 70%.
6. **Tuning with proof:** the weights of the deterministic scoring and ranking may be tuned from outcomes, but **only adopted after a point-in-time replay on history shows an out-of-sample improvement**.
7. **Guardrails:**
   - minimum sample sizes before any lesson or weight change is used;
   - lessons expire or must be re-validated;
   - no look-ahead anywhere;
   - an owner-visible log of every change in behaviour.

**Acceptance criteria:**
- A dashboard shows hit rate, average return against the KMI-30, and calibration, by horizon, setup and sector.
- The replay harness can re-run any past day using only the data known on that day.
- Each lesson shows the calls it came from.

## 5. Latest prices and candles

**Owner's decision:** always analyse the latest prices and candles.

**Proposals:**
- **One canonical source and one price pipeline:**
  - the official PSX market-summary files for end-of-day OHLCV;
  - one candle service, adjusted for corporate actions;
  - one feature library, used by every part of the system.
  - yfinance stops being a primary source. The audit found it shifts dates a day early (B6) and gives different numbers on different pages (B5).
- **A hard freshness gate:**
  - analysis refuses to run, or clearly flags its output, when the latest completed session is missing;
  - every analysis is stamped with its `data_as_of` session, not the clock time.
- **A PKT trading calendar with PSX holidays**, so weekends and Eid don't create fake sessions or false "stale" flags.
- **Live intraday prices** during market hours. Whether these are needed is open (§9.4). If they are, investigate the PSX data portal's intraday endpoints and store them separately from official closes.
- **History check:** confirm whether old market-watch rows stored intraday prices as closes (audit B11). If they did, re-ingest history from the official files.
- **A per-source ingestion ledger:** last success, last attempt, row count and error for every source, visible in the UI.

**Acceptance criteria:**
- No analysis runs on a session older than the latest completed PSX session without a visible warning.
- The same stock shows the same price and indicators on every page.

## 6. Original sources that move the stock

**Owner's decision:** use the original sources that impact the stock.

**Proposal:** primary sources first, news second. Each item stores its source URL, publish time and ingest time, a content hash, and the tickers it relates to, so analysis is **point-in-time** (it can only use what was known on that day).

| Kind | Primary sources |
|---|---|
| Company | PSX company announcements (financial results, board meetings, material information, payouts and book closures, credit ratings); quarterly and annual financial statements; director and insider trades (PSX disclosures) |
| Market | PSX market summary; KMI-30 and KMI All Share constituents and recompositions; NCCPL foreign and local flows, if a reliable feed can be found; short-sell and block trades |
| Macro and regulatory | SBP (monetary policy statements, policy rate, reserves, PKR); PBS (CPI); Finance Ministry and budget; IMF statements; OGRA (fuel prices); NEPRA (tariffs); SECP |
| Commodities | Brent oil, coal, gold, and other inputs relevant to each sector |
| News (secondary) | Business Recorder, Dawn, Profit, Express Tribune, and similar. Weighted by source credibility, deduplicated, and linked back to the primary filing where one exists |

- Ticker matching uses word boundaries, company names and aliases, plus an LLM relevance tag. The current substring match ties POL to "policy" (audit B8).
- Each document is OCR'd or parsed **once**, stored as raw text and as validated fields, and checked for sanity (for example, quantity × price ≈ value for insider trades).

**Open:**
- Is the insider-trade OCR worth keeping? On which model (the Claude stage map vs. today's OpenAI)?
- Is FIPI worth a paid or manual feed, or should it be dropped?

## 7. Efficiency and result quality

**Proposals:**
- **Deterministic first, LLM for judgement:**
  - screening, features and ranking happen in code, for free;
  - the expensive model only sees stocks that pass;
  - catalysts (a new filing, results, an insider buy) can also put a stock into deep analysis. Today only one-day price momentum can (audit B3).
- **Model map** (saved decision, see `agents/claude_client.py`):
  - Opus 5.5 for the analyst and the critic;
  - Sonnet 5.5 for extraction, news and reflection;
  - Haiku 5.5 for tagging and volume work;
  - no `temperature` parameter.
- **Cost controls:**
  - the Message Batches API for daily runs (50% off);
  - prompt caching, with system prompts above the cache minimum;
  - reuse of results when inputs are unchanged (`input_hash`);
  - a per-run budget cap;
  - per-call cost tracking, which already exists.
- **Scheduling:**
  - an automatic end-of-day job at about 16:30 PKT (ingest, then analyse, then grade);
  - the report ready well before the 09:30 open;
  - work runs as durable background jobs, not inside HTTP requests (audit D3).
- **Result quality is measured, not assumed:**
  - every change to prompts, models or weights is checked on the replay harness and the live track record;
  - the free deterministic screen is graded too, as a baseline the AI must beat.

## 8. Cleaning up unimportant and irrelevant files

**Owner's decision:** remove files that are of no use. **Proposal:** three tiers.

### Tier 1: safe now (not tied to the redesign)
- `machine_learning_iqra,zooha.pptx` (untracked). An unrelated presentation. **Move it out of the repo**; don't delete it, because it is the owner's file.
- `__pycache__/`, `.pytest_cache/`: regenerable caches.
- Dead helpers in `backend/main.py`: `_file_meta`, `NCCPL_DATA_DIR`, `POSTS_DIR` (each defined and never used). Check `_split_news` before removing it.
- Stale "CrewAI" text in `agents/__init__.py`, `run_analysis.py` banners, `agents/skills/tools.py`, and the comments at `backend/main.py:1136, 1255`.
- `.env.bak`, `.env_dev.env` (now gitignored): the owner decides whether these local copies are still needed.

### Tier 2: becomes irrelevant once Shariah-only is built
Remove these only after the new system replaces what they do.

- **Conventional funnel:**
  - `agents/crew.py`, `agents/config/agents.yaml`, `agents/config/tasks.yaml`, `run_analysis.py`;
  - prompts `triage_scout.md`, `stock_picker.md`, `content_writer.md`;
  - `agents/skills/prefilter.py`, `tools.py`, `learning.py`;
  - `backend/screener.py` with `BestPicksPage.jsx`;
  - `ReportPage.jsx`, `PipelinePage.jsx`.
  - `news_analyst.md` and `technicals.py` only if the new design doesn't reuse them.
- **Old outputs:** the `trading_reports`, `picks` and `pick_outcomes` tables, retired by a migration after any history worth keeping is exported.
- **Duplicate LLM and price paths:**
  - `backend/llm.py` (replaced by `agents/claude_client.py`);
  - `scrapers/price_history.py` and `backend/stock_data.py`'s yfinance path (replaced by the canonical candle service).
- **Depends on open question §9.1** (personal tool or paid product):
  - **if personal:** subscriptions, payments, `PricingPage.jsx`, `PaywallStub.jsx`, tier gates and quotas can go, and so can social distribution: `senders/fb_poster.py`, `senders/whatsapp_sender.py`, `PostsPage.jsx`, `PostsViewer.jsx`;
  - **if paid:** they stay, and the audit's security and billing fixes (E1–E5) become required.
- **Deployment:** keep one of Cloudflare (`worker/`, `wrangler.jsonc`, root `package.json`) or Render (`render.yaml`), and drop the other (open §9.6).

### Tier 3: keep and build on
- `agents/shariah/*`, `agents/claude_client.py`, `agents/prompts/shariah_stock_analyst.md`;
- `scrapers/psx_market_summary.py`, `psx_screener.py`, `price_backfill.py`;
- `db/*`, `alembic/*`;
- the Shariah frontend components and their tests;
- the `.claude/skills/neon` skill and the Neon config.

**Rule:** commit the current work first, so every deletion can be undone, and delete through git so history is kept.

## 9. Open questions for the owner

These change what gets built. The brainstorm should ask them one at a time.

1. **Who is it for?** Only you, a paid subscriber product, or both? This decides whether billing, distribution and the security work stay (§8 Tier 2).
2. **Trading style:**
   - holding period: a few days, 1–4 week swing, or months;
   - long-only? (Short selling is limited on PSX, and Shariah rules matter here.)
3. **Universe size:** KMI-30, KSE-100 ∩ KMI All Share, or all of KMI All Share (§2)?
4. **Intraday:** is the end-of-day close enough, or do you need live intraday prices and alerts during market hours?
5. **Budget and timing:**
   - daily LLM budget;
   - when you want the analysis ready (after close, or before the next open).
6. **Where it runs:** your Windows machine, Render, or Cloudflare?
7. **What "not working well" meant to you:** wrong calls, stale data, crashes, cost, or numbers that differ between pages? Your answer sets what to fix first.
8. **Insider OCR and FIPI:** keep, change model, pay for a feed, or drop (§6)?
9. **Capital and risk:** roughly how much capital, and what share of it you're willing to risk on one trade? Position sizing (§3.3) depends on it. Do you want sizes in rupees or as a percentage?

## 10. Suggested order of work (proposal)

This is too big for one plan. Brainstorm and build it in stages, each measurable.

1. **Baseline and safety:** commit the current work; Tier-1 cleanup; security fixes if the app stays public.
2. **Data foundation:** canonical candles, PKT calendar, freshness gate, ingestion ledger, primary-source ingestion.
3. **Honest evaluation:** numeric claims, horizon grading against the KMI-30, the replay harness, and baselines. It comes before the new agent so every later change can be measured.
4. **The trader agent:** top-down analysis, investigation tools, critic step, trade plan, validator.
5. **The learning loop:** reflection, lessons memory, calibration, proven weight tuning.
6. **Tier-2 cleanup and UI:** retire the conventional funnel and duplicate paths, and reshape the frontend around the Shariah workflow.
