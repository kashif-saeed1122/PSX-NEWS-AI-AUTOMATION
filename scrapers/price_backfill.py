"""
Backfill the latest <=200 daily sessions per symbol into `stock_prices`.

Primary source: the OFFICIAL PSX daily market-summary files
(scrapers/psx_market_summary.py) — one download per trading day covers every
symbol, raw OHLCV + LDCP (corporate actions are back-adjusted at read time).
Fallback: yfinance (`SYMBOL.KA`) only for symbols still short of history;
its rows are source='yf' and never overwrite an official PSX row. After
loading, a data-quality report is computed per symbol and stored.

CLI:
    python -m scrapers.price_backfill            # active Shariah universe
    python -m scrapers.price_backfill MEBL LUCK  # specific symbols
"""

from __future__ import annotations

import logging
import sys
import time
from datetime import date
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

PSX_SUFFIX = ".KA"


def fetch_yf(symbol: str, sessions: int = 200) -> list[dict]:
    import yfinance as yf
    df = yf.Ticker(f"{symbol}{PSX_SUFFIX}").history(period="2y", interval="1d", auto_adjust=True, actions=False)
    if df is None or df.empty:
        return []
    df = df.dropna(subset=["Open", "High", "Low", "Close"]).tail(sessions)
    out = []
    for idx, row in df.iterrows():
        out.append({
            "date": idx.strftime("%Y-%m-%d"),
            "open": round(float(row["Open"]), 4),
            "high": round(float(row["High"]), 4),
            "low": round(float(row["Low"]), 4),
            "close": round(float(row["Close"]), 4),
            "volume": int(row.get("Volume", 0) or 0),
        })
    return out


def upsert_backfill(symbol: str, candles: list[dict]) -> int:
    """Insert yfinance candles; on conflict update only rows that are themselves
    yfinance rows (a PSX-scraped day is never overwritten)."""
    if not candles:
        return 0
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from db.session import SessionLocal
    from db.models import Stock, StockPrice

    rows = []
    prev_close = None
    for c in candles:
        chg = round((c["close"] - prev_close) / prev_close * 100, 2) if prev_close else None
        rows.append({"symbol": symbol, "ts": c["date"], "open": c["open"], "high": c["high"],
                     "low": c["low"], "close": c["close"], "ldcp": prev_close, "volume": c["volume"],
                     "change_pct": chg, "source": "yf"})
        prev_close = c["close"]
    with SessionLocal() as s:
        if not s.get(Stock, symbol):
            s.add(Stock(symbol=symbol, company="", sector="", listed_in=[]))
            s.flush()
        stmt = pg_insert(StockPrice).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "ts"],
            set_={k: getattr(stmt.excluded, k) for k in ("open", "high", "low", "close", "ldcp", "volume", "change_pct")},
            where=(StockPrice.source == "yf"),
        )
        s.execute(stmt)
        s.commit()
    return len(rows)


def load_candles(symbol: str, sessions: int = 200) -> list[dict]:
    """Latest `sessions` daily candles from the DB, oldest -> newest."""
    from sqlalchemy import text
    from db.session import SessionLocal
    with SessionLocal() as s:
        rows = s.execute(text(
            "SELECT ts, open, high, low, close, volume, ldcp, source FROM ("
            "  SELECT ts, open, high, low, close, volume, ldcp, source FROM stock_prices"
            "  WHERE symbol = :s AND close IS NOT NULL ORDER BY ts DESC LIMIT :n"
            ") t ORDER BY ts ASC"), {"s": symbol.upper(), "n": sessions}).mappings().all()
    return [{"date": r["ts"].isoformat(), "open": float(r["open"] or r["close"]), "high": float(r["high"] or r["close"]),
             "low": float(r["low"] or r["close"]), "close": float(r["close"]), "volume": int(r["volume"] or 0),
             # LDCP only from PSX rows: it drives corporate-action adjustment.
             "ldcp": float(r["ldcp"]) if r["ldcp"] is not None and r["source"] == "psx" else None}
            for r in rows]


def save_quality(symbol: str, q: dict, on: Optional[date] = None) -> None:
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from db.session import SessionLocal
    from db.models import DataQualityReport
    row = {"symbol": symbol, "checked_on": on or date.today(), "n_candles": q["n_candles"],
           "first_ts": q["first_ts"], "last_ts": q["last_ts"], "gaps": q["gaps"],
           "zero_vol_days": q["zero_vol_days"], "split_suspects": q["split_suspects"],
           "adjustments": q.get("adjustments") or [], "stale": q["stale"], "flags": q["flags"]}
    with SessionLocal() as s:
        stmt = pg_insert(DataQualityReport).values(row)
        stmt = stmt.on_conflict_do_update(index_elements=["symbol", "checked_on"],
                                          set_={k: getattr(stmt.excluded, k) for k in row if k not in ("symbol", "checked_on")})
        s.execute(stmt)
        s.commit()


