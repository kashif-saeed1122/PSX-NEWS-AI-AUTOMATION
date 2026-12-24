import copy

import pytest

from agents.shariah import evidence, features as feat, validator
from tests.conftest import make_candles


@pytest.fixture
def setup():
    c = make_candles()
    f = feat.compute_features(c)
    q = feat.quality_report(c, today=feat.parse_date(f["last_date"]))
    news = [{"id": 9, "title": "MEBL posts record profit", "source": "Dawn", "published": "2026-12-12",
             "impact": "POSITIVE", "impact_score": 7, "weight": 0.61, "move_since_pct": 1.2, "priced_in": "none",
             "event_class": "corporate", "relevance": "company", "age_trading_days": 2.0}]
    pack = evidence.build_pack(symbol="MEBL", company="Meezan Bank", sector="COMMERCIAL BANKS", in_kmi30=True,
                               features=f, quality=q, candles=c, news=news, nccpl_lines=[],
                               sector_ctx={"median_ret_20d": 1.5}, history_lines=[], market_ctx={"pct_above_sma50": 61.0})
    return f, q, pack


def good_verdict(f):
    last, a = f["last_close"], f["atr14"]
    el, eh = round(last - 0.5 * a, 2), last
    mid = (el + eh) / 2
    sl, t1 = round(mid - 1.5 * a, 2), round(mid + 3.2 * a, 2)
    return {
        "symbol": "MEBL", "signal": "BUY", "confidence": 70, "entry_low": el, "entry_high": eh,
        "target1": t1, "target2": None, "stop_loss": sl, "horizon": "1-2 weeks",
        "reasoning": [
            {"step": "TREND", "claim": f"Price {last} is above SMA20 at {f['sma20']} (SMA50 {f['sma50']}).", "evidence_ids": ["T1"]},
            {"step": "MOMENTUM", "claim": f"RSI(14) is {f['rsi14']} with MACD state {f['macd_state']}.", "evidence_ids": ["T2"]},
            {"step": "STRUCTURE", "claim": "A breakout over the nearest resistance is in progress.", "evidence_ids": ["P1", "P3"]},
            {"step": "CATALYST", "claim": "Record profit news, impact 7, not priced in.", "evidence_ids": ["N1"]},
            {"step": "FLOWS", "claim": "No insider or foreign-flow records.", "evidence_ids": ["I0"]},
            {"step": "SECTOR", "claim": "Sector median 20-session return is 1.5%.", "evidence_ids": ["S1"]},
            {"step": "RISK", "claim": f"ATR is {f['atr14']}, so volatility is moderate.", "evidence_ids": ["T3"]},
            {"step": "TIMING", "claim": "Entry near the 20-session average is acceptable.", "evidence_ids": ["T1", "M1"]},
        ],
        "key_risks": [{"risk": "Market-wide selloff", "evidence_ids": ["M1"]}],
        "data_gaps": [], "thesis": f"Uptrend with RSI {f['rsi14']} and a fresh catalyst.",
    }


def run(v, f, q, pack):
    return validator.validate(v, pack_keys=evidence.ev_keys(pack), pack_nums=evidence.pack_numbers(pack),
                              features=f, quality=q, symbol="MEBL")


def test_good_verdict_passes(setup):
    f, q, pack = setup
    r = run(good_verdict(f), f, q, pack)
    assert r["status"] in ("passed", "warn"), r["violations"]
    assert not [v for v in r["violations"] if v["severity"] == "hard"]


def test_unknown_evidence_id_fails(setup):
    f, q, pack = setup
    v = good_verdict(f)
    v["reasoning"][0]["evidence_ids"] = ["T99"]
    r = run(v, f, q, pack)
    assert r["status"] == "failed" and any(x["code"] == "unknown_evidence_id" for x in r["violations"])


def test_invented_number_fails(setup):
    f, q, pack = setup
    v = good_verdict(f)
    v["reasoning"][3]["claim"] = "EPS grew to Rs 48.37 per share this quarter."
    r = run(v, f, q, pack)
    assert any(x["code"] == "unsupported_number" and "48.37" in x["detail"] for x in r["violations"])


def test_missing_step_and_citation_fail(setup):
    f, q, pack = setup
    v = good_verdict(f)
    v["reasoning"] = v["reasoning"][:-1]
    v["reasoning"][0]["evidence_ids"] = []
    codes = {x["code"] for x in run(v, f, q, pack)["violations"]}
    assert {"missing_steps", "missing_citation"} <= codes


def test_level_order_and_rr(setup):
    f, q, pack = setup
    v = good_verdict(f)
    v["stop_loss"] = v["entry_high"] + 1
    assert any(x["code"] == "level_order" for x in run(v, f, q, pack)["violations"])
    v = good_verdict(f)
    mid = (v["entry_low"] + v["entry_high"]) / 2
    v["target1"] = round(mid + (mid - v["stop_loss"]) * 1.1, 2)
    assert any(x["code"] == "rr_below_min" for x in run(v, f, q, pack)["violations"])


def test_hold_needs_no_levels(setup):
    f, q, pack = setup
    v = good_verdict(f)
    v.update(signal="HOLD", entry_low=None, entry_high=None, target1=None, stop_loss=None)
    assert run(v, f, q, pack)["status"] != "failed"


def test_short_history_caps_confidence():
    c = make_candles(n=60)
    f = feat.compute_features(c)
    q = feat.quality_report(c, today=feat.parse_date(f["last_date"]))
    pack = evidence.build_pack(symbol="MEBL", company="", sector="X", in_kmi30=False, features=f, quality=q,
                               candles=c, news=[], nccpl_lines=[], sector_ctx={}, history_lines=[], market_ctx={})
    v = good_verdict(f)
    v["confidence"] = 85
    v["reasoning"][1]["claim"] = f"RSI(14) is {f['rsi14']}."
    v["reasoning"][0]["claim"] = f"Price {f['last_close']} is above SMA20 at {f['sma20']}."
    v["thesis"] = "Short history."
    v["reasoning"][3]["evidence_ids"] = ["N0"]
    r = run(v, f, q, pack)
    assert r["confidence_final"] == validator.CAP_SHORT_HISTORY


def test_extract_numbers_ignores_labels_dates_ids():
    nums = validator.extract_numbers("SMA200 and RSI(14) on 2026-12-14 per T3; 20-day view; R:R 1:2; price 412.5 (+3.4%)")
    assert nums == {412.5, 3.4}


def test_repair_message_lists_violations(setup):
    f, q, pack = setup
    v = good_verdict(f)
    v["reasoning"][0]["evidence_ids"] = ["Z1"]
    msg = validator.repair_message(run(v, f, q, pack))
    assert "unknown_evidence_id" in msg and "Z1" in msg


def test_extract_numbers_keeps_values_after_indicator_labels():
    e = validator.extract_numbers
    assert e("ATR 46.12 defines the stop distance.") == {46.12}
    assert e("RSI 61.5 and SMA50 405.3") == {61.5, 405.3}
    assert e("MACD 12/26/9 is bullish; ATR(14) is 9.84") == {9.84}


def test_compact_period_forms_are_not_data_claims():
    e = validator.extract_numbers
    assert e("-8.42% over 20d and -13.76% over 120d; RS 3.81 pp over 60D") == {-8.42, -13.76, 3.81}
    assert e("below the 20/50/200-day averages and the 20- and 60-day returns") == set()
    assert e("ranks 2nd of 3 behind EFERT at 6.41%") == {2.0, 3.0, 6.41}
