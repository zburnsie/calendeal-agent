"""Deal goals (calendeal/monitoring.py): synthetic deals, a temp store, no LLM."""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta

import pytest

from calendeal import main as cli
from calendeal import llm, matcher, monitoring, store
from calendeal.models import Deal, UserProfile
from calendeal.sources import sample
from tests.fakes import StubStructured

TODAY = date(2026, 12, 2)


@pytest.fixture(autouse=True)
def tmp_users(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(matcher, "_embed_available", lambda: False)  # TF-IDF: fast and deterministic


def deal(title: str, store_name: str = "Shop", days: int = 5, **kw) -> Deal:
    return Deal(title, store_name, TODAY, TODAY + timedelta(days=days), url="https://shop.example/x", **kw)


def user(name: str = "Mona") -> UserProfile:
    p = UserProfile(name=name)
    store.save_profile(p)
    return p


def raw_goals(name: str) -> str:
    return (store.USERS / store.slug(name) / "goals.json").read_text()


# ---------- monitoring-2: one bad goal row never stops the run ----------

def _valid_goal(query: str) -> dict:
    return {"id": query, "query": query, "created_on": TODAY.isoformat(),
            "expires_on": (TODAY + timedelta(days=7)).isoformat(), "active": True,
            "checked_on": None, "matches": []}


def test_bad_goal_rows_are_skipped_not_fatal(capsys):
    user("A"), user("B")
    missing = {"id": "missing", "query": "laptop", "active": True, "matches": []}
    garbled = {"id": "garbled", "query": "laptop", "expires_on": "soon", "active": True, "matches": []}
    store.save_goals("A", [missing, garbled, _valid_goal("laptop")])
    store.save_goals("B", [_valid_goal("pizza")])
    deals = [deal("Gaming laptop 30% off"), deal("Pizza night half price")]

    assert monitoring.has_active_goals(TODAY) is True
    rows = monitoring.check_all(deals, TODAY)

    assert {(u, g["id"]) for u, g, _ in rows} == {("a", "laptop"), ("b", "pizza")}
    assert "[warn]" in capsys.readouterr().out
    saved = store.goals("A")
    assert saved[0] == missing and saved[1] == garbled  # left exactly as they were


def test_has_active_goals_survives_a_bad_first_row():
    user("A")
    store.save_goals("A", [{"id": "x", "query": "tv", "active": True}, _valid_goal("tv")])
    assert monitoring.has_active_goals(TODAY) is True
    store.save_goals("A", [{"id": "x", "query": "tv", "active": True, "expires_on": "soon"}])
    assert monitoring.has_active_goals(TODAY) is False


def test_check_all_keeps_going_when_one_user_fails(monkeypatch, capsys):
    user("A"), user("B")
    store.save_goals("A", [_valid_goal("laptop")])
    store.save_goals("B", [_valid_goal("pizza")])
    real = monitoring.check_user

    def flaky(name, *a, **kw):
        if name == "a":
            raise RuntimeError("boom")
        return real(name, *a, **kw)

    monkeypatch.setattr(monitoring, "check_user", flaky)
    rows = monitoring.check_all([deal("Pizza night half price")], TODAY)
    assert [u for u, _, _ in rows] == ["b"]
    assert "[warn]" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["monitor", "--today", "notadate"],
                                  ["monitor", "--snapshot", "1999-01-01"]])
def test_monitor_cli_bad_input_exits_cleanly(argv, monkeypatch, capsys):
    monkeypatch.setattr(monitoring, "has_active_goals", lambda today=None: True)
    monkeypatch.setattr(sys, "argv", ["calendeal", *argv])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code not in (0, None)
    err = capsys.readouterr().err
    assert "Traceback" not in err
    msg = str(e.value.code) if isinstance(e.value.code, str) else err
    assert msg.strip() and "\n" not in msg.strip()


# ---------- the app's Monitoring tab ----------

@pytest.fixture
def app(monkeypatch):
    import os
    os.environ.setdefault("CALENDEAL_APP_SOURCES", "sample")  # don't hit live feeds when importing the app
    mod = pytest.importorskip("app.app")
    monkeypatch.setattr(mod, "today", lambda: TODAY)
    return mod


def test_monitoring_view_shows_a_bad_goal_row_without_crashing(app):
    p = user("A")
    store.save_goals("A", [{"id": "x", "query": "tv", "active": True, "matches": []}, _valid_goal("pizza")])
    view, _, goals = app.monitoring_view({"profile": p})
    assert "pizza" in view and "tv" in view


# ---------- monitoring-5: the no-LLM fallback needs every goal word ----------

def test_fallback_needs_every_goal_word():
    shoes, belt, kids = deal("Nike running shoes 30% off"), deal("Running belt"), deal("Kids shoes sale")
    got = monitoring._qualify_goal_matches("running shoes", [belt, kids, shoes], use_llm=False)
    assert got == [shoes]


def test_fallback_aliases_and_plurals_still_count():
    smoker = deal("BBQ smoker clearance")
    assert monitoring._qualify_goal_matches("grill", [smoker], use_llm=False) == [smoker]
    shoe = deal("Trail running shoe 25% off")
    assert monitoring._qualify_goal_matches("running shoes", [shoe], use_llm=False) == [shoe]


