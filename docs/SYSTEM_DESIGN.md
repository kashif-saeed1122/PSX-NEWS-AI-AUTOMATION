# PSX AI Trading Analysis Dashboard — System Design & Technical Brief

*A full-stack, AI-powered market-intelligence platform for the Pakistan Stock Exchange, from raw scrape to monetized distribution.*

---

## 1. Executive summary

Retail traders on the Pakistan Stock Exchange face an information problem, not an access problem. Prices are public and news is abundant, but nobody can read ~480 tickers, six news feeds, and daily insider filings before the market opens — and the local analysis that does exist is mostly unstructured social-media noise with no track record.

This system turns that daily firehose into one auditable artifact: a structured trading report with **10 BUY and 10 AVOID calls across Conventional and Shariah-compliant portfolios**, each carrying an explicit multi-step reasoning chain (trend → momentum → structure → catalyst → risk → timing), entry/exit levels, and the evidence that produced it. The pipeline then reformats that report into four escalating content tiers (Facebook teaser → free WhatsApp → paid WhatsApp → comprehensive report) and serves it through a subscription-gated dashboard.

**Why it's valuable:**

- **Time compression** — replaces 4–6 hours of daily manual scanning with a ~10-minute automated pipeline.
- **Cost-engineered AI** — a three-tier funnel spends expensive model tokens only on stocks that survive cheap screens; a full-market daily run costs on the order of **tens of cents, not tens of dollars**.
- **Accountability** — every pick is persisted, graded against the next trading session (CORRECT / WRONG / NEUTRAL), and the rolling accuracy record is fed back into future prompts. The AI has a public track record, which is precisely what human tipsters in this market lack.
- **Market fit** — Shariah-compliant portfolio support and manual JazzCash/EasyPaisa billing address realities of the Pakistani market (a large faith-conscious investor base; no Stripe availability).
- **A business, not just a script** — tiered subscriptions, trials, usage quotas, per-user LLM overrides, and an admin console make it an operating product template for "AI analyst" businesses in any frontier market.

**Stack:** FastAPI + SQLAlchemy 2 + Alembic on Postgres (Neon) · React 18 + Vite + Tailwind · OpenAI GPT-4o / GPT-4.1-mini (Anthropic optional) · CrewAI · yfinance + pandas-ta · Playwright · Docker on Render or Cloudflare Workers + Containers · Cloudflare Pages.

---

## 2. High-level architecture

```mermaid
flowchart LR
    subgraph Sources["🌐 Data sources"]
        RSS["News RSS<br/>Google · Dawn · Profit.pk<br/>Tribune · ARY macro"]
        PSX["PSX Data Portal<br/>quotes · indices · summary"]
        NCCPL["NCCPL / PSX filings<br/>insider trades · FIPI<br/>short-sell · block trades"]
        YF["yfinance<br/>OHLCV history (.KA)"]
    end

    subgraph Ingest["⚙️ Scrapers"]
        FS["fetch_and_save.py"]
        NS["nccpl_scraper.py<br/>Playwright + GPT-4o Vision OCR"]
        PH["price_history.py"]
    end

    subgraph Store["🗄️ Postgres (system of record)"]
        DB[("stocks · prices · news<br/>insider signals · reports<br/>picks · outcomes · posts<br/>users · subscriptions · payments")]
    end

    subgraph AI["🤖 AI analysis funnel"]
        T0["Tier 0 — deterministic screen<br/>~480 → ~80 (pandas-ta scoring)"]
        T1["Tier 1 — concurrent triage<br/>GPT-4.1-mini · ~80 → ~30"]
        T2["Tier 2 — deep dive<br/>GPT-4o + mandated tool calls"]
        CW["Content Writer<br/>4-channel bundle"]
    end

    subgraph Serve["🖥️ Product"]
        API["FastAPI<br/>JWT auth · tier gates · quotas · SSE"]
        FE["React dashboard<br/>12 pages"]
        DIST["Distribution<br/>Facebook · WhatsApp"]
    end

    RSS --> FS
    PSX --> FS
    NCCPL --> NS
    YF --> PH
    FS --> DB
    NS --> DB
    PH --> DB
    DB --> T0 --> T1 --> T2 --> CW --> DB
    DB --> API --> FE
    API --> DIST
```

