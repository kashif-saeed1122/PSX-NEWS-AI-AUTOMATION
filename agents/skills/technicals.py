"""
Technical scoring — wraps the existing price_history.get_all_signals() and
produces a pre-ranked shortlist so the Scout agent never sees 480 raw stocks.

This is the heart of the pre-filter: we narrow the universe deterministically
in code, then let the LLM rationalise the cut.
"""

from __future__ import annotations

from typing import Iterable
from scrapers import price_history as ph

# Postgres is the system of record (DB-first). Signals are computed from the
# stock_prices table via db.reads; the JSON path (ph.get_all_signals) is a
# fallback that returns {} unless WRITE_JSON_FILES=true.
try:
    from db import reads as _db_reads
    _DB_ENABLED = True
except Exception:
    _db_reads = None
    _DB_ENABLED = False


def load_signals_map() -> dict:
    """Return {symbol: signals_dict} for the whole universe, DB-first.

    Prefers db.reads.price_signals() (computed from stock_prices). Falls back to
    the JSON-backed ph.get_all_signals() when the DB is unavailable or empty.
    """
    signals_map: dict = {}
    if _db_reads is not None:
        try:
            signals_map = _db_reads.price_signals()
        except Exception:
            signals_map = {}
    if not signals_map:
        try:
            signals_map = ph.get_all_signals()
        except Exception:
            signals_map = {}
    return signals_map


def _pct(s) -> float:
    try:
        return float(str(s or "0").replace("%", "").replace(",", "").strip())
    except (ValueError, TypeError):
        return 0.0


def _vol(s) -> int:
    try:
        return int(str(s or "0").replace(",", "").strip())
    except (ValueError, TypeError):
        return 0


def _tag_shariah(stock: dict) -> tuple[bool, str]:
    listed = stock.get("LISTED IN", "")
    if "KMI30" in listed:
        return True, "KMI30"
    if "KMIALLSHR" in listed:
        return True, "KMIALLSHR"
    return False, ""


def _setup_score(stock: dict, signals: dict) -> tuple[float, str]:
    """Return (score, one-sentence rationale).

    Higher score = stronger bullish setup. Negative score = bearish.
    Designed to degrade gracefully when price_history has only 1-2 days
    of data (most technical labels will be N/A) — falls back to change%
    and absolute volume as primary signals.
    """
    score = 0.0
    bits: list[str] = []

    chg = _pct(stock.get("CHANGE (%)"))
    vol = _vol(stock.get("VOLUME"))
    vol_label = signals.get("vol_label", "NORMAL")
    rsi_label = signals.get("rsi_label", "N/A")
    sma_sig   = signals.get("sma_signal", "N/A")
    trend     = signals.get("trend", "NEUTRAL")
    vol_ratio = signals.get("vol_ratio")
    days      = signals.get("days_of_data", 0)

    # ── Change% is always available (single-day signal) ───────────
    if chg >= 4:
        score += 2; bits.append(f"up {chg:.1f}%")
    elif chg >= 2:
        score += 1
    elif chg <= -4:
        score -= 2; bits.append(f"down {chg:.1f}%")
    elif chg <= -2:
        score -= 1

    # ── Absolute volume tier (sub for vol_ratio when history is thin)
    if days < 5 and vol_ratio is None:
        if vol >= 1_000_000:
            score += 1.5; bits.append(f"heavy volume {vol:,}")
        elif vol >= 250_000:
            score += 0.5

    # ── Multi-day technical signals (only meaningful with history) ─
    if sma_sig == "GOLDEN_CROSS":
        score += 3; bits.append("golden cross")
    elif sma_sig == "ABOVE_SMA20":
        score += 1
    elif sma_sig == "DEATH_CROSS":
        score -= 3; bits.append("death cross")
    elif sma_sig == "BELOW_SMA20":
        score -= 1

    if trend == "UPTREND":
        score += 2; bits.append("uptrend")
    elif trend == "DOWNTREND":
        score -= 2; bits.append("downtrend")

    if vol_label == "VERY_HIGH_SPIKE":
        score += 3; bits.append(f"volume {vol_ratio}x")
    elif vol_label == "HIGH_SPIKE":
        score += 2; bits.append(f"volume {vol_ratio}x")
    elif vol_label == "ELEVATED":
        score += 1
    elif vol_label == "DRY_UP":
        score -= 1

    if rsi_label == "OVERSOLD" and chg >= 0:
        score += 2; bits.append("oversold bounce setup")
    elif rsi_label == "OVERBOUGHT":
        score -= 1; bits.append("overbought")
    elif rsi_label == "STRONG":
        score += 1

    if chg >= 7:
        score -= 1; bits.append("near upper circuit")
    elif chg <= -7:
        score -= 1; bits.append("near lower circuit")

    rationale = ", ".join(bits) if bits else "no notable signal"
    return score, rationale


