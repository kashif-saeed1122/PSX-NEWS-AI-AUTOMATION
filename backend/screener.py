"""
Best-stocks-to-invest screener (admin-only feature).

A deterministic composite ranking over the existing pre-filter skills — NO
per-stock LLM calls, so it's cheap and instant. Combines four factors:

  • Technicals      — score_universe() base setup score (trend, RSI, volume, SMA, change%)
  • Sector momentum — boost stocks sitting in today's hot sectors
  • NCCPL insider/FIPI — boost insider / foreign buying, penalise selling
  • News sentiment  — boost/penalise from the latest briefing's analysed story impacts

Produces a Conventional list (whole liquid universe) and a Shariah list
(KMI30 / KMIALLSHR only), each ranked by composite score, with a per-factor
breakdown and a sector-concentration flag (we rank purely by score and only
*flag* concentration — no hard per-sector cap, per product decision).
"""
from __future__ import annotations

import math

from agents.skills import technicals
from db import reads

# ── Composite weights — one place to tune factor influence ──────────
W_SECTOR = 1.0      # multiplier on the sector-momentum boost
W_NCCPL  = 1.0      # multiplier on the insider/FIPI contribution
W_NEWS   = 0.5      # multiplier on net news-impact points

# annotate_with_nccpl() emits "<PREFIX>_<STRENGTH>" tags; map each to a score.
_NCCPL_SCORE = {
    "BUY_VERY_HIGH": 3, "BUY_HIGH": 2, "BUY_MEDIUM": 1, "BUY_LOW": 0.5,
    "FOREIGN_BUY_VERY_HIGH": 3, "FOREIGN_BUY_HIGH": 2, "FOREIGN_BUY_MEDIUM": 1, "FOREIGN_BUY_LOW": 0.5,
    "SELL_VERY_HIGH": -3, "SELL_HIGH": -2, "SELL_MEDIUM": -1, "SELL_LOW": -0.5,
    "FOREIGN_SELL_VERY_HIGH": -3, "FOREIGN_SELL_HIGH": -2, "FOREIGN_SELL_MEDIUM": -1, "FOREIGN_SELL_LOW": -0.5,
}

_NEWS_CLAMP = 6.0   # cap the raw news contribution so one loud story can't dominate
_PICK_FIELDS = (
    "symbol", "company", "sector", "shariah_compliant", "kmi_index",
    "current_price", "change_pct", "volume", "rsi_label", "sma_signal",
    "trend", "vol_label", "rationale",
)


def _sector_boosts(psx_data: dict) -> dict[str, float]:
    """sector(lower) → momentum boost. Hotter sectors (top of the ranking)
    get a bigger boost; sectors trading red get a small penalty."""
    boosts: dict[str, float] = {}
    for i, s in enumerate(technicals.sector_momentum(psx_data)):
        sec = (s.get("sector") or "").strip().lower()
        if not sec:
            continue
        if i < 3:
            b = 2.0 - 0.5 * i        # 2.0, 1.5, 1.0
        elif i < 6:
            b = 0.5
        else:
            b = 0.0
        if (s.get("avg_change_pct") or 0) < 0:
            b -= 0.5
        boosts[sec] = round(b, 2)
    return boosts


def _nccpl_signal_score(item: dict) -> float:
    return (_NCCPL_SCORE.get(item.get("insider_signal", ""), 0)
            + _NCCPL_SCORE.get(item.get("fipi_signal", ""), 0))


def _concentration(picks: list[dict]) -> dict:
    """Flag (don't cap) when one sector dominates the top-N list."""
    if not picks:
        return {"flagged": False, "note": "", "by_sector": {}}
    counts: dict[str, int] = {}
    for p in picks:
        sec = (p.get("sector") or "UNKNOWN").strip() or "UNKNOWN"
        counts[sec] = counts.get(sec, 0) + 1
    top_sec, top_ct = max(counts.items(), key=lambda kv: kv[1])
    n = len(picks)
    threshold = max(3, math.ceil(n * 0.4))
    flagged = top_ct >= threshold
    note = (
        f"{top_ct} of {n} picks are in {top_sec} — concentrated. "
        f"Diversify across sectors before allocating."
        if flagged else ""
    )
    return {"flagged": flagged, "note": note, "by_sector": counts}


def screen(psx_data: dict | None = None, top_n: int = 15) -> dict:
    """Rank the universe and return Conventional + Shariah best-picks lists."""
    psx_data = psx_data or reads.psx_portal_dict()
    scored = technicals.score_universe(psx_data).get("all_scored", [])

    nccpl = {"insider": reads.nccpl_insider_dict(), "fipi": reads.nccpl_fipi_dict()}
    scored = technicals.annotate_with_nccpl(scored, nccpl)

    sector_boosts = _sector_boosts(psx_data)
    impacts    = reads.latest_story_impacts()
    by_company = impacts.get("by_company", {})
    by_sector  = impacts.get("by_sector", {})

    ranked: list[dict] = []
    for s in scored:
        sym    = (s.get("symbol") or "").upper()
        sector = (s.get("sector") or "")
        sec_lc = sector.lower()

        tech_c  = float(s.get("score", 0) or 0)
        sect_c  = W_SECTOR * sector_boosts.get(sec_lc, 0.0)
        nccpl_c = W_NCCPL * _nccpl_signal_score(s)
        news_raw = by_company.get(sym, 0) + 0.5 * by_sector.get(sec_lc, 0)
        news_c  = W_NEWS * max(-_NEWS_CLAMP, min(_NEWS_CLAMP, news_raw))

        composite = round(tech_c + sect_c + nccpl_c + news_c, 2)
        ranked.append({
            **{k: s.get(k) for k in _PICK_FIELDS},
            "insider_signal": s.get("insider_signal", ""),
            "fipi_signal":    s.get("fipi_signal", ""),
            "factors": {
                "technical": round(tech_c, 2),
                "sector":    round(sect_c, 2),
                "nccpl":     round(nccpl_c, 2),
                "news":      round(news_c, 2),
            },
            "composite_score": composite,
        })

    ranked.sort(key=lambda x: x["composite_score"], reverse=True)
    conventional = ranked[:top_n]
    shariah      = [r for r in ranked if r.get("shariah_compliant")][:top_n]

    return {
        "conventional": {"picks": conventional, "concentration": _concentration(conventional)},
        "shariah":      {"picks": shariah,      "concentration": _concentration(shariah)},
        "news_overall":  impacts.get("overall", ""),
        "news_stale":    impacts.get("stale", False),
        "universe_size": len(scored),
        "as_of":         psx_data.get("fetched_at", ""),
        "weights":       {"sector": W_SECTOR, "nccpl": W_NCCPL, "news": W_NEWS},
    }
