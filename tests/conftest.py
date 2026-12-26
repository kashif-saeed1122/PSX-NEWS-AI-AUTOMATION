import os
import subprocess
import sys
from datetime import date, timedelta

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def run_isolated(code: str, env: dict[str, str]) -> subprocess.CompletedProcess:
    """Run `code` in a fresh interpreter at the repo root with `env` layered on
    os.environ, so module-level imports (secrets, DB engine) start clean."""
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, **env},
                          capture_output=True, text=True, timeout=120)


def make_candles(n=200, start=100.0, drift=0.3, noise=1.0, seed=7, vol=100_000, end=date(2026, 12, 14)):
    """Business-day candles ending on `end`, oldest first."""
    rng = np.random.default_rng(seed)
    days, d = [], end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    days.reverse()
    out, px = [], start
    for day in days:
        o = px
        px = max(1.0, px + drift + rng.normal(0, noise))
        hi, lo = max(o, px) + abs(rng.normal(0, noise / 2)), min(o, px) - abs(rng.normal(0, noise / 2))
        out.append({"date": day.isoformat(), "open": round(o, 2), "high": round(hi, 2),
                    "low": round(lo, 2), "close": round(px, 2), "volume": int(vol * (1 + rng.random()))})
    return out


@pytest.fixture
def uptrend():
    return make_candles()
