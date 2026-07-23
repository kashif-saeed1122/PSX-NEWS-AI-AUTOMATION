"""
Data loaders for the crew — DB-first, file fallback.

These run BEFORE crew.kickoff() and their outputs are injected into task
descriptions via the `inputs=` parameter — the LLM never calls them.

Postgres is the system of record (see db/reads.py); the legacy
backend/data/*.json files are only consulted when the DB has nothing
(e.g. offline dev with WRITE_JSON_FILES=true).
"""

from __future__ import annotations

import json
import os
import logging
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

logger = logging.getLogger(__name__)

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(_ROOT, "backend", "data")


# ─── News ───────────────────────────────────────────────────────

def load_news_articles(days_back: int = 1) -> list[dict]:
    """Recent articles for the News Analyst — from Postgres, files as fallback."""
    try:
        from db.reads import recent_news_flat
        rows = recent_news_flat(days=days_back)
        if rows:
            logger.info("Loaded %d news articles from DB (last %d day)", len(rows), days_back)
            return [
                {
                    "source":  r.get("source", ""),
                    "title":   r.get("title", ""),
                    "summary": (r.get("summary") or "")[:500],
                    "date":    r.get("date", ""),
                }
                for r in rows
            ]
    except Exception as e:
        logger.warning("DB news read failed (%s); trying legacy JSON files", e)
    return _load_news_articles_files(days_back)


def _load_news_articles_files(days_back: int = 1) -> list[dict]:
    """Legacy path: read the three news JSON files, filtered to recent days."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    sources = [
        ("01_google_news.json",     "articles"),
        ("02_dawn_business.json",   "rss.articles"),
        ("03_profit_pakistan.json", "rss.articles"),
    ]

    out: list[dict] = []
    for filename, path_key in sources:
        path = os.path.join(DATA_DIR, filename)
        if not os.path.exists(path):
            logger.warning("Missing news file: %s", path)
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            logger.warning("Could not read %s: %s", path, e)
            continue

        obj = data
        for key in path_key.split("."):
            obj = obj.get(key, {}) if isinstance(obj, dict) else {}

        source_name = data.get("source", filename)
        for a in obj if isinstance(obj, list) else []:
            pub_raw = a.get("published") or a.get("date") or ""
            include = True
            try:
                include = parsedate_to_datetime(pub_raw) >= cutoff
            except Exception:
                pass
            if include and a.get("title"):
                out.append({
                    "source": source_name,
                    "title":  a.get("title", "").strip(),
                    "summary": a.get("summary", "")[:500].strip(),
                    "date":   pub_raw,
                })

        for h in data.get("direct_scrape", {}).get("headlines", []):
            if h and len(h) > 15:
                out.append({
                    "source": f"{source_name} (headline)",
                    "title":  h.strip(),
                    "summary": "",
                    "date":   "",
                })

    logger.info("Loaded %d news articles from files (last %d day)", len(out), days_back)
    return out


# ─── PSX universe ───────────────────────────────────────────────

def load_psx_universe() -> dict:
    """Return the PSX portal payload — from Postgres, file as fallback."""
    try:
        from db.reads import psx_portal_dict
        data = psx_portal_dict()
        if data.get("all_stocks"):
            logger.info("Loaded PSX universe from DB: %d stocks", len(data["all_stocks"]))
            return data
    except Exception as e:
        logger.warning("DB PSX read failed (%s); trying legacy JSON file", e)

    path = os.path.join(DATA_DIR, "04_psx_data_portal.json")
    if not os.path.exists(path):
        raise FileNotFoundError(
            "No PSX universe available: stocks table is empty and "
            f"{path} not found — run a data fetch first"
        )
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ─── NCCPL (insider + foreign flows) ───────────────────────────

def load_nccpl() -> dict:
    """Return both insider and FIPI signal sets — from Postgres, files as fallback."""
    try:
        from db.reads import nccpl_insider_dict, nccpl_fipi_dict
        insider = nccpl_insider_dict()
        fipi    = nccpl_fipi_dict()
        if not insider.get("error") or not fipi.get("error"):
            return {"insider": insider, "fipi": fipi}
    except Exception as e:
        logger.warning("DB NCCPL read failed (%s); trying legacy JSON files", e)

    def _read(filename: str, default_keys: tuple[str, ...]) -> dict:
        path = os.path.join(DATA_DIR, filename)
        if not os.path.exists(path):
            return {**{k: [] for k in default_keys}, "error": "File not found"}
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            return {**{k: [] for k in default_keys}, "error": str(e)}

    return {
        "insider": _read("06_nccpl_insider.json", ("buy_signals", "sell_signals", "activity_signals")),
        "fipi":    _read("07_nccpl_fipi.json",    ("foreign_buying", "foreign_selling")),
    }
