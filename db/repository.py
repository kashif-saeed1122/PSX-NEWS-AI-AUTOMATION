"""Dual-write repository — all DB writes go through this module.

Every function is **idempotent** (upsert / dedupe-on-key) and wrapped by the
caller in try/except so a Postgres outage never breaks the JSON-based path.

Shapes accepted here match what the scrapers and agents currently produce —
no transformation needed at the call site.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import date as _date, datetime, timezone
from typing import Iterable

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError

from db.session import SessionLocal
from db.models import (
    IndexSnapshot,
    NccplInsiderTransaction,
    NccplSignal,
    NewsArticle,
    Stock,
    StockPrice,
)

logger = logging.getLogger(__name__)


# ─── helpers ─────────────────────────────────────────────────────

def _pf(v) -> float | None:
    if v is None:
        return None
    try:
        return float(str(v).replace(",", "").replace("%", "").strip())
    except (ValueError, TypeError):
        return None


def _pi(v) -> int | None:
    f = _pf(v)
    return int(f) if f is not None else None


def _hash(*parts: str) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(str(p or "").encode("utf-8"))
    return h.hexdigest()[:32]


def _shariah_listed(listed_in: str) -> tuple[bool, list[str]]:
    """Return (is_shariah, listed_in_array)."""
    items = [x.strip() for x in (listed_in or "").split(",") if x.strip()]
    shariah = any(x in ("KMI30", "KMIALLSHR") for x in items)
    return shariah, items


# ═══════════════════════════════════════════════════════════════════
#   A.  MARKET DATA  (called by scrapers/fetch_and_save.py)
# ═══════════════════════════════════════════════════════════════════


def upsert_stocks_from_psx(all_stocks: Iterable[dict]) -> int:
    """Upsert one row per symbol in `stocks`. Returns count touched."""
    rows = []
    for s in all_stocks:
        sym = (s.get("SYMBOL") or "").strip()
        if not sym:
            continue
        shariah, listed = _shariah_listed(s.get("LISTED IN", ""))
        rows.append({
            "symbol":    sym,
            "company":   s.get("COMPANY NAME") or s.get("COMPANY") or "",
            "sector":    s.get("SECTOR") or "",
            "listed_in": listed,
            "shariah":   shariah,
        })
    if not rows:
        return 0

    with SessionLocal() as session:
        stmt = pg_insert(Stock).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol"],
            set_={
                "company":   stmt.excluded.company,
                "sector":    stmt.excluded.sector,
                "listed_in": stmt.excluded.listed_in,
                "shariah":   stmt.excluded.shariah,
            },
        )
        session.execute(stmt)
        session.commit()
    return len(rows)


def upsert_stock_prices(all_stocks: Iterable[dict], on: _date | None = None) -> int:
    """Insert today's OHLCV row per stock (replaces any existing row for the day)."""
    day = on or _date.today()
    rows = []
    for s in all_stocks:
        sym = (s.get("SYMBOL") or "").strip()
        if not sym:
            continue
        close = _pf(s.get("CURRENT") or s.get("LDCP"))
        if not close:
            continue
        rows.append({
            "symbol":     sym,
            "ts":         day,
            # Real session OPEN when the portal provides it; LDCP/close otherwise.
            "open":       _pf(s.get("OPEN")) or _pf(s.get("LDCP")) or close,
            "high":       _pf(s.get("HIGH")) or close,
            "low":        _pf(s.get("LOW"))  or close,
            "close":      close,
            "ldcp":       _pf(s.get("LDCP")),
            "volume":     _pi(s.get("VOLUME")),
            "change_pct": (lambda v: v if v is not None and abs(v) < 1000 else None)(_pf(s.get("CHANGE (%)"))),
            "source":     "psx",
        })
    if not rows:
        return 0

    with SessionLocal() as session:
        stmt = pg_insert(StockPrice).values(rows)
        # The live PSX scrape is authoritative for its session: it overwrites a
        # yfinance-backfilled row for the same day (source flips to 'psx').
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "ts"],
            set_={
                "open":       stmt.excluded.open,
                "high":       stmt.excluded.high,
                "low":        stmt.excluded.low,
                "close":      stmt.excluded.close,
                "ldcp":       stmt.excluded.ldcp,
                "volume":     stmt.excluded.volume,
                "change_pct": stmt.excluded.change_pct,
                "source":     stmt.excluded.source,
            },
        )
        session.execute(stmt)
        session.commit()
    return len(rows)


