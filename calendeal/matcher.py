"""Decide which deals fit which person. See docs/ARCHITECTURE.md, "Matching, step by step".

  1. Hard filters: middleware (expired / invalid / flagged links), intake categories, avoid list, brand loyalty.
  2. Retrieve: semantic search of the profile against the deals.
       "embed": Chroma + all-MiniLM-L6-v2 (Lab 1), a persistent deal index: calendeal/vectorstore.py
       "tfidf": TF-IDF cosine similarity (no downloads; used by tests and as the fallback)
       "auto":  embed if chromadb is installed, else tfidf
  3. Boosts: favorite stores, preferred channel, loyal brand.
  4. Rerank: if an LLM key is set (DeepSeek by default, see llm.py), the model picks the final set
     and writes a "why you" line. Structured output via Pydantic, with a bounded retry.

The deal list passed in is shared by every session (app.POOL), so nothing here writes on it: scores
and reasons go on copies (dataclasses.replace), and those copies are what callers get back.
"""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

from pydantic import BaseModel, Field

from calendeal import llm
from calendeal.middleware import clean
from calendeal.models import Deal, UserProfile
from calendeal.tracing import step

# ---------- 1. hard filters ----------

@step("filter deals")
def hard_filter(deals: list[Deal], profile: UserProfile, today: date | None = None) -> list[Deal]:
    deals = clean(deals, today)
    if profile.categories:
        deals = [d for d in deals if not d.category or d.category.lower() in profile.categories]
    avoid = [a.lower() for a in profile.avoid]
    deals = [d for d in deals if not any(a in d.text().lower() for a in avoid)]
    loyal = {k.lower(): v.lower() for k, v in profile.brand_loyal.items()}
    deals = [
        d for d in deals
        if not (d.product_type.lower() in loyal and d.brand and d.brand.lower() != loyal[d.product_type.lower()])
    ]
    return deals


# ---------- 2. retrieve ----------

def _tfidf_scores(deals: list[Deal], query: str) -> list[float]:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
    matrix = vec.fit_transform([query] + [d.text() for d in deals])
    return [float(s) for s in cosine_similarity(matrix[0:1], matrix[1:]).ravel()]


def _embed_scores(deals: list[Deal], query: str) -> list[float]:
    from calendeal import vectorstore

    return vectorstore.scores(deals, query)


def _embed_available() -> bool:
    try:
        import chromadb  # noqa: F401
        return True
    except ImportError:
        return False


# Below these a search hit is noise: gibberish or "what's on my calendar?" still scores something.
# Checked by hand on the deal snapshot (embed: "oil change" ~0.43, "asdfgh" ~0.25).
MIN_GOOD_SCORE = {"embed": 0.4, "tfidf": 0.1}


@step("semantic search (profile)")
def retrieve(
    deals: list[Deal],
    profile: UserProfile,
    top_n: int = 15,
    retriever: str = "auto",
    today: date | None = None,
) -> list[Deal]:
    deals = hard_filter(deals, profile, today)
    if not deals:
        return []

    if retriever == "auto":
        retriever = "embed" if _embed_available() else "tfidf"
    scores = _embed_scores(deals, profile.text()) if retriever == "embed" else _tfidf_scores(deals, profile.text())

    # ---------- 3. boosts ----------
    loyal_brands = {v.lower() for v in profile.brand_loyal.values()}
    scored = []
    for d, s in zip(deals, scores):
        bonus = 0.0
        if any(st.lower() in d.store.lower() for st in profile.stores):
            bonus += 0.15
        if d.brand and d.brand.lower() in loyal_brands:
            bonus += 0.15
        if profile.prefers_online and "online" in d.channel.lower():
            bonus += 0.05
        scored.append(replace(d, score=round(s + bonus, 4)))  # a copy: never score the shared pool

    ranked = sorted(scored, key=lambda d: d.score, reverse=True)
    return [d for d in ranked if d.score > 0][:top_n]