def test_check_user_without_llm_matches_only_direct_fits():
    p = user("A")
    goal = monitoring.create("A", "running shoes", 7, TODAY)
    shoes = deal("Nike running shoes 30% off")
    monitoring.check_user("A", p, [deal("Running belt"), deal("Kids shoes sale"), shoes], TODAY)
    saved = next(g for g in store.goals("A") if g["id"] == goal["id"])
    assert [m["deal"]["deal_id"] for m in saved["matches"]] == [shoes.deal_id]


@pytest.mark.parametrize("query", ["the", "find deals for me", "  "])
def test_goal_with_no_real_words_is_rejected(query):
    with pytest.raises(ValueError) as e:
        monitoring.create("A", query, 7, TODAY)
    assert str(e.value)
    assert store.goals("A") == []


def test_create_goal_ui_shows_the_rejection(app):
    with pytest.raises(app.gr.Error):
        app.create_goal_ui({"profile": user("A")}, "find deals for me", 7)


def agent_tools(p: UserProfile, deals: list[Deal]) -> dict:
    from calendeal.agent import CalenDealAgent
    from tests.fakes import ScriptedModel
    return {t.name: t for t in CalenDealAgent(p, deals, model=ScriptedModel(script=[]), today=TODAY)._tools()}


def test_agent_goal_tool_explains_a_rejected_goal():
    out = agent_tools(user("A"), [deal("Pizza night")])["create_deal_goal"].invoke({"query": "the"})
    assert "Name the thing to watch for" in out and store.goals("A") == []


# ---------- monitoring-1: checking is idempotent per snapshot; viewing is read-only ----------

def laptops(n: int, start: int = 0) -> list[Deal]:
    return [deal(f"Laptop model {i} 20% off", f"Store {i}") for i in range(start, start + n)]


def current_matches(name: str, goal_id: str) -> list[str]:
    g = next(g for g in store.goals(name) if g["id"] == goal_id)
    return [m["deal"]["deal_id"] for m in g["matches"]
            if m.get("qualified") is True and m["deal"]["end"] >= TODAY.isoformat()]


def test_checking_the_same_deals_twice_adds_nothing_and_writes_nothing():
    p = user("A")
    goal = monitoring.create("A", "laptop", 7, TODAY)
    deals = laptops(6) + [deal("Pizza night half price")]
    first = monitoring.check_user("A", p, deals, TODAY)
    assert sum(len(r["new_matches"]) for r in first) > 0
    before = raw_goals("A")
    second = monitoring.check_user("A", p, list(reversed(deals)), TODAY)  # same snapshot, any order
    assert all(r["new_matches"] == [] for r in second)
    assert raw_goals("A") == before
    assert len(current_matches("A", goal["id"])) == len(first[0]["new_matches"])


def test_one_new_matching_deal_adds_exactly_that_deal():
    p = user("A")
    goal = monitoring.create("A", "laptop", 7, TODAY)
    deals = laptops(5) + [deal("Pizza night half price")]  # 5 laptops, at most 3 are added per check
    monitoring.check_user("A", p, deals, TODAY)
    new = deal("Laptop sleeve and laptop stand bundle", "Desk Co")
    results = monitoring.check_user("A", p, deals + [new], TODAY)
    added = next(r for r in results if r["goal"]["id"] == goal["id"])["new_matches"]
    assert [m["deal"]["deal_id"] for m in added] == [new.deal_id]


def test_matches_per_goal_never_pass_the_cap():
    p = user("A")
    goal = monitoring.create("A", "laptop", 30, TODAY)
    deals: list[Deal] = []
    for batch in range(6):  # six new snapshots, each with three new laptop deals
        deals = deals + laptops(3, start=batch * 3)
        monitoring.check_user("A", p, deals, TODAY)
        monitoring.check_user("A", p, deals, TODAY)
    assert len(current_matches("A", goal["id"])) == monitoring.MAX_MATCHES_PER_GOAL


@pytest.fixture
def app_session(app, monkeypatch):
    class NoAgent:
        def __init__(self, *a, **kw):
            pass

    monkeypatch.setattr(app, "CalenDealAgent", NoAgent)
    monkeypatch.setattr(app, "POOL", laptops(6))
    p = user("A")
    monitoring.create("A", "laptop", 7, TODAY)
    return p


def test_opening_the_monitoring_tab_is_read_only(app, app_session):
    before = raw_goals("A")
    session = app.build_session(app_session)
    for _ in range(3):
        app.monitoring_view(session)
        app.refresh_monitoring(session)  # what selecting the tab runs
    assert raw_goals("A") == before


def test_check_button_and_new_goal_run_one_check(app, app_session):
    session = app.build_session(app_session)
    view, *_ , note = app.check_monitoring(session)
    assert len(current_matches("A", store.goals("A")[0]["id"])) == monitoring.MAX_NEW_MATCHES_PER_CHECK
    before = raw_goals("A")
    app.check_monitoring(session)
    assert raw_goals("A") == before  # same snapshot, nothing new
    app.create_goal_ui(session, "laptop stand", 7)
    assert store.goals("A")[0]["checked_on"] == TODAY.isoformat()


