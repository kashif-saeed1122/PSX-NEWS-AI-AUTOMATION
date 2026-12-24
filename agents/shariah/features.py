"""
Deterministic feature computation from <=200 daily candles.

Pure functions only (no DB, no network) so results are reproducible and unit
tested. The LLM never computes a number: it receives these values as evidence.

Candle dict shape: {"date": "YYYY-MM-DD", "open", "high", "low", "close", "volume"}
oldest -> newest.
"""

from __future__ import annotations

import hashlib
import math
from datetime import date, datetime
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from agents.shariah import MAX_SESSIONS, MIN_SESSIONS_FULL


# ─── helpers ─────────────────────────────────────────────────────

def _r(v, nd: int = 2) -> Optional[float]:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, nd)


def _pct(a, b) -> Optional[float]:
    """% change from b to a."""
    if a is None or b is None or not b:
        return None
    return _r((a - b) / b * 100, 2)


def candles_hash(candles: list[dict]) -> str:
    h = hashlib.sha256()
    for c in candles:
        h.update(f"{c['date']},{c['open']},{c['high']},{c['low']},{c['close']},{c['volume']}\n".encode())
    return h.hexdigest()


CA_THRESHOLD = 0.02   # |LDCP / previous close - 1| above this = corporate action


def adjust_corporate_actions(candles: list[dict]) -> tuple[list[dict], list[dict]]:
    """Back-adjust raw PSX prices for bonus/rights/split events.

    On an ex-date PSX publishes LDCP (last day closing price) already adjusted,
    so factor = LDCP_t / close_{t-1}. Every earlier candle's OHLC is multiplied
    by the product of later factors (volume divided), giving a continuous series
    like an adjusted chart. Candles without `ldcp` (e.g. yfinance rows, already
    adjusted) pass through unchanged. Returns (adjusted candles, events).
    """
    if not candles:
        return candles, []
    factors = [1.0] * len(candles)
    events = []
    for i in range(1, len(candles)):
        ldcp, prev = candles[i].get("ldcp"), candles[i - 1].get("close")
        # Both candles must be official PSX rows (they carry LDCP). At a seam
        # with yfinance rows (already dividend-adjusted) the ratio is not a
        # corporate action, just two different price bases.
        if not ldcp or not prev or candles[i - 1].get("ldcp") is None:
            continue
        f = float(ldcp) / float(prev)
        d0, d1 = parse_date(candles[i - 1]["date"]), parse_date(candles[i]["date"])
        adjacent = d0 and d1 and np.busday_count(d0, d1) <= 5
        if abs(f - 1) > CA_THRESHOLD and adjacent:
            factors[i] = f
            events.append({"date": candles[i]["date"], "factor": round(f, 4),
                           "prev_close": float(prev), "ldcp": float(ldcp)})
    if not events:
        return candles, []
    out, cum = [None] * len(candles), 1.0
    for i in range(len(candles) - 1, -1, -1):
        c = dict(candles[i])
        if cum != 1.0:
            for k in ("open", "high", "low", "close"):
                c[k] = round(float(c[k]) * cum, 4)
            c["volume"] = int(round(float(c["volume"]) / cum))
        out[i] = c
        cum *= factors[i]
    return out, events


def to_frame(candles: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(candles)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)
    df = df.dropna(subset=["close"]).sort_values("date").drop_duplicates("date", keep="last")
    return df.tail(MAX_SESSIONS).reset_index(drop=True)


# ─── indicators (Wilder / standard definitions) ──────────────────

def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    gain = d.clip(lower=0)
    loss = -d.clip(upper=0)
    ag = gain.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    al = loss.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = ag / al.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    out[(al == 0) & ag.notna()] = 100.0
    return out


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["close"].shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev).abs(),
        (df["low"] - prev).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    line = close.ewm(span=fast, adjust=False).mean() - close.ewm(span=slow, adjust=False).mean()
    sig = line.ewm(span=signal, adjust=False).mean()
    return line, sig, line - sig


def swing_levels(df: pd.DataFrame, k: int = 3, last_n: int = 3) -> tuple[list[float], list[float]]:
    """Pivot highs/lows with a k-bar window on each side. Returns
    (supports below price, resistances above price), nearest first."""
    if len(df) < 2 * k + 1:
        return [], []
    hi, lo, px = df["high"].values, df["low"].values, float(df["close"].iloc[-1])
    piv_hi, piv_lo = [], []
    for i in range(k, len(df) - k):
        if hi[i] == max(hi[i - k:i + k + 1]):
            piv_hi.append(float(hi[i]))
        if lo[i] == min(lo[i - k:i + k + 1]):
            piv_lo.append(float(lo[i]))
    def _distinct(levels: list[float]) -> list[float]:
        # Merge levels within 0.75% of an already-kept (nearer) level.
        kept: list[float] = []
        for v in levels:
            if all(abs(v - k) / k > 0.0075 for k in kept):
                kept.append(round(v, 2))
            if len(kept) >= last_n:
                break
        return kept

    supports = _distinct(sorted((v for v in piv_lo if v < px), reverse=True))
    resist = _distinct(sorted(v for v in piv_hi if v > px))
    return supports, resist


