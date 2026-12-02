"""Evaluation comparison runs (Tier 1.12, docs/EVALUATION.md): same deals, same profiles, change one thing.

    1 keywords              TF-IDF on the profile text; no category filter, no store boost
    2 semantic              Chroma + all-MiniLM-L6-v2 (Lab 1) instead of keywords
    3 semantic + filters    + the intake checkboxes as a category filter, + favorite-store boost
    4 + AI rerank           + the LLM picks the final set and writes a "why you" line (DeepSeek by default)

Every run keeps the hard rules (expired deals, flagged links, the avoid list, brand loyalty) and the
weekly limit, so only the matching changes. Runs 1-3 are Phase 1 (no LLM); run 4 adds the LLM.

    python scripts/compare_runs.py                      # latest snapshot, the 3 demo profiles
    python scripts/compare_runs.py --snapshot 2026-12-01 --no-llm
    python scripts/compare_runs.py --score docs/eval/2026-12-01   # after someone fills in labels.csv

Writes docs/eval/<snapshot>/:
    results.md   the comparison table (automatic metrics; relevance after --score)
    picks.json   which deals each run picked for each profile
    labels.csv   BLIND labeling sheet: every picked deal once per profile, shuffled, no run names.
                 A teammate who didn't build the matcher fills `relevant` with y/n, then run --score.
With LangSmith tracing on, each run × profile is a trace named "eval: <run> · <profile>", tag `eval-comparison`.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import random
import subprocess
import sys
import time
from datetime import date
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from langchain_core.callbacks import get_usage_metadata_callback  # noqa: E402
from langsmith import traceable  # noqa: E402

from calendeal import llm, matcher, snapshot  # noqa: E402
from calendeal.models import Deal, UserProfile  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ["eats_out", "grocery_saver", "online_shopper"]
OUT = ROOT / "docs" / "eval"
# DeepSeek deepseek-flash price per 1M tokens (off-peak, peak), as recorded in DECISIONS.md D15. Check current prices.
PRICE_IN, PRICE_OUT = (0.15, 0.30), (0.60, 1.20)

RUNS = [
    {"name": "1 keywords", "retriever": "tfidf", "filters": False, "llm": False},
    {"name": "2 semantic", "retriever": "embed", "filters": False, "llm": False},
    {"name": "3 semantic + filters", "retriever": "embed", "filters": True, "llm": False},
    {"name": "4 + AI rerank", "retriever": "embed", "filters": True, "llm": True},
]


def setting(profile: UserProfile, filters: bool) -> UserProfile:
    """Runs 1-2 ignore the checkboxes (category filter) and favorite stores (boost); everything else stays."""
    if filters:
        return profile
    return UserProfile(**{**profile.__dict__, "categories": [], "stores": []})


def run_one(run: dict, profile: UserProfile, deals: list[Deal], today: date, model) -> dict:
    @traceable(name=f"eval: {run['name']} · {profile.name}", run_type="chain", tags=["eval-comparison"],
               metadata={"run": run["name"], "profile": profile.name, "retriever": run["retriever"],
                         "llm": llm.model_name() if run["llm"] else "none"})
    def traced() -> dict:
        t = time.time()
        with get_usage_metadata_callback() as usage:
            picks = matcher.match(copy.deepcopy(deals), setting(profile, run["filters"]), retriever=run["retriever"],
                                  use_llm=run["llm"], today=today, model=model if run["llm"] else None)
        tok_in = sum(u.get("input_tokens", 0) for u in usage.usage_metadata.values())
        tok_out = sum(u.get("output_tokens", 0) for u in usage.usage_metadata.values())
        return {"picks": picks, "seconds": time.time() - t, "tokens_in": tok_in, "tokens_out": tok_out}

    out = traced()
    out["metrics"] = metrics(out["picks"], profile, today)
    return out


def metrics(picks: list[Deal], profile: UserProfile, today: date) -> dict:
    """Automatic measures. `profile` is the real profile (with its checkboxes), whatever the run used."""
    n = len(picks)
    avoid = [a.lower() for a in profile.avoid]
    return {
        "picks": n,
        "category_fit": (sum(d.category in profile.categories for d in picks) / n) if n and profile.categories else None,
        "stores": len({d.store.lower() for d in picks}),
        "categories": len({d.category for d in picks}),
        "unsafe": sum(d.is_expired(today) or d.link_safe is False for d in picks),
        "avoid_hits": sum(any(a in d.text().lower() for a in avoid) for d in picks),
        "with_reason": sum(bool(d.reason) for d in picks),
    }


def preferences(p: UserProfile) -> str:
    """One line a labeler can judge relevance against."""
    bits = [f"Wants: {', '.join(p.categories) or 'any category'}"]
    if p.interests:
        bits.append(f"Likes: {', '.join(p.interests)}")
    if p.stores:
        bits.append(f"Favorite stores: {', '.join(p.stores)}")
    if p.brand_loyal:
        bits.append("Only: " + ", ".join(f"{b} {k}" for k, b in p.brand_loyal.items()))
    if p.avoid:
        bits.append(f"Never: {', '.join(p.avoid)}")
    if p.prefers_online:
        bits.append("Shops online")
    bits.append(f"Lives near: {p.location or '—'}")
    if p.notes:
        bits.append(f"Notes: {p.notes}")
    return " · ".join(bits)


def rel(path: Path) -> str:
    """Path for messages: relative to the repo when it's inside it."""
    try:
        return str(path.resolve().relative_to(ROOT.resolve()))
    except ValueError:
        return str(path)


