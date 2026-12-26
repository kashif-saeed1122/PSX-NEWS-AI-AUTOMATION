# Shariah Trader: overall design (2026-12-25)

**Status:** draft, waiting for the owner's approval.

This document covers the whole redesign: what it is for, what has been decided, the chosen approach, the stages and the cleanup. It is the roadmap. **Each stage gets its own short design document, approved by the owner, before any of it is built.** After this document is approved, the next plan covers stage 1 only. Nothing gets deleted until this document is approved.

Points marked *Claude's call* were settled by Claude after a builder review. The owner can overrule any of them.

Sources:
- `docs/redesign/2026-12-25-shariah-trader-requirements.md`: the owner's brief. Its labels (owner's decision / proposal / open) still apply. Where this document settles one of its open questions, this document wins.
- `docs/audit/2026-12-25-system-audit.md`: flaws in the current system, with evidence. Finding IDs like A1 and B3 refer to it.
- `docs/SYSTEM_DESIGN.md` §13: the Shariah engine this builds on.
- Branch `claude-shariah-baseline`, at commit `1c4e9db`.

---

## 1. Intent

The owner wants an AI tool they use every day to analyse **Shariah-compliant PSX stocks only**. For each stock it predicts **where to enter, where to put the stop and what the target is**, or it says "no trade". It works like an experienced trader: market first, then sector, then stock. It uses the latest official prices and the original filings that move a stock. It keeps a journal of its own calls, grades them honestly against the market, and learns from them.

The owner also records **their own decisions** next to the system's calls: what they took, what they skipped, and the prices they actually got. That gives them three track records to compare: the system's, their own, and the free code-only screen.

Why: the current system "is not working well". The audit confirms it. The grading looks ahead (A1), inputs are stale or wrong (B1–B11), there are four AI engines of uneven quality (C1), and the picker is forced to invent picks (B2).

**Who it's for:** the owner alone for now. It is not deployed. It may become a paid product later, so the design keeps that door open cheaply (see §5.2) without building any product features now.

## 2. Decisions made in the brainstorm

The owner made these on 2026-12-25 and 2026-12-26:

