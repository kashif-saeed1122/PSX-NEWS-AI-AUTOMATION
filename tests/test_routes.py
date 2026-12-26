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
