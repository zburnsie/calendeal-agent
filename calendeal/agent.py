"""The CalenDeal chat agent (Tier 1.7): one agent, RAG over the week's deals, tools to act on the calendar.

Pattern from the labs:
  - init_chat_model via calendeal.llm (DeepSeek by default)
  - langchain.agents.create_agent with @tool functions
  - HumanInTheLoopMiddleware on add_to_calendar when the user's hitl_mode is "approve"
    (same middleware as middlewareHITLMAS.py; the UI shows Approve / Reject and resumes the graph)
  - InMemorySaver checkpointer so interrupts can be resumed, keyed by thread_id

Tools:
  search_deals          semantic search over this week's deal pool (the "R" in RAG)
  weekly_picks          the matcher's picks for this profile
  find_local_deals      targeted live web search ("look extra hard for X") — adds to the pool
  find_times            open times for an in-person deal that fit when the user is free (D27)
  add_to_calendar       writes to the CalenDeal calendar (paused for approval in approve mode),
                        at a chosen time for in-person deals
  reschedule            moves a deal already on the calendar to another time
  remove_from_calendar  takes a deal off the calendar and never suggests it again
  my_calendar           what's on the calendar now
"""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date

from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain.tools import ToolRuntime
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from calendeal import llm, matcher, monitoring, scheduling, store
from calendeal.middleware import check_before_add
from calendeal.models import Deal, UserProfile
from calendeal.tracing import step

SYSTEM_PROMPT = """You are CalenDeal, a deal assistant for a college student in {location}.
Your job: help them save money on things they ALREADY buy, and put the deals they want on their
CalenDeal calendar. Never push extra spending.

What you know about them: {about}
Today is {today}. Calendar: {n_on_cal} deal(s) on it, weekly limit {limit}.

Rules:
- Only talk about deals returned by your tools. Never invent a deal, store, price, date, or code.
  If the tools find nothing, say so and offer to search the web for local deals (find_local_deals).
- When you mention a deal, include its id in square brackets, e.g. [3f2a9c1e0b7d4a11], so the app can show it.
- Keep replies short: a sentence of context, then a short list of deals with why each fits them.
- Before adding to the calendar, make sure they asked to add (or clearly agreed). Add by id.
  add_to_calendar tells you what's on the calendar afterwards, so don't call my_calendar in the same step.
- When they ask you to find a deal in a future time window, or to watch, monitor, or let them know about
  a future deal, create a time-bounded deal goal. Use 7 days for "next week" and 30 days for "next month".
  Report any current matches, and explain that
  future matches will appear in their Monitoring tab when new deals are checked.
- In-person deals (eating out, events, in-store) go on the calendar at a time they're free{free}.
  Before adding one, call find_times and choose a slot: one that fits when the deal runs, spread
  outings across the week (not three on one night), and meals at mealtimes. Pass your choice in
  add_to_calendar's times. Say when you put it ("Tuesday 6 pm"). If nothing fits, say so; don't force it.
  If they're busy or want another time, use reschedule. Online deals are all-day; no time needed.
- Links are checked with VirusTotal automatically right before a deal goes on the calendar, and flagged
  ones are blocked. Don't warn about link safety when listing deals; only mention it if add_to_calendar
  reports a blocked link.
- Never buy anything, ask for payment info, or message anyone on their behalf.
"""


def _about(profile: UserProfile) -> str:
    bits = []
    if profile.categories:
        bits.append("cares about " + ", ".join(profile.categories))
    if profile.interests:
        bits.append("interests: " + ", ".join(profile.interests))
    if profile.stores:
        bits.append("favorite stores: " + ", ".join(profile.stores))
    if profile.brand_loyal:
        bits.append("brand loyal: " + ", ".join(f"{b} {p}" for p, b in profile.brand_loyal.items()))
    if profile.avoid:
        bits.append("never show: " + ", ".join(profile.avoid))
    if profile.notes:
        bits.append(f"notes: {profile.notes}")
    if scheduling.is_set(profile):
        bits.append("free for in-person deals: " + _free(profile))
    return "; ".join(bits) or "nothing yet"


def _free(profile: UserProfile) -> str:
    days = ", ".join(d.title() for d in profile.free_days) or "any day"
    times = ", ".join(profile.free_times) or "any time"
    return f"{days} ({times})"


