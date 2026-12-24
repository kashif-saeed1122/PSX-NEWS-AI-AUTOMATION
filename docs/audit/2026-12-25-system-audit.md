# PSX AI system audit (2026-12-25)

This is a read-only audit of the system as it stood in the working tree on 2026-12-25, including the uncommitted Claude and Shariah work. It is the starting point for the redesign brainstorm. The three reviews covered:

- the AI engine
- the data and storage layer
- the API, frontend and deployment

The test suite passes (49 of 49). The problems are not crashes. They are about whether the analysis is correct, whether anyone can trust it, and whether it runs at all in production.

Findings marked **[checked]** were confirmed by hand against the code after the review. The rest come from the reviewers' file:line evidence and have not been re-checked one by one.

---

## The short version

1. **Nobody can tell whether the AI is any good.** Picks are graded wrongly, sometimes on the same price move that produced them. The "learning loop" feeds that noise back into the prompt. Nothing compares the LLM against the free deterministic screen.
2. **The AI gets bad inputs and is forced to make things up.** Prices can be stale with no warning. The main pipeline uses unadjusted prices and a wrong golden-cross formula. News is matched to stocks by substring. Insider and foreign-flow signals are mostly dead. The picker must output exactly 40 picks even when the data supports fewer.
3. **There are four AI engines, not one.** Only the Shariah engine has evidence citations and a validator. The others run unchecked.
4. **Production probably doesn't work.** The deployed code (git HEAD) has no working price feed, the deploy configs don't pass `ANTHROPIC_API_KEY`, and no scheduled job ever runs.
5. **Security and billing problems.** Auth falls back to a default secret, plans never expire, payments can be confirmed as the wrong tier, and any PRO user can post to the company Facebook and WhatsApp.

---

## A. The AI's track record is not trustworthy

**A1. Critical: pick grading looks ahead and ignores what was predicted.** [checked]
- `db/repository.py:492-533` (`update_pick_outcomes`) grades every ungraded pick on whatever latest `CHANGE (%)` it is handed. It never checks that the price session is after the report date.
- A re-run on the same day, a weekend run or a failed fetch therefore grades a pick on the move that produced it. Tier 0 already rewards stocks that are up today (`agents/skills/technicals.py:89`), so this inflates accuracy.
- The test is "next session ±1.5%" whatever the pick's holding period. `hit_target` and `hit_stop_loss` are hard-coded `False`.
- Entry, target, stop and holding period are stored as free-text strings (`agents/schemas.py:102-125`, `db/models.py:279-285`), so the real prediction cannot be graded.
- Shariah verdicts are never graded: nothing writes `verdict_outcomes`.

**A2. High: the "learning loop" is noise.** [checked: ordering]
- `agents/skills/learning.py:43-93` has no benchmark, so BUYs look right whenever the KSE-100 rose.
- Sector win rates are shown after as few as 3 calls. Same-day picks are correlated, so the real sample size is about the number of sessions, not the number of picks.
- Ordering bug: the learning context is built in `prepare()` (`agents/crew.py:412`), before grading runs (`crew.py:705`), so the latest results never reach the prompt.
- User-steered custom runs are mixed into the same record.

**A3. High: nothing shows the LLM beats the free screen.**
- There is no backtest or replay harness.
- The Tier-0 pool, the triage survivors and the no-LLM screener (`backend/screener.py`) are never saved or graded.
- There are no tests for `score_universe`, `compute_signals`, `update_pick_outcomes` or `build_learning_context`.

**A4. Medium: "chance %" in the Shariah engine is in-sample.** `agents/shariah/probability.py` bootstraps the same ≤200 sessions it describes, with overlapping windows, no trading costs and no out-of-sample check. `top_picks` (`orchestrator.py:834`) and the run ranking use different formulas, so a single run has two different "best" lists.

## B. Bad inputs and forced outputs

**B1. Critical: nothing stops analysis on stale data.**
- `safe()` swallows errors (`db/repository.py:563-573`), and the pipeline always reports "All data saved" (`backend/main.py:1247`).
- `psx_portal_dict` takes each symbol's latest row whatever its date (`db/reads.py:65-71`) and hard-codes `errors: []`.
- Reports are stamped with `datetime.now()`, not the trading day. A dead feed therefore produces picks and auto-posts that look current.

