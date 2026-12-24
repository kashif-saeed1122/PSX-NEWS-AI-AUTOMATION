"""Crew plumbing with Claude calls mocked (no network, no cost)."""
import pytest
import asyncio
import re
import types

from agents import claude_client, crew
from agents.schemas import (AvoidPick, BuyPick, MarketOverview, NewsBriefing, Portfolio, TradingReport,
                            TriageBatch, TriageVerdict)


def _res(parsed):
    return claude_client.StructuredResult(parsed=parsed, model="m", effort="low", served_model="m", stop_reason="end_turn",
                                          request_id=None, tokens_in=10, tokens_out=5, tokens_cached=0, latency_ms=1)


def _row(sym, score=2.0, shariah=False, sector="CEMENT"):
    return {"symbol": sym, "company": sym, "sector": sector, "shariah_compliant": shariah, "current_price": "100",
            "change_pct": "1.0", "volume": "50000", "rsi_label": "NEUTRAL", "sma_signal": "ABOVE_SMA20",
            "vol_label": "NORMAL", "rsi14": 50, "vol_ratio": 1.1, "w52_high_pct": 5.0, "score": score,
            "rationale": "x", "trend": "UPTREND", "days_of_data": 200}


def make_crew():
    c = crew.PsxCrew()
    c._today = "2026-12-15"
    c._bullish = [_row("AAA", 3, True), _row("BBB", 2), _row("CCC", 1, True, "FERT")]
    c._bearish = [_row("ZZZ", -2)]
    c._nccpl = {"insider": {"buy_signals": [{"symbol": "AAA", "signal_strength": "HIGH"}]},
                "fipi": {"foreign_selling": [{"symbol": "ZZZ", "signal_strength": "HIGH"}]}}
    return c


def test_triage_uses_claude_and_prefetches(monkeypatch):
    seen = []

    async def fake(stage, system, user, schema, **kw):
        seen.append((stage, schema))
        syms = re.findall(r"^(\w{3})\s", user, re.M)
        return _res(TriageBatch(verdicts=[TriageVerdict(symbol=s, keep=s != "BBB", conviction=70, why="ok") for s in syms]))

    monkeypatch.setattr(claude_client, "structured_async", fake)
    c = make_crew()
    nb = NewsBriefing(briefing_date="2026-12-15", overall_sentiment="NEUTRAL", sentiment_reasoning="-")
    out = c.run_triage(nb)
    assert seen and all(s == "triage" and sch is TriageBatch for s, sch in seen)
    assert [s["symbol"] for s in out["bullish"]] == ["AAA", "CCC"]           # BBB dropped by verdict
    assert out["bullish"][0]["insider_detail"] == "1xBUY"                    # prefetched NCCPL
    assert out["bearish"][0]["insider_detail"] == "FIPI-"
    assert c._triage_tokens == 15 * len(seen)


def test_triage_batch_failure_keeps_candidates(monkeypatch):
    async def boom(*a, **k):
        raise claude_client.LlmRefusal("nope")
    monkeypatch.setattr(claude_client, "structured_async", boom)
    out = make_crew().run_triage(NewsBriefing(briefing_date="d", overall_sentiment="N", sentiment_reasoning="-"))
    assert {s["symbol"] for s in out["bullish"]} == {"AAA", "BBB", "CCC"}


def test_picker_prompt_renders_universe_and_no_placeholders():
    c = make_crew()
    nb = NewsBriefing(briefing_date="d", overall_sentiment="BULLISH", sentiment_reasoning="r")
    body = c.picker_body(nb, {"bullish": c._bullish, "bearish": c._bearish}, "CEMENT: AAA*, LUCK")
    assert "CEMENT: AAA*, LUCK" in body
    assert "{{" not in body and "get_stock_signals" not in body
    assert "winH:" in body and "hist:200d" in body
    sysp = c.system_for("stock_picker", "stock_picking")
    assert "{" not in sysp and "TradingReport" in sysp


def _buy(sym, rank):
    return BuyPick(rank=rank, symbol=sym, company=sym, sector="S", current_price="1", entry_range="1", target_price="1",
                   stop_loss="1", upside_pct="1", holding_period="1 week", volume_today="1", volume_signal="x",
                   confidence="LOW", reasoning_chain=[], news_catalyst="", price_volume_reason="", risk="")


def test_enforce_shariah_universe_drops_and_reranks():
    rep = TradingReport(report_date="d", market_overview=MarketOverview(session_bias="NEUTRAL", summary="s"),
                        conventional_portfolio=Portfolio(buy_picks=[], avoid_picks=[]),
                        shariah_portfolio=Portfolio(buy_picks=[_buy("AAA", 1), _buy("HBL", 2), _buy("CCC", 3)],
                                                    avoid_picks=[AvoidPick(rank=1, symbol="PTC", company="", sector="",
                                                                           current_price="", reason="", risk_if_held="")]))
    dropped = crew._enforce_shariah_universe(rep, {"AAA", "CCC"})
    assert dropped == ["HBL", "PTC"]
    assert [(p.symbol, p.rank) for p in rep.shariah_portfolio.buy_picks] == [("AAA", 1), ("CCC", 2)]
    assert "HBL" in rep.shariah_portfolio.note
    assert crew._enforce_shariah_universe(rep, set()) == []      # no finalized universe → no-op


def test_stage_usage_accumulates_per_stage():
    usage = {}
    r = _res(None)
    r.tokens_cache_write = 3
    crew._add_usage(usage, "triage", r)
    crew._add_usage(usage, "triage", r)
    crew._add_usage(usage, "stock_picker", r)
    assert usage["triage"]["calls"] == 2 and usage["triage"]["uncached_in"] == 20 and usage["triage"]["cache_write"] == 6
    t = crew.usage_totals(usage)
    assert t["calls"] == 3 and t["output"] == 15 and t["cost_usd"] == pytest.approx(3 * r.cost_usd)