def _fmt(deals: list[Deal]) -> str:
    if not deals:
        return "No matching deals."
    lines = []
    for d in deals:
        line = d.short()
        if d.when:
            line += f" · planned {scheduling.label(d.when)}"
        if d.reason:
            line += f" — {d.reason}"
        if d.description:
            line += f"\n    {d.description[:160]}"
        lines.append(line)
    return "\n".join(lines)


# Small local models (e.g. qwen2.5:7b on Ollama) sometimes return a completely empty message: no text,
# no tool call. Retry a bounded number of times with a nudge (same idea as llm.structured), then fall
# back to a friendly line so the app never shows a blank reply.
EMPTY_RETRIES = 2
NUDGE = ("(Your last reply was empty. Respond to my previous message: call a tool if it needs one, "
         "otherwise answer in text.)")
FALLBACK_REPLY = "Sorry, I didn't catch that. Could you say it another way?"


# Search-only chat (no AI key) talks to students, not developers: plain words, no deal ids.
SEARCH_ONLY_NOTE = ("Chat can only search deals right now (no AI key), so it can't change your calendar "
                    "or see what's on it. To add your picks, use This week. To watch for deals like these, "
                    "save a goal on Monitoring.")
NO_GOOD_MATCHES = "No good matches. Try other words, like a store or something you need."


def _fmt_plain(deals: list[Deal]) -> str:
    """Search results for people: like _fmt, without the [deal id] the agent's tools need."""
    if not deals:
        return NO_GOOD_MATCHES
    lines = []
    for d in deals:
        line = "- " + re.sub(r"^\[[0-9a-f]+\] ", "", d.short())
        if d.description:
            line += f"\n  {d.description[:160]}"
        lines.append(line)
    return "\n".join(lines)


def _fmt_calendar(deals: list[Deal]) -> str:
    return _fmt(deals) if deals else "The CalenDeal calendar is empty."


