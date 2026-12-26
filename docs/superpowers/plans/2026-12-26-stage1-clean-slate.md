# Stage 1: Clean Slate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the code the owner's decisions retired and the built-in default secrets. The Shariah engine, the data pages and a news refresh keep working.

**Architecture:** This stage is mostly deletion, done in small commits on a stage branch. New tests pin three things: which routes exist, the refusal to start without secrets, and the trimmed model map. Two small additions keep behaviour the deletions would otherwise lose: a `refresh_news` helper with a `POST /data/news/refresh` endpoint, and a news Refresh button.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, pytest (`.venv/Scripts/python.exe`); React 18 + Vite; Git Bash on Windows.

**Spec:** `docs/superpowers/specs/2026-12-26-stage1-clean-slate-design.md` (parent: `docs/superpowers/specs/2026-12-25-shariah-trader-design.md` §7–§8).

## Global Constraints

- Work on branch `stage-1-clean-slate`, created from `claude-shariah-baseline`. Merge back only after the owner approves.
- Code only. No Alembic migration. No table or column is dropped. Model classes in `db/models.py` stay, including `Payment`, `Subscription`, `UsageCounter` and `User.tier`.
- `git add` only the paths a task names. Never stage `.mcp.json`, `neon.ts`, `skills-lock.json` or any `.env*` file except `.env.example`.
- Every commit message ends with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Tests run as `.venv/Scripts/python.exe -m pytest -q` from the repo root, and must pass after every task.
  - Baseline: **49 passed**. 5 of those are in `tests/test_crew_plumbing.py`, which Task 2 deletes.
- From Task 5 on, `cd frontend && npm run build` must succeed.
- Tests make no LLM or network calls. Subprocess tests set `DATABASE_URL=sqlite://`.
- The only paid call in this stage is Task 7's live run on one stock, about $0.03.
- Out of scope, leave unchanged:
  - `backend/stock_data.py`, `scrapers/price_history.py`, `scrapers/fetch_and_save.py`;
  - `agents/shariah/*` behaviour, `agents/shariah/probability.py`;
  - `alembic/` and `docs/SYSTEM_DESIGN.md`.
- "Missing secret" also means blank or whitespace-only. Name the first variable in the error message, e.g. `JWT_SECRET_KEY`.

## Review Focus

These inputs and failure modes are implied by the spec but no task's tests exercise them otherwise. Each is now pinned by the task named:

1. **A secret present but blank in `.env`** (`JWT_SECRET_KEY=` or spaces). Expected: refuse to start, exactly as if it were missing. Pinned in Task 1.
2. **One news source is down during a refresh.** Expected: the other sources are still fetched, the response names the failed source, and there is no HTTP 500. Pinned in Task 2.
3. **`app_settings.llm_stages` still holds overrides for removed stages**, such as `triage`. Expected: the model map lists only kept stages and doesn't error. Pinned in Task 6.
4. **A kept page still calls a removed `api` method.** Expected: no such call remains. The build can't catch this; it fails only on click with "is not a function". Pinned by a grep check in Task 5.
5. **A navigation event names a removed page id**, such as `deepdive` or `pricing`. Expected: the Live Desk shows, not a blank screen. Pinned by the Dashboard fallback and a grep check in Task 5.

---

### Task 1: Stage branch, local tidy, and no default secrets

**Files:**
- Modify: `backend/auth.py:28-35`
- Modify: `start.ps1` (the "Default login: admin / admin123" line)
- Modify: `tests/conftest.py` (add helper)
- Create: `tests/test_auth_secrets.py`

**Interfaces:**
- Produces:
  - `backend.auth._required_env(*names: str, environ: Mapping[str, str] | None = None) -> str`. It returns the first value among `names` that is non-blank after `strip()`. Otherwise it raises `RuntimeError` whose message contains `names[0]` and the words "in .env". `environ` defaults to `os.environ`.
  - `tests.conftest.run_isolated(code: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]`. It runs `[sys.executable, "-c", code]` with `cwd` set to the repo root and `env={**os.environ, **env}`, using `capture_output=True, text=True, timeout=120`.

- [ ] **Step 1: Create the branch and record the baseline**

```bash
cd /e/PSX-NEWS-AI-AUTOMATION
git switch claude-shariah-baseline && git switch -c stage-1-clean-slate
.venv/Scripts/python.exe -m pytest -q | tail -1
```
Expected: `49 passed`. The owner's uncommitted `package.json` and lockfile changes carry over unstaged. That is fine.

