"""
Evidence pack: the ONLY information the analyst model may use.

Every fact gets an ID (T1, P2, N3, I1, S1, H1, M1, D1). The model must cite IDs
for every claim, and validator.py checks that cited IDs exist and that every
number the model writes appears in the pack. Pure: the orchestrator gathers the
raw inputs (DB reads) and passes them in.
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Optional


def _kv(d: dict, keys: Iterable[str]) -> dict:
    return {k: d.get(k) for k in keys if d.get(k) is not None}


def build_pack(*, symbol: str, company: str, sector: str, in_kmi30: bool,
               features: dict, quality: dict, candles: list[dict],
               news: list[dict], nccpl_lines: list[str], sector_ctx: dict,
               history_lines: list[str], market_ctx: dict) -> dict:
    """Return {"header": {...}, "items": [ {ev_key, kind, label, payload, ...} ]}."""
    items: list[dict] = []

    def add(key: str, kind: str, label: str, payload: Any, **extra):
        items.append({"ev_key": key, "kind": kind, "label": label, "payload": payload, **extra})

    f = features
    add("T1", "technical", "Trend & moving averages", _kv(f, (
        "last_close", "last_date", "trend", "sma20", "sma50", "sma200", "ema9", "ema21",
        "pct_vs_sma20", "pct_vs_sma50", "pct_vs_sma200")))
    add("T2", "technical", "Momentum (RSI14, MACD 12/26/9)", _kv(f, (
        "rsi14", "rsi14_5d_ago", "rsi_slope_5d", "macd", "macd_signal", "macd_hist", "macd_state")))
    add("T3", "technical", "Volatility (ATR14, Bollinger 20/2)", _kv(f, (
        "atr14", "atr_pct", "bb_pct_b", "bb_width_pct", "volatility_20d_ann_pct")))
    add("T4", "technical", "Returns over sessions", _kv(f, (
        "change_1d_pct", "ret_5d", "ret_20d", "ret_60d", "ret_120d")))
    add("T5", "technical", "Volume & liquidity", _kv(f, (
        "volume_last", "avg_volume_20d", "volume_ratio_20d", "avg_value_20d_pkr_mn")))
    add("T6", "technical", "Relative strength (return difference, percentage points)", _kv(f, (
        "rs_vs_universe_20d", "rs_vs_universe_60d", "rs_vs_sector_20d", "rs_vs_sector_60d")))

    add("P1", "price", f"{f.get('window_sessions', 0)}-session range (NOT a 52-week range)", _kv(f, (
        "window_sessions", "window_high", "window_low", "pct_from_window_high", "pct_from_window_low")))
    add("P2", "price", "Swing-low supports below price (nearest first)", {"supports": f.get("supports") or []})
    add("P3", "price", "Swing-high resistances above price (nearest first)", {"resistances": f.get("resistances") or []})
    tail = candles[-20:]
    add("P4", "price", f"Last {len(tail)} daily candles (date, open, high, low, close, volume)",
        [[c["date"], c["open"], c["high"], c["low"], c["close"], c["volume"]] for c in tail])

    for i, n in enumerate(news, 1):
        add(f"N{i}", "news",
            f"{n['event_class']} news · {n['relevance']}-level · {n['age_trading_days']:.0f} trading days old",
            {k: n.get(k) for k in ("title", "source", "published", "impact", "impact_score",
                                   "weight", "move_since_pct", "priced_in")},
            source_ref=str(n["id"]) if n.get("id") is not None else None,
            weight=n.get("weight"), age_days=n.get("age_trading_days"), priced_in=n.get("priced_in"))
    if not news:
        add("N0", "news", "No relevant company, sector or policy news in the last 30 days", {})

    real_flows = [ln for ln in (nccpl_lines or []) if not ln.lower().startswith("no nccpl")]
    for i, ln in enumerate(real_flows[:6], 1):
        add(f"I{i}", "flows", "NCCPL insider / foreign-flow record", {"record": ln})
    if not real_flows:
        add("I0", "flows", "No NCCPL insider or foreign-flow activity recorded", {})

    add("S1", "sector", f"Sector context within the Shariah KSE-100 universe: {sector or 'Unknown'}", sector_ctx)

    hist = [h for h in (history_lines or []) if h.strip()]
    if hist:
        add("H1", "history", "Past calls on this stock by this system and their outcomes", {"lines": hist[:8]})
    else:
        add("H0", "history", "No past calls recorded for this stock", {})

    add("M1", "market", "Market regime (Shariah KSE-100 universe proxy + index snapshot)", market_ctx)

    add("D1", "data", "Data coverage & quality", _kv(quality, (
        "n_candles", "first_ts", "last_ts", "gaps", "zero_vol_days", "split_suspects", "stale", "flags")))

    header = {"symbol": symbol, "company": company, "sector": sector,
              "shariah_index": "KMI30" if in_kmi30 else "KMIALLSHR",
              "as_of": f.get("last_date"), "last_close": f.get("last_close")}
    return {"header": header, "items": items}


def render_pack(pack: dict) -> str:
    """Compact, deterministic text rendering for the model (sorted keys, no
    timestamps) so identical inputs produce byte-identical prompts."""
    h = pack["header"]
    lines = [
        "=== EVIDENCE PACK ===",
        f"Symbol: {h['symbol']} | Company: {h['company']} | Sector (PSX): {h['sector']} | "
        f"Shariah index: {h['shariah_index']} | Data as of: {h['as_of']} | Last close: {h['last_close']}",
        "",
    ]
    for it in pack["items"]:
        payload = json.dumps(it["payload"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        lines.append(f"[{it['ev_key']}] {it['label']}: {payload}")
    lines.append("=== END EVIDENCE PACK ===")
    return "\n".join(lines)


def ev_keys(pack: dict) -> set[str]:
    return {it["ev_key"] for it in pack["items"]}


def numbers_in(obj: Any, out: Optional[set] = None) -> set[float]:
    """Every numeric value in the pack (recursively), incl. numbers inside
    strings such as NCCPL records and headlines."""
    from agents.shariah.validator import extract_numbers  # local import: avoid cycle
    out = out if out is not None else set()
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, str):
        out.update(extract_numbers(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            numbers_in(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            numbers_in(v, out)
    return out


def pack_numbers(pack: dict) -> set[float]:
    s: set[float] = set()
    numbers_in(pack["header"], s)
    for it in pack["items"]:
        numbers_in(it["payload"], s)
    return s
