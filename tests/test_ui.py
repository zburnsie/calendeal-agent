"""Deal-card rendering (styling only: the labels and pieces each card shows)."""
import os
from datetime import date

import pytest

os.environ.setdefault("CALENDEAL_APP_SOURCES", "sample")  # don't hit live feeds when importing the app
app = pytest.importorskip("app.app")
from calendeal.models import Deal  # noqa: E402

TODAY = date(2026, 12, 1)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(app, "today", lambda: TODAY)


def test_ends_labels():
    assert app._ends(Deal("A", "S", TODAY, TODAY)) == ("Ends today", True)
    assert app._ends(Deal("A", "S", TODAY, date(2026, 12, 2))) == ("Ends tomorrow", True)
    assert app._ends(Deal("A", "S", TODAY, date(2026, 12, 6))) == ("Ends Sun Dec 6", False)
    assert app._ends(Deal("A", "S", date(2026, 12, 4), date(2026, 12, 6))) == ("Starts Fri Dec 4", False)


def test_card_pieces():
    d = Deal("Running shoes 40% off", "Nike <Outlet>", TODAY, TODAY, url="https://x.example",
             promo_code="CYBER + EXTRA20", reason="You run a lot")
    html = app.card(d)
    assert '<div class="save"' in html and "40%" in html           # sticker from the % in the title
    assert '<span class="code">CYBER + EXTRA20</span>' in html
    assert 'class="ends soon">Ends today' in html
    assert "Get deal" in html and "Why you:" in html
    assert "Nike &lt;Outlet&gt;" in html                              # still escaped
    assert "not safety-checked" in html                               # link_safe is None


def test_card_without_extras():
    html = app.card(Deal("Board game BOGO", "Game shop", TODAY, date(2026, 12, 5)))
    assert 'class="save"' not in html and 'class="code"' not in html and "Get deal" not in html
