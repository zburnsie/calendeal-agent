"""Starting the monitoring workflow from the app (calendeal/monitor_dispatch.py). GitHub is faked, never called."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

from calendeal import monitor_dispatch as md
from calendeal import store

NOW = datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS_TOKEN", "test-token")
    calls = {"dispatch": 0, "active": False, "fail": None}

    def fake_active():
        if calls["fail"]:
            raise calls["fail"]
        return calls["active"]

    def fake_dispatch():
        calls["dispatch"] += 1

    monkeypatch.setattr(md, "_run_active", fake_active)
    monkeypatch.setattr(md, "_dispatch", fake_dispatch)
    return calls


def test_not_configured_does_nothing(setup, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS_TOKEN")
    ok, msg = md.start(NOW)
    assert not ok and "isn't set up" in msg and setup["dispatch"] == 0


def test_starts_once_then_cooldown(setup):
    assert md.start(NOW)[0]
    ok, msg = md.start(NOW + timedelta(minutes=5))
    assert not ok and "25 minute" in msg
    assert setup["dispatch"] == 1


def test_allowed_again_after_cooldown(setup):
    md.start(NOW)
    assert md.start(NOW + timedelta(minutes=md.COOLDOWN_MINUTES, seconds=1))[0]
    assert setup["dispatch"] == 2


def test_cooldown_survives_restart(setup, monkeypatch):
    """The last start is saved in the store, not in memory."""
    md.start(NOW)
    monkeypatch.setattr(md, "_lock", threading.Lock())  # a fresh process
    assert not md.start(NOW + timedelta(minutes=1))[0]


def test_skips_when_a_run_is_already_going(setup):
    setup["active"] = True
    ok, msg = md.start(NOW)
    assert not ok and "already running" in msg and setup["dispatch"] == 0
    assert md.last_started() is None  # nothing started, so no cooldown either


def test_github_error_is_a_message_not_a_crash(setup):
    setup["fail"] = RuntimeError("network down")
    ok, msg = md.start(NOW)
    assert not ok and "Couldn't start" in msg and md.last_started() is None


def test_system_record_is_not_a_student(setup):
    md.start(NOW)
    assert store.list_users() == []
