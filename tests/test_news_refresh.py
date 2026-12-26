from scrapers.news_refresh import refresh_news


def test_one_failing_source_does_not_stop_the_others():
    calls = []
    def ok_a(): calls.append("a"); return {"articles": [{"title": "x"}]}
    def boom(): raise ConnectionError("dawn down")
    def ok_c(): calls.append("c"); return {"rss": {"articles": [{"title": "y"}, {"title": "z"}]}}
    out = refresh_news([("A", ok_a), ("Dawn Business", boom), ("C", ok_c)])
    assert calls == ["a", "c"]
    assert out["ok"] is False
    assert [s["name"] for s in out["sources"]] == ["A", "Dawn Business", "C"]
    assert out["sources"][1] == {"name": "Dawn Business", "ok": False, "articles": 0, "error": "ConnectionError: dawn down"}
    assert out["sources"][0] == {"name": "A", "ok": True, "articles": 1, "error": None}
    assert out["sources"][2] == {"name": "C", "ok": True, "articles": 2, "error": None}


def test_all_sources_ok():
    assert refresh_news([("A", lambda: {"articles": [{"title": "x"}]})])["ok"] is True


def test_source_that_reports_an_error_counts_as_failed():
    # The real fetchers catch their own exceptions and return {"error": ...}.
    out = refresh_news([("Google News", lambda: {"error": "No entries returned from RSS feed", "articles": []}),
                        ("Dawn Business", lambda: {"rss": {"error": "timed out", "articles": []}})])
    assert out["ok"] is False
    assert out["sources"][0]["error"] == "No entries returned from RSS feed"
    assert out["sources"][1]["error"] == "timed out"


def test_source_with_zero_articles_counts_as_failed():
    out = refresh_news([("Profit Pakistan", lambda: {"rss": {"articles": []}})])
    assert out["sources"][0] == {"name": "Profit Pakistan", "ok": False, "articles": 0, "error": "no articles returned"}
