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
    assert "VirusTotal" not in html                                   # suggestions: checked when added (D23)
    assert "not known to VirusTotal" in app.card(d, google=True)      # on the calendar, still unknown


def test_card_without_extras():
    html = app.card(Deal("Board game BOGO", "Game shop", TODAY, date(2026, 12, 5)))
    assert 'class="save"' not in html and 'class="code"' not in html and "Get deal" not in html


def test_status_note_hides_model():
    note = app.status_note()
    assert note.startswith(f"{len(app.POOL)} deals · ")
    assert "deepseek" not in note.lower() and "llm" not in note.lower()


def test_busy_and_idle_buttons():
    assert app.busy("Adding…")() == {"__type__": "update", "value": "Adding…", "interactive": False}
    assert app.idle("Add")()["interactive"] is True


def test_compact_subscribe_card():
    assert app.subscribe_box(None, compact=True) == ""
    s = {"profile": __import__("calendeal.models", fromlist=["UserProfile"]).UserProfile(name="Test Person"),
         "base_url": "https://calendeal.example.com"}
    html = app.subscribe_box(s, compact=True)
    assert "Connect your calendar first" in html and "webcal://" in html and "calendar.google.com" in html
    assert "Google Calendar has one extra step" in html and "shows up there by itself" not in html
    for box in (html, app.subscribe_box(s)):
        # Google's phone app can't subscribe: the cid button is computer-only, phones get email/copy + steps
        assert 'class="subbtn desktop-only"' in box or 'class="desktop-only"' in box
        assert 'class="gdet phone-only"' in box and "mailto:?" in box and "Copy my calendar link" in box
    assert "settings/addbyurl" in app.subscribe_box(s)  # the desktop fallback link on the Calendar tab
    # QA calendar-linking-3 (+ review): the Apple button says which devices it's for in a small sub-label,
    # so the main label stays on one line; the phone Google toggle is just "Google Calendar"
    assert ">🍎 Apple Calendar<small>iPhone · Mac</small></a>" in html
    assert ">🍎 Subscribe in Apple Calendar<small>iPhone · Mac</small></a>" in app.subscribe_box(s)
    assert '<summary class="subbtn alt">Google Calendar</summary>' in html
    # QA onboarding-picks-5: folded on the This week card, open on the Calendar tab
    assert '<details class="gdet phone-only">' in html and '<details class="gdet phone-only" open>' in app.subscribe_box(s)


def test_google_phone_block_steps_in_order():
    """QA calendar-linking-2: send yourself the link first (Email/Copy inside step 1), then the computer steps."""
    from calendeal import feed
    lk = feed.links("Test Person", "https://calendeal.example.com")
    block = app.google_phone_block(lk, False)
    assert block.startswith('<details class="gdet phone-only">') and " open" not in block.split(">")[0]
    assert '<details class="gdet phone-only" open>' in app.google_phone_block(lk, True)
    steps = block.split("<li>")[1:]
    assert len(steps) == 3
    assert "Send yourself the link" in steps[0] and "mailto:?" in steps[0] and "Copy my calendar link" in steps[0]
    assert "Settings" in steps[1] and "Add calendar" in steps[1] and "From URL" in steps[1]
    assert "Paste the link" in steps[2]
    shown = block.replace(lk["email"].replace("&", "&amp;"), "")   # the email itself may carry the URL
    assert "addbyurl" not in shown and "<code>" not in shown       # no raw URL to read on a phone


def test_subscribe_box_hides_google_on_localhost():
    s = {"profile": __import__("calendeal.models", fromlist=["UserProfile"]).UserProfile(name="Test Person"),
         "base_url": "http://127.0.0.1:7860"}
    assert "phone-only" not in app.subscribe_box(s, compact=True)
    assert "works once the app is online" in app.subscribe_box(s)


def test_calendar_cards_have_per_deal_google_link():
    d = Deal("Pizza BOGO", "Pizza Pie Cafe", TODAY, date(2026, 12, 5), promo_code="BOGO")
    assert "+ Google Calendar" in app.cards([d], "", google=True)
    assert "+ Google Calendar" not in app.cards([d], "")  # not on This week picks (not on the calendar yet)


def test_add_selected_does_not_search_again(monkeypatch):
    from calendeal.models import UserProfile
    p = UserProfile(name="Test Person")
    d = Deal("Running shoes 40% off", "Nike", TODAY, TODAY)
    session = {"profile": p, "picks": [d]}

    def boom(*a, **k):
        raise AssertionError("add_selected should reuse the picks, not search again")
    monkeypatch.setattr(app.matcher, "match", boom)
    monkeypatch.setattr(app.store, "add", lambda name, deals, limit=None, today=None, bring_back=False: deals)
    monkeypatch.setattr(app.store, "calendar", lambda name: [])
    monkeypatch.setattr(app, "calendar_view", lambda s: ("", None, None, ""))
    out = app.add_selected(session, [d.deal_id])
    assert "Added 1 deal(s)" in out[3] and "subscribed" in out[3]


