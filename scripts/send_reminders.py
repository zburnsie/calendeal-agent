"""Send today's text reminders to opted-in users (calendeal/reminders.py). Dry run unless --send.

    python scripts/send_reminders.py                      # dry run: prints the texts, sends nothing
    python scripts/send_reminders.py --send               # really texts (needs TWILIO_* in .env)
    python scripts/send_reminders.py --date 2026-11-23    # pretend it's that day (demo on old deals)
    python scripts/send_reminders.py --user "Tessa"       # just one user

Run it once a day, in the morning. Each reminder is sent at most once (remembered per user), and
nobody gets more than reminders.MAX_PER_DAY texts a day. Phone numbers are masked in all output.
For now it's run by hand; putting it on a timer (e.g. a GitHub Actions schedule) is a team decision.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from calendeal import reminders  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--send", action="store_true", help="really send texts (default: dry run)")
    ap.add_argument("--date", type=date.fromisoformat, default=None, help="act as if today is YYYY-MM-DD")
    ap.add_argument("--user", action="append", help="only this user (repeatable)")
    args = ap.parse_args(argv)

    today = args.date or date.today()
    try:
        sender = reminders.TwilioSender() if args.send else reminders.PrintSender()
    except RuntimeError as e:
        print(f"Can't send: {e}. Run without --send for a dry run.")
        return 1

    print(f"Reminders for {today:%a %b %d, %Y} ({'SENDING' if args.send else 'dry run, nothing is sent'})")
    results = reminders.run(today, sender, users=args.user)
    if not results:
        print("Nothing due today (no opted-in users with deals starting today or ending tomorrow).")
    for r in results:
        print(f"  {r.status:<12} {r.user} {r.to}: {r.deal} ({r.kind})")
    return 1 if any(r.status.startswith("failed") for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