Everything flows through Postgres. Scrapers only write; the AI layer and API only read (then write their outputs back). The frontend never touches a file or an external API — it sees only the FastAPI surface.

---

## 3. Data ingestion layer

| Source | Mechanism | Lands in |
|---|---|---|
| Google News RSS (PSX-targeted queries) | `feedparser` | `news_articles` (dedup on URL hash) |
| Dawn Business, Profit.pk | RSS + HTML fallback (`BeautifulSoup`) | `news_articles` |
| Macro/general news (SBP, IMF, currency, geopolitics) | Google News macro queries + Tribune/Nation/ARY feeds | `news_articles` |
| PSX Data Portal (`dps.psx.com.pk`) | HTML scrape of market-watch/indices/summary; `stooq.com` CSV fallback for the KSE-100 | `stocks`, `stock_prices`, `index_snapshots` |
| PSX company announcements (insider disclosures) | **Playwright** browser automation; disclosure GIFs read by **GPT-4o Vision OCR** into structured rows | `nccpl_insider_transactions`, `nccpl_signals` |
| NCCPL FIPI/LIPI foreign–local flows | Direct fetch (currently Cloudflare-blocked upstream — known limitation) | `nccpl_signals` |
| PSX downloads: short-sell PDF, block-trades CSV, futures-OI XLS | Dated file downloads proxied on demand | served live via API |
| yfinance (`SYMBOL.KA`) | OHLCV history + pandas-ta indicators | `stock_prices` + 15-min in-process cache |

Two design rules make ingestion resilient:

1. **Every write is idempotent.** `db/repository.py` upserts on natural keys (symbol+date, URL hash, filing doc-key), so re-running a scrape can never duplicate data.
2. **Every write is wrapped in `safe()`.** A Postgres hiccup degrades a scrape instead of crashing the pipeline.

A quirk worth knowing: yfinance lags PSX by a trading day, so `backend/stock_data.py` stitches the live PSX-portal quote onto the historical series as a synthetic "today" candle — charts are current even though the upstream feed isn't.

---

## 4. Data layer — DB-first with legacy-shape reads

The system was originally file-based (`backend/data/*.json`). The migration to Postgres used a pattern worth copying:

- **`db/repository.py`** — the only module that writes. Idempotent upserts per domain.
- **`db/reads.py`** — the only module the API reads through. Each function **reconstructs the exact JSON shape the legacy code expected** (`psx_portal_dict()`, `news_by_source_dict()`, `latest_report_payload()`, …). Consumers swapped `json.load(...)` for `reads.xyz()` with zero shape changes — the whole storage engine was replaced without touching business logic.
- **`WRITE_JSON_FILES=false`** — file writes still exist behind a flag as a debugging mirror, defaulted off.

### Schema domains (`db/models.py`)

| Domain | Tables | Purpose |
|---|---|---|
| Market data | `stocks`, `stock_prices`, `index_snapshots`, `intraday_ticks` | Universe, daily OHLCV, index levels; minute ticks reserved for a future alerts engine |
| Intelligence | `news_articles`, `nccpl_signals`, `nccpl_insider_transactions` | Deduped news (GIN-indexed by sector/company), aggregated + row-level insider activity |
| AI outputs | `pipeline_runs`, `news_briefings` + `news_stories`, `trading_reports` + `picks`, `pick_outcomes`, `posts` | The full audit trail: every run, every reasoning chain, every pick, every grade, every generated post |
| Users & billing | `users`, `subscriptions`, `payments`, `usage_counters`, `app_settings` | Tiers, manual payments, monthly/daily quota buckets, runtime LLM config |
| Personalization | `watchlists`, `stock_run_configs`, `selected_runs`, `alerts`, `alert_deliveries`, `user_portfolios` | Favorites, per-stock analysis prefs, ≤20-stock custom runs; alerts schema is forward-looking (not yet wired) |