- [ ] **Step 2: Move the owner's slides and clear caches** (none of these files are tracked)

```bash
mkdir -p "/e/PSX-NEWS-AI-AUTOMATION-files"
mv "machine_learning_iqra,zooha.pptx" "/e/PSX-NEWS-AI-AUTOMATION-files/"
find . -name __pycache__ -type d -not -path './.venv/*' -not -path '*/node_modules/*' -prune -exec rm -rf {} +
rm -rf .pytest_cache
ls "/e/PSX-NEWS-AI-AUTOMATION-files/"
```
Expected: the listing shows `machine_learning_iqra,zooha.pptx`, and `git status` no longer lists it.

- [ ] **Step 3: Write the failing tests**

Add `run_isolated` to `tests/conftest.py`, per its Interfaces line. Then create `tests/test_auth_secrets.py`:

```python
import os
os.environ.setdefault("JWT_SECRET_KEY", "test-secret")
os.environ.setdefault("ADMIN_PASSWORD", "test-pass")

import pathlib
import pytest
from backend import auth
from tests.conftest import run_isolated

ROOT = pathlib.Path(__file__).resolve().parents[1]
SQLITE = {"DATABASE_URL": "sqlite://"}


def test_required_env_returns_first_non_blank():
    assert auth._required_env("A", "B", environ={"A": "  ", "B": "beta"}) == "beta"


@pytest.mark.parametrize("environ", [{}, {"A": ""}, {"A": "   "}])
def test_required_env_rejects_missing_or_blank(environ):
    with pytest.raises(RuntimeError, match=r"A.*in \.env"):
        auth._required_env("A", "B", environ=environ)


def test_app_refuses_to_start_without_jwt_secret():
    # A single space survives the Windows env block; load_dotenv won't override it.
    r = run_isolated("import backend.auth", {**SQLITE, "JWT_SECRET_KEY": " ", "JWT_SECRET": " ", "ADMIN_PASSWORD": "x"})
    assert r.returncode != 0 and "JWT_SECRET_KEY" in r.stderr


def test_app_refuses_to_start_without_admin_password():
    r = run_isolated("import backend.auth", {**SQLITE, "JWT_SECRET_KEY": "k", "ADMIN_PASSWORD": " "})
    assert r.returncode != 0 and "ADMIN_PASSWORD" in r.stderr


def test_jwt_secret_alias_is_accepted():
    r = run_isolated("import backend.auth", {**SQLITE, "JWT_SECRET_KEY": " ", "JWT_SECRET": "alias", "ADMIN_PASSWORD": "x"})
    assert r.returncode == 0, r.stderr


def test_no_builtin_default_secrets_remain():
    for rel in ("backend/auth.py", "start.ps1"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "psx-dashboard-secret-2025" not in text and "admin123" not in text, rel
```

- [ ] **Step 4: Run the tests to see them fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_auth_secrets.py -q`
Expected: FAIL. `_required_env` doesn't exist, and the refusal tests return code 0.

- [ ] **Step 5: Implement `_required_env` and use it in `backend/auth.py`**
  - `SECRET_KEY = _required_env("JWT_SECRET_KEY", "JWT_SECRET")`.
  - `ADMIN_PASS = _required_env("ADMIN_PASSWORD")`.
  - `ADMIN_USER` keeps its `"admin"` default.
  - Replace the `render.yaml / worker` comment with one saying both names are accepted.
  - In `start.ps1`, replace the two login lines with `Write-Host "Log in with ADMIN_USERNAME / ADMIN_PASSWORD from .env" -ForegroundColor Cyan`.

- [ ] **Step 6: Run the full suite**

Run: `.venv/Scripts/python.exe -m pytest -q | tail -1`
Expected: `57 passed` (49 + 8 new).

- [ ] **Step 7: Commit**

```bash
git add backend/auth.py start.ps1 tests/conftest.py tests/test_auth_secrets.py
git commit -m "Stage 1: refuse to start without JWT secret and admin password" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Retire the conventional funnel, keep a news refresh

**Files:**
- Delete:
  - `agents/crew.py`, `agents/config/agents.yaml`, `agents/config/tasks.yaml`, `run_analysis.py`;
  - `agents/prompts/triage_scout.md`, `stock_picker.md`, `content_writer.md`, `news_analyst.md`;
  - `agents/skills/prefilter.py`, `tools.py`, `learning.py`, `data_loaders.py`. `technicals.py` waits for Task 3, because `backend/screener.py` still imports it;
  - `agents/schemas.py`, `tests/test_crew_plumbing.py`.
