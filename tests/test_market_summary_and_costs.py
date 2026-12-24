import io
import zipfile

import pytest

from agents import claude_client as cc
from agents.shariah import features as feat
from scrapers import psx_market_summary as ms


def _zip(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("closing11.lis", text)
    return buf.getvalue()


def test_parse_summary_rows():
    raw = _zip("15DEC2026|MEBL|0807|Meezan Bank Ltd|540.15|542.5|539|540.88|420751|540.13|||\n"
               "15DEC2026|BAD|0807|No close|1|1|1||10|1|||\n"
               "garbage line\n")
    rows = ms.parse_summary(raw)
    assert len(rows) == 1
    r = rows[0]
    assert r["symbol"] == "MEBL" and r["close"] == 540.88 and r["volume"] == 420751 and r["ldcp"] == 540.13
    assert r["date"].isoformat() == "2026-12-15" and r["sector_code"] == "0807"


def test_parse_summary_rejects_html_404():
    with pytest.raises(ValueError):
        ms.parse_summary(b"<!DOCTYPE html><html>not found</html>")


def test_legacy_rows_shape(monkeypatch):
    rows = ms.parse_summary(_zip("15DEC2026|LUCK|0804|Lucky Cement|419.0|421.8|415.9|419.3|565910|417.02|||\n"))
    monkeypatch.setattr(ms, "latest", lambda: (rows[0]["date"], rows))
    import scrapers.psx_screener as sc
    monkeypatch.setattr(sc, "fetch_screener", lambda: {"sectors": {"0804": "CEMENT"},
                                                       "rows": [{"symbol": "LUCK", "listed_in": ["KSE100", "KMIALLSHR"]}]})
    d, out = ms.legacy_rows()
    r = out[0]
    assert r["SYMBOL"] == "LUCK" and r["SECTOR"] == "CEMENT" and r["LISTED IN"] == "KSE100,KMIALLSHR"
    assert r["CURRENT"] == "419.30" and r["LDCP"] == "417.02" and r["CHANGE (%)"] == "0.55%" and r["VOLUME"] == "565,910"


def test_corporate_action_back_adjustment():
    # 1-for-5 bonus: ex-date LDCP = 100 / 1.2 = 83.33
    c = [{"date": "2026-12-07", "open": 99, "high": 101, "low": 98, "close": 100.0, "volume": 1000, "ldcp": 99.0},
         {"date": "2026-12-08", "open": 100, "high": 102, "low": 99, "close": 100.0, "volume": 1200, "ldcp": 100.0},
         {"date": "2026-12-09", "open": 84, "high": 85, "low": 83, "close": 84.0, "volume": 1500, "ldcp": 83.33}]
    adj, ev = feat.adjust_corporate_actions(c)
    assert len(ev) == 1 and ev[0]["date"] == "2026-12-09" and ev[0]["factor"] == pytest.approx(0.8333, abs=1e-4)
    assert adj[1]["close"] == pytest.approx(83.33, abs=0.01) and adj[0]["close"] == pytest.approx(83.33, abs=0.01)
    assert adj[2]["close"] == 84.0                                   # ex-date onwards untouched
    assert adj[1]["volume"] == round(1200 / 0.8333)                  # volume scaled inversely
    q = feat.quality_report(adj, adjustments=ev)
    assert "ADJUSTED" in q["flags"] and "SPLIT_SUSPECT" not in q["flags"]


def test_no_adjustment_for_normal_days_or_yf_rows():
    c = [{"date": "2026-12-08", "open": 1, "high": 1, "low": 1, "close": 100.0, "volume": 1, "ldcp": 99.5},
         {"date": "2026-12-09", "open": 1, "high": 1, "low": 1, "close": 101.0, "volume": 1, "ldcp": 100.0},
         {"date": "2026-12-10", "open": 1, "high": 1, "low": 1, "close": 90.0, "volume": 1, "ldcp": None}]
    adj, ev = feat.adjust_corporate_actions(c)
    assert ev == [] and adj == c


def test_cost_breakdown_meters_and_batch():
    live = cc.cost_breakdown(cc.OPUS, uncached_in=1_000_000, cache_write=1_000_000, cache_read=1_000_000, output=1_000_000)
    assert live["input"] == 4.0 and live["cache_write"] == 5.0 and live["cache_read"] == 0.2 and live["output"] == 20.0
    assert live["total"] == 29.2 and live["billing"] == "live"
    batch = cc.cost_breakdown(cc.OPUS, uncached_in=1_000_000, cache_write=1_000_000, cache_read=1_000_000,
                              output=1_000_000, batch=True)
    assert batch["total"] == 14.6 and batch["rates_per_mtok"]["output"] == 10.0
    r = cc.StructuredResult(parsed=None, model=cc.HAIKU, effort="low", served_model=cc.HAIKU, stop_reason="end_turn",
                            request_id=None, tokens_in=2000, tokens_out=500, tokens_cached=0, latency_ms=1,
                            tokens_cache_write=1000, billing="batch")
    assert r.cost_usd == pytest.approx((2000 * 0.1 + 1000 * 0.125 + 500 * 0.5) / 1e6 * 0.5)


def test_usage_meters_from_api_usage():
    class U:
        input_tokens, cache_creation_input_tokens, cache_read_input_tokens, output_tokens = 10, 20, 30, 40
    assert cc.usage_meters(U()) == {"uncached_in": 10, "cache_write": 20, "cache_read": 30, "output": 40}


def test_no_false_adjustment_at_yfinance_seam():
    c = [{"date": "2026-10-29", "open": 1, "high": 1, "low": 1, "close": 543.19, "volume": 1, "ldcp": None},   # yf row
         {"date": "2026-10-30", "open": 1, "high": 1, "low": 1, "close": 560.0, "volume": 1, "ldcp": 561.05}]  # psx row
    assert feat.adjust_corporate_actions(c)[1] == []


def test_pct_change_guards_overflow():
    assert ms._pct_change(10.0, 0.001) is None and ms._pct_change(105.0, 100.0) == 5.0 and ms._pct_change(1, None) is None


def test_futures_and_bonds_are_skipped():
    raw = _zip("15DEC2026|MEBL|0807|Meezan Bank Ltd|540|542|539|540.88|420751|540.13|||\n"
               "15DEC2026|BAHL-JUN|40|Bank AL-Habib|1|1|1|150|10|150|||\n"
               "15DEC2026|P03FRR180629|36|3 Year Fixed Rate|1|1|1|99|10|99|||\n")
    assert [r["symbol"] for r in ms.parse_summary(raw)] == ["MEBL"]
    assert len(ms.parse_summary(raw, equities_only=False)) == 3
