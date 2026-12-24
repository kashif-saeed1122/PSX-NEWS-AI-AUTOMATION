"""
PSX index membership + sectors from the public Stock Screener page
(https://dps.psx.com.pk/screener).

Why: the legacy market-watch page (/market-watch) now returns HTTP 404, so the
daily scrape no longer refreshes `stocks.listed_in`. The screener page lists
every symbol with its PSX sector code, company name and LISTED IN indices; the
page's own sector <select> maps codes (e.g. 0804) to PSX's official sector
names (e.g. CEMENT).

    from scrapers.psx_screener import refresh_membership
    refresh_membership()   # -> {"total": 760, "kse100": 100, "kse100_kmiallshr": 66}
"""

from __future__ import annotations

import logging

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

URL = "https://dps.psx.com.pk/screener"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
}


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_screener(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    sectors = {o.get("value"): o.get_text(strip=True) for o in soup.find_all("option")
               if (o.get("value") or "").isdigit() and len(o.get("value")) == 4}
    table = soup.find("table")
    rows = []
    for tr in (table.find_all("tr")[1:] if table else []):
        tds = tr.find_all("td")
        if len(tds) < 6:
            continue
        a = tds[0].find("a")
        sym = (tds[0].get("data-order") or tds[0].get_text(" ", strip=True).split()[0]).strip().upper()
        code = tds[1].get_text(strip=True)
        rows.append({
            "symbol": sym,
            "company": (a.get("data-title") if a else "") or "",
            "sector_code": code,
            "sector": sectors.get(code, code or "UNKNOWN"),
            "listed_in": [x.strip().upper() for x in tds[2].get_text(strip=True).split(",") if x.strip()],
            "market_cap": _f(tds[3].get("data-order")),
            "price": _f(tds[4].get("data-order")),
            "change_pct": _f(tds[5].get("data-order")),
        })
    return {"sectors": sectors, "rows": rows}


def fetch_screener(timeout: int = 30) -> dict:
    r = requests.get(URL, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return parse_screener(r.text)


def refresh_membership() -> dict:
    """Upsert company / PSX sector name / LISTED IN / shariah flag for every
    symbol on the screener. Idempotent."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from db.session import SessionLocal
    from db.models import Stock

    data = fetch_screener()
    rows = [{"symbol": r["symbol"], "company": r["company"], "sector": r["sector"][:64],
             "listed_in": r["listed_in"],
             "shariah": any(x in ("KMI30", "KMIALLSHR") for x in r["listed_in"])}
            for r in data["rows"] if r["symbol"]]
    if not rows:
        raise RuntimeError("PSX screener returned no rows")
    with SessionLocal() as s:
        stmt = pg_insert(Stock).values(rows)
        stmt = stmt.on_conflict_do_update(index_elements=["symbol"], set_={
            "company": stmt.excluded.company, "sector": stmt.excluded.sector,
            "listed_in": stmt.excluded.listed_in, "shariah": stmt.excluded.shariah})
        s.execute(stmt)
        s.commit()
    kse = [r for r in rows if "KSE100" in r["listed_in"]]
    out = {"total": len(rows), "kse100": len(kse),
           "kse100_kmiallshr": sum(1 for r in kse if "KMIALLSHR" in r["listed_in"])}
    logger.info("PSX screener membership refreshed: %s", out)
    return out