- Create: `scrapers/news_refresh.py`, `tests/test_news_refresh.py`, `tests/test_routes.py`
- Modify: `backend/main.py`, `requirements.txt` (drop `pyyaml>=6.0`; only `agents/crew.py` used it)

**Interfaces:**
- Consumes: `tests.conftest.run_isolated` (Task 1).
- Produces:
  - `scrapers.news_refresh.refresh_news(fetchers: list[tuple[str, Callable[[], object]]] | None = None) -> dict`. It returns `{"ok": bool, "sources": [{"name": str, "ok": bool, "error": str | None}, ...]}`, in fetcher order. `ok` is true only if every source succeeded. A source's exception becomes `"error": f"{type(e).__name__}: {e}"`, and the remaining fetchers still run.
  - With `fetchers=None`, it imports `scrapers.fetch_and_save as fas` lazily and sets `fas.TIMESTAMP = datetime.now().strftime("%Y-%m-%d %H:%M:%S")`. It then uses `[("Google News", fas.fetch_google_news), ("Dawn Business", fas.fetch_dawn), ("Profit Pakistan", fas.fetch_profit_pk), ("General News", fas.fetch_general_news)]`.
  - `POST /data/news/refresh`: auth required. It runs `refresh_news()` in the default executor, returns its dict, and never returns 500 for a failing source.
  - `tests/test_routes.py` holds `REMOVED: dict[str, list[str]]` and `KEPT: list[str]`. Later tasks add groups to `REMOVED`.

- [ ] **Step 1: Write the failing tests**

`tests/test_news_refresh.py`:

```python
from scrapers.news_refresh import refresh_news


def test_one_failing_source_does_not_stop_the_others():
    calls = []
    def ok_a(): calls.append("a")
    def boom(): raise ConnectionError("dawn down")
    def ok_c(): calls.append("c")
    out = refresh_news([("A", ok_a), ("Dawn Business", boom), ("C", ok_c)])
    assert calls == ["a", "c"]
    assert out["ok"] is False
    assert [s["name"] for s in out["sources"]] == ["A", "Dawn Business", "C"]
    assert out["sources"][1] == {"name": "Dawn Business", "ok": False, "error": "ConnectionError: dawn down"}
    assert out["sources"][0] == {"name": "A", "ok": True, "error": None}


def test_all_sources_ok():
    assert refresh_news([("A", lambda: None)])["ok"] is True
```

`tests/test_routes.py`:

```python
import json
import pytest
from tests.conftest import run_isolated

ENV = {"DATABASE_URL": "sqlite://", "JWT_SECRET_KEY": "test-secret", "ADMIN_PASSWORD": "test-pass"}

REMOVED = {
    "funnel": ["/pipeline/run", "/pipeline/status", "/analysis/custom", "/data/report",
               "/data/reports/history", "/runs/selected", "/runs/selected/{run_id}",
               "/runs/selected/{run_id}/publish", "/stocks/{symbol}/config",
               "/stocks/{symbol}/news-options"],
}
KEPT = ["/auth/login", "/auth/signup", "/auth/me", "/admin/users", "/admin/users/{user_id}/admin",
        "/favorites", "/favorites/{symbol}", "/data/status", "/data/news", "/data/news/refresh",
        "/data/psx", "/data/psx/refresh", "/stocks/live", "/stocks/historical/{symbol}",
        "/data/nccpl/insiders", "/data/nccpl/refresh", "/data/nccpl/short-sell",
        "/data/nccpl/block-trades", "/data/nccpl/futures-oi", "/shariah/runs", "/shariah/universe"]


@pytest.fixture(scope="module")
def paths():
    r = run_isolated("import json, backend.main as m; print(json.dumps(sorted({r.path for r in m.app.routes})))", ENV)
    assert r.returncode == 0, r.stderr
    return set(json.loads(r.stdout.strip().splitlines()[-1]))


@pytest.mark.parametrize("group", sorted(REMOVED))
def test_removed_routes_are_gone(paths, group):
    assert not (set(REMOVED[group]) & paths)


def test_kept_routes_exist(paths):
    assert not (set(KEPT) - paths)


def test_kept_modules_import():
    mods = ["backend.main", "agents.shariah.orchestrator", "agents.shariah.run", "db.reads",
            "db.repository", "scrapers.fetch_and_save", "scrapers.nccpl_scraper", "scrapers.news_refresh"]
    r = run_isolated("import importlib; [importlib.import_module(m) for m in %r]" % mods, ENV)
    assert r.returncode == 0, r.stderr
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_news_refresh.py tests/test_routes.py -q`
Expected: FAIL. `scrapers.news_refresh` is missing, the funnel routes are present, and `/data/news/refresh` is missing.

