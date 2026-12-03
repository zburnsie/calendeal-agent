"""Deal goals (calendeal/monitoring.py): synthetic deals, a temp store, no LLM."""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta

import pytest

from calendeal import main as cli
from calendeal import matcher, monitoring, store
from calendeal.models import Deal, UserProfile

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
