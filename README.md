# 📈 PSX AI Trading Analysis Dashboard

> 🔧 **Being redesigned as a Shariah-only trading analyst** — see [`docs/superpowers/specs/2026-12-25-shariah-trader-design.md`](docs/superpowers/specs/2026-12-25-shariah-trader-design.md). This README covers what runs today; the full docs rewrite comes at the end of the redesign.

**An AI-assisted analysis tool for Shariah-compliant stocks on the Pakistan Stock Exchange (PSX).**

It loads official PSX daily prices, news and insider filings into Postgres, and runs an evidence-grounded Claude analysis on each Shariah-compliant stock: entry, stop and target with every claim citing data that exists, checked by a code validator.

> ⚠️ **Disclaimer:** This project is for research and education. Nothing it produces is financial advice. Trade at your own risk.

📐 **System detail:** [System Design & Technical Brief](docs/SYSTEM_DESIGN.md) (§13 covers the Shariah engine; other sections describe the pre-redesign system).

---

## ✨ What it does

| Area | Capability |
|---|---|
| 🗞️ Ingestion | Google News, Dawn, Profit.pk and macro feeds (Newsroom → Refresh), official PSX daily market summaries, and NCCPL/PSX insider filings |
| 🤖 AI analysis | Shariah engine: versioned universe, 200-session features, evidence packs with an ID on every fact, cited verdicts checked by a code validator, durable resumable runs (live or Message Batches) |
| 📊 Dashboard | Live watchlist + candlestick/RSI/volume charts, PSX universe, favorites, newsroom, insider wire, Shariah analysis |

**Stack:** FastAPI · SQLAlchemy 2 + Alembic · Postgres (Neon) · React 18 + Vite + Tailwind · TradingView lightweight-charts · Claude (Opus 5.5 / Sonnet 5.5 / Haiku 5.5, Anthropic SDK) · Playwright

---

## 🚀 Quick start (local)

### Prerequisites

- **Python 3.12+**
- **Node.js 18+**
- **PostgreSQL** — a local install *or* a free [Neon](https://neon.tech) database
- An **Anthropic API key** (and an OpenAI key for the insider-filing OCR, until it moves to Claude)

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

Open `.env` and set the required values. **The app refuses to start without `JWT_SECRET_KEY` and `ADMIN_PASSWORD`** — there are no built-in defaults.

```
DATABASE_URL=postgresql+psycopg2://user:pass@host/dbname
ANTHROPIC_API_KEY=sk-ant-...
JWT_SECRET_KEY=<any long random string>
ADMIN_PASSWORD=<a strong password>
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
2. Log in with `ADMIN_USERNAME` (default `admin`) and the `ADMIN_PASSWORD` you set in `.env`
3. **Newsroom → Refresh** fetches the news feeds; **PSX Universe → Fetch Live PSX** loads today's prices
4. **Shariah KSE-100 → Data readiness** backfills price history; **Analysis** starts a run

---

## ⚙️ Environment variables

The full annotated list lives in [`.env.example`](.env.example).

| Group | Variables |
|---|---|
| **Required** | `DATABASE_URL`, `ANTHROPIC_API_KEY`, `JWT_SECRET_KEY` (or `JWT_SECRET`), `ADMIN_PASSWORD` |
| Admin login | `ADMIN_USERNAME` (default `admin`) |
| Insider OCR | `OPENAI_API_KEY` |
| Browser origins | `CORS_ORIGINS`, `VITE_API_BASE` (frontend build) |
| Debug | `WRITE_JSON_FILES` |

---

## 🏗️ Project structure

```
├── backend/            FastAPI app — endpoints, auth (JWT), stock data
│   └── routers/        Shariah API (universe, data, runs, verdicts, model map)
├── frontend/           React 18 + Vite + Tailwind dashboard
├── agents/             Claude client (per-stage model map, cost meters)
│   └── shariah/        Shariah engine: versioned universe, 200-session features,
│                       evidence packs, cited verdicts + validator, durable resumable runs
├── scrapers/           News RSS, PSX daily market summary, PSX screener, NCCPL insider filings
├── db/                 SQLAlchemy models, read layer (reads.py), write layer (repository.py)
├── alembic/            Database migrations
└── docs/               System design, audit, redesign brief and specs
```

---

## 🤝 Contributing

Issues and PRs are welcome. Please open an issue to discuss bigger changes first.

## 📄 License

[MIT](LICENSE) — free to use, modify, and distribute. Not financial advice.