def _diverse_take(items: list[dict], n: int, cap: int,
                  counts: dict[str, int] | None = None) -> list[dict]:
    """Take up to `n` items, allowing at most `cap` per sector, in input order.

    Keeps breadth: a single hot sector cannot crowd out the whole pool. Pass a
    shared `counts` dict to enforce the cap ACROSS multiple takes (e.g. a Shariah
    reserve followed by a general fill) — otherwise each take counts from zero
    and a sector can exceed `cap` in the merged result.
    """
    out: list[dict] = []
    per_sec = counts if counts is not None else {}
    for s in items:
        if len(out) >= n:
            break
        sec = s.get("sector") or "UNKNOWN"
        if per_sec.get(sec, 0) >= cap:
            continue
        out.append(s)
        per_sec[sec] = per_sec.get(sec, 0) + 1
    return out


def score_universe(
    psx_data: dict,
    *,
    top_bullish: int = 60,
    top_bearish: int = 20,
    per_sector_cap: int = 8,
    min_shariah: int = 15,
    signals_map: dict | None = None,
) -> dict:
    """Reduce ~480 stocks to a pre-ranked, sector-diverse candidate pool.

    The pool is intentionally WIDE (Tier 0 of the funnel): the LLM triage tier
    narrows it further. `per_sector_cap` keeps breadth; `min_shariah` guarantees
    the Shariah portfolio cannot starve downstream.

    Returns:
        {
          "bullish": [stock dicts annotated with signals + setup_note + score],
          "bearish": [...],
          "all_scored": [...]  # full list, for reference
        }
    """
    if signals_map is None:
        signals_map = load_signals_map()

    all_stocks = psx_data.get("all_stocks", [])
    scored: list[dict] = []

    for s in all_stocks:
        sym = (s.get("SYMBOL") or "").strip()
        if not sym:
            continue
        if _vol(s.get("VOLUME")) < 5000:
            # Skip illiquid stocks — T+2 settlement risk
            continue
        sig = signals_map.get(sym, {})
        # Allow scoring on day-1 history: change% and absolute volume
        # still produce a usable ranking via _setup_score's fallbacks.
        if sig.get("days_of_data", 0) < 1:
            continue

        shariah, kmi_idx = _tag_shariah(s)
        score, rationale = _setup_score(s, sig)
        scored.append({
            "symbol":   sym,
            "company":  s.get("COMPANY NAME") or s.get("COMPANY") or "",
            "sector":   s.get("SECTOR") or s.get("Sector") or "",
            "shariah_compliant": shariah,
            "kmi_index": kmi_idx,
            "current_price": s.get("CURRENT", ""),
            "change_pct":    s.get("CHANGE (%)", ""),
            "volume":        s.get("VOLUME", ""),
            "rsi_label":  sig.get("rsi_label", ""),
            "sma_signal": sig.get("sma_signal", ""),
            "trend":      sig.get("trend", ""),
            "vol_label":  sig.get("vol_label", ""),
            "rsi14":      sig.get("rsi14"),
            "vol_ratio":  sig.get("vol_ratio"),
            "w52_high_pct": sig.get("w52_high_pct"),
            "days_of_data": sig.get("days_of_data", 0),
            "change_pct_num": _pct(s.get("CHANGE (%)")),
            "score":     round(score, 2),
            "rationale": rationale,
        })

    # Stable, deterministic ordering: score, then today's move, then symbol.
    scored.sort(key=lambda x: (x["score"], x["change_pct_num"], x["symbol"]), reverse=True)

    bullish_all = [s for s in scored if s["score"] > 0]
    bearish_all = [s for s in reversed(scored) if s["score"] < 0]

    # Reserve a Shariah minimum so the Shariah portfolio can't starve, then fill
    # the rest with the most diverse, highest-scoring names. A SHARED sector
    # counter keeps the per-sector cap honoured across both takes.
    counts: dict[str, int] = {}
    shariah_first = [s for s in bullish_all if s.get("shariah_compliant")]
    reserved = _diverse_take(shariah_first, min_shariah, per_sector_cap, counts)
    reserved_syms = {s["symbol"] for s in reserved}
    remaining = [s for s in bullish_all if s["symbol"] not in reserved_syms]
    bullish = reserved + _diverse_take(
        remaining, max(0, top_bullish - len(reserved)), per_sector_cap, counts
    )
    # Restore score order after the quota merge (reserved names may be lower-scored).
    bullish.sort(key=lambda x: (x["score"], x["change_pct_num"], x["symbol"]), reverse=True)

    bearish = _diverse_take(bearish_all, top_bearish, per_sector_cap)

    return {"bullish": bullish, "bearish": bearish, "all_scored": scored}