def period_return(close: pd.Series, n: int) -> Optional[float]:
    if len(close) <= n:
        return None
    return _pct(float(close.iloc[-1]), float(close.iloc[-1 - n]))


# ─── public ──────────────────────────────────────────────────────

def compute_features(candles: list[dict], *, ref_returns: Optional[dict] = None) -> dict:
    """Compute the full feature dict. `ref_returns` optionally carries benchmark
    returns for relative strength:
        {"universe": {"ret_20d": x, "ret_60d": y}, "sector": {...}}
    """
    df = to_frame(candles)
    n = len(df)
    if n == 0:
        return {"n_candles": 0}
    close, vol = df["close"], df["volume"]
    last = float(close.iloc[-1])
    f: dict = {
        "n_candles": n,
        "first_date": df["date"].iloc[0].strftime("%Y-%m-%d"),
        "last_date": df["date"].iloc[-1].strftime("%Y-%m-%d"),
        "last_close": _r(last),
        "change_1d_pct": _pct(last, float(close.iloc[-2])) if n >= 2 else None,
    }

    for p in (20, 50, 200):
        s = close.rolling(p).mean().iloc[-1] if n >= p else None
        f[f"sma{p}"] = _r(s)
        f[f"pct_vs_sma{p}"] = _pct(last, s) if s else None
    for p in (9, 21):
        f[f"ema{p}"] = _r(close.ewm(span=p, adjust=False).mean().iloc[-1]) if n >= p else None

    # Trend label from SMA stacking (only what the data supports).
    s20, s50, s200 = f["sma20"], f["sma50"], f["sma200"]
    if s20 and s50 and s200:
        if last > s20 > s50 > s200:
            trend = "STRONG_UPTREND"
        elif last > s50 and last > s200:
            trend = "UPTREND"
        elif last < s20 < s50 < s200:
            trend = "STRONG_DOWNTREND"
        elif last < s50 and last < s200:
            trend = "DOWNTREND"
        else:
            trend = "SIDEWAYS"
    elif s20 and s50:
        trend = "UPTREND" if last > s20 > s50 else ("DOWNTREND" if last < s20 < s50 else "SIDEWAYS")
    else:
        trend = "INSUFFICIENT_DATA"
    f["trend"] = trend

    r = rsi(close)
    f["rsi14"] = _r(r.iloc[-1], 1)
    f["rsi14_5d_ago"] = _r(r.iloc[-6], 1) if n >= 6 else None
    f["rsi_slope_5d"] = _r(f["rsi14"] - f["rsi14_5d_ago"], 1) if f["rsi14"] is not None and f["rsi14_5d_ago"] is not None else None

    if n >= 35:
        ml, ms, mh = macd(close)
        f["macd"], f["macd_signal"], f["macd_hist"] = _r(ml.iloc[-1], 3), _r(ms.iloc[-1], 3), _r(mh.iloc[-1], 3)
        bull, bull_prev = ml.iloc[-1] > ms.iloc[-1], ml.iloc[-2] > ms.iloc[-2]
        f["macd_state"] = ("BULLISH_CROSS" if bull and not bull_prev else
                           "BEARISH_CROSS" if bull_prev and not bull else
                           "BULLISH" if bull else "BEARISH")
    else:
        f.update(macd=None, macd_signal=None, macd_hist=None, macd_state="INSUFFICIENT_DATA")

    a = atr(df)
    f["atr14"] = _r(a.iloc[-1])
    f["atr_pct"] = _r(a.iloc[-1] / last * 100) if f["atr14"] else None

    if n >= 20:
        m, sd = close.rolling(20).mean().iloc[-1], close.rolling(20).std(ddof=0).iloc[-1]
        up, lo = m + 2 * sd, m - 2 * sd
        f["bb_pct_b"] = _r((last - lo) / (up - lo), 2) if up != lo else None
        f["bb_width_pct"] = _r((up - lo) / m * 100) if m else None
        rets = close.pct_change().tail(20)
        f["volatility_20d_ann_pct"] = _r(rets.std(ddof=0) * math.sqrt(248) * 100)
    else:
        f.update(bb_pct_b=None, bb_width_pct=None, volatility_20d_ann_pct=None)

    for k in (5, 20, 60, 120):
        f[f"ret_{k}d"] = period_return(close, k)

    prev20 = vol.iloc[-21:-1] if n >= 21 else vol.iloc[:-1]
    avg20 = float(prev20.mean()) if len(prev20) else 0.0
    f["volume_last"] = int(vol.iloc[-1])
    f["avg_volume_20d"] = int(avg20) if avg20 else None
    f["volume_ratio_20d"] = _r(vol.iloc[-1] / avg20, 2) if avg20 else None
    f["avg_value_20d_pkr_mn"] = _r((close.tail(20) * vol.tail(20)).mean() / 1e6, 1) if n >= 5 else None

    wh, wl = float(df["high"].max()), float(df["low"].min())
    f["window_sessions"] = n
    f["window_high"], f["window_low"] = _r(wh), _r(wl)
    f["pct_from_window_high"] = _pct(last, wh)
    f["pct_from_window_low"] = _pct(last, wl)

    sup, res = swing_levels(df)
    f["supports"], f["resistances"] = sup, res

    ref = ref_returns or {}
    for scope in ("universe", "sector"):
        rr = ref.get(scope) or {}
        for k in ("20d", "60d"):
            mine, theirs = f.get(f"ret_{k}"), rr.get(f"ret_{k}")
            f[f"rs_vs_{scope}_{k}"] = _r(mine - theirs) if mine is not None and theirs is not None else None

    f["technical_quality"] = technical_quality(f)
    return f