def upsert_index_snapshots(indices_live: dict, on: _date | None = None) -> int:
    """`indices_live` is the dict-of-dicts shape from fetch_psx_portal."""
    day = on or _date.today()
    rows = []
    for name, idx in (indices_live or {}).items():
        if not name:
            continue
        rows.append({
            "index_name": name[:32],
            "ts":         day,
            "level":      _pf(idx.get("level")),
            "change_pct": _pf(idx.get("change_pct")),
        })
    if not rows:
        return 0

    with SessionLocal() as session:
        stmt = pg_insert(IndexSnapshot).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["index_name", "ts"],
            set_={"level": stmt.excluded.level, "change_pct": stmt.excluded.change_pct},
        )
        session.execute(stmt)
        session.commit()
    return len(rows)


def upsert_news_articles(articles: Iterable[dict], source_label: str) -> int:
    """Dedupe by url_hash (sha1 of title+url+source). Accepts a flat list of dicts
    with keys: title, summary, link/url, published/date, sectors?, companies?
    """
    rows = []
    for a in articles or []:
        title = (a.get("title") or "").strip()
        if not title:
            continue
        url = a.get("link") or a.get("url") or ""
        url_hash = _hash(title, url, source_label)
        published_at = None
        for k in ("published", "date", "pub_date"):
            v = a.get(k)
            if v:
                try:
                    from email.utils import parsedate_to_datetime
                    published_at = parsedate_to_datetime(v)
                except Exception:
                    try:
                        published_at = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
                    except Exception:
                        published_at = None
                if published_at:
                    if published_at.tzinfo is None:
                        published_at = published_at.replace(tzinfo=timezone.utc)
                    break

        rows.append({
            "source":       source_label[:64],
            "title":        title,
            "summary":      (a.get("summary") or "")[:2000],
            "url":          url,
            "published_at": published_at,
            "sectors":      a.get("sectors")   or [],
            "companies":    a.get("companies") or [],
            "url_hash":     url_hash,
        })
    if not rows:
        return 0

    with SessionLocal() as session:
        stmt = pg_insert(NewsArticle).values(rows)
        # On duplicate url_hash — leave the original. (Avoids overwriting older
        # published_at metadata with re-scraped versions.)
        stmt = stmt.on_conflict_do_nothing(index_elements=["url_hash"])
        session.execute(stmt)
        session.commit()
    return len(rows)


# ═══════════════════════════════════════════════════════════════════
#   B.  NCCPL  (called by scrapers/fetch_and_save.py after nccpl scrape)
# ═══════════════════════════════════════════════════════════════════