YF_FALLBACK_BELOW = 120   # sessions; below this after the PSX pass, try yfinance


def backfill(symbols: Iterable[str], sessions: int = 200, pause: float = 0.4, progress=None,
             use_yf_fallback: bool = True) -> list[dict]:
    """Official PSX history for the whole market, then yfinance top-up for
    any requested symbol still short, then a quality report per symbol.
    `progress(i, n, label)` is called as work advances (for UI polling)."""
    from agents.shariah.features import adjust_corporate_actions, quality_report
    from scrapers.psx_market_summary import backfill_sessions
    syms = [s.upper().strip() for s in symbols if s and s.strip()]
    psx_info: dict = {}
    try:
        psx_info = backfill_sessions(sessions, progress=(lambda f, n, d: progress(f, n + len(syms), f"Step 1/2 · official PSX file for {d} ({f}/{n} trading days)"))
                                     if progress else None)
    except Exception as e:  # the yfinance path below still runs
        psx_info = {"error": f"{type(e).__name__}: {e}"[:300]}
        logger.warning("PSX market-summary backfill failed: %s", e)
    base = psx_info.get("sessions", 0) or 0
    report = []
    for i, sym in enumerate(syms, 1):
        row = {"symbol": sym, "source": "psx", "yf_written": 0, "error": None}
        have = len(load_candles(sym, sessions))
        if use_yf_fallback and have < YF_FALLBACK_BELOW:
            try:
                row["yf_written"] = upsert_backfill(sym, fetch_yf(sym, sessions))
                row["source"] = "psx+yf" if have else "yf"
                time.sleep(pause)
            except Exception as e:  # one bad ticker must not stop the batch
                row["error"] = f"yfinance: {type(e).__name__}: {e}"[:300]
        try:
            adj, events = adjust_corporate_actions(load_candles(sym, sessions))
            q = quality_report(adj, adjustments=events)
            save_quality(sym, q)
            row["quality"] = q
        except Exception as e:
            row["error"] = row["error"] or f"quality: {e}"[:300]
        report.append(row)
        if progress:
            progress(base + i, base + len(syms), f"Step 2/2 · checking {sym} ({i}/{len(syms)} stocks)")
    if report:
        report[0]["psx_backfill"] = psx_info
    return report


def coverage(symbols: list[str]) -> list[dict]:
    """Latest stored quality report per symbol (for the Data readiness tab)."""
    from sqlalchemy import text
    from db.session import SessionLocal
    if not symbols:
        return []
    with SessionLocal() as s:
        rows = s.execute(text(
            "SELECT DISTINCT ON (symbol) symbol, checked_on, n_candles, first_ts, last_ts, gaps, "
            "zero_vol_days, split_suspects, adjustments, stale, flags FROM data_quality_reports "
            "WHERE symbol = ANY(:syms) ORDER BY symbol, checked_on DESC"), {"syms": symbols}).mappings().all()
        live = s.execute(text(
            "SELECT symbol, count(*) AS n, max(ts) AS last_ts FROM ("
            "  SELECT symbol, ts, row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) rn FROM stock_prices"
            "  WHERE symbol = ANY(:syms)) t WHERE rn <= 200 GROUP BY symbol"), {"syms": symbols}).mappings().all()
    q = {r["symbol"]: dict(r) for r in rows}
    n = {r["symbol"]: r for r in live}
    out = []
    for sym in symbols:
        r = q.get(sym, {})
        out.append({
            "symbol": sym,
            "n_candles": int(n[sym]["n"]) if sym in n else 0,
            "last_ts": n[sym]["last_ts"].isoformat() if sym in n and n[sym]["last_ts"] else None,
            "checked_on": r.get("checked_on").isoformat() if r.get("checked_on") else None,
            "gaps": r.get("gaps"), "zero_vol_days": r.get("zero_vol_days"),
            "split_suspects": r.get("split_suspects") or [], "adjustments": r.get("adjustments") or [],
            "stale": r.get("stale"),
            "flags": r.get("flags") or ([] if sym in n else ["NO_DATA"]),
        })
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = sys.argv[1:]
    if not args:
        from agents.shariah.universe import active_members
        _, members = active_members()
        args = [m["symbol"] for m in members]
        if not args:
            sys.exit("No active Shariah universe — finalize one first, or pass symbols.")
    for r in backfill(args, progress=lambda i, n, s: print(f"[{i}/{n}] {s}", flush=True)):
        print(r["symbol"], r["written"], (r.get("quality") or {}).get("flags"), r["error"] or "")
