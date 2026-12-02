"""The evaluation comparison script (scripts/compare_runs.py): settings, metrics, blind labels, scoring."""
import csv
import json
from datetime import date

from calendeal.models import Deal, UserProfile
from calendeal.sources import sample
from scripts import compare_runs as cr

TODAY = date(2026, 11, 22)


def prof(**kw):
    base = dict(name="Fran", categories=["food"], stores=["Maverik"], interests=["pizza"], avoid=["beer"])
    return UserProfile(**{**base, **kw})


def test_runs_1_and_2_drop_only_the_checkboxes_and_stores():
    p = prof(brand_loyal={"detergent": "Tide"})
    plain = cr.setting(p, filters=False)
    assert plain.categories == [] and plain.stores == []
    assert plain.avoid == ["beer"] and plain.brand_loyal == {"detergent": "Tide"}  # hard rules stay
    assert cr.setting(p, filters=True) is p


def test_metrics():
    d1 = Deal("Pizza", "A", TODAY, TODAY, category="food", reason="why")
    d2 = Deal("Beer night", "B", TODAY, TODAY, category="entertainment")
    old = Deal("Old", "A", date(2026, 11, 1), date(2026, 11, 2), category="food")
    m = cr.metrics([d1, d2, old], prof(), TODAY)
    assert m["picks"] == 3 and round(m["category_fit"], 2) == 0.67
    assert m["stores"] == 2 and m["unsafe"] == 1 and m["avoid_hits"] == 1 and m["with_reason"] == 1


def test_overlap_and_cost():
    assert cr.jaccard({"a", "b"}, {"b", "c"}) == 1 / 3
    assert cr.cost_range(0, 0) == "$0"
    assert cr.cost_range(1_000_000, 0) == "$0.15000–0.30000"


def test_keyword_run_end_to_end_writes_blind_labels(tmp_path):
    deals = sample.fetch()
    profiles = [prof(), prof(name="Gwen", categories=["electronics"], stores=[], interests=["gaming"])]
    run = cr.RUNS[0]
    results = {run["name"]: {p.name: cr.run_one(run, p, deals, TODAY, None) for p in profiles}}
    meta = {"snapshot": "test", "deals": len(deals), "today": TODAY.isoformat(), "commit": "x", "llm": "none",
            "profiles": [p.name for p in profiles]}
    cr.write_outputs(tmp_path, results, profiles, meta, force=False)
    rows = list(csv.DictReader((tmp_path / "labels.csv").open()))
    assert rows and "run" not in rows[0] and all(r["relevant (y/n)"] == "" for r in rows)  # blind and empty
    fran = next(r for r in rows if r["profile"] == "Fran")
    assert "Wants: food" in fran["what this person wants"] and "Never: beer" in fran["what this person wants"]
    assert "| 1 keywords |" in (tmp_path / "results.md").read_text()


def test_score_fills_in_relevance(tmp_path):
    (tmp_path / "picks.json").write_text(json.dumps({"meta": {}, "picks": {
        "1 keywords": {"Fran": ["a", "b"]}, "3 semantic + filters": {"Fran": ["a", "c"]}}}))
    with (tmp_path / "labels.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["profile", "deal_id", "title", "store", "category", "description", "relevant (y/n)"])
        w.writerows([["Fran", "a", "", "", "", "", "y"], ["Fran", "b", "", "", "", "", "n"],
                     ["Fran", "c", "", "", "", "", "Yes"]])
    (tmp_path / "results.md").write_text("| 1 keywords | — | x |\n| 3 semantic + filters | — | x |")
    cr.score(tmp_path)
    md = (tmp_path / "results.md").read_text()
    assert "| 1 keywords | 50% |" in md and "| 3 semantic + filters | 100% |" in md
