"""
Refresh the news feeds into the database, one source at a time.

A failing source is recorded and the rest still run, so one site being down
never blocks the others. This replaces the retired pipeline's "data only"
mode for news (the Shariah engine reads news_articles as evidence).
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, Optional

Fetcher = tuple[str, Callable[[], object]]


def _default_fetchers() -> list[Fetcher]:
    from scrapers import fetch_and_save as fas
    fas.TIMESTAMP = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return [
        ("Google News", fas.fetch_google_news),
        ("Dawn Business", fas.fetch_dawn),
        ("Profit Pakistan", fas.fetch_profit_pk),
        ("General News", fas.fetch_general_news),
    ]


def refresh_news(fetchers: Optional[list[Fetcher]] = None) -> dict:
    """Run each fetcher in order. Returns {"ok", "sources": [{"name", "ok", "error"}]}."""
    sources = []
    for name, fetch in (fetchers if fetchers is not None else _default_fetchers()):
        try:
            fetch()
            sources.append({"name": name, "ok": True, "error": None})
        except Exception as e:  # one bad source must not stop the rest
            sources.append({"name": name, "ok": False, "error": f"{type(e).__name__}: {e}"})
    return {"ok": all(s["ok"] for s in sources), "sources": sources}
