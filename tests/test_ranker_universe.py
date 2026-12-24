from agents.shariah import ranker
from agents.shariah.universe import candidates_from_stocks, diff_members, group_by_sector, number_members


def v(sym, sector, signal, conf, status="passed", score=1.0, tq=0.5):
    return {"symbol": sym, "sector": sector, "signal": signal, "confidence": conf,
            "validation": {"status": status, "score": score}, "technical_quality": tq}


def test_rank_orders_and_excludes_failed():
    out = ranker.rank([v("A", "CEMENT", "BUY", 80), v("B", "CEMENT", "AVOID", 90), v("C", "FERT", "HOLD", 50),
                       v("D", "FERT", "BUY", 60), v("E", "FERT", "BUY", 99, status="failed", score=0)])
    assert [r["symbol"] for r in out["overall"]] == ["A", "D", "C", "B"]
    assert [r["rank"] for r in out["overall"]] == [1, 2, 3, 4]
    assert out["excluded"][0]["symbol"] == "E"
    assert [r["symbol"] for r in out["by_sector"]["FERT"]] == ["D", "C"]
    assert out["by_sector"]["FERT"][0]["rank"] == 1
    assert {s["sector"] for s in out["sectors"]} == {"CEMENT", "FERT"}


def test_hold_ties_broken_by_technical_quality():
    out = ranker.rank([v("X", "S", "HOLD", 50, tq=0.2), v("Y", "S", "HOLD", 50, tq=0.9)])
    assert [r["symbol"] for r in out["overall"]] == ["Y", "X"]


def test_candidate_rule_requires_kse100_and_kmiallshr():
    stocks = [
        {"symbol": "MEBL", "sector": "BANKS", "listed_in": ["KSE100", "KMI30", "KMIALLSHR"]},
        {"symbol": "HBL", "sector": "BANKS", "listed_in": ["KSE100", "KSE30"]},
        {"symbol": "SMALL", "sector": "TEXTILE", "listed_in": ["KMIALLSHR"]},
        {"symbol": "LUCK", "sector": "CEMENT", "listed_in": ["KSE100", "KMIALLSHR"]},
    ]
    c = candidates_from_stocks(stocks)
    assert {m["symbol"] for m in c} == {"MEBL", "LUCK"}
    assert next(m for m in c if m["symbol"] == "MEBL")["in_kmi30"] is True


def test_numbering_by_sector_size_then_symbol():
    ms = [{"symbol": s, "sector": sec, "excluded": False} for s, sec in
          [("ZZ", "CEMENT"), ("AA", "CEMENT"), ("MM", "FERT"), ("BB", "CEMENT"), ("XX", "TECH")]]
    ms.append({"symbol": "EX", "sector": "CEMENT", "excluded": True})
    number_members(ms)
    by = {m["symbol"]: (m["global_no"], m["sector_no"]) for m in ms}
    assert by["AA"] == (1, 1) and by["BB"] == (2, 2) and by["ZZ"] == (3, 3)
    assert by["MM"] == (4, 1) and by["XX"] == (5, 1)
    assert by["EX"] == (None, None)
    groups = group_by_sector(ms)
    assert [g["sector"] for g in groups] == ["CEMENT", "FERT", "TECH"] and groups[0]["count"] == 3


def test_diff_members():
    prev = [{"symbol": "A", "sector": "X"}, {"symbol": "B", "sector": "X"}]
    new = [{"symbol": "B", "sector": "Y"}, {"symbol": "C", "sector": "X"}]
    d = diff_members(prev, new)
    assert d["added"] == ["C"] and d["removed"] == ["A"]
    assert d["sector_changed"] == [{"symbol": "B", "from": "X", "to": "Y"}]
