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


def _outcome(result: object) -> tuple[int, Optional[str]]:
    """(articles saved, error) from a fetcher's returned dict. The real fetchers
    catch their own exceptions and report them as result["error"] (or
    result["rss"]["error"]); saved articles live in "articles" or "rss.articles"."""
    data = result if isinstance(result, dict) else {}
    rss = data.get("rss") if isinstance(data.get("rss"), dict) else {}
    count = len(data.get("articles") or []) + len(rss.get("articles") or [])
    error = data.get("error") or rss.get("error")
    if count == 0:
        return 0, str(error) if error else "no articles returned"
    return count, None


def refresh_news(fetchers: Optional[list[Fetcher]] = None) -> dict:
    """Run each fetcher in order.
    Returns {"ok", "sources": [{"name", "ok", "articles", "error"}]}; a source
    fails if it raises, reports an error, or saves no articles."""
    sources = []
    for name, fetch in (fetchers if fetchers is not None else _default_fetchers()):
        try:
            count, error = _outcome(fetch())
        except Exception as e:  # one bad source must not stop the rest
            count, error = 0, f"{type(e).__name__}: {e}"
        sources.append({"name": name, "ok": error is None, "articles": count, "error": error})
    return {"ok": all(s["ok"] for s in sources), "sources": sources}
