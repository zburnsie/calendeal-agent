from datetime import date

from calendeal.matcher import hard_filter, match, retrieve
from calendeal.models import Deal, UserProfile
from calendeal.sources import sample

TODAY = date(2026, 11, 22)


def deals():
    return sample.fetch()


def profile(**kw):
    base = dict(name="t", interests=["pizza", "hot drinks"], stores=["Maverik"], avoid=["grocery"])
    base.update(kw)
    return UserProfile(**base)


def test_sample_source_loads():
    assert len(deals()) > 0


def test_avoid_filters_out_deals():
    picks = retrieve(deals(), profile(), retriever="tfidf", today=TODAY)
    assert all("grocery" not in d.category for d in picks)


def test_relevant_deals_rank_first():
    picks = retrieve(deals(), profile(), retriever="tfidf", today=TODAY)
    assert picks[0].store == "Maverik" or "pizza" in picks[0].title.lower()


def test_expired_deals_never_returned():
    picks = retrieve(deals(), profile(avoid=[]), retriever="tfidf", today=TODAY)
    assert all(d.end >= TODAY for d in picks)
    assert not any("Expired" in d.title for d in picks)


def test_category_checkboxes_filter():
    picks = retrieve(deals(), profile(categories=["clothing"], avoid=[]), retriever="tfidf", today=TODAY)
    assert picks and all(d.category == "clothing" for d in picks)


def test_brand_loyal_drops_other_brands():
    p = profile(interests=["laundry detergent"], avoid=[], categories=["grocery"], brand_loyal={"detergent": "Tide"})
    kept = hard_filter(deals(), p, TODAY)
    detergents = [d for d in kept if d.product_type == "detergent"]
    assert detergents and all(d.brand == "Tide" for d in detergents)


def test_weekly_limit_respected():
    picks = match(deals(), profile(avoid=[], max_deals_per_week=3), retriever="tfidf", use_llm=False, today=TODAY)
    assert len(picks) <= 3


def test_flagged_links_are_dropped():
    good = Deal("A", "S", TODAY, TODAY, url="https://ok.example", link_safe=True)
    bad = Deal("B", "S", TODAY, TODAY, url="https://bad.example", link_safe=False)
    unchecked = Deal("C", "S", TODAY, TODAY, url="https://new.example")
    kept = hard_filter([good, bad, unchecked], UserProfile(name="x"), TODAY)
    assert {d.title for d in kept} == {"A", "C"}


def test_demo_profiles_get_different_deals():
    import glob

    results = {}
    for path in sorted(glob.glob("profiles/*.json")):
        p = UserProfile.load(path)
        results[path] = {d.deal_id for d in match(deals(), p, retriever="tfidf", use_llm=False, today=TODAY)}
    a, b = results["profiles/eats_out.json"], results["profiles/grocery_saver.json"]
    assert a and b and not (a & b)


def test_reason_is_trimmed_at_a_word_boundary():
    from calendeal.matcher import _short
    long = "You love pizza and eat out with roommates most nights, " * 5
    out = _short(long)
    assert len(out) <= 141 and out.endswith("…") and not out[:-1].endswith(" ")
    assert long.startswith(out[:-1])
    assert _short("Short and sweet.") == "Short and sweet."


def test_picks_schema_rejects_an_empty_list():
    import pytest
    from pydantic import ValidationError

    from calendeal.matcher import Picks
    with pytest.raises(ValidationError):
        Picks(picks=[])


# ---------- shared pool safety (QA finding monitoring-7) ----------
# The app keeps one deal pool for every session. Scoring must never write onto those shared objects,
# or one user's scores and "Why you" lines show up on another user's cards.

def _snapshot(pool):
    return [(id(d), d.score, d.reason) for d in pool]


def test_match_and_search_leave_the_shared_pool_untouched():
    from calendeal.matcher import Pick, Picks, search
    from tests.fakes import StubStructured

    pool = deals()
    before = _snapshot(pool)
    a = match(pool, profile(), retriever="tfidf", today=TODAY,
              model=StubStructured(Picks(picks=[Pick(i=0, reason="for A")])))
    b = search(pool, profile(name="b", interests=[], avoid=[]), "oil change", retriever="tfidf", today=TODAY)

    assert _snapshot(pool) == before                      # nobody wrote on the shared deals
    assert a and a[0].reason == "for A" and a[0].score > 0  # results carry their own score/reason
    assert b and b[0].score > 0 and b[0].reason == ""
    ids = {id(d) for d in pool}
    assert not any(id(d) in ids for d in a + b)           # copies, not the pool's objects


def test_two_profiles_scoring_one_pool_do_not_affect_each_other():
    from calendeal.matcher import search

    pool = deals()
    first = [(d.deal_id, d.score) for d in retrieve(pool, profile(), retriever="tfidf", today=TODAY)]
    hits_a = search(pool, profile(), "pizza", retriever="tfidf", today=TODAY)
    kept_a = [(d.deal_id, d.score) for d in hits_a]
    retrieve(pool, profile(name="b", interests=["oil change", "car wash"], stores=[], avoid=[]),
             retriever="tfidf", today=TODAY)
    search(pool, profile(name="b"), "car wash", retriever="tfidf", today=TODAY)
    assert [(d.deal_id, d.score) for d in hits_a] == kept_a
    assert [(d.deal_id, d.score) for d in retrieve(pool, profile(), retriever="tfidf", today=TODAY)] == first


def test_rerank_does_not_write_reasons_on_its_input():
    from calendeal.matcher import Pick, Picks, rerank_with_llm
    from tests.fakes import StubStructured

    cands = deals()[:4]
    out = rerank_with_llm(cands, profile(), model=StubStructured(Picks(picks=[Pick(i=1, reason="yours")])))
    assert out[0].reason == "yours" and out[0].deal_id == cands[1].deal_id
    assert all(d.reason == "" for d in cands)