**B2. High: the picker is forced to invent picks.** [checked]
- `agents/prompts/stock_picker.md:8,137,142` says "exactly 10 BUY + 10 AVOID" per portfolio and "You must fill all 40 picks".
- Supply is about 20 bullish and at most 10 bearish rows, with no Shariah reserve on the bearish side. So some picks must be names with no data row, which breaks the prompt's own rule against stating numbers that are not on the row.
- No validator checks that symbols came from the shortlist, that stop < entry < target, or that prices match.

**B3. High: Tier 0 is a one-day momentum filter.** `_setup_score` (`technicals.py:68-142`) uses only today's change, volume, moving averages and RSI. Insider tags are attached after the cut (`crew.py:407-408`) and news first appears at triage, so a director buy or results on a flat stock can never reach the LLM.

**B4. Medium: the golden/death-cross formula is wrong.** [checked] `scrapers/price_history.py:173-178` labels GOLDEN_CROSS when price > SMA20 and the previous SMA5 ≤ SMA20. It never checks that SMA5 is now above SMA20. DEATH_CROSS fires on every pullback in an uptrend. It is the largest single score term (±3, `technicals.py:106-111`).

**B5. High: three price pipelines and three indicator libraries.**
- The main pipeline and the screener compute on unadjusted closes (`db/reads.py:702-721`), so a bonus ex-date looks like a crash.
- Only the Shariah engine back-adjusts (`agents/shariah/features.py`).
- `/stocks/analyze` uses yfinance plus pandas-ta.
- RSI is a simple average in one place and Wilder's in another, so the same stock shows a different RSI and trend on different pages.

**B6. High: yfinance dates are shifted a day early.** [checked] `backend/stock_data.py:148` converts the PKT-midnight index to UTC before formatting the date (line 155), which gives the previous day. `_inject_today` then appends a session yfinance already had. This may explain part of the "yfinance lags a day" belief.

**B7. High: insider and foreign-flow signals are mostly dead or wrong.**
- FIPI is a hard-coded "Cloudflare blocked" stub (`scrapers/nccpl_scraper.py:470-496`) but is still weighted in the screener.
- Insider strength only reaches HIGH via OCR, which needs `OPENAI_API_KEY` (gpt-4.1-mini, mislabelled "gpt-4o-vision"). Otherwise it defaults to MEDIUM, so none of the picker's insider rules can fire.
- `doc_id` hashes the scrape date (`repository.py:268`), so every refresh re-inserts the window. Reads have no age cutoff, and the oldest row wins with BUY beating SELL (`technicals.py:290-309`).
- The pipeline never fetches insider data itself.

**B8. Medium: news is weak evidence.**
- `news_for_symbol` matches by substring (`db/reads.py:354-356`) [checked]: POL matches "policy", UBL "public", ISL "Islamabad".
- Undated articles always count as recent.
- The News Analyst gets up to 400 rows in one call, and its `article_refs` are never saved or checked.
- Shariah news weighting matches impact scores by exact model-written headline, which probably misses often.

**B9. High: all-or-nothing writes fail silently on foreign keys.** If the screener is down, a single new symbol (an IPO) fails the whole day's `upsert_stock_prices`, and `safe()` hides it. `save_nccpl_signals` has no known-symbol filter either.

**B10. Medium: no timezone or trading calendar.** Naive `date.today()` is used everywhere and the container runs in UTC. Weekend runs create fake index sessions. `busday_count` ignores PSX holidays, so Eid weeks are flagged STALE. `fetch_day` treats a 403 block as a holiday.

**B11. Medium: possibly corrupted history.** Old market-watch scrapes stored the live intraday price as the close, migration a6b7 labelled them all `source='psx'`, and the backfill skips those days. This needs a SQL check; if it is confirmed, re-ingest history from the official `.Z` files.

## C. Four engines, no single design