# ---------- monitoring-3: the add note says what was skipped and why ----------

def test_add_matches_note_counts_already_added_and_limit(app):
    p = UserProfile(name="A", max_deals_per_week=8)
    store.save_profile(p)
    six = laptops(6)
    store.add("A", laptops(4, start=100) + six[:1])  # 5 on the calendar, one of them among the six
    session = {"profile": p, "monitor_deals": six}
    _, _, _, note, *_ = app.add_monitor_matches(session, [d.deal_id for d in six])
    assert len(store.calendar("A")) == 8
    assert "Added 3 deal(s)" in note
    assert "1 was already on your calendar" in note
    assert "2 not added: your calendar is full (limit 8)" in note


def test_add_matches_note_is_plain_when_everything_fits(app):
    p = user("A")
    deals = laptops(2)
    _, _, _, note, *_ = app.add_monitor_matches({"profile": p, "monitor_deals": deals}, [d.deal_id for d in deals])
    assert note == "Added 2 deal(s) to your calendar."


def test_matches_already_on_the_calendar_are_marked(app, app_session):
    session = app.build_session(app_session)
    app.check_monitoring(session)
    first = session["monitor_deals"][0]
    store.add("A", [first])
    _, choices, _ = app.monitoring_view(session)
    labels = dict((v, k) for k, v in choices["choices"])
    assert labels[first.deal_id].endswith("(on your calendar)")
    assert sum(lbl.endswith("(on your calendar)") for lbl in labels.values()) == 1


# ---------- monitoring-5 review: deal-generic words don't have to be in the deal ----------

@pytest.mark.parametrize("query", ["laptop sale", "cheap laptop", "laptop near me", "discount laptop"])
def test_generic_deal_words_are_ignored(query):
    target = deal("Laptop model 1 20% off")
    assert monitoring._qualify_goal_matches(query, [target], use_llm=False) == [target]


def test_goal_of_only_generic_words_is_rejected():
    with pytest.raises(ValueError):
        monitoring.create("A", "cheap deals on sale", 7, TODAY)


# ---------- monitoring-1 review: inactive goals drop their seen list; expired shows Expired ----------

def test_seen_list_is_dropped_when_a_goal_stops_or_expires():
    p = user("A")
    stopped = monitoring.create("A", "laptop", 7, TODAY)
    expiring = monitoring.create("A", "laptop stand", 3, TODAY)
    monitoring.check_user("A", p, laptops(4), TODAY)
    assert all("seen_deal_ids" in g for g in store.goals("A"))
    monitoring.stop("A", stopped["id"])
    monitoring.check_user("A", p, laptops(4), TODAY + timedelta(days=10))
    goals = {g["id"]: g for g in store.goals("A")}
    assert not goals[expiring["id"]]["active"]
    assert "seen_deal_ids" not in goals[stopped["id"]] and "seen_deal_ids" not in goals[expiring["id"]]


def test_expired_goal_shows_expired_after_a_check(app, monkeypatch):
    p = user("A")
    monitoring.create("A", "laptop", 7, TODAY)
    later = TODAY + timedelta(days=8)
    monitoring.check_user("A", p, laptops(2), later)
    monkeypatch.setattr(app, "today", lambda: later)
    view, _, goals = app.monitoring_view({"profile": p})
    assert "Expired ·" in view and "Stopped" not in view
    assert goals["choices"] == []


def test_add_selected_on_this_week_uses_the_same_counts(app):
    p = UserProfile(name="A", max_deals_per_week=8, hitl_mode="approve")
    store.save_profile(p)
    six = laptops(6)
    store.add("A", laptops(4, start=100) + six[:1])
    note = app.add_selected({"profile": p, "picks": six}, [d.deal_id for d in six])[3]
    assert "Added 3 deal(s)" in note and "1 was already on your calendar" in note
    assert "2 not added: your calendar is full (limit 8)" in note and "subscribed" in note


# ---------- monitoring-7: goal reasons never land on the shared pool ----------

SAMPLE_TODAY = date(2026, 11, 22)  # the sample deals are built around this day


def test_check_user_does_not_write_reasons_on_the_shared_pool(monkeypatch):
    # QA finding monitoring-7: the goal check's "why" line must land on the user's saved match only.
    pick = monitoring.GoalSelection(picks=[monitoring.GoalPick(index=0, reason="oil change for your car")])
    monkeypatch.setattr(llm, "get_model", lambda *a, **k: StubStructured(pick))
    pool = sample.fetch()
    before = [(d.score, d.reason) for d in pool]

    monitoring.create("Ana", "oil change", 7, today=SAMPLE_TODAY)
    result = monitoring.check_user("Ana", UserProfile(name="Ana"), pool, today=SAMPLE_TODAY, agentic=True)

    saved = result[0]["new_matches"]
    assert saved and saved[0]["deal"]["reason"] == "oil change for your car"
    assert [(d.score, d.reason) for d in pool] == before