- [ ] **Step 3: Implement `refresh_news` in `scrapers/news_refresh.py`** (per Interfaces)

- [ ] **Step 4: Edit `backend/main.py`**
  - Delete these endpoints and everything only they use:
    - `/pipeline/run` and `/pipeline/status`, with `_evt`, `_pipeline_stream` and `_pipeline_lock`. Remove the `pipeline_running` key from `/data/status`;
    - `/analysis/custom`, with `ArticleIn` and `CustomAnalysisRequest`;
    - `/data/report` and `/data/reports/history`;
    - `/runs/selected*`, with `SELECTED_POST_SYSTEM`, `_compose_selected_posts`, `SelectedStockCfg`, `SelectedRunRequest` and `PublishDraftRequest`;
    - `/stocks/{symbol}/config` and `/stocks/{symbol}/news-options`, with `StockConfigBody` and `_norm_months`.
  - Add `POST /data/news/refresh` next to `/data/psx/refresh`.
  - Remove imports this leaves unused, such as `StreamingResponse`.
  - Before deleting each of the agents/skills files, run `grep -rn "<module name>" --include=*.py . --exclude-dir=.venv`. Only the deleted files and the removed endpoints may match.

- [ ] **Step 5: Delete the files listed above and drop `pyyaml` from `requirements.txt`**

- [ ] **Step 6: Run the full suite**

Run: `.venv/Scripts/python.exe -m pytest -q | tail -1`
Expected: `57 passed`. That is 57 − 5 crew tests + 2 news-refresh tests + 3 route tests (one parametrized group).

- [ ] **Step 7: Commit**

```bash
git add -A agents/ run_analysis.py tests/test_crew_plumbing.py
git add backend/main.py requirements.txt scrapers/news_refresh.py tests/test_news_refresh.py tests/test_routes.py
git commit -m "Stage 1: retire the conventional funnel; keep a news refresh endpoint" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Retire the no-LLM screener and the separate deep-dive engine

**Files:**
- Delete: `backend/screener.py`, `agents/skills/technicals.py`, `agents/skills/__init__.py` (the folder is then gone)
- Modify: `backend/main.py`, `backend/auth.py` (delete `require_best_picks`), `tests/test_routes.py`

**Interfaces:**
- Consumes: `REMOVED`/`KEPT` from Task 2.

- [ ] **Step 1: Add the failing route group as a new key inside the `REMOVED` dict literal**

```python
    "screener_deepdive": ["/best-picks", "/admin/users/{user_id}/best-picks", "/stocks/analyze",
                          "/stocks/analyze/batch", "/stocks/{symbol}/news"],
```

- [ ] **Step 2: Run it to see it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_routes.py -q`
Expected: `test_removed_routes_are_gone[screener_deepdive]` FAILS.

- [ ] **Step 3: Edit `backend/main.py`**
  - Delete the five endpoints, with `SetBestPicksRequest`, `AnalyzeStockRequest`, `BatchAnalyzeRequest`, `TRADER_SYSTEM_PROMPT` and `from backend import screener`.
  - Then check each of these helpers with `grep -n "<name>" backend/main.py`, and delete every one with no remaining reference: `_parse_article_date`, `_load_recent_news`, `_MACRO_KW`, `_match_stock_news`, `_split_news`, `_get_nccpl_for_symbol`, `_get_sector_peers_context`, `_get_ph_signals_text`, `_get_stock_call_history`, `_analyze_one_deep`, `_alog`.
  - Delete `require_best_picks` from `backend/auth.py` and from main's import list.
  - Delete `backend/screener.py` and `agents/skills/`. Before that, `grep -rn "technicals" --include=*.py . --exclude-dir=.venv` must show only the screener and the file itself.

- [ ] **Step 4: Run the full suite**

Run: `.venv/Scripts/python.exe -m pytest -q | tail -1`
Expected: `58 passed`.