**C1. High: four single-stock engines and two LLM wrappers.**
- The engines are the main funnel (`agents/crew.py`), the Shariah engine (`agents/shariah/`), `/stocks/analyze`, and selected runs (`backend/main.py:1576, 1942`).
- The last two use `backend/llm.py complete_json`, which scrapes JSON out of free text: no schema, no caching, no cost tracking, no validator.
- Only the Shariah engine has evidence IDs and a validator.

**C2. Medium: model routing doesn't match the agreed stage map.** Only 5 of the 11 stages in `STAGE_DEFAULTS` are used. Deep dive, selected runs and `/posts/generate` fall back to the admin default, Opus at high effort with a 16k floor, so a social post runs on Opus. `custom_analysis` resolves a model and then ignores it.

**C3. Medium: no checkpointing in the main pipeline.** Picker, writer and save are one stage (`crew.py:669-715`). If the writer fails, a valid Opus report is thrown away.

**C4. Low: prompt caching does nothing in the main pipeline.** The system prompts are under the 512-token minimum, and the long instructions sit in the uncached user message.

**C5. Low: the content writer has an LLM retype every price.** That's 32k tokens of Sonnet for templating work, with no check against the report.

## D. Reliability and operations

**D1. High: production probably runs no AI and no price feed.** [checked: env]
- `worker/index.js` and `render.yaml` pass `OPENAI_API_KEY` but not `ANTHROPIC_API_KEY`, and Anthropic is now the default provider.
- At git HEAD, the only price source is `/market-watch`, which returns 404. The fix is uncommitted, and `render.yaml` has `autoDeploy: true`.

**D2. Medium: nothing runs on a schedule.** There is no cron in wrangler, render or GitHub Actions, so `run_analysis.py` never runs in production and picks are only graded when someone clicks Run. `feedparser.parse` has no timeout, and there are no retries or backoff anywhere.

**D3. High: heavy AI work runs inside HTTP requests.**
- Selected runs make 20 parallel LLM calls, batch analyze makes 15, and custom analysis runs the full funnel synchronously.
- Quota is charged before the work starts.
- The SSE pipeline only advances while a browser is reading it. A disconnect cancels the later stages but leaves the worker thread running.

**D4. High: synchronous DB calls inside async handlers** (`main.py:1392-1398, 779-891, 1979-1983, 1832-1842`), with `--workers 1`. One slow query stalls every user.

**D5. High: the pipeline lock is a bare global bool.** It is checked and set in different event-loop ticks. The cron entry and custom analysis never take it.

**D6. Medium: fragile in-process state.** `importlib.reload` happens inside handlers. `stock_data._cache` has no eviction and is keyed on user input. Shariah runs and watchers are daemon threads that Cloudflare's `sleepAfter: 20m` kills.

## E. Security and billing

**E1. Critical: auth falls back to known secrets.** [checked] `backend/auth.py:31` falls back to `"psx-dashboard-secret-2025"` and `:35` to `admin123`. `/pipeline/run` trusts the token's `tier` claim and skips quota for unknown users, so a forged token gets unlimited Opus runs and auto-posts.

**E2. Critical: plans never expire.** [checked] `expires_at` is only displayed and sorted, never enforced, so a 7-day trial is permanent PRO. Signup has no email verification or rate limit.

**E3. High: payments are confirmed as the wrong tier.** The `Payment` row stores only the amount, and the admin UI guesses the tier from it (`AdminPage.jsx:7-14`). Basic for 3 months becomes PRO for 1 month.

**E4. High: users can write to shared content.** Any PRO user can publish into the global `posts` table, and a PRO user's `mode=full` run auto-posts to the company Facebook and WhatsApp. Shariah run lists show other users' emails and costs. Any PRO user can resume any run.

**E5. High (conditional): admin takeover.** `ensure_admin_user` matches `email == ADMIN_USER OR name == ADMIN_USER` with `.first()` (`auth.py:178-187`), and anyone can sign up with the name "admin".

**E6. Medium:**
- The JWT is in the SSE query string, so it ends up in logs.
- There is no rate limiting on login or signup.
- Quota counters are not atomic.
- Any free user can trigger Playwright and OCR scrapes without limit.