def save_nccpl_signals(insider: dict, fipi: dict) -> int:
    """Flatten the insider + FIPI signal sets into nccpl_signals rows.
    Idempotent — dedupes on (source, doc_id) where doc_id is hashed.
    """
    now = datetime.now(timezone.utc)
    rows: list[dict] = []

    def _emit(items: list[dict] | None, source: str, direction: str):
        for it in items or []:
            sym = (it.get("symbol") or "").strip().upper()
            if not sym:
                continue
            summary = (it.get("summary") or "")[:500]
            strength = (it.get("signal_strength") or "MEDIUM")[:16]
            doc_id = _hash(source, direction, sym, summary, now.strftime("%Y-%m-%d"))
            rows.append({
                "symbol":    sym,
                "source":    source,
                "direction": direction,
                "strength":  strength,
                "summary":   summary,
                "filed_at":  now,
                "doc_id":    doc_id,
            })

    _emit(insider.get("buy_signals")      if insider else None, "insider", "BUY")
    _emit(insider.get("sell_signals")     if insider else None, "insider", "SELL")
    _emit(insider.get("activity_signals") if insider else None, "insider", "ACTIVITY")
    _emit(fipi.get("foreign_buying")      if fipi    else None, "fipi",    "BUY")
    _emit(fipi.get("foreign_selling")     if fipi    else None, "fipi",    "SELL")

    if not rows:
        return 0

    with SessionLocal() as session:
        stmt = pg_insert(NccplSignal).values(rows)
        stmt = stmt.on_conflict_do_nothing(index_elements=["source", "doc_id"])
        session.execute(stmt)
        session.commit()
    return len(rows)


def save_insider_transactions(insider: dict) -> int:
    """Persist row-level insider disclosure filings.

    Idempotent on `doc_key` — uses PSX doc_id when available, falls back to
    a hash of (symbol, date, title, action, person) so re-runs don't duplicate
    rows for filings that lack a doc_id. Rows missing a symbol are skipped.
    Symbols not yet in the `stocks` table are also skipped to avoid breaking
    the FK constraint (the next PSX scrape will create them)."""
    txs = (insider or {}).get("transactions") or []
    if not txs:
        return 0

    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        known = {s for (s,) in session.query(Stock.symbol).all()}

    rows: list[dict] = []
    for t in txs:
        sym = (t.get("symbol") or "").strip().upper()
        if not sym or sym not in known:
            continue
        doc_id = (t.get("doc_id") or "").strip()
        doc_key = doc_id or _hash(
            sym,
            t.get("date") or "",
            t.get("title") or "",
            t.get("action") or "",
            t.get("person") or "",
        )
        rows.append({
            "doc_key":          doc_key[:96],
            "symbol":           sym,
            "company":          (t.get("company") or "")[:255] or None,
            "title":            t.get("title") or None,
            "filed_date":       (t.get("date") or "")[:32] or None,
            "transaction_date": (t.get("transaction_date") or "")[:32] or None,
            "action":           (t.get("action") or "UNKNOWN")[:16],
            "person":           (t.get("person") or "")[:255] or None,
            "role":             (t.get("role") or "")[:128] or None,
            "quantity":         int(t.get("quantity") or 0) or None,
            "price":            float(t.get("price") or 0) or None,
            "value":            float(t.get("value") or 0) or None,
            "market":           (t.get("market") or "")[:16] or None,
            "signal_strength":  (t.get("signal_strength") or "")[:16] or None,
            "doc_id":           doc_id[:64] or None,
            "pdf_url":          t.get("pdf_url") or None,
            "gif_url":          t.get("gif_url") or None,
            "ocr_source":       (t.get("ocr_source") or "")[:32] or None,
            "filed_at":         now,
        })

    if not rows:
        return 0

    with SessionLocal() as session:
        stmt = pg_insert(NccplInsiderTransaction).values(rows)
        stmt = stmt.on_conflict_do_nothing(index_elements=["doc_key"])
        session.execute(stmt)
        session.commit()
    return len(rows)


# ═══════════════════════════════════════════════════════════════════
#   C.  AI OUTPUTS  (called by news_agent / trading_agent / crew)
# ═══════════════════════════════════════════════════════════════════


# ─── Convenience wrapper used by callers ──────────────────────────

def safe(fn, *args, **kwargs):
    """Run a repository call, swallow DB errors with a log line.
    Use this from caller code so a Postgres outage NEVER breaks the JSON path.
    """
    try:
        return fn(*args, **kwargs)
    except SQLAlchemyError as e:
        logger.warning("DB write failed in %s: %s", fn.__name__, e)
    except Exception as e:
        logger.warning("Unexpected error in %s: %s", fn.__name__, e)
    return None
