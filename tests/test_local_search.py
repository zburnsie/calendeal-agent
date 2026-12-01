from datetime import date

from calendeal.sources import local_search
from calendeal.sources.local_search import FoundDeal, FoundDeals
from tests.fakes import StubStructured

TODAY = date(2026, 11, 22)
RESULTS = [
    {"title": "Cafe X BOGO bowls", "url": "https://cafex.example/deals", "snippet": "BOGO bowls through Nov 28"},
    {"title": "Top 10 deals", "url": "https://listicle.example", "snippet": "..."},
]


def test_extract_keeps_only_cited_urls_and_fills_dates():
    found = FoundDeals(deals=[
        FoundDeal(title="BOGO bowls", store="Cafe X", url="https://cafex.example/deals", end="2026-11-28",
                  description="Buy one bowl, get one free"),
        FoundDeal(title="Made up", store="Nowhere", url="https://invented.example"),
    ])
    deals = local_search.extract(RESULTS, "food", "Provo, UT", TODAY, model=StubStructured(found))
    assert [d.title for d in deals] == ["BOGO bowls"]
    d = deals[0]
    assert d.start == TODAY and d.end == date(2026, 11, 28)
    assert d.category == "food" and d.source == "local_search" and d.location == "Provo, UT"


def test_search_runs_each_query_and_skips_failures():
    seen = []

    def searcher(q):
        seen.append(q)
        if "car wash" in q:
            raise RuntimeError("network")
        return RESULTS

    found = FoundDeals(deals=[FoundDeal(title="BOGO bowls", store="Cafe X", url="https://cafex.example/deals")])
    deals = local_search.search(["car"], "Provo, UT", extra="cheap tires", today=TODAY,
                                model=StubStructured(found), searcher=searcher)
    assert seen[0] == "cheap tires Provo, UT" and len(seen) == 3
    assert len(deals) == 2  # oil change query + extra query; car wash failed


def test_fetch_off_by_default(monkeypatch):
    monkeypatch.delenv("CALENDEAL_LOCAL_SEARCH", raising=False)
    assert local_search.fetch() == []


def test_extract_drops_store_pages_with_no_offer():
    results = [{"title": "JCPenney Provo | Clothing store", "url": "https://jcp.example/provo",
                "snippet": "Visit JCPenney at Provo Towne Centre. Hours and directions."},
               {"title": "$5 movie tickets", "url": "https://megaplex.example/deals",
                "snippet": "$5 a ticket for classics this week"}]
    found = FoundDeals(deals=[FoundDeal(title="JCPenney", store="JCPenney", url="https://jcp.example/provo"),
                              FoundDeal(title="$5 MegaReelDeals", store="Megaplex", url="https://megaplex.example/deals")])
    deals = local_search.extract(results, "entertainment", "Provo, UT", TODAY, model=StubStructured(found))
    assert [d.store for d in deals] == ["Megaplex"]


def test_names_an_offer():
    yes = ["BOGO bowls", "$5 tickets", "20% off", "Free hot cocoa", "2 for $10 tacos", "half-price shakes",
           "Student discount on haircuts", "Happy hour specials"]
    no = ["JCPenney Provo store hours", "Jiffy Lube - Quick oil change at 290 W 1230 N", "J&C Liquidator"]
    assert all(local_search.names_an_offer(t) for t in yes)
    assert not any(local_search.names_an_offer(t) for t in no)


def test_web_search_retries_then_succeeds(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    import sys
    import types

    calls = {"n": 0}

    class FakeDDGS:
        def text(self, q, max_results=8):
            calls["n"] += 1
            if calls["n"] < 2:
                raise RuntimeError("No results found.")
            return [{"title": "t", "href": "https://x.example", "body": "b"}]

    monkeypatch.setitem(sys.modules, "ddgs", types.SimpleNamespace(DDGS=FakeDDGS))
    monkeypatch.setattr(local_search.time, "sleep", lambda s: None)
    assert local_search.web_search("q")[0]["url"] == "https://x.example" and calls["n"] == 2


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status_code, self._payload = status, payload or {}

    def json(self):
        return self._payload


def test_tavily_used_when_key_set(monkeypatch):
    import requests

    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        sent.update(url=url, auth=headers["Authorization"], body=json)
        return FakeResponse(200, {"results": [{"title": "BOGO bowls", "url": "https://cafex.example",
                                               "content": "Buy one get one", "score": 0.9}]})

    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    monkeypatch.setattr(requests, "post", fake_post)
    out = local_search.web_search("bogo Provo")
    assert out == [{"title": "BOGO bowls", "url": "https://cafex.example", "snippet": "Buy one get one"}]
    assert sent["url"] == "https://api.tavily.com/search" and sent["auth"] == "Bearer tvly-test"
    assert sent["body"]["query"] == "bogo Provo" and sent["body"]["search_depth"] == "basic"
    assert local_search.search_backend() == "tavily"


def test_tavily_failure_falls_back_to_free_search_without_leaking_key(monkeypatch, capsys):
    import requests

    monkeypatch.setenv("TAVILY_API_KEY", "tvly-secret-value")
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResponse(432))
    monkeypatch.setattr(local_search, "ddgs_search", lambda q, n, t: [{"title": "t", "url": "u", "snippet": "s"}])
    assert local_search.web_search("q")[0]["url"] == "u"
    out = capsys.readouterr().out
    assert "HTTP 432" in out and "tvly-secret-value" not in out


def test_no_key_means_free_search(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setattr(local_search, "ddgs_search", lambda q, n, t: [{"title": "t", "url": "free", "snippet": "s"}])
    assert local_search.search_backend() == "ddgs" and local_search.web_search("q")[0]["url"] == "free"
