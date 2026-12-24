"""
News relevance x impact x time-decay weighting + "priced-in" check.

Recommendation implemented here (agreed in the plan):
  * 30-day lookback; the weight, not a hard cutoff, decides what matters.
  * Half-life depends on the event class — results/dividends matter for ~2
    weeks, policy/macro ~1.5 weeks, sector news ~1 week, market chatter 2 days.
  * Age is counted in trading (business) days.
  * Price-reaction check: if the stock already moved strongly in the news'
    direction since publication, the catalyst is flagged as priced in, so the
    model does not treat stale news as fresh.

Pure functions — the caller supplies articles and candles.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Optional

import numpy as np

from agents.shariah.features import parse_date, _r

HALF_LIFE = {"corporate": 10.0, "policy": 7.0, "sector": 5.0, "market": 2.0}
RELEVANCE = {"company": 1.0, "sector": 0.6, "macro": 0.35, "market": 0.2}
DEFAULT_IMPACT = 5  # /10, when no analysed story covers the article

_CORPORATE = re.compile(
    r"\b(profit|earnings|eps|dividend|payout|bonus|right(s)? issue|board meeting|"
    r"financial results|quarterly|half[- ]year|annual results|acquisition|merger|"
    r"buy-?back|material information|book closure|capex|expansion|commission(ed|ing)|"
    r"order|contract|tender|ipo|delist)\b", re.I)
_POLICY = re.compile(
    r"\b(sbp|state bank|policy rate|interest rate|monetary policy|imf|budget|"
    r"rupee|pkr|dollar|exchange rate|inflation|cpi|crude|oil price|brent|"
    r"circular debt|petroleum levy|gas price|tariff|tax|fbr|current account|"
    r"remittance|reserves|t-?bill|pib|sukuk)\b", re.I)


def classify(title: str, summary: str = "", *, company_hit: bool, sector_hit: bool) -> str:
    text = f"{title} {summary}"
    if company_hit and _CORPORATE.search(text):
        return "corporate"
    if _POLICY.search(text):
        return "policy"
    if sector_hit or company_hit:
        # Company/sector news that is not a corporate action (e.g. "shares
        # surge", "sector outlook") decays like sector news.
        return "sector"
    return "market"


def match(article: dict, symbol: str, company: str, sector: str) -> tuple[bool, bool]:
    """(company_hit, sector_hit) using the ingest tags first, then text."""
    sym = symbol.upper()
    tags_co = {(c or "").upper() for c in article.get("companies") or []}
    tags_sec = {(s or "").lower() for s in article.get("sectors") or []}
    hay = f"{article.get('title', '')} {article.get('summary', '')}"
    co_hit = sym in tags_co or bool(re.search(rf"\b{re.escape(sym)}\b", hay))
    co_name = (company or "").split("(")[0].strip()
    # Use the first two words of the company name (e.g. "Lucky Cement") to avoid
    # generic suffixes ("Limited", "Pakistan") matching everything.
    short = " ".join(co_name.split()[:2])
    if not co_hit and len(short) >= 5:
        co_hit = short.lower() in hay.lower()
    sec = (sector or "").lower().strip()
    sec_hit = bool(sec) and (sec in tags_sec or any(sec in t or t in sec for t in tags_sec if t))
    return co_hit, sec_hit


def age_trading_days(published: Optional[date], as_of: date) -> float:
    if not published:
        return 10.0  # undated: treat as fairly old rather than fresh
    return float(max(0, np.busday_count(published, as_of)))


def priced_in(direction: str, published: Optional[date], candles: list[dict]) -> tuple[Optional[float], str]:
    """Return (% move since the last close before publication, label).

    label: none | partial | largely | contrary | unknown
    """
    if not published or not candles:
        return None, "unknown"
    before = [c for c in candles if parse_date(c["date"]) and parse_date(c["date"]) < published]
    if not before:
        return None, "unknown"
    base = float(before[-1]["close"])
    last = float(candles[-1]["close"])
    move = _r((last - base) / base * 100) if base else None
    if move is None or direction not in ("POSITIVE", "NEGATIVE"):
        return move, "unknown"
    signed = move if direction == "POSITIVE" else -move
    if signed >= 8:
        return move, "largely"
    if signed >= 3:
        return move, "partial"
    if signed <= -3:
        return move, "contrary"
    return move, "none"


def weigh_articles(articles: list[dict], *, symbol: str, company: str, sector: str,
                   as_of: date, candles: list[dict], story_impacts: Optional[dict] = None,
                   lookback_days: int = 30) -> list[dict]:
    """Score every article and return the relevant ones sorted by weight desc.

    story_impacts: optional {normalized_title: {"impact": POSITIVE|NEGATIVE|NEUTRAL,
    "impact_score": 1-10}} from the News Analyst's analysed stories.
    """
    story_impacts = story_impacts or {}
    out = []
    for a in articles:
        pub = parse_date(a.get("published_at") or a.get("date"))
        if pub and (as_of - pub).days > lookback_days:
            continue
        co_hit, sec_hit = match(a, symbol, company, sector)
        cls = classify(a.get("title", ""), a.get("summary", ""), company_hit=co_hit, sector_hit=sec_hit)
        if co_hit:
            rel_key = "company"
        elif sec_hit:
            rel_key = "sector"
        elif cls == "policy":
            rel_key = "macro"
        else:
            continue  # unrelated market chatter for this stock — not evidence
        story = story_impacts.get(_norm(a.get("title", ""))) or {}
        impact = int(story.get("impact_score") or DEFAULT_IMPACT)
        direction = story.get("impact") or "UNKNOWN"
        age = age_trading_days(pub, as_of)
        decay = 0.5 ** (age / HALF_LIFE[cls])
        weight = RELEVANCE[rel_key] * (impact / 10) * decay
        move, pi_label = priced_in(direction, pub, candles) if rel_key != "macro" else (None, "unknown")
        out.append({
            "id": a.get("id"),
            "title": a.get("title", ""),
            "source": a.get("source", ""),
            "url": a.get("url") or a.get("link") or "",
            "published": pub.isoformat() if pub else None,
            "age_trading_days": age,
            "event_class": cls,
            "relevance": rel_key,
            "impact": direction,
            "impact_score": impact,
            "weight": round(weight, 4),
            "move_since_pct": move,
            "priced_in": pi_label,
        })
    out.sort(key=lambda x: (x["weight"], x["published"] or ""), reverse=True)
    return out


def select_top(weighted: list[dict], k: int = 8, max_macro: int = 3, min_weight: float = 0.01) -> list[dict]:
    picked, macro = [], 0
    for w in weighted:
        if w["weight"] < min_weight:
            break
        if w["relevance"] == "macro":
            if macro >= max_macro:
                continue
            macro += 1
        picked.append(w)
        if len(picked) >= k:
            break
    return picked


def _norm(t: str) -> str:
    return re.sub(r"\W+", " ", (t or "").lower()).strip()


def norm_title(t: str) -> str:
    return _norm(t)
