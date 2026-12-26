"""DB read layer — reconstructs the exact JSON shapes the API + agents expect,
sourced entirely from Postgres (no JSON files).

This is the read-side counterpart to repository.py (the write-side). Everything
here is read-only and returns plain dicts/lists shaped to match what the
frontend pages and legacy agents already consume, so callers swap a
`json.load(open(...))` for a `reads.something()` with no shape change.
"""
from __future__ import annotations

from datetime import date as _date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select, text

from db.session import SessionLocal
from db.models import (
    NccplInsiderTransaction,
    NccplSignal,
    NewsArticle,
    Pick,
    PickOutcome,
    Stock,
    StockPrice,
    TradingReport,
)

# Indices we surface as cards / use for portfolio grouping.
DISPLAY_INDICES = ["KSE100", "KSE100PR", "KMI30", "KMIALLSHR"]


# ─── formatting helpers ──────────────────────────────────────────

def _num_str(v, dp: int = 2) -> str:
    """Format a DB numeric as the string shape the PSX portal/agents expect."""
    if v is None:
        return ""
    try:
        f = float(v)
        return f"{f:.{dp}f}"
    except (ValueError, TypeError):
        return str(v)


def _int_str(v) -> str:
    if v is None:
        return "0"
    try:
        return str(int(float(v)))
    except (ValueError, TypeError):
        return "0"


def _pf(v) -> float:
    try:
        return float(str(v).replace(",", "").replace("%", "").strip())
    except (ValueError, TypeError, AttributeError):
        return 0.0


# ─── latest-price snapshot ───────────────────────────────────────

def _latest_prices(session) -> dict[str, dict]:
    """symbol -> latest stock_prices row (most recent ts per symbol)."""
    rows = session.execute(text(
        "SELECT DISTINCT ON (symbol) symbol, ts, open, high, low, close, ldcp, "
        "volume, change_pct FROM stock_prices ORDER BY symbol, ts DESC"
    )).mappings().all()
    return {r["symbol"]: dict(r) for r in rows}


def _latest_indices(session) -> dict[str, dict]:
    rows = session.execute(text(
        "SELECT DISTINCT ON (index_name) index_name, ts, level, change_pct "
        "FROM index_snapshots ORDER BY index_name, ts DESC"
    )).mappings().all()
    return {r["index_name"]: dict(r) for r in rows}


def _stock_row(stock: Stock, price: Optional[dict]) -> dict:
    """Build one all_stocks entry in PSX-portal string shape."""
    price = price or {}
    listed = stock.listed_in or []
    close = price.get("close")
    ldcp = price.get("ldcp")
    return {
        "SYMBOL":      stock.symbol,
        "COMPANY NAME": stock.company or "",
        "SECTOR":      stock.sector or "UNKNOWN",
        "LISTED IN":   ", ".join(listed),
        "LDCP":        _num_str(ldcp),
        "OPEN":        _num_str(price.get("open")),
        "HIGH":        _num_str(price.get("high")),
        "LOW":         _num_str(price.get("low")),
        "CURRENT":     _num_str(close),
        "CHANGE (%)":  _num_str(price.get("change_pct")),
        "VOLUME":      _int_str(price.get("volume")),
    }


# ─── PSX portal dict (replaces 04_psx_data_portal.json) ──────────

