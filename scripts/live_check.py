"""Live check of the real LLM: does the agent actually work with the model in CALENDEAL_LLM?

Runs against the made-up sample deals (so results are repeatable) with a throwaway test user:
  1. smoke test: a plain reply, structured output, and one tool call
  2. chat agent in "Ask me first" mode: search, add → pauses → Approve adds it,
     add → pauses → Reject leaves the calendar alone, "what's on my calendar"
  3. weekly picks with the LLM rerank: every pick has a "why you" line

Prints PASS/FAIL for each step and exits 1 if anything failed. Never prints API keys.

    python scripts/live_check.py                                   # model from .env (DeepSeek by default)
    CALENDEAL_LLM=ollama:qwen2.5:7b python scripts/live_check.py   # local model
    # On GitHub: Actions → "Live LLM check" → Run workflow (uses the DEEPSEEK_API repo secret)
"""
from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from langchain_core.tools import tool  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from calendeal import llm, matcher, store  # noqa: E402
from calendeal.agent import CalenDealAgent  # noqa: E402
from calendeal.models import UserProfile  # noqa: E402
from calendeal.sources import sample  # noqa: E402

TODAY = date(2026, 11, 22)  # the sample deals run the week of Nov 23
ROOT = Path(__file__).resolve().parents[1]
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)
    return ok


def tool_calls(agent: CalenDealAgent, since: int) -> tuple[list[str], int]:
    msgs = agent.graph.get_state(agent.config).values.get("messages", [])
    names = [tc["name"] for m in msgs[since:] for tc in (getattr(m, "tool_calls", None) or [])]
    return names, len(msgs)


def smoke(model) -> None:
    print("\n1. Smoke test", flush=True)
    t = time.time()
    try:
        text = model.invoke("Reply with just the word OK").text
        check("plain reply", "ok" in text.lower(), f"{time.time() - t:.0f}s")
    except Exception as e:  # noqa: BLE001
        check("plain reply", False, f"{type(e).__name__}: {str(e)[:200]}")
        return

    class Offer(BaseModel):
        store: str
        percent_off: int

    got = llm.structured(Offer, "Extract the store and percent off: 'Get 30% off all pizzas at Dominos this week'",
                         model=model)
    check("structured output", bool(got) and got.percent_off == 30, repr(got))

    @tool
    def add_to_calendar(deal_id: str) -> str:
        """Add a deal to the user's calendar by id."""
        return "ok"

    try:
        r = model.bind_tools([add_to_calendar]).invoke("Add deal abc123 to my calendar")
        ok = any(tc["name"] == "add_to_calendar" and "abc123" in json.dumps(tc["args"]) for tc in r.tool_calls)
        check("tool call", ok, str(r.tool_calls)[:150])
    except Exception as e:  # noqa: BLE001
        check("tool call", False, f"{type(e).__name__}: {str(e)[:200]}")


def chat_flow(model) -> None:
    print("\n2. Chat agent, 'Ask me first' mode", flush=True)
    prof = UserProfile.load(ROOT / "profiles" / "eats_out.json")
    prof.name, prof.hitl_mode = "Live Check User", "approve"
    store.clear(prof.name)
    pool = sample.fetch()
    pizza = next(d for d in pool if d.title == "Pizza 2-for-1")
    coffee = next(d for d in pool if d.title.startswith("Coffee half off"))
    a = CalenDealAgent(prof, pool, model=model, today=TODAY)
    n = 0

    def say(msg: str) -> dict:
        nonlocal n
        t = time.time()
        out = a.chat(msg)
        used, n = tool_calls(a, n)
        print(f"     you: {msg}\n     tools: {used}  ({time.time() - t:.0f}s)\n     agent: {out['reply'][:220]!r}",
              flush=True)
        return out

    try:
        out = say("Any cheap pizza deals this weekend?")
        check("search finds the pizza deal", pizza.deal_id in out["reply"] or "pizza" in out["reply"].lower())

        out = say("Add the pizza deal to my calendar")
        if check("add pauses for approval", bool(out["pending"]), str([d.title for d in out["pending"] or []])):
            out = a.decide(True)
            print(f"     [Approve] agent: {out['reply'][:220]!r}", flush=True)
            on_cal = [d.deal_id for d in store.calendar(prof.name)]
            check("Approve puts it on the calendar", pizza.deal_id in on_cal)
            check("reply after Approve doesn't claim it failed",
                  not any(w in out["reply"].lower() for w in ("issue", "error", "failed", "wasn't added", "mix-up")))
        n = len(a.graph.get_state(a.config).values.get("messages", []))

        out = say("Also add the coffee half off deal")
        if not out["pending"]:  # fine for the agent to look the deal up first, then add when confirmed
            out = say("Yes, add that coffee deal")
        if check("second add pauses for approval", bool(out["pending"])):
            out = a.decide(False, "Not this one")
            print(f"     [Reject] agent: {out['reply'][:220]!r}", flush=True)
            check("Reject leaves it off the calendar", coffee.deal_id not in [d.deal_id for d in store.calendar(prof.name)])
        n = len(a.graph.get_state(a.config).values.get("messages", []))

        out = say("What's on my calendar?")
        check("calendar answer mentions the pizza deal", "pizza" in out["reply"].lower())
    except Exception as e:  # noqa: BLE001
        check("chat flow ran without errors", False, f"{type(e).__name__}: {str(e)[:300]}")
    finally:
        store.clear(prof.name)


def picks(model) -> None:
    print("\n3. Weekly picks with the LLM rerank", flush=True)
    prof = UserProfile.load(ROOT / "profiles" / "eats_out.json")
    t = time.time()
    chosen = matcher.match(sample.fetch(), prof, today=TODAY, model=model)
    for d in chosen:
        print(f"     {d.title} @ {d.store}  ← {d.reason}", flush=True)
    check("gets picks", len(chosen) >= 3, f"{len(chosen)} picks, {time.time() - t:.0f}s")
    check("every pick has a 'why you' line", bool(chosen) and all(d.reason for d in chosen))
    check("never shows the avoid list", not any("beer" in d.text().lower() for d in chosen))


def main() -> int:
    print(f"Model: {llm.model_name()}", flush=True)
    model = llm.get_model()
    if model is None:
        print("No API key for this model (set it in .env, or run the GitHub workflow). Nothing to check.")
        return 1
    smoke(model)
    chat_flow(model)
    picks(model)
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed" + (" ✅" if not failed else " ❌"))
    for name, _, detail in failed:
        print(f"  FAILED: {name}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
