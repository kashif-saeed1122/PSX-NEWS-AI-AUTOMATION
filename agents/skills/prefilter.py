"""
Pre-filters that run BEFORE the LLM sees data.

These trim the input set deterministically so the agents only reason about
meaningful candidates, not the full universe.
"""

from __future__ import annotations

from difflib import SequenceMatcher


def dedupe_headlines(articles: list[dict], similarity: float = 0.85) -> list[dict]:
    """Drop near-duplicate headlines across sources.

    Keeps the first occurrence (which is usually the most authoritative,
    given the order in data_loaders.load_news_articles).
    """
    out: list[dict] = []
    seen_titles: list[str] = []
    for a in articles:
        title = (a.get("title") or "").strip().lower()
        if not title:
            continue
        dup = False
        for s in seen_titles:
            if SequenceMatcher(None, title, s).ratio() >= similarity:
                dup = True
                break
        if not dup:
            out.append(a)
            seen_titles.append(title)
    return out


def is_shariah_compliant(stock: dict) -> bool:
    """A stock is Shariah-compliant if listed in KMI30 or KMIALLSHR."""
    listed = stock.get("LISTED IN", "") or stock.get("kmi_index", "")
    return "KMI30" in listed or "KMIALLSHR" in listed
