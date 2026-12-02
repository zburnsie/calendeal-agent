"""How much memory does the app need? Render's free plan gives 512 MB.

Loads the app the way the server does, then runs what a user would: the weekly picks for three
profiles (semantic search with the Chroma index) and, if an LLM key is set, one chat turn.
Prints memory after each step and the peak. Exits 1 if the peak is over --limit (default 512 MB).

    python scripts/memory_check.py
    python scripts/memory_check.py --limit 512 --no-chat
"""
from __future__ import annotations

import argparse
import resource
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def rss_mb() -> float:
    try:
        import psutil

        return psutil.Process().memory_info().rss / 1048576
    except ImportError:
        return peak_mb()


def peak_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 1048576 if sys.platform == "darwin" else peak / 1024  # bytes on macOS, KB on Linux


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=512)
    ap.add_argument("--no-chat", action="store_true")
    args = ap.parse_args()

    rows = []

    def mark(step: str) -> None:
        rows.append((step, rss_mb(), peak_mb()))

    mark("python started")
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    import app.app as A  # loads the deal pool, like the server

    mark("app imported (deals loaded)")
    A.build()
    mark("web UI built")

    from calendeal import llm, matcher
    from calendeal.models import UserProfile

    for name in ["eats_out", "grocery_saver", "online_shopper"]:
        matcher.match(A.POOL, UserProfile.load(ROOT / "profiles" / f"{name}.json"), use_llm=False)
        mark(f"weekly picks: {name}")

    if not args.no_chat and llm.available():
        from calendeal.agent import CalenDealAgent

        agent = CalenDealAgent(UserProfile.load(ROOT / "profiles" / "eats_out.json"), list(A.POOL))
        agent.chat("Any cheap pizza deals this week?")
        mark("one chat turn (LLM)")

    print(f"{'step':40} {'now MB':>8} {'peak MB':>8}")
    for step, now, peak in rows:
        print(f"{step:40} {now:8.0f} {peak:8.0f}")
    peak = max(p for _, _, p in rows)
    ok = peak <= args.limit
    print(f"\nPeak {peak:.0f} MB vs limit {args.limit} MB: {'fits ✅' if ok else 'too big ❌'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
