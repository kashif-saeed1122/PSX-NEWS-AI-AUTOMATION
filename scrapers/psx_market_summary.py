"""
Official PSX daily market summary — the primary price source.

PSX publishes one file per trading day at
    https://dps.psx.com.pk/download/mkt_summary/YYYY-MM-DD.Z
(a zip holding a pipe-delimited `.lis` file, ~1,050 rows, posted ~16:00 PKT):

    15DEC2026|MEBL|0807|Meezan Bank Ltd|540.15|542.5|539|540.88|420751|540.13|||
    date     |sym |sector code|company |open  |high |low|close |volume|LDCP

Why this source:
  * Official exchange data for every listed symbol (yfinance misses several
    KSE-100 names: GAL, NOVENTRA, TPLRF1, ENGROH, sometimes HUBC).
  * One file covers the whole market, so a 200-session backfill is ~200
    small downloads instead of one request per symbol.
  * It replaces the retired /market-watch page (HTTP 404) as the daily feed.
  * LDCP lets us detect corporate actions exactly: on an ex-bonus/ex-rights
    day PSX sets LDCP to the adjusted previous close, so LDCP / previous close
    is the adjustment factor (see agents.shariah.features.adjust_corporate_actions).

Non-trading days return an HTML 404 page; they are skipped.
"""

from __future__ import annotations

import io
import logging
import time
import zipfile
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

import requests

logger = logging.getLogger(__name__)

BASE = "https://dps.psx.com.pk/download/mkt_summary/{d}.Z"
HEADERS = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")}

# PSX sector codes → names (from the screener's sector list). Refreshed live
# from the screener when possible; this table is the offline fallback.
SECTOR_NAMES = {
    "0801": "AUTOMOBILE ASSEMBLER", "0802": "AUTOMOBILE PARTS & ACCESSORIES",
    "0803": "CABLE & ELECTRICAL GOODS", "0804": "CEMENT", "0805": "CHEMICAL",
    "0806": "CLOSE - END MUTUAL FUND", "0807": "COMMERCIAL BANKS", "0808": "ENGINEERING",
    "0809": "FERTILIZER", "0810": "FOOD & PERSONAL CARE PRODUCTS", "0811": "GLASS & CERAMICS",
    "0812": "INSURANCE", "0813": "INV. BANKS / INV. COS. / SECURITIES COS.", "0814": "JUTE",
    "0815": "LEASING COMPANIES", "0816": "LEATHER & TANNERIES", "0818": "MISCELLANEOUS",
    "0819": "MODARABAS", "0820": "OIL & GAS EXPLORATION COMPANIES",
    "0821": "OIL & GAS MARKETING COMPANIES", "0822": "PAPER, BOARD & PACKAGING",
    "0823": "PHARMACEUTICALS", "0824": "POWER GENERATION & DISTRIBUTION", "0825": "REFINERY",
    "0826": "SUGAR & ALLIED INDUSTRIES", "0827": "SYNTHETIC & RAYON",
    "0828": "TECHNOLOGY & COMMUNICATION", "0829": "TEXTILE COMPOSITE", "0830": "TEXTILE SPINNING",
    "0831": "TEXTILE WEAVING", "0832": "TOBACCO", "0833": "TRANSPORT",
    "0834": "VANASPATI & ALLIED INDUSTRIES", "0835": "WOOLLEN",
    "0836": "REAL ESTATE INVESTMENT TRUST", "0837": "EXCHANGE TRADED FUNDS", "0838": "PROPERTY",
    "0839": "APPAREL",
}


def _f(v) -> Optional[float]:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def is_equity(sector_code: str) -> bool:
    """Shares only. The file also carries futures contracts (code 40, e.g.
    BAHL-JUN) and debt instruments (code 36, e.g. P03FRR180629); equity
    sectors are the 08xx codes."""
    return (sector_code or "").startswith("08")


