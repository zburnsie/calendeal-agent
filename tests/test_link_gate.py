"""The VirusTotal check right before deals go on a calendar (middleware.check_before_add, D23)."""
from datetime import date

from langchain_core.messages import AIMessage

from calendeal import middleware, store
from calendeal.agent import CalenDealAgent
from calendeal.middleware import PER_MINUTE, check_before_add
from calendeal.models import Deal, UserProfile
from calendeal.tracing import summarize
from tests.fakes import ScriptedModel, tool_call

TODAY = date(2026, 11, 22)
BAD = "http://bad.example/malware"


def deal(title: str, url: str, end: date = date(2026, 11, 28)) -> Deal:
    return Deal(title=title, store="Shop", start=date(2026, 11, 23), end=end, url=url)


def fake_vt(verdicts: dict):
    calls = []

    def lookup(url, key):
        calls.append(url)
        return verdicts.get(url)

    return lookup, calls


def test_flagged_link_is_blocked_and_clean_one_allowed():
    lookup, _ = fake_vt({BAD: False, "https://ok.example": True})
    gate = check_before_add([deal("Bad", BAD), deal("Good", "https://ok.example")], key="k", lookup=lookup)
    assert [d.title for d in gate.blocked] == ["Bad"]
    assert [d.title for d in gate.allowed] == ["Good"] and gate.allowed[0].link_safe is True


def test_unknown_link_is_allowed_but_stays_unverified():
    lookup, _ = fake_vt({})  # VirusTotal hasn't seen it: None
    gate = check_before_add([deal("New", "https://new.example")], key="k", lookup=lookup)
    assert gate.allowed[0].link_safe is None and not gate.blocked


def test_verdicts_are_cached_so_a_link_is_checked_once():
    lookup, calls = fake_vt({BAD: False})
    check_before_add([deal("Bad", BAD)], key="k", lookup=lookup)
    gate = check_before_add([deal("Bad again", BAD)], key="k", lookup=lookup)
    assert calls == [BAD] and gate.blocked


def test_no_key_means_no_lookups_and_nothing_blocked():
    lookup, calls = fake_vt({BAD: False})
    gate = check_before_add([deal("Bad", BAD)], key=None, lookup=lookup)
    assert calls == [] and gate.allowed and gate.allowed[0].link_safe is None


def test_stays_inside_the_free_per_minute_limit():
    lookup, calls = fake_vt({})
    deals = [deal(f"D{i}", f"https://d{i}.example") for i in range(PER_MINUTE + 3)]
    gate = check_before_add(deals, key="k", lookup=lookup)
    assert len(calls) == PER_MINUTE and len(gate.allowed) == len(deals)


def test_a_failed_lookup_does_not_block():
    def boom(url, key):
        raise RuntimeError("VirusTotal quota hit")

    gate = check_before_add([deal("D", "https://d.example")], key="k", lookup=boom)
    assert gate.allowed and gate.allowed[0].link_safe is None


def test_gate_summary_for_traces():
    gate = middleware.LinkGate([deal("Good", "u")], [deal("Bad", BAD)])
    out = summarize(gate)
    assert out["allowed"]["count"] == 1 and out["blocked"]["first"] == ["Bad @ Shop"]


# ----- the agent's add_to_calendar uses the gate -----

def agent_add(pool: list[Deal], ids: list[str], name: str) -> str:
    model = ScriptedModel(script=[tool_call("add_to_calendar", {"deal_ids": ids}), AIMessage(content="ok")])
    a = CalenDealAgent(UserProfile(name=name, hitl_mode="auto"), pool, model=model, today=TODAY)
    a.chat("add it")
    return next(m.content for m in a.graph.get_state(a.config).values["messages"] if m.type == "tool")


def test_agent_will_not_add_a_flagged_link(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    bad = deal("Scam TV", BAD)
    bad.link_safe = False  # flagged earlier (snapshot check or cache)
    msg = agent_add([bad], [bad.deal_id], "Gate1")
    assert store.calendar("Gate1") == []
    assert "flagged the link as unsafe" in msg


def test_agent_will_not_add_an_ended_deal_even_by_id(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    old = deal("Old pizza deal", "https://pizza.example", end=date(2026, 11, 1))
    msg = agent_add([old], [old.deal_id], "Gate2")
    assert store.calendar("Gate2") == []
    assert "has ended" in msg


def test_agent_notes_unverified_links(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "USERS", tmp_path / "users")
    d = deal("Pizza", "https://pizza.example")
    msg = agent_add([d], [d.deal_id], "Gate3")
    assert [x.title for x in store.calendar("Gate3")] == ["Pizza"]
    assert "aren't known to VirusTotal yet" in msg