def psx_portal_dict() -> dict:
    """Reconstruct the full PSX portal payload from the DB.

    Shape matches fetch_and_save.fetch_psx_portal()'s output closely enough for
    every consumer: all_stocks, by_index, by_sector, indices_computed, fetched_at.
    """
    with SessionLocal() as session:
        stocks = session.query(Stock).all()
        prices = _latest_prices(session)
        idx_live = _latest_indices(session)
        last_ts = session.execute(select(func.max(StockPrice.ts))).scalar()
        last_fetch = session.execute(select(func.max(Stock.updated_at))).scalar()

    all_stocks = [_stock_row(s, prices.get(s.symbol)) for s in stocks]

    by_index: dict[str, list] = {}
    by_sector: dict[str, list] = {}
    for row in all_stocks:
        for idx in [x.strip() for x in row["LISTED IN"].split(",") if x.strip()]:
            by_index.setdefault(idx, []).append(row)
        by_sector.setdefault(row["SECTOR"] or "UNKNOWN", []).append(row)

    # Breadth / momentum per display index, computed from the price rows.
    indices_computed: dict[str, dict] = {}
    for idx_name in DISPLAY_INDICES:
        idx_rows = by_index.get(idx_name, [])
        if not idx_rows:
            continue
        adv = dec = unc = 0
        total_vol = 0
        changes = []
        for r in idx_rows:
            chg = _pf(r["CHANGE (%)"])
            changes.append(chg)
            total_vol += int(_pf(r["VOLUME"]))
            if chg > 0:
                adv += 1
            elif chg < 0:
                dec += 1
            else:
                unc += 1
        avg_chg = round(sum(changes) / len(changes), 2) if changes else 0
        entry = {
            "name":      idx_name,
            "stocks":    len(idx_rows),
            "advancing": adv,
            "declining": dec,
            "unchanged": unc,
            "avg_chg":   avg_chg,
            "total_vol": total_vol,
        }
        live = idx_live.get(idx_name)
        if live:
            entry["level"] = float(live["level"]) if live.get("level") is not None else None
            entry["change_pct"] = float(live["change_pct"]) if live.get("change_pct") is not None else None
        indices_computed[idx_name] = entry

    fetched_at = (
        last_fetch.strftime("%Y-%m-%d %H:%M:%S") if last_fetch
        else (last_ts.isoformat() if last_ts else "")
    )

    return {
        "source":            "Postgres (psx_dashboard)",
        "fetched_at":        fetched_at,
        "trading_day":       last_ts.isoformat() if last_ts else "",
        "all_stocks":        all_stocks,
        "by_index":          by_index,
        "by_sector":         by_sector,
        "indices_computed":  indices_computed,
        "indices":           [],   # raw scrape table no longer kept
        "indices_live":      idx_live and {k: {kk: (float(vv) if isinstance(vv, (int, float)) or vv is None else vv) for kk, vv in v.items() if kk in ("level", "change_pct")} for k, v in idx_live.items()} or {},
        "errors":            [],
    }


# ─── live watchlist (replaces /stocks/live file read) ────────────

def live_watchlist(symbols: list[str]) -> list[dict]:
    sym_set = {s.upper() for s in symbols}
    with SessionLocal() as session:
        prices = _latest_prices(session)
    out = []
    for sym in symbols:
        p = prices.get(sym) or prices.get(sym.upper())
        if not p:
            continue
        close = float(p["close"]) if p.get("close") is not None else 0.0
        ldcp = float(p["ldcp"]) if p.get("ldcp") is not None else close
        chg = round(close - ldcp, 2)
        chgp = float(p["change_pct"]) if p.get("change_pct") is not None else (
            round(chg / ldcp * 100, 2) if ldcp else 0
        )
        out.append({
            "symbol":     sym,
            "price":      round(close, 2),
            "change":     chg,
            "change_pct": chgp,
            "volume":     int(p["volume"]) if p.get("volume") is not None else 0,
            "open":       float(p["open"]) if p.get("open") is not None else close,
            "high":       float(p["high"]) if p.get("high") is not None else close,
            "low":        float(p["low"]) if p.get("low") is not None else close,
            "updated":    p["ts"].isoformat() if p.get("ts") else "",
        })
    return out


def today_candle(symbol: str) -> Optional[dict]:
    """Latest stored candle for a symbol (used to stitch onto yfinance history)."""
    with SessionLocal() as session:
        p = session.execute(text(
            "SELECT ts, open, high, low, close, ldcp, volume FROM stock_prices "
            "WHERE symbol = :s ORDER BY ts DESC LIMIT 1"
        ), {"s": symbol.upper()}).mappings().first()
    if not p or p.get("close") is None:
        return None
    close = float(p["close"])
    open_ = float(p["open"]) if p.get("open") is not None else close
    high = float(p["high"]) if p.get("high") is not None else close
    low = float(p["low"]) if p.get("low") is not None else close
    if high < close:
        high = close
    if low > close:
        low = close
    return {
        "time":   p["ts"].strftime("%Y-%m-%d"),
        "open":   round(open_, 2),
        "high":   round(high, 2),
        "low":    round(low, 2),
        "close":  round(close, 2),
        "volume": int(p["volume"] or 0),
    }


