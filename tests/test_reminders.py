"""Opt-in text reminders (calendeal/reminders.py). No real texts: fake senders and a mocked Twilio call."""
import json
from datetime import date

import pytest

from calendeal import reminders, store
from calendeal.models import Deal, UserProfile
from calendeal.reminders import MAX_PER_DAY, PrintSender, TwilioSender, due, mask, message, normalize_phone, run
from calendeal.tracing import summarize

MON, TUE, WED = date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25)
PHONE = "+18015550100"


@pytest.fixture(autouse=True)
def tmp_users(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")


def deal(title, start=MON, end=MON, **kw):
    return Deal(title=title, store="Shop", start=start, end=end, url="https://shop.example/" + title, **kw)


def user(name="Rem", phone=PHONE, sms=True, when=("start",), deals=()):
    p = UserProfile(name=name, sms_reminders=sms, phone=phone, remind_when=list(when))
    store.save_profile(p)
    store.add(name, list(deals))
    return p


class FakeSender:
    dry_run = False

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, to, body):
        if self.fail:
            raise RuntimeError("Twilio error 21608: https://www.twilio.com/docs/errors/21608")
        self.sent.append((to, body))
        return "SM1"


# ----- phone numbers -----

@pytest.mark.parametrize("raw,want", [("801-555-0100", PHONE), ("(801) 555 0100", PHONE), ("18015550100", PHONE),
                                      ("+1 801 555 0100", PHONE), ("555-0100", None), ("", None), ("call me", None)])
def test_normalize_phone(raw, want):
    assert normalize_phone(raw) == want


def test_mask_shows_only_last_four():
    assert mask(PHONE) == "•••0100" and "801" not in mask(PHONE)


# ----- what's due -----

def test_due_on_the_morning_a_deal_starts():
    p = UserProfile(name="x", remind_when=["start"])
    assert [(d.title, k) for d, k in due(p, [deal("A"), deal("B", start=TUE, end=TUE)], MON)] == [("A", "start")]


def test_due_the_day_before_it_ends():
    p = UserProfile(name="x", remind_when=["ending"])
    week = deal("Week", start=MON, end=WED)
    assert [(d.title, k) for d, k in due(p, [week], TUE)] == [("Week", "ending")]
    assert due(p, [week], MON) == []


def test_no_reminders_for_ended_deals():
    p = UserProfile(name="x", remind_when=["start", "ending"])
    assert due(p, [deal("Old", start=MON, end=MON)], TUE) == []


def test_message_has_code_link_and_opt_out():
    text = message(deal("Pizza", promo_code="PIE5"), "start")
    assert "starts today" in text and "Code PIE5" in text and "https://shop.example/Pizza" in text
    assert text.endswith("Reply STOP to opt out.")


def test_long_message_is_shortened_but_keeps_opt_out():
    text = message(deal("x" * 400), "start")
    assert len(text) <= reminders.SMS_LIMIT and text.endswith("Reply STOP to opt out.")


# ----- the daily run -----

def test_only_opted_in_users_get_texts():
    user("Yes", deals=[deal("A")])
    user("No", sms=False, deals=[deal("A")])
    s = FakeSender()
    out = run(MON, s)
    assert [r.user for r in out] == ["Yes"] and s.sent[0][0] == PHONE


def test_invalid_phone_is_skipped():
    user("Bad", phone="12", deals=[deal("A")])
    s = FakeSender()
    assert run(MON, s) == [] and s.sent == []


def test_never_the_same_reminder_twice():
    user(deals=[deal("A")])
    s = FakeSender()
    run(MON, s)
    run(MON, s)
    assert len(s.sent) == 1


def test_daily_cap():
    user(deals=[deal(f"D{i}") for i in range(MAX_PER_DAY + 2)])
    s = FakeSender()
    out = run(MON, s)
    assert len(s.sent) == MAX_PER_DAY
    assert sum(r.status.startswith("skipped") for r in out) == 2


def test_dry_run_sends_nothing_and_remembers_nothing(capsys):
    user(deals=[deal("A")])
    out = run(MON, PrintSender())
    assert out[0].status == "dry run" and store.sent_reminders("Rem") == set()
    printed = capsys.readouterr().out
    assert "•••0100" in printed and PHONE not in printed


def test_a_failed_text_is_reported_without_the_number():
    user(deals=[deal("A")])
    out = run(MON, FakeSender(fail=True))
    assert out[0].status.startswith("failed") and PHONE not in out[0].status
    assert store.sent_reminders("Rem") == set()  # will be retried next run


def test_results_in_traces_are_masked():
    user(deals=[deal("A")])
    out = summarize(run(MON, FakeSender()))
    assert PHONE not in json.dumps(out, ensure_ascii=False) and "•••0100" in json.dumps(out, ensure_ascii=False)


# ----- Twilio -----

def test_twilio_needs_its_keys(monkeypatch):
    for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError, match="TWILIO_ACCOUNT_SID"):
        TwilioSender()


def test_twilio_error_does_not_leak_the_number(monkeypatch):
    class Resp:
        status_code = 400

        def json(self):
            return {"code": 21608, "message": f"The number {PHONE} is unverified.",
                    "more_info": "https://www.twilio.com/docs/errors/21608"}

    import requests
    monkeypatch.setattr(requests, "post", lambda *a, **k: Resp())
    s = TwilioSender(sid="AC1", token="t", from_number="+15005550006")
    with pytest.raises(RuntimeError) as e:
        s.send(PHONE, "hi")
    assert "21608" in str(e.value) and PHONE not in str(e.value)


def test_twilio_posts_to_from_body(monkeypatch):
    seen = {}

    class Resp:
        status_code = 201

        def json(self):
            return {"sid": "SM123"}

    def post(url, auth, data, timeout):
        seen.update(url=url, data=data)
        return Resp()

    import requests
    monkeypatch.setattr(requests, "post", post)
    assert TwilioSender(sid="AC1", token="t", from_number="801-555-0199").send(PHONE, "hi") == "SM123"
    assert seen["url"].endswith("/Accounts/AC1/Messages.json")
    assert seen["data"] == {"To": PHONE, "From": "+18015550199", "Body": "hi"}


# ----- profile -----

def test_old_profiles_without_reminder_fields_still_load():
    old = {"name": "Old", "interests": ["pizza"], "hitl_mode": "approve", "max_deals_per_week": 5}
    p = UserProfile(**old)
    assert p.sms_reminders is False and p.phone == "" and p.remind_when == ["start"]


def test_agent_still_has_no_messaging_tool():
    """Reminders are a separate job; the agent must still be unable to text anyone (GUARDRAILS.md)."""
    from calendeal.agent import CalenDealAgent
    from tests.fakes import ScriptedModel

    a = CalenDealAgent(UserProfile(name="x"), [], model=ScriptedModel(script=[]))
    names = [t.name for t in a._tools()]
    assert not any(w in n for n in names for w in ("send", "text", "sms", "message"))


def test_failed_sends_still_count_toward_the_daily_limit():
    # e.g. a Twilio trial that rejects every message: stop after MAX_PER_DAY tries, not one per deal
    user(deals=[deal(f"D{i}") for i in range(MAX_PER_DAY + 3)])
    out = run(MON, FakeSender(fail=True))
    assert sum(r.status.startswith("failed") for r in out) == MAX_PER_DAY
    assert sum("limit" in r.status for r in out) == 3
    assert not store.sent_reminders("Rem")  # nothing marked sent, so it retries tomorrow