def sector_momentum(psx_data: dict) -> list[dict]:
    """Aggregate change% and volume per sector. Sorted hot -> cold."""
    by_sector = psx_data.get("by_sector", {})
    out: list[dict] = []
    for sector, stocks in by_sector.items():
        adv = dec = 0
        changes: list[float] = []
        total_vol = 0
        for s in stocks:
            chg = _pct(s.get("CHANGE (%)"))
            changes.append(chg)
            total_vol += _vol(s.get("VOLUME"))
            if chg > 0: adv += 1
            elif chg < 0: dec += 1
        if not changes:
            continue
        out.append({
            "sector": sector,
            "avg_change_pct": round(sum(changes) / len(changes), 2),
            "advancing": adv,
            "declining": dec,
            "total_volume": total_vol,
            "n": len(stocks),
        })
    out.sort(key=lambda x: x["avg_change_pct"], reverse=True)
    return out


def annotate_with_nccpl(shortlist: Iterable[dict], nccpl: dict) -> list[dict]:
    """Tag each shortlisted stock with insider/FIPI signals if present."""
    insider = nccpl.get("insider", {})
    fipi    = nccpl.get("fipi", {})

    def _index(items: list[dict], prefix: str) -> dict[str, str]:
        idx: dict[str, str] = {}
        for it in items or []:
            sym = it.get("symbol", "")
            strength = it.get("signal_strength", "")
            if sym and strength:
                idx[sym] = f"{prefix}_{strength}"
        return idx

    insider_buy  = _index(insider.get("buy_signals",  []), "BUY")
    insider_sell = _index(insider.get("sell_signals", []), "SELL")
    fipi_buy     = _index(fipi.get("foreign_buying",  []), "FOREIGN_BUY")
    fipi_sell    = _index(fipi.get("foreign_selling", []), "FOREIGN_SELL")

    out: list[dict] = []
    for s in shortlist:
        sym = s["symbol"]
        annotated = dict(s)
        annotated["insider_signal"] = insider_buy.get(sym) or insider_sell.get(sym) or ""
        annotated["fipi_signal"]    = fipi_buy.get(sym)    or fipi_sell.get(sym)    or ""
        out.append(annotated)
    return out