# ─── news (replaces 01..05 news json files) ──────────────────────

# DB source label -> the file-shape bucket NewsPage expects.
_NEWS_SOURCE_MAP = {
    "Google News":   "google_news",
    "Dawn Business": "dawn_business",
    "Profit.pk":     "profit_pakistan",
    "General News":  "general_news",
}


def _article_out(a: NewsArticle) -> dict:
    return {
        "title":     a.title,
        "summary":   a.summary or "",
        "published": a.published_at.isoformat() if a.published_at else "",
        "date":      a.published_at.isoformat() if a.published_at else "",
        "link":      a.url or "",
        "source":    a.source,
    }


def news_by_source_dict(limit_per_source: int = 60) -> dict:
    """Reconstruct the source-keyed shape /data/news used to return from files."""
    out = {
        "google_news":     {"source": "Google News RSS", "articles": []},
        "dawn_business":   {"source": "Dawn Business", "rss": {"articles": []}},
        "profit_pakistan": {"source": "Profit Pakistan", "rss": {"articles": []}},
        "general_news":    {"source": "General Pakistan News (Macro & Geopolitical)", "articles": []},
    }
    with SessionLocal() as session:
        rows = (
            session.query(NewsArticle)
            .order_by(NewsArticle.published_at.desc().nullslast(), NewsArticle.ingested_at.desc())
            .limit(limit_per_source * 4)
            .all()
        )
    counts: dict[str, int] = {}
    for a in rows:
        bucket = _NEWS_SOURCE_MAP.get(a.source)
        if not bucket:
            continue
        if counts.get(bucket, 0) >= limit_per_source:
            continue
        counts[bucket] = counts.get(bucket, 0) + 1
        art = _article_out(a)
        if bucket in ("dawn_business", "profit_pakistan"):
            out[bucket]["rss"]["articles"].append(art)
        else:
            out[bucket]["articles"].append(art)
    return out


# ─── NCCPL (replaces 06/07 nccpl json files) ─────────────────────

def _nccpl_rows(session, source: str):
    return (
        session.query(NccplSignal)
        .filter(NccplSignal.source == source)
        .order_by(NccplSignal.filed_at.desc())
        .all()
    )


def nccpl_insider_dict(days_back: int = 7) -> dict:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    with SessionLocal() as session:
        rows = _nccpl_rows(session, "insider")
        tx_rows = (
            session.query(NccplInsiderTransaction)
            .filter(NccplInsiderTransaction.filed_at >= cutoff)
            .order_by(NccplInsiderTransaction.filed_at.desc())
            .all()
        )

    buy, sell, act = [], [], []
    for r in rows:
        item = {"symbol": r.symbol, "signal_strength": r.strength, "summary": r.summary}
        if r.direction == "BUY":
            buy.append(item)
        elif r.direction == "SELL":
            sell.append(item)
        else:
            act.append(item)

    transactions = [{
        "date":            t.filed_date or "",
        "symbol":          t.symbol,
        "company":         t.company or "",
        "title":           t.title or "",
        "action":          t.action or "UNKNOWN",
        "person":          t.person or "",
        "role":            t.role or "",
        "quantity":        int(t.quantity) if t.quantity is not None else 0,
        "price":           float(t.price) if t.price is not None else 0.0,
        "value":           float(t.value) if t.value is not None else 0.0,
        "market":          t.market or "",
        "signal_strength": t.signal_strength or "LOW",
        "doc_id":          t.doc_id or "",
        "pdf_url":         t.pdf_url or "",
        "gif_url":         t.gif_url or "",
        "ocr_source":      t.ocr_source,
    } for t in tx_rows]

    return {
        "source":           "NCCPL Insider (Postgres)",
        "total_found":      len(rows),
        "days_back":        days_back,
        "transactions":     transactions,
        "buy_signals":      buy,
        "sell_signals":     sell,
        "activity_signals": act,
        "fetched_at":       rows[0].filed_at.isoformat() if rows else "",
    }


