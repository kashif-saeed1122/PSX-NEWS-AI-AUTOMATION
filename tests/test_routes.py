import json
import pytest
from tests.conftest import run_isolated

ENV = {"DATABASE_URL": "sqlite://", "JWT_SECRET_KEY": "test-secret", "ADMIN_PASSWORD": "test-pass"}

REMOVED = {
    "funnel": ["/pipeline/run", "/pipeline/status", "/analysis/custom", "/data/report",
               "/data/reports/history", "/runs/selected", "/runs/selected/{run_id}",
               "/runs/selected/{run_id}/publish", "/stocks/{symbol}/config",
               "/stocks/{symbol}/news-options"],
    "screener_deepdive": ["/best-picks", "/admin/users/{user_id}/best-picks", "/stocks/analyze",
                          "/stocks/analyze/batch", "/stocks/{symbol}/news"],
    "billing_posting": ["/subscriptions/tiers", "/subscriptions/me", "/subscriptions/start-trial",
                        "/payments/initiate", "/payments/pending", "/payments/cancel/{payment_id}",
                        "/payments/me", "/payments/confirm", "/admin/users/{user_id}/tier",
                        "/admin/users/{user_id}/llm", "/admin/llm", "/posts/generate", "/data/posts"],
}
KEPT = ["/auth/login", "/auth/signup", "/auth/me", "/admin/users", "/admin/users/{user_id}/admin",
        "/favorites", "/favorites/{symbol}", "/data/status", "/data/news", "/data/news/refresh",
        "/data/psx", "/data/psx/refresh", "/stocks/live", "/stocks/historical/{symbol}",
        "/data/nccpl/insiders", "/data/nccpl/refresh", "/data/nccpl/short-sell",
        "/data/nccpl/block-trades", "/data/nccpl/futures-oi", "/shariah/runs", "/shariah/universe"]


@pytest.fixture(scope="module")
def paths():
    # openapi() flattens included routers (app.routes holds _IncludedRouter wrappers).
    r = run_isolated("import json, backend.main as m; print(json.dumps(sorted(m.app.openapi()['paths'])))", ENV)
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


def test_no_tier_gates_or_quota_module_left():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    assert not (root / "backend/llm.py").exists() and not (root / "senders").exists()
    for rel in ("backend/main.py", "backend/routers/shariah.py", "backend/auth.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "require_tier" not in text and "TIER_RANK" not in text, rel


def test_paid_shariah_runs_are_admin_only():
    code = (
        "import json\n"
        "from backend.routers.shariah import router\n"
        "from backend.auth import require_admin\n"
        "out = {}\n"
        "for r in router.routes:\n"
        "    if getattr(r, 'path', '') in ('/shariah/runs', '/shariah/runs/{run_id}/resume') and 'POST' in getattr(r, 'methods', set()):\n"
        "        out[r.path] = any(d.call is require_admin for d in r.dependant.dependencies)\n"
        "print(json.dumps(out))\n"
    )
    r = run_isolated(code, ENV)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == {"/shariah/runs": True, "/shariah/runs/{run_id}/resume": True}
