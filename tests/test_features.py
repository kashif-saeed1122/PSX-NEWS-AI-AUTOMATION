from datetime import date

from agents.shariah import features as feat
from tests.conftest import make_candles


def test_sma_and_basic_fields(uptrend):
    f = feat.compute_features(uptrend)
    closes = [c["close"] for c in uptrend]
    assert f["n_candles"] == 200
    assert abs(f["sma20"] - round(sum(closes[-20:]) / 20, 2)) < 0.01
    assert f["last_close"] == closes[-1]
    assert f["trend"] in ("STRONG_UPTREND", "UPTREND")
    assert f["window_sessions"] == 200 and f["window_high"] >= f["last_close"]
    assert 0 <= f["technical_quality"] <= 1


def test_rsi_monotonic_series_is_100():
    c = [{"date": f"2026-01-{i + 1:02d}", "open": i + 1, "high": i + 1.5, "low": i + 0.5, "close": i + 1.0, "volume": 1000}
         for i in range(25)]
    f = feat.compute_features(c)
    assert f["rsi14"] == 100.0


def test_short_history_marks_long_features_missing():
    f = feat.compute_features(make_candles(n=40))
    assert f["sma200"] is None and f["sma50"] is None
    assert f["ret_60d"] is None


def test_relative_strength_uses_reference():
    f = feat.compute_features(make_candles(), ref_returns={"universe": {"ret_20d": 0.0, "ret_60d": 0.0}})
    assert f["rs_vs_universe_20d"] == f["ret_20d"]


def test_supports_below_and_resistances_above(uptrend):
    f = feat.compute_features(uptrend)
    assert all(s < f["last_close"] for s in f["supports"])
    assert all(r > f["last_close"] for r in f["resistances"])


def test_quality_flags_split_and_stale():
    c = make_candles(n=150, end=date(2026, 12, 1))
    c[100]["close"] = c[99]["close"] * 1.6  # +60% jump → split suspect
    q = feat.quality_report(c, today=date(2026, 12, 15))
    assert "SPLIT_SUSPECT" in q["flags"]
    assert q["stale"] and "STALE" in q["flags"]
    assert feat.quality_report(make_candles(n=60), today=date(2026, 12, 15))["flags"] == ["SHORT_HISTORY"]


def test_candles_hash_is_stable(uptrend):
    assert feat.candles_hash(uptrend) == feat.candles_hash([dict(c) for c in uptrend])
