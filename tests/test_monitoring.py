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