| Topic | Decision |
|---|---|
| Users | Personal tool, single user, not deployed. May be sold later. |
| Core output | Per-stock trade plan: entry zone, stop, target(s), how long the call is valid; or "no trade". |
| Trading style | Swing trades of 1–4 weeks. Long-only (short selling is not Shariah-compliant). AVOID means "don't buy"; REDUCE means "sell part of what you hold". |
| Universe | **All of KMI All Share** (297 stocks as of 15 Dec 2026), versioned and approved by the owner as today. Claude recommended a PKR 25m/day liquidity filter (about 73 stocks); the owner chose full coverage. Thin stocks are handled by the rules in §5.6. |
| Intraday | End-of-day only. Intraday alerts may come later as their own small stage. |
| Triggering | The owner starts work locally with dashboard buttons. An automatic schedule is built but switched off. Before analysis starts, the owner sees which data it will use and how old each source is, and is notified when it starts and finishes. |
| Owner's decisions | Recorded next to each call (took / skipped / changed, with a reason) together with the actual fills. |
| Past calls | Can't be edited, and are graded automatically. |
| Product features | Billing, tiers, quotas, payments and Facebook/WhatsApp posting are removed (through git, so they can be restored). |
| Security | Minimal while the tool isn't deployed: no built-in default secrets. The full audit fixes (E1–E6) come back only if it is ever deployed. |
| Approach | The "trading desk" (§4, approach B). |
| Stage order | As in §7. |
| Baseline coverage | From stage 3 the current engine runs on **all 297 stocks** every day the analysis runs. That costs about $4.20 a day; the owner chose it over the 66 KSE-100 Shariah stocks at about $0.93. Its graded record is the baseline the desk must beat. |
| Testing the AI | **The AI is judged only on new data.** It is never re-run on past days, so its track record is its live record. |
| Shortlist and chance % | A shortlist of **up to 10** calls, ranked by expected profit after costs. It is never padded to 10. Each call shows the **chance of hitting the target before the stop**. From stage 3 the chance is a historical figure computed in code from prices since 2021, checked out of sample and shown with its sample size. Stage 6 replaces it with the system's own live hit rates (§5.5). Agreed 2026-12-26, after input from a friend who trades. |
| Choosing stocks | **Every AI run can be limited to stocks the owner chooses**: a number, a sector, a saved list, or hand-picked stocks. That lets the owner test on a few stocks and check the results. The defaults (all 297 for the baseline; the desk's flagged stocks during the trial) are only defaults. See §5.3. |

Defaults Claude proposed and the owner did not object to (all of them configurable):
- Calls ready the same evening, by about 18:00 PKT.
- LLM spend capped at **$5 a day**, with a warning before a run that would go over.
- Risk **1% of capital per trade**, at most **6%** across all open trades, and no position larger than **10% of the stock's average daily traded value**.
- Insider trades read by **Claude Sonnet** instead of OpenAI. FIPI dropped until a reliable source exists.
- Models: per `agents/claude_client.py` and the saved stage map. Opus 5.5 for judgement (market view, analyst, investigator, critic), Sonnet 5.5 for extraction and the weekly review, Haiku 5.5 for tagging. Never send `temperature` or `budget_tokens`.

## 3. Goals, non-goals, anti-goals

**Goals**
1. Every evening, a trade plan or "no trade" for the Shariah universe, built from the latest completed PSX session.
2. Every number comes from code. Every claim cites evidence that exists. A code validator checks this, as the current engine already does.
3. An honest, uneditable track record that compares the system, the owner and the code-only screen against the KMI-30.
4. Changes to prompts, models or weights are adopted only when measured: code changes on past prices, AI changes live on new data (§5.8).
5. A smaller codebase: one engine, one price pipeline, one LLM client.

**Non-goals**
- Conventional (non-Shariah) stocks.
- Placing orders or auto-trading.
- Training or fine-tuning models.
- Intraday trading and intraday data (for now).
- Paid-product features: billing, multi-user admin, public sharing (for now).
- Order-book depth and paid data feeds.

**Anti-goals** (failure even if the code "works")
- Calls that look current but were made on stale data.
- A track record that flatters the system: graded on the move that produced the call, graded without a benchmark, or edited afterwards.
- "Learning" that reacts to noise: lessons from a handful of calls, or weight changes adopted without out-of-sample proof.
- A quota of picks. "No trade" is a normal answer.
- The AI writing a price or percentage that isn't in its evidence.

## 4. Approaches considered

| | A. Analyst on every stock, every day | **B. Trading desk (chosen)** |
|---|---|---|
| Shape | Today's engine, scaled up: one Opus call per stock for all 297, richer evidence, code sizing, a critic on BUY/ACCUMULATE | Code screen and filing triggers flag about 40–60 stocks → one daily market view → Opus analyst on the flagged stocks (batch) → investigator and critic on the about 5–15 candidates → code risk manager |
| Cost per day | About $8–12 (over the $5 cap) | About $2–4 |
| For | Every stock always has a fresh AI view; nothing can be missed by a screen; simplest to build | Top-down like a trader; the AI investigates and gets challenged only where it matters; filing triggers fix audit B3 |
| Against | Most of the AI's effort concludes "no trade" on thin stocks; no investigation | More parts; the screen can miss a stock. This is measured, because the screen's rejected stocks are graded too. Any stock can be analysed on demand |

Dropped:
- **A free-roaming tool-using agent on every stock:** costly and slow, can't really use the batch discount, defeats reuse by `input_hash`, and is hard to validate and reproduce.
- **A cheap-model AI scan of all 297:** a code screen with filing triggers does the same job for free.

Why B: it fits the budget, follows the owner's description of how a trader works, puts the agentic part where it pays off, and stays measurable at every step.

## 5. The target system

### 5.1 Facts it is built on (checked 2026-12-25)

- **Prices:** `stock_prices` holds exactly 200 sessions (2026-02-24 to 2026-12-15), all from the official PSX daily files, all with LDCP. Nothing has been ingested since 15 Dec, so 7 sessions are missing.
- **The PSX archive** (`dps.psx.com.pk/download/mkt_summary/YYYY-MM-DD.Z`) has files back to at least 2018. Files from 2021 onward parse with `scrapers/psx_market_summary.fetch_day`. The 2018 file downloads but parses to 0 rows, so the older layout differs.
- **Index history:** `index_snapshots` holds one day. The daily file has no index rows, so **KMI-30 history needs another source.**
- **Track record:** one complete run (15 Dec, batch, 66 stocks, $0.93), giving 99 verdicts: 0 BUY, 20 ACCUMULATE, 79 HOLD/AVOID. `verdict_outcomes`, `picks` and `posts` are empty, and there are no subscriptions. The database has one user.
- **Original sources:** 0 rows in `nccpl_signals` and `nccpl_insider_transactions`. PSX announcements are scraped (Playwright) only to OCR insider trades. `news_articles` has 182 rows from 3 aggregator feeds.
- **Universe:** KMI All Share has 297 stocks; 290 have recent prices. On 20-session average traded value, 113 trade at least PKR 10m a day, 73 at least 25m and 52 at least 50m.
- **Model knowledge:** Opus 5.5's training data runs to about mid-2026 (June 2026). For days before that, the model may already know what happened next. The AI is judged only on new data anyway (§2).
- **Hosting:** the database is Neon Postgres in the cloud. The GitHub repo `kashif-saeed1122/PSX-NEWS-AI-AUTOMATION` is **public under MIT**.

### 5.2 Two kinds of data

- **Market data** (the same for anyone): prices, indices, filings, news, features, evidence, the market view, the system's calls and their grades.
- **Personal data** (the owner's): decisions on calls, fills, positions, capital and risk settings, notes. **Every personal table has an owner (`user_id`) column from day one,** even though there is one user. It is cheap now and expensive to add later.
- The daily analysis is **one shared run**, not a per-user one. Sizing and portfolio warnings are computed per owner from their settings and positions.

### 5.3 The daily job and run control

One job, with three steps, started three ways. The dashboard button, the CLI and the schedule all call the same code.

1. **Refresh data.** This downloads every missing PSX daily file since the last one, so gaps fill themselves. It also fetches index history and, from stage 4, filings, SBP items and news. Each source writes to an **ingestion ledger**: last attempt, last success, latest data date, row count and error.
2. **Analyse.** The owner first **chooses the stocks**, then sees a **pre-run summary** (sketch below).
   - **Stock choices:** the whole universe; the top N by traded value; one or more sectors; a liquidity bucket; a saved list (Favorites becomes one); or hand-picked symbols. Lists can be saved and named. The same choices apply to every AI step: the current engine, the desk, the trial and shadow tests.
   - **Run type** (*Claude's call*):
     - a **record** run counts in the track record;
     - a **test** run is graded exactly the same way, but kept in its own record. It doesn't feed lessons and isn't blocked by the one-open-call rule (§5.5), so the owner can try any stock at any time.
   - **Speed** (*Claude's call*): small selections (default under 10 stocks) run live and finish in minutes at full price. Larger ones use Message Batches at half price. The summary says which.
   - **Code steps** (features, screen, code-only status) always cover the whole universe, because they cost nothing. Choosing stocks limits only the AI steps, so the screen's misses are still measured (§5.4) (*Claude's call*).
   - **The pre-run summary** shows:
     - the data date and whether it is the latest PSX session;
     - each source's freshness, and what's new since the last run;
     - what won't be included and why;
     - the chosen stocks, the run type, and the estimated cost and time.

   If the latest completed session is missing, the summary shows it in red and the button reads "Analyse anyway". Every call from that run is stamped stale.

   ```
   Analyse ────────────────────────────────────────────────
    Stocks:  ( ) All KMI All Share                 297
             ( ) Top [ 20 ] by traded value
             ( ) Sector   [ Cement, Fertiliser ▾ ]
             ( ) Saved list [ My test 10 ▾ ]
             (•) Pick:  [LUCK] [MEBL] [ENGROH] [ + ]
    Run as:  (•) Test only   ( ) Counts in track record
   ────────────────────────────────────────────────────────
    Data: 24 Dec 2026 (latest session) · prices ✓ · filings ✓ · news 2h old
    3 stocks · live · about $0.10 · about 3 min        [ Analyse ]
   ```
3. **Grade.** This runs after every refresh. Open calls are checked against the new candles (§5.5).

Rules:
- A **PSX trading calendar in PKT** (weekends and PSX holidays) defines "latest completed session". No naive `date.today()` anywhere in the new code (audit B10).
- Calls are stamped with **`data_as_of` (the session date)**, never the wall-clock time (audit B1).
- **Jobs run outside HTTP requests** (audit D3). A run survives closing the browser, can be resumed, and reports progress the page can poll. Only one job runs at a time. The orchestrator notes that Postgres advisory locks misbehave through Neon's pooler, so the lock must survive that (for example a row lock with a heartbeat, or the unpooled URL).
- **Notifications:** in the app, plus a browser notification when the dashboard tab is open, at run start, finish and failure.
- **Schedule:** built and switched off. Whether it runs as GitHub Actions or Windows Task Scheduler is decided when it is switched on (see §10, repo visibility).

### 5.4 The trading desk (stage 5)

```
Universe (KMI All Share, versioned)
  │
  ├─ Code, free: features for every stock → screen (setups) + triggers (new filing,
  │   results, payout or book closure, insider buy, KMI inclusion, unusual volume)
  │   → about 40–60 flagged stocks. Every stock gets a code-only status.
  │
  ├─ Market view: 1 Opus call a day → the main driver, the market mood
  │   (risk-on / neutral / risk-off), a stance per sector. Cited and validated
  │   like the analyst. Fed to every stock as evidence (M items).
  │
  ├─ Analyst: Opus, Message Batches, 1 call per flagged stock. The evidence pack
  │   (today's pattern) plus filings, the market view and relevant lessons
  │   → a trade plan or "no trade". Levels are chosen from code-computed
  │   candidates: supports, resistances, ATR, window high/low.
  │
  ├─ Investigator + critic: Opus, live, only BUY/ACCUMULATE candidates (about 5–15).
  │   A bounded loop (step and token caps) with read-only tools: open a filing,
  │   more candles, compare sector peers, past calls and lessons on the stock.
  │   Every tool result becomes an evidence item with an ID. A critic argues
  │   the strongest case against; the final call must answer it.
  │
  ├─ Risk manager (code): position size from the stop distance and risk per trade,
  │   capped by liquidity; total open risk; sector or driver overlap warnings;
  │   fewer and smaller positions in a risk-off market. Uses the owner's open positions.
  │
  └─ Validator (code) after every AI step; then calls → journal → grading.
```

- **On demand:** any universe stock, or any selection from §5.3, can be sent through analyst, investigator and critic. The owner can also limit the desk's daily run to a selection.
- **Screen misses are measured:** stocks the screen rejected get a code-only signal that is graded like a call (§5.5), so the screen's misses show up in the track record.
- A call contains:
  - the main driver and market mood, plus the sector view;
  - the thesis with the independent signals that agree, and the counter-thesis;
  - base, bull and bear scenarios;
  - the entry zone, how many sessions entry stays valid, the stop, target 1 and target 2;
  - reward:risk, the expiry horizon and confidence;
  - "wrong if…", and event risk inside the horizon (results, MPS, book closure);
  - the size, in shares and PKR.
- The checks the current validator already makes stay, and are extended:
  - cited IDs exist, and every written number is in the pack;
  - stop < entry ≤ entry high < target1 ≤ target2;
  - reward:risk ≥ 1.5;
  - the stop is 0.8–3× ATR away;
  - the target is reachable within the horizon;
  - one repair attempt, then the call is failed.
- **Already gone by then:** `probability.py`'s in-sample "chance %" (audit A4), replaced in stage 3 by the historical chance (§5.5). **Retired with the desk:** the second, competing "best" list (A4). The desk ranks with the stage-3 shortlist rule.

### 5.5 Calls, the journal and grading (stage 3)

**Calls can't be edited.** A call is an append-only record. It holds:
- the symbol, `data_as_of`, the run, model, prompt version and SHA, feature version and `input_hash`;
- signal, entry low and high, entry validity (sessions), stop, target1, target2, horizon (sessions) and confidence;
- the setup and thesis tags, and the cited evidence IDs.

What happens later (stop moved, early exit) is added as **events on the call**. The original fields never change. A database rule blocks updates to them.

**After a call is issued** (*Claude's call*, configurable):
- **One open call per stock** (record runs only; test runs are free of it, §5.3). While a system call on a stock is waiting or open, later record runs don't issue a new call on that stock. That stops near-duplicate calls from inflating the counts and the lesson sample gates. A new call is possible only after the previous one closes.
- **Code checks open calls every day:** stop, targets, entry window and horizon.
- **The AI re-checks the thesis only when new material evidence arrives:** a filing, results, or a move of more than 2× ATR. It can recommend an early exit, which is recorded as an event and fills at the next session's open.
- **Exit rules:**
  - at target 1, half the position closes and the stop moves to the entry price;
  - the other half runs toward target 2, with the stop trailing at 2× ATR below the highest close;
  - a time stop applies at the horizon.

  These implement the brief's §3.3 exits (partial exits, trailing stops, time stops, exit when the thesis breaks).
- **Signals describe the stock, not anyone's holdings.** HOLD, REDUCE and AVOID are the system's view, shared for everyone. The personal layer adds flags for the owner's positions. If the owner holds a stock whose call or review says REDUCE, AVOID or exit, they see a warning.

**Grading rules** for BUY/ACCUMULATE, on official daily candles strictly after `data_as_of`:

| Situation | Result |
|---|---|
| Price doesn't trade in the entry zone within the entry window (default 5 sessions) | **Not triggered.** Recorded; neither a win nor a loss |
| Entry touched, then the stop is hit before target 1 | **Loss** at the stop |
| Entry touched, then target 1 is hit first | Half closes at target 1 and the stop moves to entry. The other half follows the exit rules above. The call's result is the average of the two halves |
| Stop and target both inside the same day's range | **Loss.** Daily candles can't show which came first |
| The session opens below the stop | **Loss at the opening price** |
| Locked at the lower circuit (can't sell) | Exit at the next session's open |
| Early exit after a thesis review | Exit at the next session's open |
| Still open at the horizon | **Timed out** at that session's close |

A call counts as a **win** if its result, after costs, is positive.

- Every result also gets **return minus the KMI-30's return over the same sessions**, after a configurable round-trip cost. The default of 0.5% covers brokerage, exchange and clearing fees and CVT. Capital gains tax is excluded because it depends on the owner.
- **AVOID and REDUCE** are graded on how the stock did against the KMI-30 at 5, 10 and 20 sessions. **HOLD** is recorded with the same numbers but no win/loss.
- **A code-only baseline is graded from stage 3** (*Claude's call*). Its first version is a simple screen built from the existing features (`technical_quality`, trend, ATR-based stop and target), labelled "code baseline v0". Stage 5's screen replaces it and is graded the same way. `backend/screener.py` isn't kept for this: it computes on unadjusted prices (audit B5) and is removed in stage 1.
- **The owner's trades** are graded on their actual fills.
- Grading the current engine's calls starts as soon as stage 3 lands. It runs on all 297 stocks (§2), and its record becomes **the baseline** the desk must beat.

**Chance of hitting the target** (stage 3; the method is *Claude's call*):
- It is computed in code and never asked of the model.
- **The question:** for a BUY/ACCUMULATE call, how often did similar past cases reach target 1 before the stop, within the call's horizon? It uses the same rules as the grading table: entry must trigger, a day touching both stop and target counts as a loss, gaps fill at the open, and the 0.5% cost applies.
- **Similar past cases** come from every universe stock's adjusted daily history since 2021, not one stock's 200 days. They are grouped by:
  - stop distance and target distance, both in ATR multiples;
  - horizon;
  - liquidity bucket;
  - market mood once stage 5 has it.
- **Point in time:** only history before the call's `data_as_of` is used.
- **Out of sample:** groups are built on 2021–2024 and checked on 2025 onward. A group whose checked hit rate misses its stated one by more than a set tolerance, or that has too few cases, shows **"not enough evidence"** instead of a number.
- **Shown with its sample size**, e.g. "52% (from 1,240 similar past cases, 2021–2026)", and labelled historical. It is not a promise. A figure near 90%+ on a swing target should be treated as a warning sign.
- It replaces `probability.py`'s in-sample figure (audit A4) in stage 3.
- **Stage 6:** once the system's own graded calls in a group pass the lesson gate (§5.8), the live hit rate is shown beside the historical one. When the live rate has enough calls, it replaces the historical one.

**The shortlist:**
- At most 10 calls, ranked by **expected profit after costs**: chance × reward − (1 − chance) × risk − cost, in % of entry.
- Only calls with positive expected profit qualify, so fewer than 10 is normal and the list is never padded.
- Calls showing "not enough evidence" are listed after the ranked ones, and are marked.

**The journal** (personal data): per call, the owner's decision (took / skipped / changed) with a reason. Fills: buy and sell date, price and quantity. Positions are derived from the fills.
- **Positions that don't come from a call** (*Claude's call*), such as holdings bought before the system, can be entered too. The owner may give a stop. If they don't, the risk manager counts risk using a suggested stop at 2× ATR below the last close, and flags it.

**Track-record page:** hit rate, average return against the KMI-30, and "not triggered" and "timed out" rates. These are broken down by horizon, setup, sector and **liquidity bucket**, for the system, the owner and the screen. Calibration (stated confidence against the realised hit rate) is shown once samples allow.
- It can be filtered to **one run, a saved list, or record vs test runs**, so the owner can check how a chosen set of stocks did.
- **Run report:** for each run, every stock's call, its evidence, the validator result and the cost. Grades are filled in as later candles arrive. Two runs on the same stocks and days (for example old engine vs desk, or two prompt versions) can be compared side by side.

**Past days** (the owner's decision: the AI works only on new data):
- **The AI is never run on past days.** Its record is built only from live calls made on the latest data. That also removes any doubt about the model already knowing what happened (§5.1).
- **Code parts** (features, screen, risk rules, weights) can be re-run on any past day from 2021. A re-run uses only data known by 18:00 PKT on that session. This is not AI analysis (*Claude's reading of the decision*).
- A live run's **knowledge cutoff** is its start time. Items published after it are invisible to that run.

### 5.6 Thin stocks

- Every universe stock gets data, features and the code-only status every day.
- A position never exceeds 10% of the average daily traded value. If that makes the size trivially small, the call says "too thin to trade at your size".
- Operator warnings: volume spikes with no filing or news, repeated upper locks, a small free float.
- The track record is split by liquidity bucket, so the owner can decide later from evidence whether thin stocks are worth covering.

### 5.7 Original sources (stage 4)

Primary sources come first; news is secondary.

- **PSX company announcements:** financial results, board meetings, payouts and book closures, material information, credit ratings, and insider trades. Insider trades are read by Sonnet, with sanity checks such as quantity × price ≈ value.
- **SBP:** the policy rate and monetary policy statement dates.
- **KMI recompositions:** inclusions and exclusions, with dates. They update the universe, and they are a trigger.
- **News:** kept as secondary evidence. Ticker matching uses word boundaries, company names and aliases (fixing audit B8), with a Haiku relevance tag. Items are deduplicated and linked to the primary filing where one exists.
- Every item stores its source URL, publish time, ingest time, content hash, related tickers and parsed fields. Each document is parsed once.
- **How far back** (*Claude's call*): primary sources (announcements, insider trades, SBP items, KMI recompositions) are backfilled about **12 months** where the archive allows. This is background for the analyst and investigator, such as recent results, payouts and insider trades. It isn't for re-running the AI, which never happens (§5.5). Code re-runs on days before the backfill use prices only and are labelled that way.

Later, and only if the track record shows the current inputs aren't enough: MUFAP flows, MTS (margin financing) data, OGRA/NEPRA, commodities, financial statements and valuation, foreign-flow (FIPI) data. Each new source must earn its place.

### 5.8 Learning loop (stage 6)

- **Weekly review** (Sonnet) of the graded calls. What worked, what failed, which evidence types predicted outcomes, which setups keep failing.
- **Lessons** are stored with their scope (stock, sector, setup, regime), the calls they came from, the statistic and the sample size. A lesson is used only after a minimum sample: by default at least 20 graded calls across at least 8 different weeks, because calls on the same day move together. Lessons expire after 90 days unless they are re-validated.
- **Relevant lessons** are fed into the analyst's evidence as items with IDs.
- **Calibration:** stated confidence is mapped to realised hit rates and shown on calls once samples allow. The system's live hit rates join, then replace, the historical chance % from stage 3 (§5.5).
- **Measuring changes** (*Claude's call*). The AI is never re-run on past days, so:
  - code weights (screen and ranking) may be tuned from outcomes, but are adopted only after a code re-run of past days shows an out-of-sample improvement;
  - a prompt or model change first runs **in shadow** (a test run, §5.3) beside the current version, on new data, on stocks the owner chooses, within the daily cap. It is adopted only when its graded calls beat the current version's on the same stocks and days.
- **The owner can see every change in behaviour** in a change log.

## 6. Constraints

- Build on the Shariah engine's pattern:
  - an evidence pack with IDs;
  - numbers computed in code;
  - the validator with one repair attempt;
  - durable `analysis_runs` and `analysis_tasks`, reuse by `input_hash`, and Message Batches;
  - per-call cost meters in `llm_calls`.
- All LLM calls go through `agents/claude_client.py`.
- Postgres on Neon, with linear Alembic migrations. Parameterised SQL.
- The code runs on the owner's Windows machine. The schedule may run on GitHub Actions.
- PSX realities:
  - a ±7.5% circuit breaker;
  - T+2 settlement;
  - ex-dates and LDCP-based back-adjustment for bonus, rights and splits (`features.adjust_corporate_actions`; check it against real announcements);
  - thin liquidity;
  - rollover-week swings.
- LLM spend: $5 a day by default. From stage 3 the baseline takes about $4.20 of it. That leaves about $0.80 for stage 4's reading of filings and news, and stage 4's design checks that it fits. For the desk's trial, see stage 5 in §7.
- **Storage** (*Claude's call*):
  - The database was 52 MB on 2026-12-25; `stock_prices` was 39 MB for 213k rows.
  - Price history from 2021 for equities only (no futures or debt) is roughly 720k rows, about 130 MB.
  - Code re-runs keep their results, not their evidence packs, which can be rebuilt from point-in-time data.
  - Database size appears in the data-status panel, and the Neon plan's limit is checked in stage 2.

## 7. Stages

Each stage gets its own design (short for small stages), the owner's approval, a plan, the build, and verification. **Each stage deletes the code it makes unused;** stage 7 sweeps up whatever is left.

| # | Stage | Scope | Done when |
|---|---|---|---|
| 1 | **Clean slate** | Tier-1 cleanup. Removal of the Tier-2 parts already retired by decision (§8). Remove the default secret and admin password fallbacks. Code only; no database tables dropped. | The removed code is gone in reviewed commits. The app refuses to start without `JWT_SECRET` and the admin password. Remaining tests pass. The Shariah page works end to end, checked with a one-stock run. |
| 2 | **Fresh prices and run control** | Switch the universe rule from KSE100 ∩ KMIALLSHR (`agents/shariah/universe.py`) to all of KMI All Share, for data, features and code-only status. PKT trading calendar with PSX holidays. Price history from 2021 to the latest session for all equities (2018–2020 if the old layout is easy to parse). KMI-30 and other index history (§10). Ingestion ledger and data-status panel. Refresh and Analyse buttons with the stock picker, saved lists and the pre-run summary. Stale-data gate. Notifications. Jobs outside HTTP with one lock. Schedule built and off. Every page moves to canonical candles; the yfinance path is removed. History check for audit B11. | The refresh button fills every missing session. The panel shows each source's freshness. A stale run is flagged. A run on 3 hand-picked stocks analyses only those, and its actual cost is close to the estimate. The same stock shows the same price and indicators on every page. The current engine runs on the new pipeline. |
| 3 | **Honest track record** | Uneditable call records with numeric levels, call events, one open call per stock, exit rules. Grading engine per §5.5, with tests for each rule. KMI-30 comparison and costs. Journal (decisions, fills, positions, including positions that don't come from a call). Record and test runs. Track-record page with filters by run, saved list and run type. Run report. Code baseline v0. Historical chance % (replaces `probability.py`) and the up-to-10 shortlist ranked by expected profit (§5.5). Re-running past days for code parts. Daily grading of the current engine and the code baseline starts. | Every call is graded only on later candles; tests cover every row of the grading table and the exit rules. The owner can record a decision, fills and an outside position. The page shows the system, owner and code-baseline records by horizon, sector and liquidity bucket. A test run on chosen stocks is graded and shown apart from the record. A past day can be re-run for code parts. Every BUY/ACCUMULATE call shows a chance % with its sample size (or "not enough evidence"), built only from data before `data_as_of`, and the out-of-sample check is visible. The shortlist holds at most 10 calls with positive expected profit. |
| 4 | **Original sources** | PSX announcements (including insider trades via Sonnet), SBP rate and MPS dates, KMI recompositions, news ticker matching. Each with ledger entries and point-in-time stamps. | Each source appears in the ledger and the pre-run summary. Items carry publish and ingest times. Ticker matching passes tests for POL/"policy", UBL/"public" and ISL/"Islamabad". New items appear as evidence in the current engine. |
| 5 | **Trading desk** | §5.4: screen and triggers, market view, analyst v2, investigator and critic, risk manager, validator updates, on-demand analysis. A live trial against the current engine. Retire the duplicate ranking. *Claude's call:* by default, during the trial the current engine runs only on the stocks the desk analyses that day. The owner can instead pick the trial stocks. That keeps both within the $5 cap; keeping it on all 297 would need about $6–8 a day. | Calls meet the brief's §3 acceptance criteria. Cost stays within the cap. Desk and current engine run side by side on new data, on the same stocks and days, for at least 8 weeks. The owner then decides adoption with the numbers in front of them. |
| 6 | **Learning loop** | §5.8. | Lessons show their source calls and sample sizes. Calibration is shown. Live hit rates appear beside the historical chance % and replace it once samples allow. Code weight changes are adopted only with re-run proof; prompt and model changes only after a shadow run on new data. The change log lists every behaviour change. |
| 7 | **Dashboard reshape and final cleanup** | Sidebar around the Shariah workflow (data → analysis → calls → journal → track record). Remove whatever is still unused. Drop retired tables after exporting anything non-empty. | No dead pages or endpoints. Retired tables dropped by migration. Docs updated (`SYSTEM_DESIGN.md`, README). |

Why this order:
- Cleanup first, so the redesign builds on a smaller codebase.
- Prices and the calendar next, because everything depends on them.
- The track record third, so the clock starts early and the current engine becomes the baseline. The AI's record is built only from live calls, so every week counts.
- Sources before the desk, because the desk's triggers need filings.
- Learning only once there are graded calls to learn from.

## 8. Cleanup tiers

**Nothing is deleted until this document is approved.** Deletions go through git on the working branch, in reviewed commits, with tests passing after each. The owner's untracked files are moved, never deleted.

### Tier 1: stage 1
- `machine_learning_iqra,zooha.pptx` (untracked, the owner's): **move** it out of the repo to a folder the owner names.
- `__pycache__/` and `.pytest_cache/`.
- Stale "CrewAI" text: `agents/__init__.py`, `run_analysis.py` banners (the file itself goes in Tier 2), `agents/skills/tools.py`, and comments in `backend/main.py`.
- Check `_split_news` in `backend/main.py`; remove it if it's unused.
- `.env.bak` and `.env_dev.env` (local, gitignored): the owner decides.
- Already done: `_file_meta`, `NCCPL_DATA_DIR` and `POSTS_DIR` were removed in `1c4e9db`.

### Tier 2a: retired by decision, removed in stage 1 (code only)
- **Conventional funnel:**
  - `agents/crew.py`, `agents/config/agents.yaml`, `agents/config/tasks.yaml`, `run_analysis.py`;
  - prompts `triage_scout.md`, `stock_picker.md`, `content_writer.md`;
  - `agents/skills/prefilter.py`, `tools.py`, `learning.py`;
  - `tests/test_crew_plumbing.py`;
  - endpoints `/pipeline/run`, `/pipeline/status`, `/analysis/custom`, `/data/report`, `/data/reports/history`, `/runs/selected*`;
  - `ReportPage.jsx`, `PipelinePage.jsx`.
- **No-LLM screener:** `backend/screener.py`, `/best-picks`, `BestPicksPage.jsx`, `/admin/users/{id}/best-picks`. Stage 5's code screen replaces it, built on the canonical features.
- **Separate deep-dive engine** (unchecked, audit C1): `/stocks/analyze`, `/stocks/analyze/batch`, `StockDeepDivePage.jsx`. *Claude's call:* until stage 5's on-demand button exists, a single stock can be analysed with the Shariah engine (`create_run(symbols=[…])`).
- **Billing and tiers:**
  - `/subscriptions/*`, `/payments/*`, `/admin/users/{id}/tier`;
  - quotas and usage counters;
  - `PricingPage.jsx`, `PaywallStub.jsx`, and the tier and payment parts of `AdminPage.jsx`;
  - `require_tier` becomes "logged in" (it is used 9 times in `backend/main.py` and 9 in `backend/routers/shariah.py`).
- **Social posting:** `senders/fb_poster.py`, `senders/whatsapp_sender.py`, `/posts/generate`, `/data/posts`, `PostsPage.jsx`, `PostsViewer.jsx`.
- **Per-user LLM overrides:** `/admin/users/{id}/llm` (the stage map in `app_settings.llm_stages` stays).
- Before deleting each file, check nothing kept imports it. In particular, check what the Shariah engine uses from `agents/skills/technicals.py`, `data_loaders.py`, `agents/schemas.py`, `db/reads.py`, `backend/llm.py` and `agents/prompts/news_analyst.md`.

### Tier 2b: removed in the stage that replaces them
- `backend/stock_data.py`'s yfinance path and `scrapers/price_history.py`: stage 2 (canonical candles).
- `backend/llm.py`: when nothing uses it any more, stage 1 or stage 5.
- `agents/shariah/probability.py` chance %: stage 5.
- `agents/skills/technicals.py` and `news_analyst.md`: when nothing uses them.

### Tier 2c: database tables, stage 7
- `trading_reports`, `picks`, `pick_outcomes`, `posts`, `subscriptions`, `payments`, `usage_counters`, `selected_runs`, `stock_run_configs`. Dropped by migration after exporting anything non-empty (`picks`, `posts` and `subscriptions` were empty on 2026-12-25).

### Tier 3: keep and build on
- `agents/shariah/*`, `agents/claude_client.py`, `agents/prompts/shariah_stock_analyst.md`.
- `scrapers/psx_market_summary.py`, `psx_screener.py`, `price_backfill.py`.
- `db/*`, `alembic/*`, the remaining tests.
- Data pages, reshaped in stage 7: Shariah, Live Market, PSX Universe, News, Insider Wire (NCCPL), Favorites.
- `users` and auth (single login), `app_settings`.
- The `.claude/skills/neon` skill and the Neon config.

## 9. Risks

| Risk | Handling |
|---|---|
| Judging the AI only on live calls means months pass before its record means much | The clock starts at stage 3. The baseline covers all 297 stocks, so its record fills quickly. HOLD/AVOID and screen signals are graded too. Code parts are tested on past prices from 2021 |
| The chance % is read as a promise, or an all-stocks figure doesn't fit one stock | Labelled historical, shown with its sample size, and checked out of sample. Groups are split by liquidity and later by market mood. Weak groups show "not enough evidence". Stage 6 replaces it with the system's own live record |
| The baseline leaves only about $0.80 a day for other AI work | Stage 4's design checks the cost of reading filings and news. The meter warns before any run that would go over the cap |
| Small samples make the track record and lessons noisy | Sample-size gates counted in weeks, not calls. HOLD/AVOID and screen signals are graded too, for more data. Expect months before lessons qualify |
| Code re-runs use today's KMI membership (survivorship bias) | Stage 2/3 looks for historical membership (recomposition notices). If none is found, code re-runs are labelled as using current membership |
| No source for KMI-30 history | Stage 2 finds one (PSX portal index history). Fallback: an equal-weight index of the current KMI-30 members, clearly labelled as a proxy |
| PSX or NCCPL pages change or block scrapers | The ledger shows failures at once. The official daily files are the core and have years of archive |
| Announcements need Playwright | Look for the portal's underlying data endpoint first; keep Playwright as a fallback |
| LDCP back-adjustment is wrong on some events | Check against real bonus and rights announcements in stage 2 |
| The public repo exposes trading logic and job logs | The owner decides on making it private before the new prompts and trading logic go in (§10) |
| Selling calls later may need SECP research-analyst registration | Check before charging. Out of scope now |

## 10. Open items (decided in the stage named)

- **Repo visibility** (owner, before stage 5 at the latest; before switching on GitHub Actions): public or private.
- **Stage-1 inputs** (owner, stage 1 design): where to move `machine_learning_iqra,zooha.pptx`; whether to keep `.env.bak` and `.env_dev.env`.
- **Deployment configs** (owner, stage 1): `worker/`, `wrangler.jsonc`, root `package.json`/lockfile, `render.yaml`, `Dockerfile`. Keep for a possible future deploy, or remove. If they go, the root `package.json` must stay: it now also holds the uncommitted `@neon/config` and `@neon/env` dependencies for the Neon config, which is kept.
- **Where the schedule runs** (when it's switched on): GitHub Actions or Windows Task Scheduler.
- **KMI-30 history source** (stage 2): to be found.
- **Capital figure** (owner, stage 5): entered in settings; sizing shows percentages until then.

## 11. Left to the builder

These are settled in each stage's design or plan, not here:
- table and column design;
- the job runner's mechanics;
- exact screen setups and trigger thresholds;
- the chance-% group boundaries, minimum cases per group and the out-of-sample tolerance;
- tool definitions for the investigator;
- step and token caps;
- prompt wording and versions;
- page layouts (the owner sees mockups before UI-heavy stages);
- how the 2018–2020 archive layout is parsed;
- default numbers marked configurable above.