Migrations are Alembic, applied automatically on container boot (`alembic upgrade head` before uvicorn starts) — deploys are self-migrating.

---

## 5. The AI layer — a cost-shaped funnel

The central design insight: **most of the market is obviously not interesting on any given day, so don't pay a frontier model to discover that.** The funnel spends tokens in inverse proportion to how many candidates remain.

```mermaid
flowchart TD
    A["~480 listed stocks"] -->|"Tier 0 — deterministic, $0<br/>pandas-ta setup scoring, sector momentum,<br/>NCCPL annotation, sector caps + Shariah reserve"| B["~80 candidates<br/>(60 bullish + 20 bearish)"]
    B -->|"Tier 1 — GPT-4.1-mini, concurrent<br/>batches of 10, keep/drop + 0–100 conviction"| C["~30 survivors<br/>(20 bullish + 10 bearish)"]
    C -->|"Tier 2 — GPT-4o, tools mandated<br/>get_stock_signals() + get_insider_history()<br/>per BUY · 6-step reasoning chain"| D["Trading report<br/>10 BUY + 10 AVOID × 2 portfolios"]
    D -->|"Content Writer — GPT-4.1-mini"| E["4-channel content bundle"]
```

**Tier 0 (free):** pure Python. `technicals.score_universe` scores every stock on RSI/SMA/volume/trend setups, blends sector momentum and insider-activity annotations, then applies breadth controls — per-sector caps and a Shariah-compliant reserve — so the pool is *diverse*, not just top-N by score (which would hand the LLM one hot sector and no choices).

**Tier 1 (cheap, parallel):** candidate batches fan out concurrently to GPT-4.1-mini (`kickoff_for_each_async`), each returning structured keep/drop verdicts with conviction scores. If triage fails, selection degrades gracefully to Tier-0 scores — the pipeline never dies mid-funnel.

**Tier 2 (expensive, narrow):** GPT-4o gets the survivors plus the news briefing, sector rotation context, and a learning digest of its own past accuracy. The prompt **mandates tool calls** — `get_stock_signals(symbol)` and `get_insider_history(symbol)` for every BUY — so the model must ground each pick in actual indicator and insider data rather than pattern-matching on ticker vibes (`max_iter=60` to accommodate ~40 tool round-trips). Output is a Pydantic-validated `TradingReport` with a per-pick 6-step reasoning chain and PSX-specific rules baked in (±7.5% circuit breakers, T+2 settlement, Shariah exclusion criteria).

> **Update (Dec 2026):** every LLM stage now runs as one structured Claude call through `agents/claude_client.py` (Opus 5.5 for the picker and deep dive, Sonnet 5.5 for news and content, Haiku 5.5 for triage; admin-overridable per stage). CrewAI was removed; the picker's tool data is prefetched onto every survivor row. See §13 for the Shariah KSE-100 engine.

**One engine everywhere.** The CrewAI crew (`agents/`, config-driven via `agents.yaml`/`tasks.yaml` with prompt bodies in versioned `.md` files) is the production analysis engine for all three entry points: the web SSE pipeline, the custom-analysis endpoint (which injects hand-picked articles and an optional symbol-focus note into the same funnel), and the CLI. It began life as a contract-identical alternative to a legacy single-prompt path — same report schema, same tables — which made the swap a contained change and let the legacy path be deleted without touching the API or frontend. The crew loads all inputs DB-first (`db/reads.py`) and exposes a staged session (`PsxPipelineSession`: prepare → news → triage → report) so the SSE endpoint can stream progress between tiers.

**Hard-won LLM lessons encoded here:** OpenAI structured outputs reject Pydantic length/range constraints and `List[dict]` fields, so schemas stay constraint-light; per-stage `max_tokens` budgets are explicit (triage 4k, news 8k, picker/writer 16k) because undersized caps throw `LengthFinishReasonError` mid-run.

---

## 6. API layer (FastAPI)

