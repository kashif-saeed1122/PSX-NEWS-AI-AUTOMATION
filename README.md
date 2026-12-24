# 📈 PSX AI Trading Analysis Dashboard

**An open-source, AI-powered market-intelligence platform for the Pakistan Stock Exchange (PSX).**

Every day it scrapes news, prices, and insider filings for ~480 listed companies, runs them through a cost-optimized multi-tier LLM analysis funnel, produces a full trading report (10 BUY / 10 AVOID, Conventional + Shariah-compliant portfolios) with auditable step-by-step reasoning, tracks its own historical accuracy, and distributes tiered content to Facebook and WhatsApp — all behind a subscription-gated React dashboard.

> ⚠️ **Disclaimer:** This project is for research and education. Nothing it produces is financial advice. Trade at your own risk.

📐 **Deep dive:** see the full [System Design & Technical Brief](docs/SYSTEM_DESIGN.md).

---

## ✨ What it does

| Area | Capability |
|---|---|
| 🗞️ Ingestion | Scrapes Google News, Dawn, Profit.pk, Tribune/ARY macro feeds, the PSX Data Portal (live quotes, indices), and NCCPL/PSX insider filings (director trades OCR'd from disclosure images with GPT-4o Vision) |
| 🤖 AI analysis | 3-tier funnel: deterministic technical screen (~480 → ~80) → concurrent GPT-4.1-mini triage (~80 → ~30) → GPT-4o deep dive with mandated tool calls → full trading report |
| 📊 Dashboard | Live watchlist + candlestick/RSI/volume charts, stock deep-dives, newsroom, insider wire, screener ("Best Picks"), report viewer, SSE-streamed pipeline monitor |
| 🎯 Track record | Every pick is graded against the next session (CORRECT/WRONG/NEUTRAL) and the accuracy history is fed back into future prompts |
| 📣 Distribution | Auto-generates 4 content tiers (FB teaser → free WhatsApp → paid WhatsApp → comprehensive report) and can auto-post via Graph API / Twilio |
| 💳 Monetization | FREE / BASIC / PRO tiers, 7-day trials, manual JazzCash/EasyPaisa/bank payments (built for a market without Stripe), admin approval console, per-user LLM model overrides and usage quotas |

**Stack:** FastAPI · SQLAlchemy 2 + Alembic · Postgres (Neon) · React 18 + Vite + Tailwind · TradingView lightweight-charts · Claude (Opus 5.5 / Sonnet 5.5 / Haiku 5.5, Anthropic SDK) · yfinance + pandas-ta · Playwright · Docker · Cloudflare Workers/Pages or Render

---

## 🧠 How the AI engine works

The analysis engine is a **staged Claude pipeline** (roles and output contracts in YAML, prompt bodies in versioned markdown, one structured call per stage via `agents/claude_client.py`) shaped as a cost funnel — expensive model tokens are spent only on stocks that survive cheap screens:

```mermaid
flowchart TD
    A["~480 listed stocks"] -->|"Tier 0 — deterministic, $0<br/>pandas-ta scoring + sector caps + Shariah reserve"| B["~80 candidates"]
    B -->|"Tier 1 — Claude Haiku 5.5 triage<br/>concurrent batches, keep/drop + conviction"| C["~30 survivors"]
    C -->|"Tier 2 — Claude Opus 5.5 deep dive<br/>signals + NCCPL prefetched onto every row"| D["Trading report<br/>10 BUY + 10 AVOID × 2 portfolios"]
    D -->|"Content Writer — Claude Sonnet 5.5"| E["4-channel content bundle"]
```

The same crew powers all three entry points — the dashboard's SSE pipeline (each tier streams its progress live to the step tracker), the custom-analysis endpoint (hand-picked articles + symbol focus), and the CLI. All agent inputs load from Postgres, every LLM boundary is Pydantic-validated, and every pick is graded against the next session so the crew reads its own accuracy record before making new calls. Full detail in the [System Design doc](docs/SYSTEM_DESIGN.md).

---

## 🚀 Quick start (local)

### Prerequisites

- **Python 3.12+**
- **Node.js 18+**
- **PostgreSQL** — a local install *or* a free [Neon](https://neon.tech) database
- An **OpenAI API key**

### 1. Clone & install

```bash
git clone https://github.com/kashif-saeed1122/PSX-NEWS-AI-AUTOMATION.git
cd PSX-NEWS-AI-AUTOMATION

# Python backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
# source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium        # needed by the insider-filings scraper

# React frontend
cd frontend && npm install && cd ..
```

### 2. Configure

```bash
# Windows:
copy .env.example .env
# macOS/Linux:
# cp .env.example .env
```

Open `.env` and set **two required values** (everything else is optional):

```
DATABASE_URL=postgresql+psycopg2://user:pass@host/dbname
OPENAI_API_KEY=sk-...
```

### 3. Create the database schema

```bash
alembic upgrade head
```

### 4. Run

**Windows one-liner** (opens backend + frontend in two windows):

```powershell
.\start.ps1
```

**Or manually, in two terminals:**

```bash
# Terminal 1 — API on :8000
uvicorn backend.main:app --reload --port 8000

# Terminal 2 — UI on :5173
cd frontend && npm run dev
```

### 5. Log in & load data

1. Open **http://localhost:5173**
2. Log in with the bootstrap admin — `admin` / `admin123` (or whatever you set in `.env`)
3. Go to **Run Pipeline → "Data only"** to scrape news + PSX prices into Postgres (~2 min)
4. Go to **Run Pipeline → "Full run"** to run the AI analysis and generate today's report

That's it — the Report, Newsroom, Insider Wire, and Live Desk pages light up as data arrives.

### CLI alternative (no UI)

```bash
python run_analysis.py --dry-run          # fetch + analyze, print everything, send nothing
python run_analysis.py --no-fetch         # re-analyze existing data
python run_analysis.py --no-fb            # skip the Facebook publish step
```

---

## ⚙️ Environment variables

Only `DATABASE_URL` and `OPENAI_API_KEY` are required. The full annotated list lives in [`.env.example`](.env.example).

| Group | Variables |
|---|---|
| **Required** | `DATABASE_URL`, `OPENAI_API_KEY` |
| **Security** (set in prod!) | `JWT_SECRET_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD` |
| Alt LLM | `ANTHROPIC_API_KEY` |
| Web deploy | `CORS_ORIGINS`, `VITE_API_BASE` (frontend build) |
| Facebook posting | `AUTO_POST`, `FACEBOOK_PAGE_ID`, `FACEBOOK_ACCESS_TOKEN` |
| WhatsApp (Twilio) | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM`, `FREE_WHATSAPP_TO`, `WHATSAPP_TO` |
| Funnel links | `FREE_WA_GROUP_LINK`, `PAID_CHANNEL_LINK` |
| Manual billing | `ADMIN_JAZZCASH_NUMBER`, `ADMIN_EASYPAISA_NUMBER`, `ADMIN_BANK_DETAILS` |
| Debug | `WRITE_JSON_FILES` |

---

## 🏗️ Project structure

```
├── backend/            FastAPI app — all endpoints, auth (JWT + tiers), LLM router,
│                       yfinance+pandas-ta stock data, composite screener
├── frontend/           React 18 + Vite + Tailwind dashboard (12 pages, light fintech theme)
├── agents/             3-tier Claude analysis pipeline — the production engine for the web
│                       pipeline, custom analysis, and CLI (config-driven roles, .md prompts,
│                       Pydantic schemas, technical-screen + triage skills, per-stage model map)
│   └── shariah/        Shariah KSE-100 engine: versioned universe, 200-session features,
│                       evidence packs, cited verdicts + validator, durable resumable runs
├── scrapers/           News RSS, PSX Data Portal, NCCPL insider/FIPI (Playwright + Vision OCR)
├── senders/            Facebook Graph API poster, WhatsApp (Twilio) sender
├── db/                 SQLAlchemy models, read layer (reads.py), write layer (repository.py)
├── alembic/            Database migrations (run automatically on Docker boot)
├── worker/             Cloudflare Worker wrapper for the containerized backend
├── run_analysis.py     CLI pipeline entry point (schedule with cron / Task Scheduler)
├── docs/               System design & technical brief
├── Dockerfile          Backend container (runs migrations, then uvicorn)
└── render.yaml         One-click Render deployment blueprint
```

---

## ☁️ Deployment

Two supported paths (both use [Neon](https://neon.tech) for Postgres and Cloudflare Pages for the frontend):

**Option A — Render (simplest):** the repo ships a [`render.yaml`](render.yaml) blueprint. Create a Render Blueprint from the repo, set the secrets it prompts for (`DATABASE_URL`, `OPENAI_API_KEY`, `JWT_SECRET_KEY`, admin credentials, `CORS_ORIGINS`), and it builds the Dockerfile and deploys.

**Option B — Cloudflare Worker + Container:** [`wrangler.jsonc`](wrangler.jsonc) + [`worker/index.js`](worker/index.js) front the same Docker image with a Worker that pins all traffic to a single container instance. `npm install && npx wrangler deploy` from the repo root, after setting the same secrets with `npx wrangler secret put`.

**Frontend:** `cd frontend && npm run build`, deploy `dist/` to Cloudflare Pages (or Netlify/Vercel), and set `VITE_API_BASE` to your backend URL at build time. Add that Pages URL to `CORS_ORIGINS` on the backend.

> The backend intentionally runs as a **single instance / single worker**: the pipeline lock and SSE progress state are in-process. See the [System Design doc](docs/SYSTEM_DESIGN.md#deployment-topology) before scaling out.

### 🔒 Production checklist

- [ ] Set a strong `JWT_SECRET_KEY` (the code accepts `JWT_SECRET` as an alias)
- [ ] Change `ADMIN_PASSWORD` from the default `admin123`
- [ ] Restrict `CORS_ORIGINS` to your real frontend origin
- [ ] Keep `AUTO_POST=false` until you've reviewed generated content

---

## 🤝 Contributing

Issues and PRs are welcome. Good first areas: wiring the alerts engine (schema already exists), adding tests, multi-horizon pick grading, and new data sources. Please open an issue to discuss bigger changes first.

## 📄 License

[MIT](LICENSE) — free to use, modify, and distribute. Not financial advice.
