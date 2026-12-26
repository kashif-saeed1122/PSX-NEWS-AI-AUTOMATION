from scrapers.news_refresh import refresh_news


def test_one_failing_source_does_not_stop_the_others():
    calls = []
    def ok_a(): calls.append("a")
    def boom(): raise ConnectionError("dawn down")
    def ok_c(): calls.append("c")
    out = refresh_news([("A", ok_a), ("Dawn Business", boom), ("C", ok_c)])
    assert calls == ["a", "c"]
    assert out["ok"] is False
    assert [s["name"] for s in out["sources"]] == ["A", "Dawn Business", "C"]
    assert out["sources"][1] == {"name": "Dawn Business", "ok": False, "error": "ConnectionError: dawn down"}
    assert out["sources"][0] == {"name": "A", "ok": True, "error": None}


def test_all_sources_ok():
    assert refresh_news([("A", lambda: None)])["ok"] is True