class CalenDealAgent:
    """Holds one user's agent, deal pool, and conversation thread."""

    def __init__(self, profile: UserProfile, pool: list[Deal], model=None, today: date | None = None,
                 thread_id: str | None = None):
        self.profile = profile
        self.pool = pool
        self.today = today
        self.thread_id = thread_id or f"{store.slug(profile.name)}-chat"
        # The matcher returns scored copies (the pool is shared by every session). Keep this user's
        # copies so an add or approval carries their score and "why you" line.
        self._scored: dict[str, Deal] = {}
        self.model = model if model is not None else llm.get_model(temperature=0.3)
        self.graph = self._build() if self.model is not None else None

    # ----- tools (closures so they see this user's profile and pool) -----
    def _tools(self):
        agent = self

        by_ids = agent._by_ids

        @tool
        def search_deals(query: str) -> str:
            """Search this week's deals for what the user is asking about (e.g. 'cheap pizza tonight',
            'oil change', 'detergent'). Returns matching deals with their ids."""
            return _fmt(agent.remember(matcher.search(agent.pool, agent.profile, query, k=6, today=agent.today)))

        @tool
        def weekly_picks() -> str:
            """The deals picked for this user this week based on their profile, with reasons."""
            picks = matcher.match(agent.pool, agent.profile, today=agent.today, model=agent.model)
            return _fmt(agent.remember(picks))

        @tool
        def create_deal_goal(query: str, duration_days: int = 7) -> str:
            """Save a time-bounded goal to watch for deals, e.g. query='sushi' and duration_days=7.
            Use when the user asks to monitor something or be notified about future deals. Maximum 90 days."""
            try:
                goal = monitoring.create(agent.profile.name, query, duration_days, today=agent.today)
            except ValueError as e:
                return f"Not saved: {e}"
            checked = monitoring.check_user(agent.profile.name, agent.profile, agent.pool, agent.today)
            result = next((r for r in checked if r["goal"]["id"] == goal["id"]), None)
            matches = [Deal.from_dict(m["deal"]) for m in result["new_matches"]] if result else []
            period = (date.fromisoformat(goal["expires_on"]) - date.fromisoformat(goal["created_on"])).days
            return (f"Watching for {goal['query']!r} for {period} days, through {goal['expires_on']}. "
                    f"Current matches:\n{_fmt(matches)}" if matches else
                    f"Watching for {goal['query']!r} through {goal['expires_on']}. No current matches; "
                    "new matches will show in the Monitoring tab when deals are checked.")

        @tool
        def list_deal_goals() -> str:
            """List the user's active and completed deal monitoring goals."""
            goals = store.goals(agent.profile.name)
            if not goals:
                return "There are no saved deal goals."
            return "\n".join(
                f"[{g['id']}] {'watching' if g.get('active', True) else 'stopped'}: "
                f"{g['query']} through {g['expires_on']} ({len(g.get('matches', []))} match(es))"
                for g in goals
            )

        @tool
        def stop_deal_goal(goal_id: str) -> str:
            """Stop monitoring a saved goal by its id."""
            return "Stopped monitoring that goal." if monitoring.stop(agent.profile.name, goal_id.strip("[] ")) \
                else "No active goal found with that id."

        @tool
        def find_local_deals(request: str) -> str:
            """Search the web right now for local deals near the user, for a specific request
            ('Black Friday TV deals', 'cheap haircut'). Slower; use when search_deals finds nothing."""
            from calendeal.sources import local_search

            found = local_search.search(
                categories=agent.profile.categories or None, location=agent.profile.location or local_search.LOCATION,
                extra=request, today=agent.today, model=agent.model,
            )
            from calendeal.middleware import clean
            found = clean(found, agent.today)
            known = {d.deal_id for d in agent.pool}
            agent.pool.extend(d for d in found if d.deal_id not in known)
            return _fmt(found[:6]) if found else "The web search found no specific local deals for that."

        @tool
        def find_times(deal_id: str) -> str:
            """Open times for an in-person deal: inside the deal's dates, when the user is free, on the
            days/hours the deal runs, and not when another planned outing already is. Call before adding
            an in-person deal, then pass the time you choose to add_to_calendar."""
            deals = by_ids([deal_id])
            if not deals:
                return "That id isn't in this week's deals."
            d = deals[0]
            if not scheduling.in_person(d):
                return f"{d.title} is online: it goes on the calendar all-day, no time needed."
            if not scheduling.is_set(agent.profile):
                return ("They haven't said when they're free (Start tab), so it goes on all-day. "
                        "You can still pick a time they ask for.")
            slots = scheduling.options(d, agent.profile, store.calendar(agent.profile.name), today=agent.today)
            if not slots:
                why = scheduling.why_no_time(d, agent.profile, store.calendar(agent.profile.name), today=agent.today)
                return (f"No open time for {d.title}: {why}. (Deal runs {scheduling.when_it_runs(d)}; they're free "
                        f"{_free(agent.profile)}.) Tell them the reason in plain words. It can still go on all-day.")
            return "Open times (use the value in add_to_calendar's times):\n" + "\n".join(
                f"- {s} ({scheduling.label(s)})" for s in slots)

        @tool
        def add_to_calendar(deal_ids: list[str], times: dict[str, str] | None = None) -> str:
            """Add deals to the user's CalenDeal calendar by id. Only call when the user asked for it.
            times: optional {deal_id: "YYYY-MM-DDTHH:MM"} for in-person deals, from find_times (or a time
            they asked for). In-person deals without one get the first free time."""
            deals = by_ids(deal_ids)
            if not deals:
                return "None of those ids are in this week's deals."
            chosen = {k.strip("[] "): v for k, v in (times or {}).items()}
            refused = [d for d in deals if d.deal_id in chosen and not scheduling.fits(d, chosen[d.deal_id], agent.today)]
            deals = [replace(d, when=chosen[d.deal_id]) if d.deal_id in chosen and d not in refused else d
                     for d in deals]
            # Guardrails on the one action that changes something (GUARDRAILS.md): no ended deals,
            # and every link is checked with VirusTotal right before it goes on the calendar.
            ended = [d for d in deals if d.is_expired(agent.today)]
            gate = check_before_add([d for d in deals if not d.is_expired(agent.today)])
            removed = store.dismissed(agent.profile.name)
            # add_to_calendar only runs when they asked (and approved, in approve mode), so a deal they
            # removed earlier comes back. Suggestions and auto-add still never bring it back.
            added = store.add(agent.profile.name, gate.allowed, limit=agent.profile.max_deals_per_week,
                              today=agent.today, bring_back=True)
            skipped = len(gate.allowed) - len(added)
            msg = f"Added {len(added)} deal(s) to the CalenDeal calendar."
            back = [d.title for d in added if d.deal_id in removed]
            if back:
                msg += f" They had removed {', '.join(back)} before; it's back because they asked."
            for d in refused:
                msg += (f" Didn't use the time you gave for {d.title}: the deal runs {scheduling.when_it_runs(d)}"
                        " (picked the first free time that fits instead).")
            if skipped:
                msg += f" Skipped {skipped} (already on it, or weekly limit reached)."
            if ended:
                msg += f" Not added, the deal has ended: {', '.join(d.title for d in ended)}."
            if gate.blocked:
                msg += (" Blocked, VirusTotal flagged the link as unsafe: "
                        f"{', '.join(d.title for d in gate.blocked)}.")
            if scheduling.is_set(agent.profile):
                for d in added:
                    if d.when:
                        msg += f" {d.title}: planned {scheduling.label(d.when)}."
                    elif scheduling.in_person(d):
                        why = scheduling.why_no_time(d, agent.profile, store.calendar(agent.profile.name),
                                                     today=agent.today)
                        msg += f" {d.title}: no open time ({why}), so it's on all-day with no set time."
            unverified = [d for d in added if d.url and d.link_safe is None]
            if unverified:
                msg += (f" {len(unverified)} link(s) aren't known to VirusTotal yet (not flagged); the calendar event "
                        "notes it. No need to mention this unless they ask.")
            # Say what's on the calendar now, so the model doesn't need a separate my_calendar call
            # (in approve mode that call would run before the add and report an empty calendar).
            return msg + "\nThe calendar now has:\n" + _fmt_calendar(store.calendar(agent.profile.name))

        @tool
        def reschedule(deal_id: str, when: str) -> str:
            """Move a deal that's already on the calendar to another time, "YYYY-MM-DDTHH:MM" (e.g. from
            find_times, or a time the user asked for). Use when they're busy then or want another day."""
            on_cal = {d.deal_id: d for d in store.calendar(agent.profile.name)}
            d = on_cal.get(deal_id.strip("[] "))
            if d is None:
                return "That deal isn't on the calendar."
            if not scheduling.fits(d, when, agent.today):
                return (f"Can't put it then: the deal runs {scheduling.when_it_runs(d)}; the time must be inside "
                        "that, not in the past, 6 am–10 pm (and it must be an in-person deal). Try find_times.")
            moved = store.reschedule(agent.profile.name, d.deal_id, when)
            msg = f"Moved {moved.title} to {scheduling.label(moved.when)}."
            others = scheduling.clash(moved, moved.when, store.calendar(agent.profile.name))
            if others:
                msg += f" Note: {', '.join(o.title for o in others)} is also planned then."
            return msg

        @tool
        def remove_from_calendar(deal_id: str) -> str:
            """Remove a deal from the user's CalenDeal calendar (and don't suggest it again)."""
            ok = store.remove(agent.profile.name, deal_id.strip("[] "))
            return "Removed." if ok else "That deal wasn't on the calendar."

        @tool
        def my_calendar(runtime: ToolRuntime) -> str:
            """List the deals currently on the user's CalenDeal calendar."""
            # Models often call this in the same step as add_to_calendar. In approve mode it would run
            # before the add is approved and report the old calendar, so the model thinks the add failed.
            last = (runtime.state.get("messages") or [None])[-1]
            if any(tc.get("name") == "add_to_calendar" for tc in getattr(last, "tool_calls", None) or []):
                return "Not checked separately: add_to_calendar (same step) reports the calendar after the add."
            return _fmt_calendar(store.calendar(agent.profile.name))

        return [search_deals, weekly_picks, find_local_deals, create_deal_goal, list_deal_goals,
                stop_deal_goal, find_times, add_to_calendar, reschedule, remove_from_calendar, my_calendar]

    def _build(self):
        middleware = []
        if self.profile.hitl_mode == "approve":
            middleware.append(HumanInTheLoopMiddleware(
                interrupt_on={"add_to_calendar": {"allowed_decisions": ["approve", "reject"]}},
                description_prefix="Add these deals to your CalenDeal calendar?",
            ))
        prompt = SYSTEM_PROMPT.format(
            location=self.profile.location or "Provo, UT",
            about=_about(self.profile),
            today=(self.today or date.today()).strftime("%A %B %d, %Y"),
            n_on_cal=len(store.calendar(self.profile.name)),
            limit=self.profile.max_deals_per_week,
            free=f" ({_free(self.profile)})" if scheduling.is_set(self.profile) else
                 " (they haven't said when, so in-person deals go on all-day unless they ask for a time)",
        )
        return create_agent(self.model, tools=self._tools(), system_prompt=prompt,
                            middleware=middleware, checkpointer=InMemorySaver())

    def remember(self, deals: list[Deal]) -> list[Deal]:
        """Keep this user's scored copies (e.g. This week's picks) so adds keep their "why you"."""
        for d in deals:
            prev = self._scored.get(d.deal_id)
            if prev and prev.reason and not d.reason:
                d = replace(d, reason=prev.reason)  # a plain search hit doesn't erase the pick's reason
            self._scored[d.deal_id] = d
        return deals

    def _by_ids(self, ids: list[str]) -> list[Deal]:
        """Deals by id, preferring this user's scored copies over the shared pool's objects."""
        wanted = {i.strip("[] ") for i in ids}
        return [self._scored.get(d.deal_id, d) for d in self.pool if d.deal_id in wanted]

    # ----- running it -----
    @property
    def config(self) -> dict:
        # run_name + metadata label the agent in LangSmith traces (no effect when tracing is off).
        # LangSmith groups runs that share metadata["thread_id"] into one conversation thread.
        return {
            "configurable": {"thread_id": self.thread_id},
            "run_name": "CalenDeal agent",
            "metadata": {"thread_id": self.thread_id, "hitl_mode": self.profile.hitl_mode,
                         "llm": llm.model_name()},
        }

    def _result(self, result: dict) -> dict:
        """{'reply': str, 'pending': [deals awaiting approval] | None}"""
        if "__interrupt__" in result:
            value = result["__interrupt__"][0].value
            requests = value.get("action_requests", []) if isinstance(value, dict) else []
            ids, times = [], {}
            for r in requests:
                ids += r.get("args", {}).get("deal_ids", [])
                times.update({k.strip("[] "): v for k, v in (r.get("args", {}).get("times") or {}).items()})
            self._n_pending = max(len(requests), 1)
            # show the time the agent picked, so "Approve" approves the plan, not just the deal
            pending = [replace(d, when=times[d.deal_id]) if scheduling.fits(d, times.get(d.deal_id, ""), self.today)
                       else d for d in self._by_ids(ids)]
            return {"reply": "Want me to add these to your calendar?", "pending": pending}
        return {"reply": self._reply_text(result), "pending": None}

    @staticmethod
    def _reply_text(result: dict) -> str:
        """The model's final reply, or "" if the conversation doesn't end with one."""
        msgs = result.get("messages") or []
        if not msgs or msgs[-1].type != "ai":
            return ""
        return (msgs[-1].text or "").strip()

    def _is_empty(self, result: dict) -> bool:
        return "__interrupt__" not in result and not self._reply_text(result)

    def _run(self, payload) -> dict:
        """Invoke the graph; retry an empty model reply up to EMPTY_RETRIES times, then fall back."""
        result = self.graph.invoke(payload, self.config)
        for _ in range(EMPTY_RETRIES):
            if not self._is_empty(result):
                break
            result = self.graph.invoke({"messages": [{"role": "user", "content": NUDGE}]}, self.config)
        out = self._result(result)
        if out["pending"] is None and not out["reply"].strip():
            out["reply"] = FALLBACK_REPLY
        return out

    @step("chat turn")
    def chat(self, message: str) -> dict:
        if self.graph is None:
            # No LLM key: still useful. Plain semantic search, no generation.
            hits = matcher.search(self.pool, self.profile, message, k=6, today=self.today)
            return {"reply": f"{SEARCH_ONLY_NOTE}\n\n{_fmt_plain(hits)}", "pending": None}
        return self._run({"messages": [{"role": "user", "content": message}]})

    @step("approve / reject")
    def decide(self, approve: bool, reason: str = "") -> dict:
        decision = {"type": "approve"} if approve else {"type": "reject", "message": reason or "User said no."}
        decisions = [decision] * getattr(self, "_n_pending", 1)  # one decision per paused tool call
        self._n_pending = 0
        return self._run(Command(resume={"decisions": decisions}))
