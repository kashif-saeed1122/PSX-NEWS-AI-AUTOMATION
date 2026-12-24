"""
Deterministic post-checks on every analyst verdict (the hallucination gate).

Hard violations fail the verdict (after one repair retry it is stored with
status=failed and excluded from rankings). Soft violations only lower the
validation score. Confidence is also capped by data quality.
"""

from __future__ import annotations

import re
from typing import Optional

from agents.shariah import MIN_SESSIONS_FULL
from agents.shariah.schemas import REQUIRED_STEPS, BULLISH_SIGNALS

NUM_TOL = 0.015            # ±1.5% relative tolerance when matching a written number to evidence
MIN_RR = 1.5
STOP_ATR_MIN, STOP_ATR_MAX = 0.8, 3.0
CAP_SHORT_HISTORY = 60
CAP_STALE = 40
# Constants the prompt itself teaches (circuit breaker, R:R, ATR multiples).
RULE_NUMBERS = {7.5, 1.5, 2.5, 0.8, 3.0, 2.0, 1.0, 100.0}

_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_EVID = re.compile(r"\b[TPNISHMD]\d{1,2}\b")
# Indicator *periods* only: attached (SMA50), parenthesised (RSI(14), MACD(12,26,9))
# or a slash triplet (MACD 12/26/9). A space-separated number after the label
# ("ATR 46.12") is a VALUE and must stay visible to the number check.
_INDIC = re.compile(
    r"\b(?:SMA|EMA|RSI|ATR|MACD|BB|Bollinger)"
    r"(?:\d+|\s*\(\s*\d+(?:\s*[/,]\s*\d+)*\s*\)|\s+\d+(?:\s*/\s*\d+)+)", re.I)
_PERIOD = re.compile(r"\b\d+\s*[- ]?\s*(?:trading\s+)?(?:day|days|session|sessions|week|weeks|month|months|year|years|bar|bars)\b", re.I)
# Compact period forms real model output uses: "20d", "60D", "over 5d", and
# lists like "20/50/200-day" or "20- and 60-day" (only the last carries the unit).
_PERIOD_SHORT = re.compile(r"\b\d+\s*[dDwWmM]\b")
_PERIOD_LIST = re.compile(r"\b\d+(?:(?:\s*(?:/|,|-|and|&|to)\s*)+\d+)+\s*-?\s*(?:day|session|week|month|d)s?\b", re.I)
# Standard look-back lengths used throughout the evidence labels; a bare "20"
# or "60" in prose is almost always one of these, not a data claim.
LOOKBACKS = {5.0, 9.0, 12.0, 14.0, 20.0, 21.0, 26.0, 50.0, 60.0, 120.0, 200.0}
_RATIO = re.compile(r"\b\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?\b")
_TPLUS = re.compile(r"\bT\+\d\b", re.I)
_NUM = re.compile(r"(?<![A-Za-z_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")


def extract_numbers(text: str) -> set[float]:
    """Numbers a reader would take as data claims (prices, %, ratios, levels)."""
    t = _DATE.sub(" ", text or "")
    t = _PERIOD_LIST.sub(" ", t)
    t = _PERIOD_SHORT.sub(" ", t)
    t = _EVID.sub(" ", t)
    t = _INDIC.sub(" ", t)
    t = _PERIOD.sub(" ", t)
    t = _RATIO.sub(" ", t)
    t = _TPLUS.sub(" ", t)
    out: set[float] = set()
    for m in _NUM.finditer(t):
        try:
            out.add(float(m.group().replace(",", "")))
        except ValueError:
            pass
    return out


def _supported(x: float, allowed: set[float]) -> bool:
    ax = abs(x)
    if ax <= 3 and float(ax).is_integer():
        return True  # small counts ("two supports", "3 sessions") are not data claims
    for p in allowed:
        ap = abs(p)
        if abs(ax - ap) <= max(NUM_TOL * ap, 0.051):
            return True
    return False


def _derived_numbers(v: dict, last_close: Optional[float]) -> set[float]:
    """Numbers the model may legitimately derive from its own levels:
    upside/stop distance % vs last close and the risk:reward ratio."""
    out: set[float] = set()
    levels = [v.get(k) for k in ("entry_low", "entry_high", "target1", "target2", "stop_loss")]
    for L in levels:
        if L is None:
            continue
        out.add(float(L))
        if last_close:
            out.add(round((L - last_close) / last_close * 100, 2))
    el, eh, t1, sl = v.get("entry_low"), v.get("entry_high"), v.get("target1"), v.get("stop_loss")
    if el and eh:
        mid = (el + eh) / 2
        out.add(round(mid, 2))
        if t1 and sl and mid > sl:
            out.add(round((t1 - mid) / (mid - sl), 2))
            out.add(round((t1 - mid) / mid * 100, 2))
            out.add(round((mid - sl) / mid * 100, 2))
    out.add(float(v.get("confidence") or 0))
    return out


