"""LangSmith tracing labels for the parts of CalenDeal that aren't LangChain calls.

LangChain traces the model calls and the agent on its own once tracing is on. This module adds
the steps around them (fetching sources, link checks, filtering, semantic search, rerank), so one
trace shows the whole pipeline with timings. See docs/EVALUATION.md → "Tracing with LangSmith".

Turn it on in .env (never commit the key):
    LANGSMITH_API_KEY=...
    LANGSMITH_TRACING=true
    LANGSMITH_PROJECT=calendeal

With tracing off (the default, and always in tests) the labels do nothing.

Privacy: traces leave the machine. The steps labeled here summarize what they send: deal lists
become a count plus a few titles, and a profile becomes its name, categories and settings.
But LangChain's own traces of the model calls include the full prompts and chat messages, and
those contain profile details (interests, avoid list, brands). So trace demo profiles, not real
people's data. See docs/GUARDRAILS.md → "Privacy".
"""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, Callable

from langsmith import traceable

from calendeal.models import Deal, UserProfile

TITLES_SHOWN = 8


def summarize(value: Any) -> Any:
    """A small, privacy-safe stand-in for a value going into a trace."""
    if isinstance(value, Deal):
        return f"{value.title} @ {value.store}"
    if isinstance(value, UserProfile):
        return {
            "name": value.name,
            "categories": value.categories,
            "hitl_mode": value.hitl_mode,
            "max_deals_per_week": value.max_deals_per_week,
        }
    if isinstance(value, tuple) and hasattr(value, "_asdict"):  # NamedTuple, e.g. middleware.LinkGate
        return {k: summarize(v) for k, v in value._asdict().items()}
    if isinstance(value, (list, tuple)) and value and all(isinstance(v, Deal) for v in value):
        return {"count": len(value), "first": [summarize(v) for v in value[:TITLES_SHOWN]]}
    if isinstance(value, (list, tuple)) and value and all(isinstance(v, dict) for v in value):
        return {"count": len(value)}  # raw search results: just how many
    if isinstance(value, dict):
        return {k: summarize(v) for k, v in value.items()}
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return {"count": len(value), "first": [summarize(v) for v in value[:TITLES_SHOWN]]}
    if is_dataclass(value) and not isinstance(value, type):  # e.g. reminders.Result (numbers already masked)
        return {k: summarize(v) for k, v in asdict(value).items()}
    return type(value).__name__  # models, clients, functions: just say what they are


def _inputs(inputs: dict) -> dict:
    return {k: summarize(v) for k, v in inputs.items() if k not in ("self", "model", "searcher", "sleep", "key")}


def _outputs(output: Any) -> dict:
    out = summarize(output)
    return out if isinstance(out, dict) else {"output": out}


def step(name: str, run_type: str = "chain", **kwargs) -> Callable:
    """Label a function as a named step in the trace, with summarized inputs and outputs."""
    return traceable(name=name, run_type=run_type, process_inputs=_inputs, process_outputs=_outputs, **kwargs)