def technical_quality(f: dict) -> float:
    """0..1 score of how constructive + well-evidenced the chart is. Used only
    by the ranker as a tie-breaker multiplier, never shown to the LLM as a
    recommendation."""
    checks, passed = 0, 0

    def chk(cond: Optional[bool]):
        nonlocal checks, passed
        if cond is None:
            return
        checks += 1
        passed += 1 if cond else 0

    last = f.get("last_close")
    chk(last > f["sma50"] if last and f.get("sma50") else None)
    chk(last > f["sma200"] if last and f.get("sma200") else None)
    chk(45 <= f["rsi14"] <= 70 if f.get("rsi14") is not None else None)
    chk(f.get("macd_state") in ("BULLISH", "BULLISH_CROSS") if f.get("macd_state") not in (None, "INSUFFICIENT_DATA") else None)
    chk(f["volume_ratio_20d"] >= 1.0 if f.get("volume_ratio_20d") is not None else None)
    chk(f["rs_vs_universe_20d"] > 0 if f.get("rs_vs_universe_20d") is not None else None)
    if not checks:
        return 0.0
    coverage = min(1.0, (f.get("n_candles") or 0) / MIN_SESSIONS_FULL)
    return round(passed / checks * (0.5 + 0.5 * coverage), 3)


def quality_report(candles: list[dict], *, today: Optional[date] = None,
                   adjustments: Optional[list[dict]] = None) -> dict:
    """Coverage + sanity flags for one symbol's (already adjusted) candles.
    A remaining >30% one-day jump is impossible under PSX's 7.5% price band,
    so it is flagged as an unexplained split suspect."""
    df = to_frame(candles)
    today = today or date.today()
    if df.empty:
        return {"n_candles": 0, "first_ts": None, "last_ts": None, "gaps": 0, "adjustments": [],
                "zero_vol_days": 0, "split_suspects": [], "stale": True, "flags": ["NO_DATA"]}
    dates = df["date"].dt.date.tolist()
    gaps = sum(1 for a, b in zip(dates, dates[1:]) if np.busday_count(a, b) > 3)
    zero_vol = int((df["volume"] <= 0).sum())
    rets = df["close"].pct_change()
    splits = [df["date"].iloc[i].strftime("%Y-%m-%d") for i in range(1, len(df)) if abs(rets.iloc[i]) > 0.30]
    stale = int(np.busday_count(dates[-1], today)) > 2
    n = len(df)
    flags = []
    if n < MIN_SESSIONS_FULL:
        flags.append("SHORT_HISTORY")
    if gaps:
        flags.append("GAPS")
    if zero_vol > n * 0.1:
        flags.append("ILLIQUID")
    if splits:
        flags.append("SPLIT_SUSPECT")
    if stale:
        flags.append("STALE")
    if adjustments:
        flags.append("ADJUSTED")
    return {
        "adjustments": adjustments or [],
        "n_candles": n,
        "first_ts": dates[0].isoformat(),
        "last_ts": dates[-1].isoformat(),
        "gaps": gaps,
        "zero_vol_days": zero_vol,
        "split_suspects": splits,
        "stale": stale,
        "flags": flags,
    }


def median_returns(feature_rows: Iterable[dict]) -> dict:
    """Median ret_20d / ret_60d across a set of feature dicts (benchmark proxy)."""
    rows = list(feature_rows)
    out = {}
    for k in ("ret_20d", "ret_60d"):
        vals = [r[k] for r in rows if r.get(k) is not None]
        out[k] = _r(float(np.median(vals))) if vals else None
    return out


def parse_date(s) -> Optional[date]:
    if not s:
        return None
    if isinstance(s, date):
        return s if not isinstance(s, datetime) else s.date()
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).date()
    except ValueError:
        return None