def validate(verdict: dict, *, pack_keys: set[str], pack_nums: set[float], features: dict,
             quality: dict, symbol: str) -> dict:
    """Return {status, score, violations:[{code, severity, detail}], caps, confidence_final}."""
    vio: list[dict] = []

    def add(code: str, severity: str, detail: str):
        vio.append({"code": code, "severity": severity, "detail": detail})

    sig = verdict.get("signal")
    conf = verdict.get("confidence")

    if (verdict.get("symbol") or "").upper() != symbol.upper():
        add("symbol_mismatch", "hard", f"verdict is for {verdict.get('symbol')!r}, expected {symbol}")
    if not isinstance(conf, int) or not 0 <= conf <= 100:
        add("confidence_range", "hard", f"confidence must be an integer 0-100, got {conf!r}")

    # ── citations ────────────────────────────────────────────────
    steps_seen = set()
    for c in verdict.get("reasoning") or []:
        steps_seen.add(c.get("step"))
        ids = [i.strip().upper() for i in c.get("evidence_ids") or []]
        if not ids:
            add("missing_citation", "hard", f"step {c.get('step')} cites no evidence IDs")
        unknown = [i for i in ids if i not in pack_keys]
        if unknown:
            add("unknown_evidence_id", "hard", f"step {c.get('step')} cites IDs not in the pack: {', '.join(unknown)}")
    missing = [s for s in REQUIRED_STEPS if s not in steps_seen]
    if missing:
        add("missing_steps", "hard", f"reasoning is missing steps: {', '.join(missing)}")
    for r in verdict.get("key_risks") or []:
        unknown = [i for i in (r.get("evidence_ids") or []) if i.strip().upper() not in pack_keys]
        if unknown:
            add("unknown_evidence_id", "hard", f"risk {r.get('risk', '')[:40]!r} cites unknown IDs: {', '.join(unknown)}")

    # ── numbers must come from the pack ─────────────────────────
    last = features.get("last_close")
    allowed = set(pack_nums) | RULE_NUMBERS | LOOKBACKS | _derived_numbers(verdict, last)
    texts = [c.get("claim", "") for c in verdict.get("reasoning") or []]
    texts += [r.get("risk", "") for r in verdict.get("key_risks") or []]
    texts.append(verdict.get("thesis", ""))
    bad: list[str] = []
    for t in texts:
        for x in sorted(extract_numbers(t)):
            if not _supported(x, allowed):
                bad.append(f"{x:g}")
    if bad:
        uniq = sorted(set(bad))
        # One stray figure is usually the model's own arithmetic (e.g. a % gap
        # between two pack values): flag it, lower the score, but don't pay for a
        # repair. Two or more means the claims aren't grounded -> hard failure.
        add("unsupported_number", "soft" if len(uniq) == 1 else "hard",
            f"numbers not found in the evidence pack: {', '.join(uniq[:12])}")

    # ── price-level coherence for bullish calls ──────────────────
    if sig in BULLISH_SIGNALS:
        el, eh, t1, t2, sl = (verdict.get(k) for k in ("entry_low", "entry_high", "target1", "target2", "stop_loss"))
        if None in (el, eh, t1, sl):
            add("missing_levels", "hard", "BUY/ACCUMULATE requires entry_low, entry_high, target1 and stop_loss")
        else:
            if not (sl < el <= eh < t1) or (t2 is not None and t2 < t1):
                add("level_order", "hard", f"need stop < entry_low <= entry_high < target1 <= target2; got "
                                           f"SL {sl}, entry {el}-{eh}, T1 {t1}, T2 {t2}")
            else:
                mid = (el + eh) / 2
                rr = (t1 - mid) / (mid - sl) if mid > sl else 0
                if rr < MIN_RR:
                    add("rr_below_min", "hard", f"risk:reward {rr:.2f} is below {MIN_RR}")
                a = features.get("atr14")
                if a:
                    k = (mid - sl) / a
                    if not STOP_ATR_MIN <= k <= STOP_ATR_MAX:
                        add("stop_distance_atr", "soft", f"stop is {k:.2f}x ATR from entry (expected {STOP_ATR_MIN}-{STOP_ATR_MAX}x)")
                if last:
                    if eh > last * 1.05 or el < last * 0.85:
                        add("entry_far_from_price", "soft", f"entry {el}-{eh} is far from last close {last}")
                    wh = features.get("window_high")
                    breakout = any("breakout" in (c.get("claim", "").lower()) for c in verdict.get("reasoning") or [])
                    if wh and a and t1 > wh + a and not breakout:
                        add("target_beyond_range", "soft",
                            f"target1 {t1} is above the window high {wh} + 1 ATR without a cited breakout")

    # ── data-quality caps ────────────────────────────────────────
    caps = []
    final_conf = conf if isinstance(conf, int) else 0
    if (quality.get("n_candles") or 0) < MIN_SESSIONS_FULL and final_conf > CAP_SHORT_HISTORY:
        caps.append(f"confidence capped at {CAP_SHORT_HISTORY}: only {quality.get('n_candles')} sessions of history")
        final_conf = CAP_SHORT_HISTORY
    if quality.get("stale") and final_conf > CAP_STALE:
        caps.append(f"confidence capped at {CAP_STALE}: price data is stale (last {quality.get('last_ts')})")
        final_conf = CAP_STALE

    hard = sum(1 for v in vio if v["severity"] == "hard")
    soft = len(vio) - hard
    status = "failed" if hard else ("warn" if soft else "passed")
    score = 0.0 if hard else round(max(0.3, 1.0 - 0.15 * soft), 3)
    return {"status": status, "score": score, "violations": vio, "caps": caps,
            "confidence_final": final_conf}


def repair_message(result: dict) -> str:
    lines = ["Your previous answer failed these checks. Fix every item and return the full JSON again:"]
    for v in result["violations"]:
        lines.append(f"- [{v['code']}] {v['detail']}")
    lines.append("Use ONLY numbers that appear in the evidence pack (or your own entry/target/stop levels), "
                 "cite valid evidence IDs for every step, and include all eight steps.")
    return "\n".join(lines)