def nccpl_lines_for_symbol(symbol: str) -> list[str]:
    sym = symbol.upper()
    with SessionLocal() as session:
        rows = (
            session.query(NccplSignal)
            .filter(NccplSignal.symbol == sym)
            .order_by(NccplSignal.filed_at.desc())
            .all()
        )
    lines = []
    for r in rows:
        if r.source == "insider":
            label = {"BUY": "INSIDER BUY", "SELL": "INSIDER SELL"}.get(r.direction, "INSIDER ACTIVITY")
        else:
            label = "FOREIGN NET BUY" if r.direction == "BUY" else "FOREIGN NET SELL"
        lines.append(f"{label} [{r.strength}]: {r.summary}")
    return lines or ["No NCCPL insider or FIPI activity recorded for this stock."]


# ─── past calls (picks + pick_outcomes) ──────────────────────────

def stock_call_history_text(symbol: str) -> str:
    """Past BUY/AVOID calls + outcomes for a symbol, from picks + pick_outcomes."""
    sym = symbol.upper()
    with SessionLocal() as session:
        rows = (
            session.query(Pick, PickOutcome, TradingReport)
            .join(TradingReport, Pick.report_id == TradingReport.id)
            .outerjoin(PickOutcome, PickOutcome.pick_id == Pick.id)
            .filter(Pick.symbol == sym)
            .order_by(TradingReport.report_date.desc())
            .limit(10)
            .all()
        )
    if not rows:
        return f"No past calls recorded for {symbol}."
    lines = [f"Past calls on {symbol}:"]
    for pick, outcome, tr in rows:
        d = tr.report_date.isoformat() if tr.report_date else "?"
        result = outcome.result if outcome else "PENDING"
        actual = f"{outcome.actual_change_pct}%" if outcome and outcome.actual_change_pct is not None else "?"
        lines.append(f"  {d} | {pick.call_type:5s} | conf:{(pick.confidence or '?'):6s} | actual:{actual:>8s} | {result}")
    return "\n".join(lines)


# ─── data freshness (replaces /data/status file mtimes) ──────────

def data_status() -> dict:
    with SessionLocal() as session:
        last_news = session.execute(select(func.max(NewsArticle.ingested_at))).scalar()
        last_price = session.execute(select(func.max(StockPrice.ts))).scalar()
        last_stock = session.execute(select(func.max(Stock.updated_at))).scalar()
        n_news = session.execute(select(func.count(NewsArticle.id))).scalar()
        n_stocks = session.execute(select(func.count(Stock.symbol))).scalar()
        n_nccpl = session.execute(select(func.count(NccplSignal.id))).scalar()
        last_report = session.execute(select(func.max(TradingReport.report_date))).scalar()

    def _meta(exists, when_dt):
        if not exists:
            return {"exists": False}
        age_h = None
        if when_dt:
            if isinstance(when_dt, _date) and not isinstance(when_dt, datetime):
                when_dt = datetime(when_dt.year, when_dt.month, when_dt.day, tzinfo=timezone.utc)
            ref = when_dt if when_dt.tzinfo else when_dt.replace(tzinfo=timezone.utc)
            age_h = round((datetime.now(timezone.utc) - ref).total_seconds() / 3600, 1)
        return {
            "exists": True,
            "last_modified": when_dt.isoformat() if when_dt else None,
            "age_hours": age_h,
            "stale": (age_h is not None and age_h > 6),
        }

    news_meta = _meta(bool(n_news), last_news)
    psx_meta = _meta(bool(n_stocks), last_stock or last_price)
    return {
        "google_news":     news_meta,
        "dawn_business":   news_meta,
        "profit_pakistan": news_meta,
        "psx_data":        psx_meta,
        "general_news":    news_meta,
        "nccpl":           _meta(bool(n_nccpl), None),
        "latest_report":   last_report.isoformat() if last_report else None,
        "counts":          {"stocks": n_stocks, "news": n_news, "nccpl": n_nccpl},
    }