@step("semantic search (question)")
def search(
    deals: list[Deal],
    profile: UserProfile,
    query: str,
    k: int = 6,
    retriever: str = "auto",
    today: date | None = None,
    respect_categories: bool = False,
    strong_only: bool = False,
) -> list[Deal]:
    """Semantic search for the chat agent: the user's question, not their whole profile, is the query.

    Still applies the safety filters (expired, flagged links), the avoid list and brand loyalty.
    Categories are NOT enforced by default: if they ask about tires, show tires.
    strong_only drops weak hits (MIN_GOOD_SCORE), so an unrelated question returns [] instead of noise.
    """
    if not respect_categories:
        profile = UserProfile(**{**profile.__dict__, "categories": []})
    deals = hard_filter(deals, profile, today)
    if not deals or not query.strip():
        return []
    if retriever == "auto":
        retriever = "embed" if _embed_available() else "tfidf"
    scores = _embed_scores(deals, query) if retriever == "embed" else _tfidf_scores(deals, query)
    scored = [replace(d, score=round(s, 4)) for d, s in zip(deals, scores)]  # copies, see module doc
    ranked = sorted(scored, key=lambda d: d.score, reverse=True)
    floor = MIN_GOOD_SCORE.get(retriever, 0.0) if strong_only else 0.0
    return [d for d in ranked if d.score > 0 and d.score >= floor][:k]


# ---------- 4. rerank ----------

class Pick(BaseModel):
    i: int = Field(description="index of the deal in the candidate list")
    reason: str = Field(description="one sentence, under 20 words, specific to this person")


class Picks(BaseModel):
    # min_length=1: local models sometimes answer {"picks": []}. Ollama enforces the schema while
    # generating, and other providers fail validation, which triggers llm.structured's bounded retry.
    picks: list[Pick] = Field(min_length=1, description="the chosen deals, best first")


def rerank_prompt(candidates: list[Deal], profile: UserProfile) -> str:
    listing = "\n".join(
        f"{i}. {d.title} @ {d.store} ({d.category}, {d.channel}, {d.start}–{d.end})"
        f"{' code ' + d.promo_code if d.promo_code else ''} {d.description[:200]}"
        for i, d in enumerate(candidates)
    )
    about = {
        "interests": profile.interests, "categories": profile.categories, "stores": profile.stores,
        "brand_loyal": profile.brand_loyal, "notes": profile.notes, "location": profile.location,
        "prefers_online": profile.prefers_online,
    }
    return (
        "You pick deals for a college student. Only pick deals on things they would buy anyway; "
        "don't push extra spending. Prefer variety over several deals from one store.\n"
        f"Profile: {json.dumps(about)}\n\n"
        f"Candidate deals:\n{listing}\n\n"
        f"Choose at most {profile.max_deals_per_week} that this person would actually use, best first, "
        "each with a reason written to them: one sentence, under 20 words, about why it fits them."
    )


def _short(text: str, limit: int = 140) -> str:
    """Trim a reason at a word boundary so cards never end mid-word."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


@step("rerank with LLM")
def rerank_with_llm(candidates: list[Deal], profile: UserProfile, use_llm: bool = True, model=None) -> list[Deal]:
    """LLM picks the final set and writes a 'why you' line. Falls back to retrieval order with no model."""
    if not use_llm or not candidates:
        return candidates[: profile.max_deals_per_week]
    result = llm.structured(Picks, rerank_prompt(candidates, profile), model=model)
    if result is None:
        return candidates[: profile.max_deals_per_week]

    chosen, seen = [], set()
    for p in result.picks:
        if 0 <= p.i < len(candidates) and p.i not in seen:
            seen.add(p.i)
            chosen.append(replace(candidates[p.i], reason=_short(p.reason)))
    if not chosen:
        print("[warn] LLM rerank returned no usable picks; using retrieval order without reasons")
    return chosen[: profile.max_deals_per_week] or candidates[: profile.max_deals_per_week]


@step("weekly picks")
def match(
    deals: list[Deal],
    profile: UserProfile,
    retriever: str = "auto",
    use_llm: bool = True,
    today: date | None = None,
    model=None,
) -> list[Deal]:
    return rerank_with_llm(retrieve(deals, profile, retriever=retriever, today=today), profile, use_llm, model)