A single service (`backend/main.py`) exposes ~45 endpoints in feature groups: auth, subscriptions/payments, admin, favorites, screener, data/status, stocks (live/historical/AI), selected-stock runs, custom analysis, pipeline, and NCCPL intelligence.

**Auth & gating.** Stateless JWT (HS256, 8-hour expiry) via OAuth2 password flow; login by email or phone; bcrypt password hashing. Authorization is layered:

- `require_tier(min)` — FREE < BASIC < PRO ladder; insufficient tier returns **HTTP 402** (the paywall trigger the frontend listens for).
- `require_admin` — payment confirmation, user/LLM management.
- `require_best_picks` — feature-flag gate for the composite screener.
- Usage quotas — monthly buckets for deep analyses, daily buckets for pipeline/data runs, tracked in `usage_counters`; admins exempt.

**The SSE pipeline.** `GET /pipeline/run?token=…&mode=full|data|analyze` is the one streaming endpoint: an async generator that yields a JSON event per step (fetch → Tier-0 screen → news analyst → triage → deep-dive picker + content writer → FB → WhatsApp) so the dashboard renders a live step tracker. `EventSource` can't send headers, so the JWT rides the query string and is verified inline. A single in-process lock rejects concurrent runs with 409 — a deliberate simplicity choice (see §9).

**Composite screener** (`backend/screener.py`). A no-LLM "Best Picks" ranking that blends four factors — technical score, sector momentum, insider/FIPI activity, and news sentiment from stored briefings — into Conventional + Shariah lists with per-factor score breakdowns and a sector-concentration warning. Instant, free to run, and a useful sanity-check baseline for the AI's picks.

**LLM routing** (`backend/llm.py`). Provider-agnostic wrapper (OpenAI live, Anthropic lazy-loaded), with a global default model in `app_settings` plus **per-user overrides** — individual accounts can be pinned to cheaper or premium models from the admin console, with usage caps enforced at the same layer.

---

## 7. Frontend (React 18 + Vite + Tailwind)

A deliberately light client: no Redux, no react-router. `Dashboard.jsx` holds a `page` state string and swaps page components; cross-page handoffs (e.g. "deep-dive these 5 stocks") ride a `window` custom event. Auth is a JWT in `localStorage` with auto-logout on 401. In dev, Vite proxies API routes to :8000 — no CORS friction; in prod the same client hits `VITE_API_BASE`.

| Page | Role |
|---|---|
| Live Desk | Watchlist ticker, candlestick/RSI/volume charts (TradingView lightweight-charts), per-stock news, post generator |
| PSX Universe | Full sortable stock table; multi-select → batch AI analysis |
| Deep Dive | Charts + 10-step AI trader verdict + evidence panel (PRO) |
| Newsroom | Source-grouped articles; hand-pick articles → custom analysis |
| Insider Wire | Director-trade table, buy/sell signals, short-sell/block-trades/futures-OI |
| Best Picks | Composite screener with factor badges (feature-flagged) |
| Today's Brief | The trading report — bias, picks, portfolios (BASIC) |
| Run Pipeline | SSE step tracker + ≤20-stock selected runs (PRO) |
| Distribution | Generated 4-channel posts with copy-to-clipboard (BASIC) |
| Pricing / Admin / Favorites | Tier ladder + trials + manual payments; admin console; starred symbols |

The design system (`frontend/DESIGN_GUIDE.md`) is a single light "fintech terminal" theme built on semantic CSS-variable tokens surfaced through Tailwind: color always carries meaning (green/red reserved for market direction and always paired with a sign, violet = AI, amber = caution), numerals are monospaced, and paywalled content renders as a `PaywallStub` upsell rather than an error.

---

## 8. Business layer — monetization for a no-Stripe market

```mermaid
flowchart LR
    FB["📱 Facebook teaser<br/>(reach)"] --> FWA["💬 Free WhatsApp group<br/>(community)"] --> PWA["🔒 Paid WhatsApp channel<br/>(subscribers)"] --> APP["📊 Dashboard PRO<br/>(product)"]
```