def done(results: dict) -> list[dict]:
    """The runs that actually ran (run 4 is skipped without an LLM)."""
    return [r for r in RUNS if r["name"] in results]


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def pct(x) -> str:
    return "—" if x is None else f"{x:.0%}"


def cost_range(tok_in: int, tok_out: int) -> str:
    lo = tok_in / 1e6 * PRICE_IN[0] + tok_out / 1e6 * PRICE_OUT[0]
    hi = tok_in / 1e6 * PRICE_IN[1] + tok_out / 1e6 * PRICE_OUT[1]
    return "$0" if hi == 0 else f"${lo:.5f}–{hi:.5f}"


def summary_rows(results: dict, profiles: list[UserProfile], relevance: dict | None = None) -> list[str]:
    head = ("| Run | Relevant (labeled) | Category fit | Stores / profile | Categories / profile | Overlap between "
            "profiles | Unsafe | Avoid-list hits | \"Why you\" lines | Time / profile | Tokens / profile | Cost / profile |")
    rows = [head, "|" + "---|" * 12]
    for run in done(results):
        per = [results[run["name"]][p.name] for p in profiles]
        m = [r["metrics"] for r in per]
        fits = [x["category_fit"] for x in m if x["category_fit"] is not None]
        ids = [{d.deal_id for d in r["picks"]} for r in per]
        overlap = sum(jaccard(a, b) for a, b in combinations(ids, 2)) / max(1, len(list(combinations(ids, 2))))
        n_picks = sum(x["picks"] for x in m)
        tin, tout = sum(r["tokens_in"] for r in per), sum(r["tokens_out"] for r in per)
        k = len(per)
        rel = relevance.get(run["name"]) if relevance else None
        rows.append(
            f"| {run['name']} | {pct(rel)} | {pct(sum(fits) / len(fits) if fits else None)} "
            f"| {sum(x['stores'] for x in m) / k:.1f} | {sum(x['categories'] for x in m) / k:.1f} | {pct(overlap)} "
            f"| {sum(x['unsafe'] for x in m)} | {sum(x['avoid_hits'] for x in m)} "
            f"| {sum(x['with_reason'] for x in m)}/{n_picks} | {sum(r['seconds'] for r in per) / k:.1f} s "
            f"| {(tin + tout) // k:,} | {cost_range(tin // k, tout // k)} |"
        )
    return rows


def write_outputs(folder: Path, results: dict, profiles: list[UserProfile], meta: dict, force: bool) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    picks = {run: {p: [d.deal_id for d in r["picks"]] for p, r in by_p.items()} for run, by_p in results.items()}
    (folder / "picks.json").write_text(json.dumps({"meta": meta, "picks": picks}, indent=1))

    labels = folder / "labels.csv"
    if labels.exists() and not force:
        print(f"Kept the existing {rel(labels)} (someone may have labeled it). Use --force to replace it.")
    else:
        rows, seen = [], set()
        wants = {p.name: preferences(p) for p in profiles}
        for p in profiles:
            for by_p in results.values():
                for d in by_p[p.name]["picks"]:
                    if (p.name, d.deal_id) not in seen:
                        seen.add((p.name, d.deal_id))
                        rows.append([p.name, wants[p.name], d.deal_id, d.title, d.store, d.category,
                                     d.description[:160], ""])
        random.Random(0).shuffle(rows)  # blind: no run names, no order hints
        rows.sort(key=lambda r: r[0])   # grouped by profile, shuffled within
        with labels.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["profile", "what this person wants", "deal_id", "title", "store", "category", "description",
                        "relevant (y/n)"])
            w.writerows(rows)

    about = "\n".join(f"- **{p.name}**: categories {', '.join(p.categories) or 'all'}; interests {', '.join(p.interests)}; "
                      f"avoid {', '.join(p.avoid) or '—'}; limit {p.max_deals_per_week}/week" for p in profiles)
    md = [f"# Comparison runs: snapshot {meta['snapshot']}", "",
          f"{meta['deals']} deals, acting as if today is {meta['today']}. LLM for run 4: `{meta['llm']}`. "
          f"Commit `{meta['commit']}`. Made by `scripts/compare_runs.py`.", "", "## Profiles", about, "",
          "## Results", *summary_rows(results, profiles), "",
          "**Relevant (labeled)**: share of picks a teammate marked useful in `labels.csv` (blind); filled in by `--score`.  ",
          "**Category fit**: share of picks in the profile's checked categories (automatic stand-in for relevance). "
          "Runs 3-4 filter by category, so they score 100% by construction: only the labeled column can rank them.  ",
          "**Overlap**: average share of picks two profiles have in common (lower = more tailored).  ",
          "**Cost**: estimate from token counts and the DeepSeek prices in D15 (off-peak–peak).", "",
          "## Picks", ""]
    for run in done(results):
        md.append(f"### {run['name']}")
        for p in profiles:
            md.append(f"- **{p.name}**: " + "; ".join(
                f"{d.title} @ {d.store}" + (f" (*{d.reason}*)" if d.reason else "") for d in results[run["name"]][p.name]["picks"]
            ))
        md.append("")
    (folder / "results.md").write_text("\n".join(md))