def parse_summary(raw: bytes, equities_only: bool = True) -> list[dict]:
    """Parse the zipped .lis file into row dicts (shares only by default).
    Raises ValueError if the payload is not a zip (e.g. the HTML 404 page of a
    non-trading day)."""
    if not raw.startswith(b"PK"):
        raise ValueError("not a market-summary zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = next(n for n in z.namelist() if not n.endswith("/"))
        text = z.read(name).decode("latin-1")
    rows = []
    for line in text.splitlines():
        p = line.split("|")
        if len(p) < 10 or not p[1].strip():
            continue
        try:
            d = datetime.strptime(p[0].strip(), "%d%b%Y").date()
        except ValueError:
            continue
        close = _f(p[7])
        if not close or (equities_only and not is_equity(p[2].strip())):
            continue
        rows.append({
            "date": d, "symbol": p[1].strip().upper(), "sector_code": p[2].strip(),
            "company": p[3].strip(), "open": _f(p[4]) or close, "high": _f(p[5]) or close,
            "low": _f(p[6]) or close, "close": close, "volume": int(_f(p[8]) or 0), "ldcp": _f(p[9]),
        })
    return rows


def fetch_day(d: date, timeout: int = 30) -> Optional[list[dict]]:
    """Rows for one date, or None for a non-trading day / not yet published."""
    r = requests.get(BASE.format(d=d.isoformat()), headers=HEADERS, timeout=timeout)
    if r.status_code != 200:
        return None
    try:
        return parse_summary(r.content)
    except ValueError:
        return None


def latest(max_back_days: int = 7) -> tuple[Optional[date], list[dict]]:
    """Most recent published summary (today after ~16:00 PKT, else earlier)."""
    d = date.today()
    for _ in range(max_back_days + 1):
        if d.weekday() < 5:
            rows = fetch_day(d)
            if rows:
                return d, rows
        d -= timedelta(days=1)
    return None, []


# ─── DB ingestion ────────────────────────────────────────────────

def _ingested_dates(dates: list[date]) -> set[date]:
    from sqlalchemy import text
    from db.session import SessionLocal
    if not dates:
        return set()
    with SessionLocal() as s:
        rows = s.execute(text(
            "SELECT ts FROM stock_prices WHERE source = 'psx' AND ts = ANY(:ds) "
            "GROUP BY ts HAVING count(*) > 300"), {"ds": dates}).all()
    return {r[0] for r in rows}


def _pct_change(close, ldcp):
    """% change vs LDCP; None for junk (near-zero LDCP on odd instruments) that
    would overflow stock_prices.change_pct NUMERIC(6,2)."""
    if not ldcp:
        return None
    v = round((close - ldcp) / ldcp * 100, 2)
    return v if abs(v) < 1000 else None


def upsert_rows(rows: list[dict]) -> int:
    """Write one day's summary into stocks (new symbols only) + stock_prices.
    PSX rows are authoritative: they overwrite yfinance rows for the same day."""
    if not rows:
        return 0
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from db.session import SessionLocal
    from db.models import Stock, StockPrice

    stocks = [{"symbol": r["symbol"], "company": r["company"],
               "sector": SECTOR_NAMES.get(r["sector_code"], r["sector_code"]), "listed_in": [], "shariah": False}
              for r in rows]
    prices = [{"symbol": r["symbol"], "ts": r["date"], "open": r["open"], "high": r["high"], "low": r["low"],
               "close": r["close"], "ldcp": r["ldcp"], "volume": r["volume"],
               "change_pct": _pct_change(r["close"], r["ldcp"]),
               "source": "psx"} for r in rows]
    with SessionLocal() as s:
        # New symbols only — never clobber membership/sector refreshed from the screener.
        s.execute(pg_insert(Stock).values(stocks).on_conflict_do_nothing(index_elements=["symbol"]))
        stmt = pg_insert(StockPrice).values(prices)
        stmt = stmt.on_conflict_do_update(index_elements=["symbol", "ts"], set_={
            k: getattr(stmt.excluded, k) for k in ("open", "high", "low", "close", "ldcp", "volume", "change_pct", "source")})
        s.execute(stmt)
        s.commit()
    return len(prices)


def backfill_sessions(sessions: int = 200, *, max_calendar_days: int = 330, pause: float = 0.25,
                      progress=None) -> dict:
    """Ingest the last `sessions` trading days for the WHOLE market. Days
    already ingested are skipped, so re-running is cheap."""
    found, fetched, skipped, missing = 0, 0, 0, 0
    d = date.today()
    candidates = []
    while len(candidates) < max_calendar_days and d > date.today() - timedelta(days=max_calendar_days):
        if d.weekday() < 5:
            candidates.append(d)
        d -= timedelta(days=1)
    done = _ingested_dates(candidates)
    for i, day in enumerate(candidates, 1):
        if found >= sessions:
            break
        if day in done:
            found += 1
            skipped += 1
        else:
            rows = fetch_day(day)
            time.sleep(pause)
            if rows:
                upsert_rows(rows)
                found += 1
                fetched += 1
            else:
                missing += 1  # weekday holiday or not yet published
        if progress:
            progress(found, sessions, day.isoformat())
    out = {"sessions": found, "downloaded": fetched, "already_had": skipped, "non_trading_days": missing}
    logger.info("PSX market-summary backfill: %s", out)
    return out


def purge_non_equity(dry_run: bool = True) -> dict:
    """Remove futures/bond symbols that an earlier version imported as stocks.
    Only touches symbols with no index membership AND a non-equity sector code
    (40 stock futures, 41 index futures, 36 debt) that nothing else references. dry_run=True only counts."""
    from sqlalchemy import text
    from db.session import SessionLocal
    where = ("FROM stocks s WHERE cardinality(s.listed_in) = 0 AND s.sector IN ('40', '41', '36') "
             "AND NOT EXISTS (SELECT 1 FROM picks p WHERE p.symbol = s.symbol) "
             "AND NOT EXISTS (SELECT 1 FROM watchlists w WHERE w.symbol = s.symbol) "
             "AND NOT EXISTS (SELECT 1 FROM analysis_tasks t WHERE t.symbol = s.symbol)")
    with SessionLocal() as s_:
        n_sym = s_.execute(text(f"SELECT count(*) {where}")).scalar()
        n_px = s_.execute(text(f"SELECT count(*) FROM stock_prices WHERE symbol IN (SELECT s.symbol {where})")).scalar()
        if not dry_run:
            s_.execute(text(f"DELETE FROM stock_prices WHERE symbol IN (SELECT s.symbol {where})"))
            s_.execute(text(f"DELETE FROM data_quality_reports WHERE symbol IN (SELECT s.symbol {where})"))
            s_.execute(text(f"DELETE FROM feature_snapshots WHERE symbol IN (SELECT s.symbol {where})"))
            s_.execute(text(f"DELETE {where}"))
            s_.commit()
    return {"symbols": n_sym, "price_rows": n_px, "deleted": not dry_run}


# ─── Legacy portal shape (replaces the retired /market-watch page) ─

def legacy_rows() -> tuple[Optional[date], list[dict]]:
    """Latest summary in the old market-watch row shape the pipeline expects,
    with LISTED IN + sector names from the public screener when available."""
    d, rows = latest()
    if not rows:
        return None, []
    listed, sectors = {}, dict(SECTOR_NAMES)
    try:
        from scrapers.psx_screener import fetch_screener
        sc = fetch_screener()
        sectors.update(sc["sectors"])
        listed = {r["symbol"]: ",".join(r["listed_in"]) for r in sc["rows"]}
    except Exception as e:
        logger.warning("screener unavailable for LISTED IN (%s); index membership left blank", e)
    out = []
    for r in rows:
        ldcp, close = r["ldcp"], r["close"]
        chg = close - ldcp if ldcp else 0.0
        out.append({
            "SYMBOL": r["symbol"], "COMPANY NAME": r["company"],
            "SECTOR": sectors.get(r["sector_code"], r["sector_code"]),
            "LISTED IN": listed.get(r["symbol"], ""),
            "LDCP": f"{ldcp:.2f}" if ldcp else "", "OPEN": f"{r['open']:.2f}",
            "HIGH": f"{r['high']:.2f}", "LOW": f"{r['low']:.2f}", "CURRENT": f"{close:.2f}",
            "CHANGE": f"{chg:.2f}", "CHANGE (%)": f"{(chg / ldcp * 100) if ldcp else 0:.2f}%",
            "VOLUME": f"{r['volume']:,}",
        })
    return d, out


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    print(backfill_sessions(n, progress=lambda f, n, d: print(f"[{f}/{n}] {d}", flush=True)))
