"""
Chance of hitting the TARGET before the STOP LOSS, from the stock's own history.

Computed in code — never asked of the model (a model's "confidence" is not a
probability). Two independent estimates over the same ≤200 adjusted sessions:

  1. Historical replay: for every past session in the window, buy at that
     close with the SAME % distances to target and stop; did price touch the
     target before the stop within the holding horizon?
  2. Monte-Carlo bootstrap: 5,000 simulated paths built from the stock's own
     daily moves (5-session blocks, so streaks/volatility clusters survive);
     same question.

If both the target and the stop are touched on the same day we count a LOSS
(conservative — the intraday order is unknown). Paths that hit neither by the
horizon are "time-outs" and count as not achieved.

Pure functions; seeded per symbol so the same inputs give the same numbers.
"""

from __future__ import annotations

import hashlib
from typing import Optional

import numpy as np

HORIZON_SESSIONS = {"1-3 days": 3, "1-2 weeks": 10, "2-4 weeks": 20, "1-3 months": 60}
MC_PATHS = 5000
BLOCK = 5


def _bars(candles: list[dict]) -> np.ndarray:
    """Per-day ratios vs previous close: (high, low, close) / prev_close."""
    c = np.array([float(x["close"]) for x in candles])
    h = np.array([float(x["high"]) for x in candles])
    lo = np.array([float(x["low"]) for x in candles])
    prev = c[:-1]
    ok = prev > 0
    return np.stack([h[1:][ok] / prev[ok], lo[1:][ok] / prev[ok], c[1:][ok] / prev[ok]], axis=1)


def _first_touch(highs: np.ndarray, lows: np.ndarray, up: float, down: float) -> int:
    """+1 target first, -1 stop first (or both same day), 0 neither."""
    hit_t = highs >= up
    hit_s = lows <= down
    t = int(np.argmax(hit_t)) if hit_t.any() else None
    s = int(np.argmax(hit_s)) if hit_s.any() else None
    if t is None and s is None:
        return 0
    if s is None:
        return 1
    if t is None:
        return -1
    return 1 if t < s else -1


def historical_replay(candles: list[dict], up_pct: float, down_pct: float, horizon: int) -> dict:
    c = np.array([float(x["close"]) for x in candles])
    h = np.array([float(x["high"]) for x in candles])
    lo = np.array([float(x["low"]) for x in candles])
    wins = losses = timeouts = 0
    for i in range(len(c) - horizon):
        base = c[i]
        r = _first_touch(h[i + 1:i + 1 + horizon], lo[i + 1:i + 1 + horizon],
                         base * (1 + up_pct / 100), base * (1 - down_pct / 100))
        wins += r == 1
        losses += r == -1
        timeouts += r == 0
    n = wins + losses + timeouts
    return {"samples": n, "wins": wins, "losses": losses, "timeouts": timeouts,
            "p_target": round(wins / n, 4) if n else None}


def monte_carlo(candles: list[dict], up_pct: float, down_pct: float, horizon: int,
                n_paths: int = MC_PATHS, seed: int = 0) -> dict:
    bars = _bars(candles)
    if len(bars) < BLOCK * 4:
        return {"paths": 0, "p_target": None}
    rng = np.random.default_rng(seed)
    n_blocks = -(-horizon // BLOCK)
    starts = rng.integers(0, len(bars) - BLOCK + 1, size=(n_paths, n_blocks))
    idx = (starts[:, :, None] + np.arange(BLOCK)[None, None, :]).reshape(n_paths, -1)[:, :horizon]
    sel = bars[idx]                                   # (paths, horizon, 3)
    closes = np.cumprod(sel[:, :, 2], axis=1)          # path close relative to entry
    prev = np.concatenate([np.ones((n_paths, 1)), closes[:, :-1]], axis=1)
    highs, lows = prev * sel[:, :, 0], prev * sel[:, :, 1]
    up, dn = 1 + up_pct / 100, 1 - down_pct / 100
    hit_t, hit_s = highs >= up, lows <= dn
    t_first = np.where(hit_t.any(1), hit_t.argmax(1), horizon + 1)
    s_first = np.where(hit_s.any(1), hit_s.argmax(1), horizon + 1)
    win = (t_first < s_first) & (t_first <= horizon)
    loss = (s_first <= t_first) & (s_first <= horizon)
    timeout = ~(win | loss)
    final = closes[:, -1] - 1
    outcome = np.where(win, up_pct / 100, np.where(loss, -down_pct / 100, final))
    return {"paths": n_paths, "p_target": round(float(win.mean()), 4), "p_stop": round(float(loss.mean()), 4),
            "p_timeout": round(float(timeout.mean()), 4),
            "expected_return_pct": round(float(outcome.mean()) * 100, 2)}


def target_odds(symbol: str, candles: list[dict], *, entry: float, target: float, stop: float,
                horizon_label: Optional[str]) -> Optional[dict]:
    """Chance (0-100) of reaching `target` before `stop`, buying at `entry`."""
    if not (entry and target and stop) or not (stop < entry < target) or len(candles) < 40:
        return None
    horizon = HORIZON_SESSIONS.get(horizon_label or "", 10)
    up = (target - entry) / entry * 100
    down = (entry - stop) / entry * 100
    seed = int(hashlib.sha1(symbol.encode()).hexdigest()[:8], 16)
    hist = historical_replay(candles, up, down, horizon)
    mc = monte_carlo(candles, up, down, horizon, seed=seed)
    ps = [p for p in (hist["p_target"], mc.get("p_target")) if p is not None]
    if not ps:
        return None
    chance = sum(ps) / len(ps)
    ev = mc.get("expected_return_pct")
    if ev is None:
        ev = round(chance * up - (1 - chance) * down, 2)
    return {
        "chance_pct": round(chance * 100),
        "chance_hist_pct": round(hist["p_target"] * 100) if hist["p_target"] is not None else None,
        "chance_sim_pct": round(mc["p_target"] * 100) if mc.get("p_target") is not None else None,
        "hist": hist, "sim": mc,
        "horizon_sessions": horizon, "upside_pct": round(up, 2), "risk_pct": round(down, 2),
        "reward_risk": round(up / down, 2) if down else None,
        "expected_return_pct": ev,
        "method": ("Historical replay over the stock's own sessions + 5,000-path block bootstrap of its "
                   "daily moves; same-day target+stop counted as a loss; not reached in time = not achieved."),
    }
