"""User data is never served as static files by the Gradio mount (onboarding-picks-7c)."""
import os
import shutil
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("CALENDEAL_APP_SOURCES", "sample")  # don't hit live feeds when importing the app
app = pytest.importorskip("app.app")
from calendeal import store  # noqa: E402
from calendeal.models import UserProfile  # noqa: E402
from calendeal.sources import sample  # noqa: E402


@pytest.fixture(params=["repo-data", "tmp"])
def users_dir(request, tmp_path, monkeypatch):
    """Another student's files, both under the repo's data/ folder (where the app keeps them) and in /tmp."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    d = (app.ROOT / "data" / f"users-test-{uuid.uuid4().hex[:8]}") if request.param == "repo-data" \
        else tmp_path / "users"
    monkeypatch.setattr(store, "USERS", d)
    yield d
    if request.param == "repo-data":
        shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def client():
    with TestClient(app.make_api()) as c:
        yield c


def test_other_users_files_are_not_served(users_dir, client):
    store.save_profile(UserProfile(name="Victim", phone="+18015550100"))
    store.feed_token("Victim")
    store.add("Victim", sample.fetch()[:1])
    folder = users_dir / store.slug("Victim")
    files = [p for p in folder.iterdir() if p.is_file()]
    assert {"profile.json", "calendar.json"} <= {p.name for p in files}
    assert "calendeal.ics" not in {p.name for p in files}  # the download copy lives in a temp folder
    for f in files:
        r = client.get(f"/gradio_api/file={f.resolve()}")
        assert r.status_code != 200, f"{f.name} is downloadable"
        assert "5550100" not in r.text


def test_ics_download_is_a_temp_copy_outside_user_data(users_dir):
    p = UserProfile(name="Victim")
    store.save_profile(p)
    store.add("Victim", sample.fetch()[:2])
    _, _, path, _ = app.calendar_view({"profile": p})
    path = Path(path)
    assert path.name == "calendeal.ics"
    assert not path.resolve().is_relative_to(users_dir.resolve())
    assert not path.resolve().is_relative_to((app.ROOT / "data").resolve())
    assert path.read_text().startswith("BEGIN:VCALENDAR")
    root = path.parent.parent
    folders = set(root.iterdir())
    again = Path(app.calendar_view({"profile": p})[2])
    assert again == path and set(root.iterdir()) == folders  # same file per user, no new folder per call
    q = UserProfile(name="Someone Else")
    store.save_profile(q)
    theirs = Path(app.calendar_view({"profile": q})[2])
    assert theirs.parent != path.parent and theirs.parent.parent == root
    assert store.slug("Victim") not in str(path)  # the folder name doesn't reveal whose calendar it is