- [ ] **Step 5: Commit**

```bash
git add -A agents/skills
git add backend/main.py backend/auth.py backend/screener.py tests/test_routes.py
git commit -m "Stage 1: retire the no-LLM screener and the deep-dive engine" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Retire billing, tiers, per-user models and social posting

**Files:**
- Delete: `backend/llm.py`, `senders/fb_poster.py`, `senders/whatsapp_sender.py`, `senders/__init__.py`
- Modify:
  - `backend/auth.py`: delete `TIER_RANK`, `TIERS` and `require_tier`; change `make_token`; update the module docstring to describe login only;
  - `backend/main.py`, `backend/routers/shariah.py`;
  - `.env.example`, `requirements.txt` (the `openai` comment);
  - `tests/test_routes.py`, `tests/test_auth_secrets.py`.

**Interfaces:**
- Produces: `backend.auth.make_token(user_id: uuid.UUID, email: str) -> str`. The JWT payload is `{sub, email, exp}`, with no `tier`.
- Login and signup responses: `{access_token, token_type, user_id, email, name, is_admin}`.
- `/auth/me`: `{user_id, email, name, phone, is_admin}`.
- `/admin/users` items: `{id, email, name, phone, is_admin, created_at}`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_routes.py`, add a new key inside the `REMOVED` dict literal:

```python
    "billing_posting": ["/subscriptions/tiers", "/subscriptions/me", "/subscriptions/start-trial",
                        "/payments/initiate", "/payments/pending", "/payments/cancel/{payment_id}",
                        "/payments/me", "/payments/confirm", "/admin/users/{user_id}/tier",
                        "/admin/users/{user_id}/llm", "/admin/llm", "/posts/generate", "/data/posts"],
```

Then add this test at the end of the file:

```python
def test_no_tier_gates_or_quota_module_left():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    assert not (root / "backend/llm.py").exists() and not (root / "senders").exists()
    for rel in ("backend/main.py", "backend/routers/shariah.py", "backend/auth.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "require_tier" not in text and "TIER_RANK" not in text, rel
```

In `tests/test_auth_secrets.py`:

```python
def test_token_carries_no_tier():
    import uuid
    claims = auth.decode_token(auth.make_token(uuid.uuid4(), "owner@example.com"))
    assert claims["email"] == "owner@example.com" and "tier" not in claims
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_routes.py tests/test_auth_secrets.py -q`
Expected: FAIL. The new route group is present, `llm.py` exists, and `make_token` needs `tier`.

- [ ] **Step 3: Edit `backend/main.py`**
  - Delete `/subscriptions/*` and `/payments/*`, with `InitiatePaymentRequest` and `ConfirmPaymentRequest`.
  - Delete `/admin/users/{user_id}/tier` with `SetTierRequest`.
  - Delete `GET` and `POST /admin/llm` with `SetLlmDefaultRequest`. They only configured `backend/llm.py`, which is being removed.
  - Delete `/admin/users/{user_id}/llm` with `SetUserLlmRequest`.
  - Delete `/posts/generate` with `GeneratePostRequest` and `POST_GEN_PROMPT`, and delete `/data/posts`.
  - Reshape `/auth/login`, `/auth/signup`, `/auth/me` and `/admin/users` to the Interfaces shapes. Signup stops setting `tier`; the column default applies.
  - Remove the imports `Payment`, `Subscription`, `llm`, `save_posts`, `TIERS` and `require_tier`.

- [ ] **Step 4: Edit `backend/routers/shariah.py`**
  - Replace all 8 `Depends(require_tier(...))` with `Depends(current_user)`.
  - Drop `require_tier` from the import.
  - In `create_and_start_run`, delete `from backend import llm` and the `llm.enforce_and_count(...)` line.

- [ ] **Step 5: Edit `backend/auth.py` and delete the files**
  - `ensure_admin_user` stops setting `tier="pro"`.
  - Delete `backend/llm.py` and `senders/`.

- [ ] **Step 6: Edit `.env.example` and `requirements.txt`**
  - In `.env.example`, move `JWT_SECRET_KEY` and `ADMIN_PASSWORD` under "Required". Change the password placeholder to `ADMIN_PASSWORD=choose-a-strong-password`.
  - Delete the "content distribution" and "manual-payment billing" sections.
  - Change the OpenAI comment, in both files, to "OpenAI powers the NCCPL insider-filing OCR until stage 4 moves it to Claude Sonnet."

