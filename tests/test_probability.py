from agents.shariah import probability as pr
from tests.conftest import make_candles


def test_easy_target_far_stop_is_likely_and_reverse_unlikely():
    c = make_candles(drift=0.3, noise=1.0)          # steady uptrend
    last = c[-1]["close"]
    easy = pr.target_odds("X", c, entry=last, target=last * 1.01, stop=last * 0.90, horizon_label="1-2 weeks")
    hard = pr.target_odds("X", c, entry=last, target=last * 1.20, stop=last * 0.99, horizon_label="1-2 weeks")
    assert easy["chance_pct"] > 60 and easy["hist"]["losses"] == 0 and hard["chance_pct"] < 20
    assert abs(easy["chance_hist_pct"] - easy["chance_sim_pct"]) < 15   # two methods agree
    assert easy["hist"]["samples"] == 200 - 10


def test_deterministic_and_bounds():
    c = make_candles()
    last = c[-1]["close"]
    a = pr.target_odds("MEBL", c, entry=last, target=last * 1.05, stop=last * 0.97, horizon_label="2-4 weeks")
    b = pr.target_odds("MEBL", c, entry=last, target=last * 1.05, stop=last * 0.97, horizon_label="2-4 weeks")
    assert a == b and 0 <= a["chance_pct"] <= 100 and a["horizon_sessions"] == 20
    assert round(a["sim"]["p_target"] + a["sim"]["p_stop"] + a["sim"]["p_timeout"], 3) == 1.0


def test_invalid_levels_return_none():
    c = make_candles()
    assert pr.target_odds("X", c, entry=100, target=95, stop=90, horizon_label="1-2 weeks") is None
    assert pr.target_odds("X", c[:20], entry=100, target=110, stop=95, horizon_label="1-2 weeks") is None


def test_same_day_touch_counts_as_loss():
    assert pr._first_touch(__import__("numpy").array([1.2]), __import__("numpy").array([0.8]), 1.1, 0.9) == -1