**E7. Fixed in this session (uncommitted):**
- `.gitignore` now ignores `.env.*` and `.env_*`.
- `.dockerignore` now excludes `.env_*`, `.mcp.json` and `.claude/`. Before this, `.env_dev.env` was baked into the Docker image.

## F. Engineering health

- **Tests:** all 49 cover `agents/` and `scrapers/`. Auth, tier gates, payments, quotas, SSE and admin have no tests, and there is no CI.
- **Builds:** every dependency is `>=` with no lockfile, so builds are not reproducible.
- **Uncommitted work:** the whole Claude migration, the Shariah engine and three migrations are uncommitted. Commit them before any redesign so nothing is lost.
- **Docs drift:** `SYSTEM_DESIGN.md` still says GPT-4o and CrewAI, and says there are no tests. The customer-facing tier copy sells "GPT-4o" and a "4-agent desk". `.env.example` uses `JWT_SECRET_KEY` while the deploy configs use `JWT_SECRET`.
- **Size:** `backend/main.py` is 2,191 lines and holds route handlers, inline prompts, scraping and LLM calls. There is no frontend router and no `/api` prefix.

---

## What to keep

- **The Shariah engine's pattern:** evidence packs with an ID on every fact, a code validator with one repair attempt, numbers computed in code and never by the model, and data-quality confidence caps. It should become the one engine.
- **Durable run state:** resumable per-stock tasks, reuse by `input_hash`, Message Batches mode, and watchers that re-attach after a restart.
- **`agents/claude_client.py`:** one client, the stage map with admin override, schema-validated outputs, refusal and truncation handling, and per-call cost meters.
- **Official PSX market-summary files** as the price source, plus `source` precedence (psx over yfinance) and idempotent upserts on natural keys.
- **Corporate-action back-adjustment via LDCP**, once it is checked against real announcements.
- **News time-decay by event type and the "priced-in" check**, as concepts.
- **Versioned, immutable Shariah universes.**
- **Parameterized SQL everywhere, bcrypt, a linear Alembic chain with one head, and pure unit-tested feature functions.**

## Questions only the owner can answer

These change what the redesign looks like.

1. **Purpose:** signals for yourself, a paid subscriber product, or both?
2. **Trading style:** next-day, 1 to 4 week swing, or long-term? Long-only? This defines both the features and how picks are graded.
3. **What "not working well" means:** bad picks, crashes, cost, slowness, or inconsistent numbers between pages?
4. **Is 40 picks a day a real requirement,** or can the system output only as many as the evidence supports?
5. **Budget and deadline:** daily LLM budget, and whether the report must be ready before the 9:30 PKT open.
6. **Where production runs:** Cloudflare or Render, and are `JWT_SECRET`, `ADMIN_PASSWORD` and `ANTHROPIC_API_KEY` set there?
7. **Data history:** how much is in `stock_prices`, and was any of it scraped during market hours? This decides whether a backtest is possible and whether to re-ingest.
8. **Insider and foreign flows:** keep insider OCR (and on which model), and pay for or drop the FIPI feed?
9. **Shared output:** should the daily brief and posts be admin-curated shared output, with PRO users getting private runs only?

## Redesign directions the audit points to

These are inputs for the brainstorm, not decisions.

- **One analysis engine** built on the Shariah pattern (evidence pack → per-stock Claude call → validator → deterministic ranker), used for both the conventional and Shariah universes and for on-demand deep dives.
- **An honest evaluation layer first:** numeric predictions, grading at fixed horizons strictly after the data date, a KSE-100 benchmark, the free screen and every tier saved as baselines, and a point-in-time replay harness. Every other change should be measured with it.
- **One canonical data layer:** a PKT trading calendar, adjusted candles from the official files, one feature library, a per-source ingestion ledger, and a hard freshness gate before analysis and publishing.
- **Catalyst-aware candidate selection,** so news and insider events can put a stock into the pool, not just one-day momentum.
- **Jobs out of HTTP:** a scheduled end-of-day job (about 16:30 PKT), a durable job queue with progress events, and a Postgres advisory lock.
- **Security and billing basics before the next deploy:** refuse to boot without secrets, enforce expiry, store payment orders, and separate admin-curated output from user runs.
