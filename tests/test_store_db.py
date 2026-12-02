"""The same store functions, backed by a database (DATABASE_URL). SQLite here; Postgres on Render."""
import pytest

from calendeal import store
from calendeal.models import UserProfile
from calendeal.sources import sample


@pytest.fixture(params=["files", "sqlite"])
def backend(request, tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    if request.param == "sqlite":
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'calendeal.db'}")
    else:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    store._db = None
    yield request.param
    store._db = None


def test_profile_calendar_dismissed_and_token_round_trip(backend):
    store.save_profile(UserProfile(name="Emma Lee", categories=["food"]))
    assert store.load_profile("Emma Lee").categories == ["food"] and store.list_users() == ["emma_lee"]
    d1, d2 = sample.fetch()[:2]
    assert len(store.add("Emma Lee", [d1, d2])) == 2
    assert store.remove("Emma Lee", d1.deal_id)
    assert [d.deal_id for d in store.calendar("Emma Lee")] == [d2.deal_id]
    assert store.dismissed("Emma Lee") == {d1.deal_id} and store.add("Emma Lee", [d1]) == []
    tok = store.feed_token("Emma Lee")
    assert store.feed_token("Emma Lee") == tok and store.user_for_token(tok) == "emma_lee"
    assert d2.deal_id in store.ics_path("Emma Lee").read_text()


def test_database_survives_losing_local_files(backend, tmp_path):
    """What a free server does on restart: the local disk is wiped. With a database nothing is lost."""
    import shutil

    store.save_profile(UserProfile(name="Hank"))
    store.add("Hank", sample.fetch()[:1])
    tok = store.feed_token("Hank")
    shutil.rmtree(tmp_path / "users", ignore_errors=True)
    store._db = None  # and a fresh process/connection
    if backend == "sqlite":
        assert store.load_profile("Hank") and store.user_for_token(tok) == "hank" and len(store.calendar("Hank")) == 1
    else:
        assert store.load_profile("Hank") is None  # files mode: gone, which is why servers need DATABASE_URL