# ----- text reminders on the Start tab -----

def test_saved_phone_number_is_never_put_back_in_the_form():
    from calendeal.models import UserProfile

    form = app.profile_to_form(UserProfile(name="P", sms_reminders=True, phone="+18015550100"))
    assert len(form) == app.FORM_SIZE
    assert "+18015550100" not in [str(x) for x in form]


def test_reminder_settings_validate_the_number(tmp_path, monkeypatch):
    from calendeal import store
    from calendeal.models import UserProfile

    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    assert app.reminder_settings("P", True, "801-555-0100", ["The day before it ends"]) == (True, "+18015550100", ["ending"])
    assert app.reminder_settings("P", False, "801-555-0100", []) == (False, "", ["start"])
    with pytest.raises(app.gr.Error):
        app.reminder_settings("P", True, "12", [])
    with pytest.raises(app.gr.Error):
        app.reminder_settings("P", True, "", [])          # on, but no number anywhere
    store.save_profile(UserProfile(name="P", sms_reminders=True, phone="+18015550100"))
    assert app.reminder_settings("P", True, "", [])[1] == "+18015550100"  # empty box keeps the saved number


# ---------- Chat example chips (QA finding onboarding-picks-3) ----------

ACTION_CHIPS = ("Add the pizza deal to my calendar", "What's on my calendar?")


def test_chat_examples_are_search_questions_when_the_ai_is_off(monkeypatch):
    monkeypatch.setattr(app.llm, "available", lambda: False)
    chips = app.chat_examples()
    assert chips and not any(c in chips for c in ACTION_CHIPS)
    assert all("calendar" not in c.lower() for c in chips)


def test_chat_examples_include_actions_when_the_ai_is_on(monkeypatch):
    monkeypatch.setattr(app.llm, "available", lambda: True)
    assert all(c in app.chat_examples() for c in ACTION_CHIPS)


# ----- Start tab: demo dropdown, validation (QA onboarding-picks-1, -6, -7) -----

@pytest.fixture
def temp_users(tmp_path, monkeypatch):
    from calendeal import store
    monkeypatch.setenv("DATABASE_URL", "")             # files, never a teammate's real database
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    return store


def test_demo_dropdown_lists_only_demo_profiles(temp_users):
    from calendeal.models import UserProfile

    temp_users.save_profile(UserProfile(name="Alice Student", interests=["pizza"], location="84604"))
    choices = app.profile_choices()
    assert choices == [("Demo: Eats out", "eats_out"), ("Demo: Grocery saver", "grocery_saver"),
                       ("Demo: Online shopper", "online_shopper")]
    values = [v for _, v in choices]
    assert "alice_student" not in values and "example" not in values


def test_load_existing_only_loads_demo_profiles(temp_users):
    from calendeal.models import UserProfile

    temp_users.save_profile(UserProfile(name="Alice Student", interests=["pizza"], location="84604"))
    noop = app.load_existing("alice_student")
    assert len(noop) == app.FORM_SIZE and all(u == app.gr.update() for u in noop)
    assert app.load_existing("example") == [app.gr.update()] * app.FORM_SIZE
    assert app.load_existing("eats_out")[0] == "Eats Out Emma"      # demos still fill the form


def test_save_without_categories_or_interests_saves_nothing(temp_users):
    with pytest.raises(app.gr.Error, match="Tell us at least one thing"):
        app.save_and_find("Name Only", [], "", "", "", "", "", "Provo, UT", 15, False, "Ask me first", 8)
    assert temp_users.load_profile("Name Only") is None
    with pytest.raises(app.gr.Error, match="name"):                 # the name check still comes first
        app.save_and_find("", [], "", "", "", "", "", "", 15, False, "Ask me first", 8)


@pytest.mark.parametrize("field", ["stores", "brands", "notes", "online"])
def test_save_with_only_stores_brands_notes_or_online_still_works(temp_users, monkeypatch, field):
    """Review of onboarding-picks-6: anything UserProfile.text() matches on is enough (these profiles get picks)."""
    monkeypatch.setattr(app, "build_session", lambda p: {"profile": p})   # no matching/LLM: this is about saving
    monkeypatch.setattr(app, "find_deals", lambda s: ("", None, None, ""))
    monkeypatch.setattr(app, "calendar_view", lambda s: ("", None, None, ""))
    form = {"stores": "", "brands": "", "notes": "", "online": False}
    form[field] = {"stores": "Maverik", "brands": "detergent: Tide", "notes": "Black Friday TVs", "online": True}[field]
    app.save_and_find(f"Only {field}", [], "", form["stores"], form["brands"], "", form["notes"], "Provo, UT", 15,
                      form["online"], "Ask me first", 8)
    assert temp_users.load_profile(f"Only {field}") is not None