- **Tiers:** FREE (browse data) → BASIC (reports + posts) → PRO (deep dives, pipeline, custom runs), plus a one-shot 7-day PRO trial.
- **Payments:** card rails are unavailable to Pakistani startups, so billing is deliberately manual: the user initiates a payment and gets JazzCash/EasyPaisa/bank instructions; an admin confirms receipt in the console, which activates or extends the subscription. Low-tech, zero-dependency, and it works today.
- **Content ladder:** the same report renders as four escalating artifacts — public teaser, free-group summary, paid-channel detail, and the comprehensive report — so distribution itself is the acquisition funnel.
- **Unit economics:** GPT-4.1-mini for volume work and GPT-4o only for ~30 finalists keeps the marginal cost of a daily full-market report in the cents range; the admin can further tune global or per-user models without a deploy.

---

## 9. Deployment topology

```mermaid
flowchart LR
    subgraph CF["Cloudflare"]
        Pages["Pages<br/>React static build"]
        Worker["Worker (routing)<br/>pins to 1 container"]
        Container["Container<br/>Docker: FastAPI + Playwright"]
    end
    Render["(alt) Render<br/>same Docker image via render.yaml"]
    Neon[("Neon Postgres")]
    Ext["OpenAI · PSX · NCCPL<br/>Facebook · Twilio"]

    Pages -->|"VITE_API_BASE"| Worker --> Container --> Neon
    Pages -.-> Render --> Neon
    Container --> Ext
```

- One Docker image (`python:3.12-slim` + Chromium for Playwright) self-migrates on boot, then serves uvicorn with **one worker**.
- **Single-instance by design:** the pipeline lock and SSE progress live in process memory. The Cloudflare Worker enforces this by routing all traffic to a named singleton container; Render's free tier is naturally single-instance. Scaling out would require moving the lock and stream state to Postgres/Redis — a documented trade, not an accident: for a workload of one heavy pipeline run per market day, distributed coordination is complexity without payoff.
- Frontend is a static Cloudflare Pages deploy; the API allows it via `CORS_ORIGINS`.
- No in-process scheduler: `run_analysis.py` is the cron entry point (Task Scheduler / cron / GitHub Actions), keeping the web tier stateless-ish and restartable.

---

## 10. The learning loop

Every persisted pick is graded after the next trading session against actual price movement (`repository.update_pick_outcomes` → `pick_outcomes`: CORRECT / WRONG / NEUTRAL). At the start of each run, `db.reads.picks_with_outcomes` pulls the last 30 days of graded picks and compiles them into a text digest — overall accuracy, per-sector win rates, confidence calibration — that is injected into the picker's prompt ("you have been 68% accurate on Cement BUYs; you overweight Tech on momentum days"). The system's history is simultaneously:

1. **prompt context** (self-correction),
2. **a product surface** (the dashboard shows the track record — the trust feature human tipsters can't offer), and
3. **an evaluation dataset** (future fine-tuning or model-comparison substrate).

---

## 11. Key design decisions

| Decision | Rationale | Trade-off accepted |
|---|---|---|
| DB-first with legacy-shape read layer | Swap storage engines without rewriting consumers | `db/reads.py` mirrors historical JSON quirks |
| 3-tier cost funnel | ~10× token-cost reduction vs. deep-analyzing everything | Tier-0 heuristics can screen out a sleeper pick |
| Mandated tool calls for the picker | Grounds picks in real indicator/insider data | Slower runs, high `max_iter`, more failure surface |
| Diversity-constrained screening (sector caps, Shariah reserve) | LLM chooses among genuine alternatives; both portfolios always fillable | Slightly lower average raw score in the pool |
| Contract-identical migration (legacy → CrewAI) | New engine developed behind a stable schema, then swapped in and legacy deleted | Migration period carried two code paths |
| Single instance + in-process lock | One pipeline/day doesn't justify distributed locking | Horizontal scaling needs a state refactor |
| Manual wallet billing | Works today in a no-Stripe market; zero deps | Admin toil; no auto-renewal |
| Structured outputs everywhere (Pydantic) | Malformed LLM output fails at parse time, not in prod UI | Schema design constrained by OpenAI strict-mode rules |

---

## 12. Known limitations & roadmap

- **Alerts engine:** schema exists (`alerts`, `intraday_ticks`, `user_portfolios`); endpoints and evaluation loop not yet wired.
- **NCCPL FIPI feed** is Cloudflare-blocked upstream; currently degraded.
- **Backtesting:** outcome grading is next-session only; multi-horizon (5/20-day) grading would make the track record stronger.
- **Tests:** the project currently has no automated test suite — the highest-leverage contribution area.
- **Horizontal scale:** requires externalizing the pipeline lock + SSE state (Postgres advisory locks or Redis pub/sub).

---

## 13. Shariah KSE-100 engine (`agents/shariah/`, `backend/routers/shariah.py`)

A separate, every-stock analysis of the Shariah-compliant KSE-100 constituents, built to resist hallucination and to keep every input and output inspectable.

| Layer | What it does | Where it is saved |
|---|---|---|
| Universe | KSE100 ∩ KMIALLSHR from PSX's public screener (`scrapers/psx_screener.py`); admin edits with reasons; finalize → immutable, numbered, grouped by PSX sector | `shariah_universe_versions`, `shariah_universe_members` |
| Data | Latest ≤200 daily sessions per stock (yfinance backfill; PSX scrape wins on the same day) + quality flags | `stock_prices.source`, `data_quality_reports` |
| Features | Deterministic indicators from the 200 sessions (pure pandas) | `feature_snapshots` |
| Evidence | One pack per stock; every fact has an ID (T/P/N/I/S/H/M/D). News: 30-day lookback, decay by event class, "priced-in" check | `evidence_items` |
| Analyst | One isolated Claude Opus 5.5 call per stock (`messages.parse`, cached system prompt `prompts/shariah_stock_analyst.md`, versioned) | `llm_calls` |
| Validator | Cited IDs exist; every written number is in the pack; price-level order; R:R ≥ 1.5; ATR-based stop; confidence caps for short or stale data; one repair retry, then `failed` | `stock_verdicts.validation` |
| Ranker | Deterministic composite, overall and per sector; failed verdicts excluded | `run_rankings` |
| Runs | Durable stage machine per task (pending → … → validated), advisory lock per universe version, resume, result reuse by `input_hash`, live or Message Batches mode | `analysis_runs`, `analysis_tasks` |

A result is pinned by universe version + prompt version/sha + feature version + model + data date, so two runs can be compared (`/shariah/compare`). CLI: `python -m agents.shariah.run [--symbols …] [--batch | --poll RUN] [--resume RUN] [--dry-run]`. Backfill: `python -m scrapers.price_backfill`.

**Price data:** PSX retired `/market-watch` (HTTP 404). Daily and historical prices now come from the official PSX market-summary files (`/download/mkt_summary/YYYY-MM-DD.Z`, every listed symbol, OHLCV + LDCP; `scrapers/psx_market_summary.py`). The daily scrape falls back to that file automatically (same row shape, index membership from `/screener`), and the 200-session backfill downloads one file per trading day for the whole market. yfinance only tops up a symbol still short of history. Bonus/rights/split (and large dividend) ex-dates are back-adjusted at read time using PSX's own LDCP (`features.adjust_corporate_actions`).

**Batching + cost accounting:** runs default to the Message Batches API (50% off every meter), watched automatically until results arrive (watchers re-attach on API restart); failed or refused items and repairs go live. Every model call stores its four billing meters (uncached input, cache write at 1.25x, cache read, output incl. thinking), billing mode and exact USD (`llm_calls`). `GET /shariah/runs/{id}/costs` rolls these up per meter, stage, billing mode, model, PSX sector and stock, with live-price equivalent, batch savings, cache-hit ratio, reuse savings and spend on failed tasks. The main pipeline records the same per-stage meters in `pipeline_runs.usage` / `cost_usd`.