def score(folder: Path) -> int:
    """Read the filled-in labels.csv and add the 'Relevant (labeled)' column to results.md."""
    data = json.loads((folder / "picks.json").read_text())
    labels = {}
    with (folder / "labels.csv").open() as f:
        for row in csv.DictReader(f):
            v = (row.get("relevant (y/n)") or "").strip().lower()
            if v in ("y", "yes", "n", "no"):
                labels[(row["profile"], row["deal_id"])] = v.startswith("y")
    by_run, missing = {}, 0
    for run, by_p in data["picks"].items():
        marks = []
        for prof, ids in by_p.items():
            for i in ids:
                if (prof, i) in labels:
                    marks.append(labels[(prof, i)])
                else:
                    missing += 1
        by_run[run] = sum(marks) / len(marks) if marks else None
    print("Relevant (labeled) by run:")
    for run, v in by_run.items():
        print(f"  {run:<24} {pct(v)}")
    if missing:
        print(f"[warn] {missing} pick(s) not labeled yet; those are left out of the percentages")
    (folder / "relevance.json").write_text(json.dumps(by_run, indent=1))
    md = (folder / "results.md").read_text().splitlines()
    for i, line in enumerate(md):
        for run, v in by_run.items():
            if line.startswith(f"| {run} |"):
                cells = line.split("|")
                cells[2] = f" {pct(v)} "
                md[i] = "|".join(cells)
    (folder / "results.md").write_text("\n".join(md))
    print(f"Updated {rel(folder / 'results.md')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--snapshot", default="latest")
    ap.add_argument("--today", type=date.fromisoformat, help="act as if today is this date (default: the snapshot's date)")
    ap.add_argument("--profiles", nargs="+", default=PROFILES, help="names in profiles/ (without .json)")
    ap.add_argument("--no-llm", action="store_true", help="skip run 4 (no key, or to save tokens)")
    ap.add_argument("--force", action="store_true", help="replace an existing labels.csv")
    ap.add_argument("--score", type=Path, help="score a filled-in labels.csv in this folder, then stop")
    args = ap.parse_args(argv)
    if args.score:
        return score(args.score)

    path = snapshot.resolve(args.snapshot)
    deals = snapshot.load(args.snapshot)
    today = args.today or date.fromisoformat(path.stem)
    profiles = [UserProfile.load(ROOT / "profiles" / f"{n}.json") for n in args.profiles]
    model = None if args.no_llm else llm.get_model(temperature=0)
    runs = [r for r in RUNS if not (r["llm"] and model is None)]
    if len(runs) < len(RUNS):
        print("Run 4 skipped (no LLM key, or --no-llm).")

    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    meta = {"snapshot": path.stem, "deals": len(deals), "today": today.isoformat(), "commit": commit,
            "llm": llm.model_name() if model else "none", "profiles": [p.name for p in profiles]}
    print(f"{len(deals)} deals from {path.name}, today = {today}, profiles: {', '.join(meta['profiles'])}")

    results: dict = {}
    for run in runs:
        results[run["name"]] = {}
        for p in profiles:
            r = run_one(run, p, deals, today, model)
            results[run["name"]][p.name] = r
            m = r["metrics"]
            print(f"  {run['name']:<22} {p.name:<20} {m['picks']} picks, fit {pct(m['category_fit'])}, "
                  f"{m['stores']} stores, {r['seconds']:.1f}s, {r['tokens_in'] + r['tokens_out']} tokens")

    folder = OUT / path.stem
    write_outputs(folder, results, profiles, meta, args.force)
    print("\n" + "\n".join(summary_rows(results, profiles)))
    print(f"\nWrote {rel(folder)}/results.md, picks.json, labels.csv")
    print("Next: a teammate who didn't build the matcher fills `relevant (y/n)` in labels.csv, then\n"
          f"      python scripts/compare_runs.py --score {rel(folder)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
