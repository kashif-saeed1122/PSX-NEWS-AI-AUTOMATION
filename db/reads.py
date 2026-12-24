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
    IndexSnapshot,
    NccplInsiderTransaction,
    NccplSignal,
    NewsArticle,
    Pick,
    PickOutcome,
    Post,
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


def recent_news_flat(days: int = 2) -> list[dict]:
    """Flat newest-first article list for the analysis engine.

    Returns {title, source, date, link}. Includes undated rows (can't filter).
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with SessionLocal() as session:
        rows = (
            session.query(NewsArticle)
            .filter((NewsArticle.published_at.is_(None)) | (NewsArticle.published_at >= cutoff))
            .order_by(NewsArticle.published_at.desc().nullslast(), NewsArticle.ingested_at.desc())
            .limit(400)
            .all()
        )
    seen, out = set(), []
    for a in rows:
        t = (a.title or "").strip()
        if not t or t in seen:
            continue
        seen.add(t)
        out.append({
            "title":   t,
            "source":  a.source,
            "summary": a.summary or "",
            "date":    a.published_at.isoformat() if a.published_at else "",
            "link":    a.url or "",
        })
    return out


def _news_row_out(a) -> dict:
    """Article shape (with id) for the per-stock news picker / id resolution."""
    return {
        "id":           a.id,
        "source":       a.source,
        "title":        a.title,
        "summary":      a.summary or "",
        "published_at": a.published_at.isoformat() if a.published_at else "",
        "url":          a.url or "",
    }


def news_for_symbol(symbol: str, company: str = "", days: int = 7, limit: int = 40) -> list[dict]:
    """Already-fetched articles relevant to a stock, for the per-stock news
    picker. Matches on the companies[] tag, the ticker, or the company name in
    the title/summary. Returns rows WITH their id so a selected-run can store
    exactly which articles the user chose."""
    sym = (symbol or "").upper().strip()
    co  = (company or "").lower().split("(")[0].strip()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with SessionLocal() as session:
        rows = (
            session.query(NewsArticle)
            .filter((NewsArticle.published_at.is_(None)) | (NewsArticle.published_at >= cutoff))
            .order_by(NewsArticle.published_at.desc().nullslast(), NewsArticle.ingested_at.desc())
            .limit(400)
            .all()
        )
    out = []
    for a in rows:
        companies = [(c or "").upper() for c in (a.companies or [])]
        hay = f"{a.title or ''} {a.summary or ''}".lower()
        if (sym in companies
                or sym.lower() in hay
                or (co and len(co) >= 3 and co in hay)):
            out.append(_news_row_out(a))
        if len(out) >= limit:
            break
    return out


def articles_by_ids(ids: list[int]) -> list[dict]:
    """Resolve a list of news_article ids to article dicts (for a run snapshot)."""
    ids = [int(i) for i in (ids or []) if str(i).strip().isdigit()]
    if not ids:
        return []
    with SessionLocal() as session:
        rows = session.query(NewsArticle).filter(NewsArticle.id.in_(ids)).all()
    return [_news_row_out(a) for a in rows]


def latest_story_impacts(days: int = 7) -> dict:
    """Net news-sentiment from the latest briefing's analysed stories, keyed by
    company ticker and by sector. POSITIVE adds the story's impact magnitude,
    NEGATIVE subtracts it. Used by the best-stocks screener's news factor.

    Returns {"by_company": {SYM: score}, "by_sector": {sector_lower: score},
             "overall": "BULLISH|BEARISH|..."}.
    """
    from db.models import NewsBriefing, NewsStory
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).date()
    with SessionLocal() as session:
        nb = (
            session.query(NewsBriefing)
            .order_by(NewsBriefing.briefing_date.desc())
            .first()
        )
        if not nb:
            return {"by_company": {}, "by_sector": {}, "overall": ""}
        stale = bool(nb.briefing_date and nb.briefing_date < cutoff)
        stories = session.query(NewsStory).filter(NewsStory.briefing_id == nb.id).all()
        overall = nb.overall_sentiment or ""
    by_company: dict = {}
    by_sector: dict = {}
    for s in stories:
        mag = abs(int(s.impact_score or 0)) or 1
        sign = 1 if s.impact == "POSITIVE" else (-1 if s.impact == "NEGATIVE" else 0)
        val = sign * mag
        if not val:
            continue
        for c in (s.companies or []):
            k = (c or "").upper().strip()
            if k:
                by_company[k] = by_company.get(k, 0) + val
        for sec in (s.sectors or []):
            k = (sec or "").lower().strip()
            if k:
                by_sector[k] = by_sector.get(k, 0) + val
    return {"by_company": by_company, "by_sector": by_sector, "overall": overall, "stale": stale}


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


def nccpl_fipi_dict() -> dict:
    with SessionLocal() as session:
        rows = _nccpl_rows(session, "fipi")
    fb, fs = [], []
    for r in rows:
        item = {"symbol": r.symbol, "signal_strength": r.strength, "summary": r.summary}
        (fb if r.direction == "BUY" else fs).append(item)
    return {
        "source":          "NCCPL FIPI (Postgres)",
        "total_found":     len(rows),
        "foreign_buying":  fb,
        "foreign_selling": fs,
        "fetched_at":      rows[0].filed_at.isoformat() if rows else "",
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


# ─── trading reports + picks (replaces reports/*.json) ───────────

def _picks_to_portfolios(picks: list[Pick]) -> dict:
    """Group Pick rows back into the conventional/shariah buy/avoid structure."""
    out = {
        "conventional_portfolio": {"buy_picks": [], "avoid_picks": []},
        "shariah_portfolio":      {"buy_picks": [], "avoid_picks": []},
    }
    for p in sorted(picks, key=lambda x: (x.portfolio, x.call_type, x.rank or 0)):
        port = f"{p.portfolio}_portfolio"
        if port not in out:
            continue
        d = {
            "rank":              p.rank,
            "symbol":            p.symbol,
            "sector":            p.sector,
            "shariah_compliant": p.shariah_compliant,
            "kmi_index":         p.kmi_index or "",
            "current_price":     p.current_price or "",
            "confidence":        p.confidence or "",
        }
        if p.call_type == "BUY":
            d.update({
                "entry_range":         p.entry_range or "",
                "target_price":        p.target_price or "",
                "stop_loss":           p.stop_loss or "",
                "upside_pct":          p.upside_pct or "",
                "holding_period":      p.holding_period or "",
                "volume_signal":       p.volume_signal or "",
                "news_catalyst":       p.news_catalyst or "",
                "price_volume_reason": p.price_volume_reason or "",
                "reasoning":           p.news_catalyst or p.price_volume_reason or "",
                "risk":                p.risk or "",
            })
            out[port]["buy_picks"].append(d)
        else:
            d.update({
                "reason":       p.reason or "",
                "reasoning":    p.reason or "",
                "risk_if_held": p.risk_if_held or "",
            })
            out[port]["avoid_picks"].append(d)
    return out


def _report_to_dict(session, tr: TradingReport) -> dict:
    picks = session.query(Pick).filter(Pick.report_id == tr.id).all()
    portfolios = _picks_to_portfolios(picks)
    return {
        "report_date": tr.report_date.isoformat() if tr.report_date else "",
        "market_overview": {
            "session_bias":      tr.session_bias or "",
            "kse100_level":      tr.kse100_level or "",
            "kse100_change_pct": tr.kse100_change_pct or "",
            "kmi30_level":       tr.kmi30_level or "",
            "market_breadth":    tr.market_breadth or "",
            "summary":           tr.summary or "",
        },
        "conventional_portfolio": portfolios["conventional_portfolio"],
        "shariah_portfolio":      portfolios["shariah_portfolio"],
        "macro_watch":            tr.macro_watch or "",
        "disclaimer":             tr.disclaimer or "",
    }


def latest_report_payload() -> Optional[dict]:
    """The {news_briefing, trading_report} payload the Report page expects."""
    with SessionLocal() as session:
        tr = (
            session.query(TradingReport)
            .order_by(TradingReport.report_date.desc())
            .first()
        )
        if not tr:
            return None
        report = _report_to_dict(session, tr)
        briefing = _briefing_for_run(session, tr.pipeline_run_id)
    return {"news_briefing": briefing, "trading_report": report}


def _briefing_for_run(session, run_id) -> dict:
    from db.models import NewsBriefing, NewsStory
    nb = (
        session.query(NewsBriefing)
        .filter(NewsBriefing.pipeline_run_id == run_id)
        .order_by(NewsBriefing.briefing_date.desc())
        .first()
    )
    if not nb:
        return {}
    stories = session.query(NewsStory).filter(NewsStory.briefing_id == nb.id).all()
    return {
        "briefing_date":     nb.briefing_date.isoformat() if nb.briefing_date else "",
        "overall_sentiment": nb.overall_sentiment,
        "sentiment_reasoning": nb.sentiment_reasoning or "",
        "macro_factors":     nb.macro_factors or {},
        "shariah_market_note": nb.shariah_market_note or "",
        "key_risks":         nb.key_risks or [],
        "key_opportunities": nb.key_opportunities or [],
        "top_stories": [
            {
                "headline":      s.headline,
                "source":        s.source,
                "impact":        s.impact,
                "impact_score":  s.impact_score,
                "what":          s.what,
                "why_it_matters": s.why_it_matters,
                "second_order_effect": s.second_order,
                "shariah_lens":  s.shariah_lens,
                "trader_action": s.trader_action,
                "sectors_affected": s.sectors or [],
                "companies_mentioned": s.companies or [],
            }
            for s in stories
        ],
    }


def reports_history(limit: int = 30) -> list[dict]:
    with SessionLocal() as session:
        reports = (
            session.query(TradingReport)
            .order_by(TradingReport.report_date.desc())
            .limit(limit)
            .all()
        )
        out = []
        for tr in reports:
            buy_count = (
                session.query(func.count(Pick.id))
                .filter(Pick.report_id == tr.id, Pick.call_type == "BUY")
                .scalar()
            )
            out.append({
                "id":        str(tr.id),
                "date":      tr.report_date.isoformat() if tr.report_date else "",
                "bias":      tr.session_bias,
                "kse100":    tr.kse100_level,
                "buy_count": buy_count or 0,
            })
    return out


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


# ─── posts (replaces posts/*.txt) ────────────────────────────────

def latest_posts_dict() -> dict:
    """Latest post per channel, in the shape the Distribution page expects."""
    channels = ["facebook", "free_whatsapp", "paid_whatsapp", "comprehensive"]
    out: dict = {"facebook": None, "free_whatsapp": None, "paid_whatsapp": None, "comprehensive": None}
    with SessionLocal() as session:
        for ch in channels:
            row = (
                session.query(Post)
                .filter(Post.channel == ch)
                .order_by(Post.created_at.desc())
                .first()
            )
            if row:
                out[ch] = {
                    "filename": f"{ch}_{row.created_at.strftime('%Y%m%d_%H%M')}",
                    "content":  row.content,
                }
    return out


# ─── price-history signals (replaces price_history.get_all_signals) ──

def price_signals() -> dict:
    """{symbol: signals_dict} computed from stock_prices history in the DB."""
    from scrapers.price_history import compute_signals
    with SessionLocal() as session:
        rows = session.execute(text(
            "SELECT symbol, ts, open, high, low, close, volume FROM ("
            "  SELECT *, row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn FROM stock_prices"
            ") t WHERE rn <= 260 ORDER BY symbol, ts ASC"
        )).mappings().all()
    by_sym: dict[str, list] = {}
    for r in rows:
        by_sym.setdefault(r["symbol"], []).append({
            "date":   r["ts"].strftime("%Y-%m-%d"),
            "open":   float(r["open"]) if r["open"] is not None else 0.0,
            "high":   float(r["high"]) if r["high"] is not None else 0.0,
            "low":    float(r["low"]) if r["low"] is not None else 0.0,
            "close":  float(r["close"]) if r["close"] is not None else 0.0,
            "volume": int(r["volume"]) if r["volume"] is not None else 0,
        })
    return {sym: compute_signals(candles) for sym, candles in by_sym.items()}


def price_signals_for(symbol: str) -> dict:
    from scrapers.price_history import compute_signals
    with SessionLocal() as session:
        rows = session.execute(text(
            "SELECT ts, open, high, low, close, volume FROM ("
            "  SELECT ts, open, high, low, close, volume FROM stock_prices"
            "  WHERE symbol = :s ORDER BY ts DESC LIMIT 260"
            ") t ORDER BY ts ASC"
        ), {"s": symbol.upper()}).mappings().all()
    candles = [{
        "date":   r["ts"].strftime("%Y-%m-%d"),
        "open":   float(r["open"]) if r["open"] is not None else 0.0,
        "high":   float(r["high"]) if r["high"] is not None else 0.0,
        "low":    float(r["low"]) if r["low"] is not None else 0.0,
        "close":  float(r["close"]) if r["close"] is not None else 0.0,
        "volume": int(r["volume"]) if r["volume"] is not None else 0,
    } for r in rows]
    return compute_signals(candles) if candles else {}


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


# ─── learning context (graded picks for the crew's self-calibration) ─

def picks_with_outcomes(days: int = 30) -> list[dict]:
    """Graded picks joined with their next-session outcomes, oldest first.

    Feeds agents.skills.learning.build_learning_context — the DB replacement
    for the old trading_history.json accuracy record.
    """
    cutoff = _date.today() - timedelta(days=days)
    with SessionLocal() as session:
        rows = (
            session.query(
                TradingReport.report_date,
                Pick.portfolio,
                Pick.call_type,
                Pick.symbol,
                Pick.sector,
                Pick.confidence,
                PickOutcome.result,
            )
            .join(Pick, Pick.report_id == TradingReport.id)
            .join(PickOutcome, PickOutcome.pick_id == Pick.id)
            .filter(TradingReport.report_date >= cutoff)
            .order_by(TradingReport.report_date.asc())
            .all()
        )
    return [
        {
            "report_date": r[0].isoformat() if r[0] else "",
            "portfolio":   r[1],
            "call":        r[2],
            "symbol":      r[3],
            "sector":      r[4] or "Unknown",
            "confidence":  r[5] or "MEDIUM",
            "result":      r[6],
        }
        for r in rows
    ]