- [ ] **Step 7: Run the full suite**

Run: `.venv/Scripts/python.exe -m pytest -q | tail -1`
Expected: `61 passed`.

- [ ] **Step 8: Commit**

```bash
git add backend/main.py backend/auth.py backend/routers/shariah.py backend/llm.py senders/ .env.example requirements.txt tests/test_routes.py tests/test_auth_secrets.py
git commit -m "Stage 1: retire billing, tiers, quotas, per-user models and social posting" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Reshape the frontend to the kept features

**Files:**
- Delete:
  - `frontend/src/pages/ReportPage.jsx`, `PipelinePage.jsx`, `BestPicksPage.jsx`, `StockDeepDivePage.jsx`, `PricingPage.jsx`, `PostsPage.jsx`;
  - `frontend/src/components/PostsViewer.jsx`, `PaywallStub.jsx`.
- Modify:
  - `frontend/src/api.js`, `App.jsx`;
  - `components/Dashboard.jsx`, `Sidebar.jsx`, `Topbar.jsx`, `Signup.jsx`, `components/shariah/AnalysisTab.jsx`;
  - `pages/ShariahPage.jsx`, `LiveMarketPage.jsx`, `PSXPage.jsx`, `NewsPage.jsx`, `FavoritesPage.jsx`, `AdminPage.jsx`.

**Interfaces:**
- Consumes: the backend routes from Tasks 2–4, and `POST /data/news/refresh` returning `{ok, sources:[{name, ok, error}]}`.
- Produces: `api.refreshNews()`, which is `request('/data/news/refresh', { method: 'POST' })`.

- [ ] **Step 1: Run the leftover-reference check to see it fail**

```bash
cd /e/PSX-NEWS-AI-AUTOMATION/frontend/src
grep -rnwE "getTiers|getMySubscription|startTrial|initiatePayment|confirmPayment|getPendingPayments|getLlmConfig|setLlmDefault|setUserLlm|setUserTier|setUserBestPicks|getMyPayments|cancelPayment|getReport|getReportsHistory|getPosts|getPipelineStatus|openPipelineSSE|runCustomAnalysis|getStockNews|analyzeStock|analyzeStockBatch|generatePost|getStockConfig|saveStockConfig|getStockNewsOptions|runSelected|getSelectedRun|publishSelectedDrafts|getBestPicks|PaywallStub|tierAtLeast|PostsViewer|psx_tier|psx_best_picks|can_view_best_picks|pipeline_running|deepdive|pricing" . ; echo "exit=$?"
```
Expected: many matches, then `exit=0`. There is one known false positive: `cfg.pricing` in `components/shariah/RunsTab.jsx`. That is the model price table and it stays. Exclude it by appending `| grep -v "cfg.pricing"` to the command when re-running.

- [ ] **Step 2: Remove the retired features**
  - **`api.js`:** delete every method named in the grep; add `refreshNews()`.
  - **`App.jsx`:** stop storing or clearing `psx_tier`.
  - **`Dashboard.jsx`:**
    - remove the deleted pages from the imports, `TITLES` and the page map;
    - drop `tier`, `can_view_best_picks` and `subscription` from `me`;
    - remove the `deepDive` state and the deep-dive branch of the `psx:goto` handler;
    - render `const Page = PAGES[page] || LiveMarketPage` so an unknown id falls back to the Live Desk;
    - remove the `onGoPricing` props.
  - **`Sidebar.jsx`:**
    - groups become Market (Live Desk, PSX Universe, Favorites), Intelligence (Newsroom, Insider Wire, Shariah KSE-100) and Account (Admin, gated admin);
    - delete `TierPill`, the `bestpicks` gate and the "Pipeline live" chip.
  - **`Topbar.jsx`:** delete `TierBadge`, which holds the trial and upgrade buttons.
  - **`Signup.jsx`:** delete the tier ladder and `getTiers`, and drop the "Upgrade anytime" copy.
  - **`ShariahPage.jsx` and `AnalysisTab.jsx`:** remove the `PaywallStub`/`tierAtLeast` gating; content always shows.
  - **`LiveMarketPage.jsx`:** remove the AI analysis panel (`analyzeStock`), the post generator (`generatePost`) and both "Deep Dive" `psx:goto` buttons.
  - **`PSXPage.jsx`:** remove the batch-analyse action (`analyzeStockBatch`) and the "Deep Dive" button. Also remove the row selection if nothing else uses it.
  - **`FavoritesPage.jsx`:** remove the deep-dive button and its `psx:goto` dispatch.
  - **`NewsPage.jsx`:**
    - remove custom analysis (`runCustomAnalysis`, `PostsViewer`, article and stock selection) and the deep-dive handoff;
    - the Refresh button calls `api.refreshNews()`, then `api.getNews()`. If `ok` is false, it lists the failed source names and errors in the existing error area;
    - change "run the pipeline first" to "click Refresh to fetch news", and "Run the pipeline to fetch fresh news." to "Click Refresh to fetch fresh news.".
  - **`AdminPage.jsx`:**
    - keep the users table and the admin toggle (`getUsers`, `setUserAdmin`);
    - delete pending payments, the LLM default form, the per-user model select, the tier select, the best-picks toggle, `tierGuess` and `monthsGuess`.
  - Delete the eight files listed under Files.

- [ ] **Step 3: Run the check again to see it pass**

Run: the Step 1 command with `| grep -v "cfg.pricing"` appended.
Expected: no output.

- [ ] **Step 4: Build**

Run: `cd /e/PSX-NEWS-AI-AUTOMATION/frontend && npm run build`
Expected: ends with `✓ built in`, with no unresolved-import errors.

- [ ] **Step 5: Commit**

```bash
cd /e/PSX-NEWS-AI-AUTOMATION
git add -A frontend/src
git commit -m "Stage 1: remove retired pages and tier gating from the dashboard; news Refresh fetches news" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Deployment configs, model map, dead helpers and stale text

