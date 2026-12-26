# Stage 1: clean slate, short design (2026-12-26)

**Status:** approved by the owner on 2026-12-26.

**Parent:** `docs/superpowers/specs/2026-12-25-shariah-trader-design.md`. This is stage 1 of §7 there; §8 lists the cleanup tiers. Points marked *Claude's call* were proposed by Claude and approved with this design.

## Intent

Shrink the codebase to what the Shariah redesign builds on, before anything new is built. That means removing the code the owner's decisions retired, plus the built-in default secrets. It's code only: no database tables are touched.

## Approach

There is one sensible way: delete through git, in small reviewed commits, one area per commit, with the remaining tests passing after each.

*Claude's call:* the work happens on a new branch, `stage-1-clean-slate`, made from `claude-shariah-baseline`, and is merged back once the owner is satisfied. A stage branch is easy to throw away.

A single big-bang deletion commit was rejected. It would be hard to review and hard to bisect if something kept breaks.

## Removed

- **Conventional funnel:**
  - `agents/crew.py`, `agents/config/agents.yaml`, `agents/config/tasks.yaml` and `run_analysis.py`;
  - the prompts `triage_scout.md`, `stock_picker.md`, `content_writer.md` and `news_analyst.md`;
  - `agents/skills/prefilter.py`, `tools.py` and `learning.py`;
  - `tests/test_crew_plumbing.py`;
  - the endpoints `/pipeline/run`, `/pipeline/status`, `/analysis/custom`, `/data/report`, `/data/reports/history` and `/runs/selected*`;
  - `ReportPage.jsx` and `PipelinePage.jsx`.
- **No-LLM screener:** `backend/screener.py`, `/best-picks`, `/admin/users/{id}/best-picks` and `BestPicksPage.jsx`.
- **Separate deep-dive engine:** `/stocks/analyze`, `/stocks/analyze/batch` and `StockDeepDivePage.jsx`. A single stock can still be analysed with the Shariah engine through `create_run(symbols=[…])`.
- **Billing and tiers:**
  - `/subscriptions/*`, `/payments/*` and `/admin/users/{id}/tier`;
  - quotas and usage counters, including `llm.enforce_and_count` in `backend/routers/shariah.py`;
  - `PricingPage.jsx`, `PaywallStub.jsx`, and the tier and payment parts of `AdminPage.jsx`.

  `require_tier` becomes "logged in". Login and the single admin stay.
- **Social posting:** `senders/fb_poster.py`, `senders/whatsapp_sender.py`, `/posts/generate`, `/data/posts`, `PostsPage.jsx` and `PostsViewer.jsx`.
- **Per-user LLM overrides:** `/admin/users/{id}/llm`. The stage map in `app_settings.llm_stages` stays.
- **Helpers only the removed parts use** (checked 2026-12-26): `agents/skills/technicals.py`, `agents/skills/data_loaders.py`, `agents/schemas.py`, and the `news_analyst` entry in `agents/claude_client.py`'s stage map.
- **`backend/llm.py`:** remove whatever only quotas and the funnel used. If nothing is left in use, remove the file.
- **Tier 1:**
  - `__pycache__/` and `.pytest_cache/`;
  - stale "CrewAI" text in `agents/__init__.py`, `agents/skills/tools.py` (deleted anyway) and comments in `backend/main.py`;
  - `_split_news` in `backend/main.py`, if it is unused.
- **Deployment configs:** `worker/`, `wrangler.jsonc`, `render.yaml` and `Dockerfile`. They deploy the old system (CrewAI, OpenAI, a single-process lock), so any future deploy needs new ones. Git keeps them.

## Security

`backend/auth.py` loses its fallbacks: the default JWT secret `"psx-dashboard-secret-2025"` and the default admin password `"admin123"`. The app refuses to start unless `ADMIN_PASSWORD` and either `JWT_SECRET_KEY` or `JWT_SECRET` are set. `ADMIN_USERNAME` may keep defaulting to `admin`. The owner's `.env` already sets all of these. Tests set their own values.

## The owner's items (decided)

- **`machine_learning_iqra,zooha.pptx`:** moved, not deleted, to `E:\PSX-NEWS-AI-AUTOMATION-files\`, outside the repo.
- **`.env.bak` and `.env_dev.env`:** left untouched. Git ignores both.
  - `.env.bak` is an older copy of `.env`.
  - `.env_dev.env` holds keys only for removed features: Facebook, Twilio/Meta WhatsApp, JazzCash/Easypaisa and bank details. The owner was advised to revoke those tokens if posting is gone for good.
- **Root `package.json`:** kept, trimmed to `@neon/config` and `@neon/env`, without `wrangler`, `@cloudflare/containers` or the deploy scripts. It is committed together with a regenerated lockfile. That also commits the owner's pending Neon dependency change.

## Not touched

- `backend/stock_data.py`'s yfinance path, `scrapers/price_history.py` and `scrapers/fetch_and_save.py` (stage 2). `db/reads.py` still imports `price_history`.
- `agents/shariah/probability.py` (stage 5).
- Every database table and migration (stage 7).
- The owner's untracked files: `neon.ts`, `.mcp.json` and `skills-lock.json`.
- Kept per §8 Tier 3: `agents/shariah/*`, `agents/claude_client.py`, `db/*` (including `db/reads.py`, which the Shariah orchestrator uses), `scrapers/psx_market_summary.py`, `psx_screener.py`, `price_backfill.py`, and the data pages.

## Done when

- The removed code is gone, in reviewed commits on `stage-1-clean-slate`.
- No kept file imports a removed one: a full import check of `backend.main` and `agents.shariah` passes, and the frontend builds.
- The app refuses to start without the secrets, and starts with the owner's `.env`.
- The remaining tests pass.
- The Shariah page works end to end, checked with a live run on one stock (about $0.03).

## Left to the builder

- The commit order and grouping.
- How each frontend route and sidebar entry is removed.
- Which assertions in the remaining tests change because tiers are gone.
- Whatever `backend/llm.py` keeps.
