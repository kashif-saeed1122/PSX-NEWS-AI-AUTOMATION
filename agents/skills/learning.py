"""
Past-accuracy summariser — produces a short text block the Picker prompt
references to calibrate its confidence levels.

Ported from the legacy trading_agent._build_learning_context to keep the
'sector win-rate + confidence calibration' feature alive after the rewrite.
"""

from __future__ import annotations

import json
import os
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(_ROOT, "backend", "data")
HISTORY_FILE = os.path.join(DATA_DIR, "trading_history.json")
LEARNING_DAYS = 7


def load_history() -> list[dict]:
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_to_history(report: dict, max_entries: int = 90) -> None:
    history = load_history()
    history.append(report)
    history = history[-max_entries:]
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def update_outcomes(psx_data: dict) -> None:
    """Mark next-session price changes against past calls. Idempotent."""
    history = load_history()
    if not history:
        return

    price_map = {
        s.get("SYMBOL", ""): s.get("CHANGE (%)", "N/A")
        for s in psx_data.get("all_stocks", [])
    }
    today = datetime.now().strftime("%Y-%m-%d")
    changed = False

    for entry in history:
        if entry.get("report_date") == today or entry.get("outcomes_recorded"):
            continue
        outcomes: list[dict] = []
        for portfolio in ("conventional_portfolio", "shariah_portfolio"):
            for call_type, picks in (
                ("BUY",   entry.get(portfolio, {}).get("buy_picks", [])),
                ("AVOID", entry.get(portfolio, {}).get("avoid_picks", [])),
            ):
                for pick in picks:
                    sym = pick.get("symbol", "")
                    chg = price_map.get(sym, "N/A")
                    result = "UNKNOWN"
                    try:
                        v = float(str(chg).replace("%", "").replace(",", ""))
                        if call_type == "BUY":
                            result = "CORRECT" if v >= 1.5 else ("WRONG" if v < -1.5 else "NEUTRAL")
                        else:
                            result = "CORRECT" if v <= -1.5 else ("WRONG" if v > 1.5 else "NEUTRAL")
                    except Exception:
                        pass
                    outcomes.append({
                        "portfolio": portfolio,
                        "call": call_type,
                        "symbol": sym,
                        "actual_change": chg,
                        "result": result,
                    })
        entry["outcomes"] = outcomes
        entry["outcomes_recorded"] = True
        changed = True

    if changed:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)


def build_learning_context() -> str:
    """Return a multi-line text block summarising past accuracy.

    Falls back to a single-line note if no outcomes recorded yet.
    """
    history = load_history()
    recorded = [h for h in history if h.get("outcomes_recorded")]
    recent = recorded[-LEARNING_DAYS:]
    if not recent:
        return "PAST RECORD: No outcomes recorded yet."

    lines = [f"YOUR PAST TRADE CALL ACCURACY (last {LEARNING_DAYS} sessions):"]
    for entry in recent:
        outcomes = entry.get("outcomes", [])
        correct = sum(1 for o in outcomes if o.get("result") == "CORRECT")
        lines.append(f"  {entry.get('report_date')}  ({correct}/{len(outcomes)} correct)")

    sector_stats: dict[str, list[int]] = {}
    conf_stats = {"HIGH": [0, 0], "MEDIUM": [0, 0], "LOW": [0, 0]}

    for entry in recorded[-30:]:
        outcome_map = {o["symbol"]: o.get("result", "UNKNOWN") for o in entry.get("outcomes", [])}
        for portfolio in ("conventional_portfolio", "shariah_portfolio"):
            for pick in entry.get(portfolio, {}).get("buy_picks", []):
                sym = pick.get("symbol", "")
                sector = pick.get("sector", "Unknown")
                conf = pick.get("confidence", "MEDIUM")
                result = outcome_map.get(sym, "UNKNOWN")
                bucket = sector_stats.setdefault(sector, [0, 0])
                bucket[1] += 1
                if conf in conf_stats:
                    conf_stats[conf][1] += 1
                if result == "CORRECT":
                    bucket[0] += 1
                    if conf in conf_stats:
                        conf_stats[conf][0] += 1

    qualifying = [(sec, c, t) for sec, (c, t) in sector_stats.items() if t >= 3]
    if qualifying:
        qualifying.sort(key=lambda x: x[1] / x[2], reverse=True)
        lines.append("\nSECTOR WIN-RATE (last 30 days, sectors with >= 3 BUY calls):")
        for sec, correct, total in qualifying[:10]:
            pct = round(correct / total * 100)
            lines.append(f"  {sec[:28]:28s}  {pct:3d}%  ({correct}/{total})")

    conf_rows = [(c, v[0], v[1]) for c, v in conf_stats.items() if v[1] >= 3]
    if conf_rows:
        lines.append("\nCONFIDENCE CALIBRATION:")
        for conf, correct, total in conf_rows:
            pct = round(correct / total * 100)
            note = ""
            if conf == "HIGH" and pct < 55:
                note = "  -> HIGH confidence underperforming, raise your bar."
            elif conf == "LOW" and pct > 65:
                note = "  -> LOW confidence outperforming, don't dismiss weak signals."
            lines.append(f"  {conf:6s}: {pct:3d}% ({correct}/{total}){note}")

    return "\n".join(lines)