**Files:**
- Delete: `worker/index.js`, `wrangler.jsonc`, `render.yaml`, `Dockerfile`, `.dockerignore`
- Modify:
  - `package.json`, `package-lock.json`;
  - `agents/claude_client.py` (`STAGE_DEFAULTS`), `db/reads.py`, `db/repository.py`;
  - `agents/__init__.py`, `backend/main.py` (comments), `README.md`.
- Create: `tests/test_stage_map.py`

**Interfaces:**
- Produces: `agents.claude_client.STAGE_DEFAULTS` with exactly the keys `shariah_analyst`, `nccpl_ocr`, `sector_narrative` and `news_tagging`.

- [ ] **Step 1: Write the failing test**

```python
import time
from agents import claude_client as cc

KEPT = {"shariah_analyst", "nccpl_ocr", "sector_narrative", "news_tagging"}


def test_stage_map_has_only_kept_stages():
    assert set(cc.STAGE_DEFAULTS) == KEPT


def test_stale_overrides_for_removed_stages_are_ignored():
    cc._stage_cache.update(ts=time.time(), val={"triage": {"model": cc.SONNET},
                                                "shariah_analyst": {"model": cc.SONNET}})
    try:
        cfgs = cc.all_stage_configs()
        assert set(cfgs) == KEPT and cfgs["shariah_analyst"]["model"] == cc.SONNET
    finally:
        cc.clear_stage_cache()
```

- [ ] **Step 2: Run it to see it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_stage_map.py -q`
Expected: `test_stage_map_has_only_kept_stages` FAILS (extra stages).

- [ ] **Step 3: Trim `STAGE_DEFAULTS`**

Delete `stock_picker`, `deep_dive`, `news_analyst`, `content_writer`, `post_composer`, `triage` and `post_generator`.

- [ ] **Step 4: Remove dead helpers in `db/reads.py` and `db/repository.py`**

Run this until it prints nothing, deleting what it lists each time:

```bash
.venv/Scripts/python.exe - <<'EOF'
import re, pathlib
kept = [p for p in pathlib.Path('.').rglob('*.py') if not {'.venv', 'node_modules', 'alembic', '__pycache__'} & set(p.parts)]
for mod in ('db/reads.py', 'db/repository.py'):
    src = pathlib.Path(mod).read_text(encoding='utf-8')
    for f in re.findall(r'^def (\w+)', src, re.M):
        inside = len(re.findall(rf'\b{f}\b', src)) - 1
        outside = any(re.search(rf'\b{f}\b', p.read_text(encoding='utf-8', errors='ignore')) for p in kept if p.as_posix() != mod)
        if not inside and not outside:
            print(mod, f)
