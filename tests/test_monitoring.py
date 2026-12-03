"""Saved-goal monitoring against the shared deal pool."""
from datetime import date

import pytest

from calendeal import llm, monitoring, store
from calendeal.models import UserProfile
from calendeal.sources import sample
from tests.fakes import StubStructured

TODAY = date(2026, 11, 22)


@pytest.fixture(autouse=True)
def tmp_users(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")


def test_check_user_does_not_write_reasons_on_the_shared_pool(monkeypatch):
    # QA finding monitoring-7: the goal check's "why" line must land on the user's saved match only.
    pick = monitoring.GoalSelection(picks=[monitoring.GoalPick(index=0, reason="oil change for your car")])
    monkeypatch.setattr(llm, "get_model", lambda *a, **k: StubStructured(pick))
    pool = sample.fetch()
    before = [(d.score, d.reason) for d in pool]

    monitoring.create("Ana", "oil change", 7, today=TODAY)
    result = monitoring.check_user("Ana", UserProfile(name="Ana"), pool, today=TODAY, agentic=True)

    saved = result[0]["new_matches"]
    assert saved and saved[0]["deal"]["reason"] == "oil change for your car"
    assert [(d.score, d.reason) for d in pool] == before