def test_checklist_uses_the_cards_end_date():
    """QA onboarding-picks-4: the This week checklist says the same "Ends ..." as the deal card, not the start date."""
    d = Deal("Pizza BOGO", "Pizza Pie Cafe", TODAY, date(2026, 12, 7))
    ends = app._ends(d)[0]
    assert ends == "Ends Mon Dec 7" and ends in app.card(d)
    assert app.choice_label(d) == "Pizza BOGO @ Pizza Pie Cafe (Ends Mon Dec 7)"


def test_week_view_hint_lives_in_the_checklist_not_the_note(monkeypatch):
    from calendeal.models import UserProfile
    session = {"profile": UserProfile(name="Test Person"), "picks": [Deal("Pizza BOGO", "Pizza Pie Cafe", TODAY, TODAY)]}
    monkeypatch.setattr(app.store, "calendar", lambda name: [])
    _, choices, add_btn, note = app.week_view(session)
    assert choices["visible"] and add_btn["visible"] and note == ""


@pytest.mark.parametrize("label", ["Save & find my deals", "Add checked deals to my calendar", "Refresh picks"])
def test_busy_buttons_reset_even_when_the_action_fails(label):
    """QA onboarding-picks-1 (+ review): a gr.Error stops a plain .then chain, which left buttons stuck on
    "Finding your deals…" / "Adding…" / "Refreshing picks…". Each action step needs a .failure() reset."""
    demo = app.build()
    button = next(b for b in demo.blocks.values() if isinstance(b, app.gr.Button) and b.value == label)
    fns = {f._id: f for f in demo.fns.values()}
    resets = [f for f in fns.values() if [o._id for o in f.outputs] == [button._id] and f.fn() == app.idle(label)()]
    on_failure = [f for f in resets if f.trigger_only_on_failure]
    assert on_failure, f"{label!r} has no reset on failure"
    action = fns[on_failure[0].trigger_after]
    assert action.outputs and [o._id for o in action.outputs] != [button._id]   # follows the real work, not busy()
    assert any(not f.trigger_only_on_failure for f in resets), f"{label!r} has no reset on success"


# ----- when you're free for in-person deals (D27) -----

def test_free_times_are_saved_and_come_back_in_the_form(temp_users, monkeypatch):
    monkeypatch.setattr(app, "build_session", lambda p: {"profile": p})
    monkeypatch.setattr(app, "find_deals", lambda s: ("", None, None, ""))
    monkeypatch.setattr(app, "calendar_view", lambda s: ("", None, None, ""))
    app.save_and_find("Free Sam", [], "tacos", "", "", "", "", "Provo, UT", 15, False, "Ask me first", 8,
                      False, "", None, ["Tue", "Thu"], ["Evening (5–9)"])
    p = temp_users.load_profile("Free Sam")
    assert p.free_days == ["tue", "thu"] and p.free_times == ["evening"]
    form = app.profile_to_form(p)
    assert len(form) == app.FORM_SIZE and form[-2:] == (["Tue", "Thu"], ["Evening (5–9)"])
    assert "Free for in-person deals" in app.about_md(p)


def test_card_shows_the_planned_time():
    d = Deal("Taco BOGO", "Taco Spot", TODAY, TODAY, channel="in store", when=f"{TODAY.isoformat()}T18:00")
    assert "6 pm" in app.card(d)


# ----- text reminders are only offered when this server can send them (D24) -----

def test_text_reminders_hidden_without_twilio(monkeypatch):
    for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"):
        monkeypatch.delenv(k, raising=False)
    assert not app.reminders.configured()
    from calendeal.models import UserProfile
    p = UserProfile(name="P", sms_reminders=True, phone="+18015550100")
    assert "Text reminders" not in app.about_md(p)
    for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"):
        monkeypatch.setenv(k, "x")
    assert app.reminders.configured() and "Text reminders" in app.about_md(p)


def test_add_button_brings_back_a_deal_removed_earlier(temp_users):
    from calendeal.middleware import LinkGate
    from calendeal.models import UserProfile
    p = UserProfile(name="Back Again")
    d = Deal("Taco BOGO", "Taco Spot", TODAY, TODAY)
    temp_users.add(p.name, [d])
    temp_users.remove(p.name, d.deal_id)
    added, note = app.add_with_note(p, LinkGate([d], []))
    assert [x.deal_id for x in added] == [d.deal_id] and "Brought back 1 you'd removed before" in note
