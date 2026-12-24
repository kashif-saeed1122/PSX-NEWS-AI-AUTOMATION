from datetime import date

from agents.shariah import news_weighting as nw
from tests.conftest import make_candles

AS_OF = date(2026, 12, 14)


def art(title, published, **kw):
    return {"id": kw.pop("id", 1), "title": title, "summary": kw.pop("summary", ""), "source": "Dawn",
            "published_at": published, "companies": kw.pop("companies", []), "sectors": kw.pop("sectors", [])}


def test_corporate_news_decays_slower_than_market_chatter():
    c = make_candles()
    corp = nw.weigh_articles([art("LUCK announces dividend of Rs 15", "2026-12-04", companies=["LUCK"])],
                             symbol="LUCK", company="Lucky Cement Limited", sector="CEMENT", as_of=AS_OF, candles=c)
    sec = nw.weigh_articles([art("Cement despatches rise", "2026-12-04", sectors=["cement"])],
                            symbol="LUCK", company="Lucky Cement Limited", sector="CEMENT", as_of=AS_OF, candles=c)
    assert corp[0]["event_class"] == "corporate" and sec[0]["event_class"] == "sector"
    assert corp[0]["weight"] > sec[0]["weight"]
    assert corp[0]["age_trading_days"] == 6  # Fri 4 Dec -> Mon 14 Dec


def test_fresh_beats_old_same_class():
    c = make_candles()
    out = nw.weigh_articles([art("LUCK profit jumps", "2026-12-14", id=1, companies=["LUCK"]),
                             art("LUCK profit jumps again", "2026-11-20", id=2, companies=["LUCK"])],
                            symbol="LUCK", company="", sector="CEMENT", as_of=AS_OF, candles=c)
    assert [o["id"] for o in out] == [1, 2]


def test_unrelated_market_chatter_is_dropped():
    out = nw.weigh_articles([art("KSE-100 closes flat in thin trade", "2026-12-14")],
                            symbol="LUCK", company="Lucky Cement", sector="CEMENT", as_of=AS_OF, candles=make_candles())
    assert out == []


def test_policy_news_is_macro_relevance():
    out = nw.weigh_articles([art("SBP cuts policy rate by 100bps", "2026-12-14")],
                            symbol="LUCK", company="Lucky Cement", sector="CEMENT", as_of=AS_OF, candles=make_candles())
    assert out[0]["relevance"] == "macro" and out[0]["event_class"] == "policy"


def test_old_news_beyond_lookback_excluded():
    out = nw.weigh_articles([art("LUCK dividend", "2026-10-01", companies=["LUCK"])],
                            symbol="LUCK", company="", sector="", as_of=AS_OF, candles=make_candles())
    assert out == []


def test_priced_in_labels():
    c = [{"date": "2026-12-01", "close": 100.0}, {"date": "2026-12-02", "close": 101.0}, {"date": "2026-12-10", "close": 110.0}]
    assert nw.priced_in("POSITIVE", date(2026, 12, 2), c) == (10.0, "largely")
    assert nw.priced_in("NEGATIVE", date(2026, 12, 2), c)[1] == "contrary"
    assert nw.priced_in("UNKNOWN", date(2026, 12, 2), c)[1] == "unknown"
    c2 = [{"date": "2026-12-01", "close": 100.0}, {"date": "2026-12-05", "close": 104.0}]
    assert nw.priced_in("POSITIVE", date(2026, 12, 3), c2)[1] == "partial"


def test_select_top_caps_macro():
    items = [{"weight": 0.5 - i * 0.01, "relevance": "macro"} for i in range(5)] + [{"weight": 0.1, "relevance": "company"}]
    picked = nw.select_top(items, k=8, max_macro=3)
    assert sum(1 for p in picked if p["relevance"] == "macro") == 3
    assert len(picked) == 4
