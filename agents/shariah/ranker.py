"""
Deterministic ranking of validated verdicts — overall and within each PSX sector.
No LLM: every factor is stored so the UI can explain each rank.

    composite = direction(signal) x confidence x validation_score x (0.5 + 0.5 x technical_quality)

Failed verdicts are excluded (shown separately, never ranked).
"""

from __future__ import annotations

from collections import defaultdict

DIRECTION = {"BUY": 1.0, "ACCUMULATE": 0.6, "HOLD": 0.0, "REDUCE": -0.6, "AVOID": -1.0}


def factors(v: dict) -> dict:
    d = DIRECTION.get(v.get("signal"), 0.0)
    conf = float(v.get("confidence") or 0)
    vs = float((v.get("validation") or {}).get("score") or 0)
    tq = float(v.get("technical_quality") or 0)
    composite = round(d * conf * vs * (0.5 + 0.5 * tq), 3)
    return {"direction": d, "confidence": conf, "validation_score": vs,
            "technical_quality": tq, "composite": composite}


def _order_key(row: dict):
    f = row["factors"]
    # Higher composite first; ties (e.g. all HOLDs at 0) broken by chart quality,
    # then confidence, then symbol for a stable order.
    return (-f["composite"], -f["technical_quality"], -f["confidence"], row["symbol"])


def rank(verdicts: list[dict]) -> dict:
    """Return {"overall": [...], "by_sector": {sector: [...]}, "sectors": [...], "excluded": [...]}.
    Each ranked row: {symbol, sector, signal, rank, composite, factors}."""
    ranked, excluded = [], []
    for v in verdicts:
        if (v.get("validation") or {}).get("status") == "failed":
            excluded.append({"symbol": v["symbol"], "sector": v.get("sector"), "reason": "validation_failed"})
            continue
        f = factors(v)
        ranked.append({"symbol": v["symbol"], "sector": v.get("sector") or "UNKNOWN",
                       "signal": v.get("signal"), "composite": f["composite"], "factors": f})

    overall = sorted(ranked, key=_order_key)
    for i, r in enumerate(overall, 1):
        r["rank"] = i

    by_sector: dict[str, list] = defaultdict(list)
    for r in overall:
        by_sector[r["sector"]].append(dict(r))
    for rows in by_sector.values():
        rows.sort(key=_order_key)
        for i, r in enumerate(rows, 1):
            r["rank"] = i

    sectors = []
    for sec, rows in by_sector.items():
        mix: dict[str, int] = defaultdict(int)
        for r in rows:
            mix[r["signal"]] += 1
        sectors.append({
            "sector": sec,
            "n": len(rows),
            "mean_composite": round(sum(r["composite"] for r in rows) / len(rows), 3),
            "mix": dict(mix),
            "top": rows[0]["symbol"],
        })
    sectors.sort(key=lambda s: (-s["mean_composite"], s["sector"]))
    return {"overall": overall, "by_sector": dict(by_sector), "sectors": sectors, "excluded": excluded}