EOF
```
Expected first pass: it lists the report, posts and picks readers and writers. Examples: `latest_report_payload`, `reports_history`, `latest_posts_dict`, `save_posts`, `save_trading_report_with_picks`, `picks_with_outcomes`. Remove any imports this leaves unused.

- [ ] **Step 5: Remove the deployment configs and trim `package.json`**

Delete the five files. Replace `package.json` with:

```json
{
  "name": "psx-news-ai-automation",
  "private": true,
  "version": "1.0.0",
  "description": "Neon configuration tooling for the PSX Shariah trader",
  "dependencies": {
    "@neon/config": "^1.14.22",
    "@neon/env": "^2.1.25"
  }
}
```

Then run `npm install` at the repo root.

Verify: `npm ls --depth=0` lists only `@neon/config` and `@neon/env`.

- [ ] **Step 6: Fix stale text**
  - **`agents/__init__.py` docstring:** "agents/ — the Claude client and the Shariah analysis engine (agents/shariah)."
  - **`backend/main.py`:** remove comments that mention CrewAI, the pipeline, tiers or quotas.
  - **`README.md`:**
    - delete the "CLI alternative (no UI)" block and the "☁️ Deployment" section, including the production checklist;
    - remove pipeline, Best Picks, Deep Dive and posting mentions from the feature list and "Log in & load data";
    - add one line under the title: "Being redesigned as a Shariah-only trading analyst — see `docs/superpowers/specs/2026-12-25-shariah-trader-design.md`."
  - The full docs rewrite is stage 7.

- [ ] **Step 7: Run the full suite and build**

Run: `.venv/Scripts/python.exe -m pytest -q | tail -1 && (cd frontend && npm run build | tail -1)`
Expected: `63 passed`, then a `✓ built in` line.

- [ ] **Step 8: Commit**

```bash
git add worker wrangler.jsonc render.yaml Dockerfile .dockerignore package.json package-lock.json agents/claude_client.py agents/__init__.py db/reads.py db/repository.py backend/main.py README.md tests/test_stage_map.py
git commit -m "Stage 1: drop deploy configs, trim model map and dead DB helpers, fix stale docs" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: End-to-end verification and handoff

**Files:** none changed, unless a check fails. A failure gets fixed in the task that owns the code, with its own commit.

- [ ] **Step 1: The app refuses to start without secrets**

```bash
JWT_SECRET_KEY=" " JWT_SECRET=" " .venv/Scripts/python.exe -m uvicorn backend.main:app --port 8001 2>&1 | tail -3
```
Expected: it exits with `RuntimeError` naming `JWT_SECRET_KEY`.

- [ ] **Step 2: The app starts with the owner's `.env`**

Start `.venv/Scripts/python.exe -m uvicorn backend.main:app --port 8000` in the background. Then run `curl -s localhost:8000/openapi.json | .venv/Scripts/python.exe -c "import sys,json; print(len(json.load(sys.stdin)['paths']))"`.

Expected: it prints a path count, and the log shows no import errors.

- [ ] **Step 3: Log in and run the Shariah engine on one stock, live (about $0.03)**
  1. Get a token from `POST /auth/login` (form fields `username`, `password` from `.env`).
  2. Pick the first `symbol` from `GET /shariah/universe`.
  3. Call `POST /shariah/runs` with `{"symbols": ["<symbol>"], "mode": "live"}`.
  4. Poll `GET /shariah/runs/<run_id>` until `status` is `ok` or `error`.

Expected: `ok`, 1 verdict, and `validation_status` of `pass` or `warn`. Read the run's cost from `GET /shariah/runs/<run_id>/costs`. It should be about $0.03.

- [ ] **Step 4: Click through the dashboard**

Run `cd frontend && npm run dev`, log in, and open every sidebar page.
- The Live Desk, PSX Universe, Favorites, Newsroom, Insider Wire, Shariah and Admin pages render.
- Newsroom Refresh reports its sources.
- Nothing links to a removed page.

Stop the dev server and uvicorn after the check.

- [ ] **Step 5: Final state**

```bash
git status --short && git log --oneline claude-shariah-baseline..stage-1-clean-slate
```
Expected:
- the status shows only the owner's untracked `.mcp.json`, `neon.ts` and `skills-lock.json`;
- the log shows 6 commits, from Task 1 to Task 6.

Report to the owner: the verdict and cost of the one-stock run, and the test count (63). Ask whether to merge `stage-1-clean-slate` into `claude-shariah-baseline`.
