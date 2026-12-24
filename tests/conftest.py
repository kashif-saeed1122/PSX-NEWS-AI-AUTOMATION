import os
import sys
from datetime import date, timedelta

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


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
