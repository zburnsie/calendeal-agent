"""LangSmith tracing labels: privacy-safe summaries, and nothing changes when tracing is off."""
import os
from datetime import date

from calendeal import llm, matcher
from calendeal.agent import CalenDealAgent
from calendeal.matcher import Pick, Picks
from calendeal.models import UserProfile
from calendeal.sources import sample
from calendeal.tracing import TITLES_SHOWN, _inputs, _outputs, step, summarize
from tests.fakes import ScriptedModel, StubStructured

TODAY = date(2026, 11, 22)


def test_tests_run_with_tracing_off():
    assert os.environ["LANGSMITH_TRACING"] == "false"


def test_deal_lists_become_a_count_and_a_few_titles():
    deals = sample.fetch()
    out = summarize(deals)
    assert out["count"] == len(deals)
    assert len(out["first"]) == TITLES_SHOWN
    assert out["first"][0] == f"{deals[0].title} @ {deals[0].store}"


def test_profile_summary_leaves_out_private_fields():
    p = UserProfile(name="Fran", categories=["food"], notes="lives at 123 Main St", avoid=["alcohol"],
                    brand_loyal={"detergent": "Tide"})
    out = summarize(p)
    assert out["name"] == "Fran" and out["categories"] == ["food"]
    assert "notes" not in out and "avoid" not in out and "brand_loyal" not in out
    assert "123 Main" not in str(out)


def test_inputs_drop_self_model_and_keys():
    out = _inputs({"self": object(), "model": object(), "key": "secret-key", "query": "pizza"})
    assert out == {"query": "pizza"}


def test_outputs_are_always_a_dict():
    assert _outputs("hi") == {"output": "hi"}
    assert _outputs({"reply": "ok", "pending": None}) == {"reply": "ok", "pending": None}


def test_step_returns_the_same_result_with_tracing_off():
    @step("double")
    def double(x):
        return 2 * x

    assert double(4) == 8


def test_labeled_pipeline_still_matches():
    picks = matcher.match(sample.fetch(), UserProfile(name="t", interests=["pizza"]), retriever="tfidf",
                          use_llm=False, today=TODAY)
    assert picks


def test_structured_call_is_named_for_the_trace():
    stub = StubStructured(Picks(picks=[Pick(i=0, reason="fits you")]))
    llm.structured(Picks, "pick one", model=stub)
    assert stub.config == {"run_name": "LLM: Picks"}


def test_agent_config_labels_the_run_and_thread():
    p = UserProfile(name="Gwen", hitl_mode="approve")
    a = CalenDealAgent(p, sample.fetch(), model=ScriptedModel(script=[]), today=TODAY)
    cfg = a.config
    assert cfg["configurable"]["thread_id"] == a.thread_id
    assert cfg["run_name"] == "CalenDeal agent"
    assert cfg["metadata"]["thread_id"] == a.thread_id and cfg["metadata"]["hitl_mode"] == "approve"
