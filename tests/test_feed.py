from urllib.parse import unquote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from calendeal import feed, store
from calendeal.models import UserProfile
from calendeal.sources import sample


@pytest.fixture(autouse=True)
def tmp_users(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    monkeypatch.delenv("CALENDEAL_PUBLIC_URL", raising=False)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)


def client():
    return TestClient(feed.add_routes(FastAPI()))


def test_token_is_stable_secret_and_maps_back():
    t = store.feed_token("Emma")
    assert t == store.feed_token("Emma") and len(t) >= 20
    assert store.feed_token("Hank") != t
    assert store.user_for_token(t) == "emma"
    assert store.user_for_token("nope") is None and store.user_for_token("") is None


def test_feed_serves_the_users_calendar_and_follows_changes():
    store.save_profile(UserProfile(name="Emma"))
    d1, d2 = sample.fetch()[:2]
    store.add("Emma", [d1, d2])
    url = f"/feed/{store.feed_token('Emma')}.ics"
    r = client().get(url)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    assert d1.deal_id in r.text and d2.deal_id in r.text
    assert "X-WR-CALNAME:CalenDeal · Emma" in r.text and "REFRESH-INTERVAL;VALUE=DURATION:PT1H" in r.text
    store.remove("Emma", d1.deal_id)  # removing a deal takes it off every subscribed calendar
    r = client().get(url)
    assert d1.deal_id not in r.text and d2.deal_id in r.text


def test_unknown_token_is_404():
    store.feed_token("Emma")
    assert client().get("/feed/not-a-real-token.ics").status_code == 404


def test_links_for_apple_google_and_public_flag(monkeypatch):
    lk = feed.links("Emma", "https://calendeal.hf.space")
    tok = store.feed_token("Emma")
    assert lk["url"] == f"https://calendeal.hf.space/feed/{tok}.ics"
    assert lk["apple"] == f"webcal://calendeal.hf.space/feed/{tok}.ics"
    assert lk["google"].startswith("https://calendar.google.com/calendar/r?cid=")
    assert unquote(lk["google"].split("cid=", 1)[1]) == lk["url"]
    assert lk["public"] and not feed.links("Emma", "http://127.0.0.1:7860")["public"]


def test_public_base_prefers_env_then_proxy_headers(monkeypatch):
    assert feed.public_base({"Host": "x.hf.space", "X-Forwarded-Proto": "https"}) == "https://x.hf.space"
    assert feed.public_base(None).startswith("http://127.0.0.1")
    monkeypatch.setenv("CALENDEAL_PUBLIC_URL", "https://calendeal.example/")
    assert feed.public_base({"Host": "x.hf.space"}) == "https://calendeal.example"


def test_feed_answers_head_requests():
    store.save_profile(UserProfile(name="Emma"))
    r = client().head(f"/feed/{store.feed_token('Emma')}.ics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")


def test_empty_feed_has_a_placeholder_so_google_can_subscribe():
    # Google refuses a calendar file with no events ("Unable to add calendar"); people subscribe before adding deals
    store.save_profile(UserProfile(name="New"))
    url = f"/feed/{store.feed_token('New')}.ics"
    r = client().get(url)
    assert r.text.count("BEGIN:VEVENT") == 1 and "SUMMARY:CalenDeal is connected" in r.text
    d = sample.fetch()[0]
    store.add("New", [d])  # the placeholder goes away once a real deal is on the calendar
    r = client().get(url)
    assert r.text.count("BEGIN:VEVENT") == 1 and d.deal_id in r.text and "is connected" not in r.text


def test_download_file_has_no_placeholder():
    assert "BEGIN:VEVENT" not in store.ics_path("Nobody").read_text()


def test_links_offer_phone_fallbacks_for_google():
    from urllib.parse import parse_qs, urlparse
    lk = feed.links("Emma", "https://calendeal.example.com")
    assert lk["google_add_by_url"].endswith("/settings/addbyurl")
    q = parse_qs(urlparse(lk["email"]).query)
    assert lk["email"].startswith("mailto:?") and lk["url"] in q["body"][0] and "subject" in q


def test_google_event_link_is_all_day_with_exclusive_end():
    from datetime import date
    from urllib.parse import parse_qs, urlparse
    from calendeal.models import Deal
    d = Deal("Tacos 2 for $5", "Cafe Rio", date(2026, 12, 3), date(2026, 12, 6), url="https://x.example",
             promo_code="TACO", location="Provo, UT")
    link = feed.google_event_link(d)
    q = parse_qs(urlparse(link).query)
    assert link.startswith("https://calendar.google.com/calendar/render?")
    assert q["action"] == ["TEMPLATE"] and q["dates"] == ["20261203/20261207"]
    assert "code TACO" in q["text"][0] and "https://x.example" in q["details"][0]
    assert q["location"] == ["Provo, UT"] and "+" not in link.split("?", 1)[1].split("&")[1][:5]
