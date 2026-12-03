"""Planning in-person deals into the times the user is free (calendeal/scheduling.py, D27)."""
from datetime import date, datetime

import pytest
from langchain_core.messages import AIMessage

from calendeal import scheduling, store
from calendeal.agent import CalenDealAgent
from calendeal.ics import build_ics
from calendeal.models import Deal, UserProfile
from calendeal.scheduling import assign, deal_days, deal_hours, fits, label, options
from tests.fakes import ScriptedModel, tool_call

MON = date(2026, 12, 7)  # a Monday


@pytest.fixture(autouse=True)
def tmp_users(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")


def deal(title="Taco BOGO", start=MON, end=date(2026, 12, 13), channel="in store", description="", **kw):
    return Deal(title=title, store="Taco Spot", start=start, end=end, channel=channel, description=description, **kw)


def person(days=("tue", "thu"), times=("evening",), name="Sam", **kw):
    return UserProfile(name=name, free_days=list(days), free_times=list(times), **kw)


# ----- reading the deal -----

def test_days_named_in_a_deal():
    assert deal_days(deal("$5 Tuesdays")) == {1}
    assert deal_days(deal("Wings", description="every Wednesday and Friday")) == {2, 4}
    assert deal_days(deal("Black Friday TV sale", description="Cyber Monday too")) == set()


@pytest.mark.parametrize("text,hours", [("Happy hour 2-5 pm", (14, 17)), ("lunch 11am–2pm", (11, 14)),
                                        ("11-2 pm lunch", (11, 14)), ("4 to 6 PM", (16, 18)),
                                        ("$10-15 off", None), ("open late", None)])
def test_hours_named_in_a_deal(text, hours):
    assert deal_hours(deal(description=text)) == hours


# ----- finding times -----

def test_options_are_free_days_and_times_inside_the_deal():
    slots = options(deal(), person(), today=MON)
    assert slots == ["2026-12-08T18:00", "2026-12-10T18:00"]  # Tue and Thu evening, deal runs Mon–Sun
    assert label(slots[0]) == "Tue Dec 8, 6 pm"


def test_deal_only_on_its_own_day():
    assert options(deal("$5 Tuesdays"), person(days=("tue", "thu")), today=MON) == ["2026-12-08T18:00"]


def test_happy_hour_moves_into_the_hours_it_runs():
    p = person(days=("wed",), times=("afternoon", "evening"))
    assert options(deal("Happy hour", description="2-5 pm"), p, today=MON) == ["2026-12-09T14:00"]


def test_nothing_fits():
    assert options(deal("$5 Tuesdays"), person(days=("sat",)), today=MON) == []


def test_online_deals_and_people_without_free_times_stay_all_day():
    assert options(deal(channel="online"), person(), today=MON) == []
    assert options(deal(), UserProfile(name="x"), today=MON) == []


def test_no_time_already_past_today():
    now = datetime(2026, 12, 8, 19, 0)  # Tuesday 7 pm: Tuesday evening is gone
    assert options(deal(), person(), today=date(2026, 12, 8), now=now)[0] == "2026-12-10T18:00"


def test_outings_are_spread_out():
    a, b = assign([deal("Tacos"), deal("Movie")], person(), today=MON)
    assert a.when == "2026-12-08T18:00" and b.when == "2026-12-10T18:00"


def test_fits_checks_the_deal_window():
    d = deal()
    assert fits(d, "2026-12-12T13:00", MON) and not fits(d, "2026-12-20T13:00", MON)
    assert not fits(d, "2026-12-08T03:00", MON) and not fits(deal(channel="online"), "2026-12-08T18:00", MON)


# ----- on the calendar -----

def test_adding_gives_in_person_deals_a_time_and_online_ones_none():
    store.save_profile(person())
    added = store.add("Sam", [deal("Tacos"), deal("Shoes", channel="online")], today=MON)
    assert [d.when for d in added] == ["2026-12-08T18:00", ""]
    assert store.calendar("Sam")[0].when == "2026-12-08T18:00"  # saved


def test_reschedule():
    store.save_profile(person())
    d = store.add("Sam", [deal()], today=MON)[0]
    assert store.reschedule("Sam", d.deal_id, "2026-12-12T12:00").when == "2026-12-12T12:00"
    assert store.reschedule("Sam", "nope", "2026-12-12T12:00") is None


def test_calendar_file_has_a_timed_event():
    text = build_ics([deal(when="2026-12-08T18:00"), deal("Shoes", channel="online")])
    assert "BEGIN:VTIMEZONE" in text and "DTSTART;TZID=America/Denver:20261208T180000" in text
    assert "DTEND;TZID=America/Denver:20261208T190000" in text and "TRIGGER:-PT60M" in text
    assert "DTSTART;VALUE=DATE:20261207" in text  # the online one stays all-day


def test_no_time_zone_block_when_nothing_is_timed():
    assert "VTIMEZONE" not in build_ics([deal()])


def test_old_calendars_without_when_still_load():
    old = deal().to_dict()
    old.pop("when")
    assert Deal.from_dict(old).when == ""


# ----- the agent -----

def chat(profile, pool, script):
    model = ScriptedModel(script=script + [AIMessage(content="ok")])
    a = CalenDealAgent(profile, pool, model=model, today=MON)
    a.chat("plan it")
    return a, [m.content for m in a.graph.get_state(a.config).values["messages"] if m.type == "tool"]


def test_agent_finds_times_and_adds_at_the_one_it_chose():
    p = person(hitl_mode="auto")
    store.save_profile(p)
    d = deal()
    a, tool_out = chat(p, [d], [tool_call("find_times", {"deal_id": d.deal_id}),
                               tool_call("add_to_calendar", {"deal_ids": [d.deal_id],
                                                             "times": {d.deal_id: "2026-12-10T18:00"}})])
    assert "2026-12-08T18:00" in tool_out[0] and "2026-12-10T18:00" in tool_out[0]
    assert store.calendar("Sam")[0].when == "2026-12-10T18:00"  # Thursday: its choice, not the first slot


def test_agent_cannot_schedule_outside_the_deal():
    p = person(hitl_mode="auto")
    store.save_profile(p)
    d = deal()
    chat(p, [d], [tool_call("add_to_calendar", {"deal_ids": [d.deal_id], "times": {d.deal_id: "2026-12-25T18:00"}})])
    assert store.calendar("Sam")[0].when == "2026-12-08T18:00"  # ignored the bad time, used the first free one


def test_agent_reschedules():
    p = person(hitl_mode="auto")
    store.save_profile(p)
    d = store.add("Sam", [deal()], today=MON)[0]
    _, tool_out = chat(p, [d], [tool_call("reschedule", {"deal_id": d.deal_id, "when": "2026-12-12T12:00"})])
    assert "Sat Dec 12, 12 pm" in tool_out[0] and store.calendar("Sam")[0].when == "2026-12-12T12:00"


def test_approval_shows_the_planned_time():
    p = person(hitl_mode="approve")
    store.save_profile(p)
    d = deal()
    model = ScriptedModel(script=[tool_call("add_to_calendar", {"deal_ids": [d.deal_id],
                                                                "times": {d.deal_id: "2026-12-10T18:00"}}),
                                  AIMessage(content="ok")])
    out = CalenDealAgent(p, [d], model=model, today=MON).chat("add tacos")
    assert out["pending"][0].when == "2026-12-10T18:00" and store.calendar("Sam") == []


def test_prompt_tells_the_agent_when_they_are_free():
    from calendeal.agent import _about
    assert "free for in-person deals: Tue, Thu (evening)" in _about(person())


def test_a_tuesday_only_deal_cannot_be_put_on_thursday():
    tue = deal("$5 Tuesdays")
    assert fits(tue, "2026-12-08T18:00", MON) and not fits(tue, "2026-12-10T18:00", MON)
    happy = deal("Happy hour", description="2-5 pm")
    assert fits(happy, "2026-12-09T15:00", MON) and not fits(happy, "2026-12-09T18:00", MON)


def test_agent_is_told_when_its_time_was_refused():
    p = person(days=("tue", "thu"), hitl_mode="auto")
    store.save_profile(p)
    d = deal("$5 Tuesdays")
    _, tool_out = chat(p, [d], [tool_call("add_to_calendar", {"deal_ids": [d.deal_id],
                                                              "times": {d.deal_id: "2026-12-10T18:00"}})])
    assert store.calendar("Sam")[0].when == "2026-12-08T18:00" and "Tuesdays only" in tool_out[0]


def test_reschedule_warns_about_two_outings_at_once():
    p = person(hitl_mode="auto")
    store.save_profile(p)
    a, b = store.add("Sam", [deal("Tacos"), deal("Movie")], today=MON)  # Tue and Thu evening
    _, tool_out = chat(p, [a, b], [tool_call("reschedule", {"deal_id": a.deal_id, "when": b.when})])
    assert "Movie is also planned then" in tool_out[0]


def test_add_says_when_each_deal_is_planned_or_that_nothing_fit():
    p = person(days=("tue",), hitl_mode="auto")
    store.save_profile(p)
    a, b = deal("Tacos"), deal("$5 Tuesdays")
    _, tool_out = chat(p, [a, b], [tool_call("add_to_calendar", {"deal_ids": [a.deal_id, b.deal_id]})])
    assert "Tacos: planned Tue Dec 8, 6 pm" in tool_out[0]
    assert "$5 Tuesdays: no open time (their free times on those days are already taken" in tool_out[0]  # by the tacos


# ----- saying why nothing fits -----

def test_why_no_time_when_this_weeks_tuesday_has_passed():
    d = deal("$5 Tuesdays", start=date(2026, 12, 1), end=date(2026, 12, 7))
    p = person(days=("tue", "thu"))
    assert options(d, p, today=date(2026, 12, 3)) == []
    why = scheduling.why_no_time(d, p, today=date(2026, 12, 3))
    assert "Tue Dec 1" in why and "already passed" in why


def test_why_no_time_when_they_are_never_free_that_day():
    why = scheduling.why_no_time(deal("$5 Tuesdays"), person(days=("sat",)), today=MON)
    assert "only runs on Tuesdays" in why


def test_why_no_time_when_slots_are_taken():
    p = person(days=("tue",))
    taken = assign([deal("Tacos")], p, today=MON)
    assert "already taken" in scheduling.why_no_time(deal("Movie"), p, taken, today=MON)


def test_find_times_explains_the_reason():
    p = person(days=("tue", "thu"), hitl_mode="auto")
    store.save_profile(p)
    d = deal("$5 Tuesdays", start=date(2026, 12, 1), end=date(2026, 12, 7))
    model = ScriptedModel(script=[tool_call("find_times", {"deal_id": d.deal_id}), AIMessage(content="ok")])
    a = CalenDealAgent(p, [d], model=model, today=date(2026, 12, 3))
    a.chat("when can I go?")
    out = next(m.content for m in a.graph.get_state(a.config).values["messages"] if m.type == "tool")
    assert "already passed" in out and "Tue Dec 1" in out
