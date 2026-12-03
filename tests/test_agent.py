from datetime import date

import pytest
from langchain_core.messages import AIMessage

from calendeal import store
from calendeal.agent import EMPTY_RETRIES, NUDGE, SEARCH_ONLY_NOTE, CalenDealAgent
from calendeal.matcher import Pick, Picks, rerank_with_llm, search
from calendeal.models import UserProfile
from calendeal.sources import sample
from tests.fakes import ScriptedModel, StubStructured, tool_call

TODAY = date(2026, 11, 22)


@pytest.fixture(autouse=True)
def tmp_users(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")


def pool():
    return sample.fetch()


def pizza_id():
    return next(d.deal_id for d in pool() if "Pizza" in d.title)


def test_search_uses_the_question_not_categories():
    p = UserProfile(name="t", categories=["food"])
    hits = search(pool(), p, "oil change", today=TODAY)
    assert hits and hits[0].category == "car"


def test_rerank_with_structured_output_sets_reasons():
    cands = pool()[:5]
    model = StubStructured(Picks(picks=[Pick(i=2, reason="you love this"), Pick(i=99, reason="bad index")]))
    out = rerank_with_llm(cands, UserProfile(name="t"), model=model)
    assert len(out) == 1 and out[0].reason == "you love this"


def test_agent_auto_mode_adds_without_asking():
    pid = pizza_id()
    model = ScriptedModel(script=[tool_call("add_to_calendar", {"deal_ids": [pid]}), AIMessage(content="Done!")])
    a = CalenDealAgent(UserProfile(name="Auto", hitl_mode="auto"), pool(), model=model, today=TODAY)
    out = a.chat("add the pizza deal")
    assert out["pending"] is None and out["reply"] == "Done!"
    assert [d.deal_id for d in store.calendar("Auto")] == [pid]


def test_agent_approve_mode_pauses_then_resumes():
    pid = pizza_id()
    model = ScriptedModel(script=[tool_call("add_to_calendar", {"deal_ids": [pid]}), AIMessage(content="Added it.")])
    a = CalenDealAgent(UserProfile(name="Approver", hitl_mode="approve"), pool(), model=model, today=TODAY)
    out = a.chat("add the pizza deal")
    assert out["pending"] and out["pending"][0].deal_id == pid
    assert store.calendar("Approver") == []            # nothing written before approval
    out = a.decide(approve=True)
    assert out["reply"] == "Added it."
    assert [d.deal_id for d in store.calendar("Approver")] == [pid]


def test_agent_reject_writes_nothing():
    pid = pizza_id()
    model = ScriptedModel(script=[tool_call("add_to_calendar", {"deal_ids": [pid]}), AIMessage(content="Okay, skipped.")])
    a = CalenDealAgent(UserProfile(name="Rejecter", hitl_mode="approve"), pool(), model=model, today=TODAY)
    a.chat("add pizza")
    a.decide(approve=False)
    assert store.calendar("Rejecter") == []


def test_agent_search_tool_runs():
    model = ScriptedModel(script=[tool_call("search_deals", {"query": "pizza"}), AIMessage(content="Found pizza.")])
    a = CalenDealAgent(UserProfile(name="S"), pool(), model=model, today=TODAY)
    assert a.chat("any pizza?")["reply"] == "Found pizza."


def test_agent_without_llm_falls_back_to_search(monkeypatch):
    monkeypatch.setenv("CALENDEAL_LLM", "deepseek:deepseek-flash")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    a = CalenDealAgent(UserProfile(name="NoKey"), pool(), today=TODAY)
    out = a.chat("pizza")
    assert "can't change your calendar" in out["reply"] and "Pizza" in out["reply"]


def test_store_remove_dismisses_and_rebuilds_ics():
    d = pool()[0]
    store.add("U", [d])
    assert d.deal_id in store.ics_path("U").read_text()
    store.remove("U", d.deal_id)
    assert d.deal_id not in store.ics_path("U").read_text()
    assert store.add("U", [d]) == []                   # dismissed deals never come back


def test_store_respects_weekly_limit():
    added = store.add("L", pool()[:10], limit=3)
    assert len(added) == 3


def test_agent_retries_an_empty_reply_then_works():
    # Small local models sometimes return nothing at all; the agent should nudge and retry.
    pid = pizza_id()
    model = ScriptedModel(script=[AIMessage(content=""), tool_call("add_to_calendar", {"deal_ids": [pid]}),
                                  AIMessage(content="Added it.")])
    a = CalenDealAgent(UserProfile(name="Retry", hitl_mode="approve"), pool(), model=model, today=TODAY)
    out = a.chat("add the pizza deal")
    assert out["pending"] and out["pending"][0].deal_id == pid
    assert a.decide(approve=True)["reply"] == "Added it."


def test_agent_never_returns_a_blank_reply():
    model = ScriptedModel(script=[AIMessage(content="")])
    a = CalenDealAgent(UserProfile(name="Blank"), pool(), model=model, today=TODAY)
    out = a.chat("hello?")
    assert out["reply"].strip() and out["pending"] is None
    msgs = a.graph.get_state(a.config).values["messages"]
    assert sum(m.type == "human" and m.content == NUDGE for m in msgs) == EMPTY_RETRIES  # bounded


def test_add_reports_the_calendar_and_empty_calendar_is_clear():
    pid = pizza_id()
    model = ScriptedModel(script=[tool_call("my_calendar", {}), tool_call("add_to_calendar", {"deal_ids": [pid]}, "c2"),
                                  AIMessage(content="ok")])
    a = CalenDealAgent(UserProfile(name="Cal", hitl_mode="auto"), pool(), model=model, today=TODAY)
    a.chat("what's on my calendar, then add pizza")
    tool_msgs = [m for m in a.graph.get_state(a.config).values["messages"] if m.type == "tool"]
    assert tool_msgs[0].content == "The CalenDeal calendar is empty."
    assert "The calendar now has:" in tool_msgs[1].content and "Pizza" in tool_msgs[1].content


def test_my_calendar_steps_aside_when_add_is_in_the_same_step():
    # Approve mode: the add waits for approval, so a parallel my_calendar would report the old calendar.
    pid = pizza_id()
    both = AIMessage(content="", tool_calls=[{"name": "add_to_calendar", "args": {"deal_ids": [pid]}, "id": "a1"},
                                             {"name": "my_calendar", "args": {}, "id": "m1"}])
    model = ScriptedModel(script=[both, AIMessage(content="Added it.")])
    a = CalenDealAgent(UserProfile(name="Both", hitl_mode="approve"), pool(), model=model, today=TODAY)
    assert a.chat("add pizza")["pending"]
    a.decide(approve=True)
    tools = {m.name: m.content for m in a.graph.get_state(a.config).values["messages"] if m.type == "tool"}
    assert tools["my_calendar"].startswith("Not checked separately")
    assert "Pizza" in tools["add_to_calendar"]


def test_agent_keeps_why_you_without_writing_on_the_shared_pool(monkeypatch):
    # QA finding monitoring-7: picks are copies now, so the agent must add its own scored copy
    # (with the "why you" line) to the calendar, and the shared pool must stay untouched.
    from dataclasses import replace

    from calendeal import matcher
    monkeypatch.setattr(matcher, "rerank_with_llm",
                        lambda c, p, use_llm=True, model=None: [replace(c[0], reason="for you")])
    shared = pool()
    me = UserProfile(name="Auto", hitl_mode="auto", interests=["pizza"])
    pid = matcher.match(shared, me, today=TODAY)[0].deal_id
    model = ScriptedModel(script=[tool_call("weekly_picks", {}, "c1"),
                                  tool_call("add_to_calendar", {"deal_ids": [pid]}, "c2"),
                                  AIMessage(content="Done!")])
    a = CalenDealAgent(me, shared, model=model, today=TODAY)
    a.chat("add my best pick")
    assert [(d.deal_id, d.reason) for d in store.calendar("Auto")] == [(pid, "for you")]
    assert all(d.reason == "" and d.score == 0.0 for d in shared)



def _patch_rerank(monkeypatch, reason="for you"):
    from dataclasses import replace

    from calendeal import matcher
    monkeypatch.setattr(matcher, "rerank_with_llm",
                        lambda c, p, use_llm=True, model=None: [replace(c[0], reason=reason)])
    return matcher


def test_a_later_search_does_not_drop_the_why_you(monkeypatch):
    # Reviewer must_fix (monitoring-7): weekly_picks, then search_deals for the same deal, then add.
    matcher = _patch_rerank(monkeypatch)
    shared = pool()
    me = UserProfile(name="Auto", hitl_mode="auto", interests=["pizza"])
    top = matcher.match(shared, me, today=TODAY)[0]
    model = ScriptedModel(script=[tool_call("weekly_picks", {}, "c1"),
                                  tool_call("search_deals", {"query": top.title}, "c2"),
                                  tool_call("add_to_calendar", {"deal_ids": [top.deal_id]}, "c3"),
                                  AIMessage(content="Done!")])
    CalenDealAgent(me, shared, model=model, today=TODAY).chat("add my best pick")
    assert [(d.deal_id, d.reason) for d in store.calendar("Auto")] == [(top.deal_id, "for you")]


def test_this_week_picks_handed_to_the_agent_keep_the_why_you(monkeypatch):
    # Reviewer must_fix (monitoring-7): app.find_deals hands its picks to the agent with remember().
    matcher = _patch_rerank(monkeypatch)
    shared = pool()
    me = UserProfile(name="Auto", hitl_mode="auto", interests=["pizza"])
    picks = matcher.match(shared, me, today=TODAY)
    model = ScriptedModel(script=[tool_call("add_to_calendar", {"deal_ids": [picks[0].deal_id]}),
                                  AIMessage(content="Done!")])
    a = CalenDealAgent(me, shared, model=model, today=TODAY)
    a.remember(picks)
    a.chat("add that pick")
    assert [d.reason for d in store.calendar("Auto")] == ["for you"]


# ---------- search-only chat, no AI key (QA finding onboarding-picks-3) ----------
import re  # noqa: E402

RAW_ID = re.compile(r"\[[0-9a-f]{16}\]")


@pytest.fixture
def search_only(monkeypatch):
    from calendeal import llm
    monkeypatch.setattr(llm, "get_model", lambda *a, **k: None)
    return CalenDealAgent(UserProfile(name="NoKey"), pool(), today=TODAY)


def test_search_only_reply_is_plain_and_says_what_chat_cant_do(search_only):
    for message in ("What's on my calendar?", "Add the pizza deal to my calendar", "oil change"):
        out = search_only.chat(message)
        reply = out["reply"]
        assert out["pending"] is None
        assert reply.startswith(SEARCH_ONLY_NOTE)
        assert "can't change your calendar" in reply and "use This week" in reply and "on Monitoring" in reply
        assert "LLM" not in reply and not RAW_ID.search(reply)


def test_search_only_shows_matches_without_ids(search_only):
    reply = search_only.chat("Look for oil change deals near me")["reply"]
    assert "Oil change $20 off" in reply and "No good matches" not in reply
    assert not RAW_ID.search(reply)


def test_search_only_says_no_good_matches_only_when_nothing_is_found(search_only):
    search_only.pool = []  # nothing to search
    reply = search_only.chat("running shoes")["reply"]
    assert "No good matches" in reply and "@" not in reply


def test_search_only_keeps_exact_hits(search_only):
    reply = search_only.chat("running shoes")["reply"]
    assert "Running shoes 40% off" in reply and "No good matches" not in reply


def test_search_results_do_not_nag_about_unchecked_links():
    # links are checked right before a deal goes on the calendar (D23), so listing deals shouldn't warn
    from calendeal.agent import _fmt, _fmt_plain
    d = sample.fetch()[0]
    d.url, d.link_safe = "https://shop.example", None
    assert "safety" not in _fmt([d]) and "safety" not in _fmt_plain([d])


def test_a_removed_deal_comes_back_only_when_the_user_picks_it(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    d = sample.fetch()[0]
    store.add("U2", [d])
    store.remove("U2", d.deal_id)
    assert store.add("U2", [d]) == []                          # auto-add / suggestions: stays gone
    assert [x.deal_id for x in store.add("U2", [d], bring_back=True)] == [d.deal_id]  # they picked it
    assert d.deal_id not in store.dismissed("U2")              # no longer counts as removed


def test_agent_adds_back_a_deal_the_user_asks_for(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    d = sample.fetch()[0]
    store.add("Back", [d])
    store.remove("Back", d.deal_id)
    model = ScriptedModel(script=[tool_call("add_to_calendar", {"deal_ids": [d.deal_id]}), AIMessage(content="ok")])
    a = CalenDealAgent(UserProfile(name="Back", hitl_mode="auto"), [d], model=model, today=d.start)
    a.chat("add that one back")
    out = next(m.content for m in a.graph.get_state(a.config).values["messages"] if m.type == "tool")
    assert [x.deal_id for x in store.calendar("Back")] == [d.deal_id] and "removed" in out
