"""Start the "Deal goal monitoring" GitHub Actions workflow from the hosted app ("Search for new deals now").

The workflow (.github/workflows/deal-monitoring.yml) fetches fresh deals and checks *every* user's active
goals, and may spend Tavily/DeepSeek quota on targeted searches. So one click starts at most one run:

  - Cooldown: at most one start every COOLDOWN_MINUTES, for the whole app (not per user). The last start
    time is saved in the store (Postgres on Render), so a restart or a second worker doesn't reset it.
  - No overlap: if a run is already queued or in progress, we don't start another.

Needs GITHUB_ACTIONS_TOKEN on the server: a fine-grained token limited to zburnsie/calendeal-agent with
"Actions: Read and write". It is read only here, server-side, and never sent to the browser.
Without the token the button just says it isn't set up; everything else works as before.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone

from calendeal import store

REPO = os.getenv("GITHUB_REPOSITORY", "zburnsie/calendeal-agent")
WORKFLOW = "deal-monitoring.yml"
REF = os.getenv("CALENDEAL_MONITOR_REF", "main")
COOLDOWN_MINUTES = int(os.getenv("CALENDEAL_MONITOR_COOLDOWN_MINUTES", "30"))
API = "https://api.github.com"

# App-wide record, stored like a user's record but under a name no student can save (profile.json is
# never written here, so it never shows up in store.list_users()).
_SYSTEM_USER = "calendeal-system"
_RECORD = "monitor_dispatch.json"
_lock = threading.Lock()  # two clicks at the same moment in one server: only one gets through


def configured() -> bool:
    return bool(os.getenv("GITHUB_ACTIONS_TOKEN", "").strip())


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {os.environ['GITHUB_ACTIONS_TOKEN'].strip()}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _now() -> datetime:
    return datetime.now(timezone.utc)


def last_started() -> datetime | None:
    raw = store._read_json(_SYSTEM_USER, _RECORD, {}).get("started_at")
    try:
        return datetime.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def cooldown_left(now: datetime | None = None) -> timedelta:
    """Time until another start is allowed (zero if allowed now)."""
    last = last_started()
    if not last:
        return timedelta(0)
    left = last + timedelta(minutes=COOLDOWN_MINUTES) - (now or _now())
    return max(left, timedelta(0))


def _run_active() -> bool:
    """True if a monitoring run is already queued or running."""
    import requests

    for status in ("in_progress", "queued"):
        r = requests.get(f"{API}/repos/{REPO}/actions/workflows/{WORKFLOW}/runs",
                         headers=_headers(), params={"status": status, "per_page": 1}, timeout=10)
        r.raise_for_status()
        if r.json().get("total_count", 0):
            return True
    return False


def _dispatch() -> None:
    import requests

    r = requests.post(f"{API}/repos/{REPO}/actions/workflows/{WORKFLOW}/dispatches",
                      headers=_headers(), json={"ref": REF}, timeout=10)
    r.raise_for_status()  # GitHub answers 204 No Content on success


def _minutes(td: timedelta) -> int:
    return max(1, int(td.total_seconds() // 60) + (1 if td.total_seconds() % 60 else 0))


def start(now: datetime | None = None) -> tuple[bool, str]:
    """Try to start one monitoring run. Returns (started, message for the user). Never raises."""
    if not configured():
        return False, "Searching on demand isn't set up on this server yet. Goals are still checked once a day."
    with _lock:
        now = now or _now()
        left = cooldown_left(now)
        if left:
            return False, (f"A fresh search was started recently. You can start another in about {_minutes(left)} "
                           "minute(s); goals are also checked once a day.")
        try:
            if _run_active():
                return False, "A search is already running. Check back in a few minutes."
            _dispatch()
        except Exception as e:  # network error, bad/expired token, GitHub down: say so, don't crash the tab
            code = getattr(getattr(e, "response", None), "status_code", None)
            return False, f"Couldn't start a search right now{f' (GitHub said {code})' if code else ''}. Try again later."
        store._put(_SYSTEM_USER, _RECORD, json.dumps({"started_at": now.isoformat()}))
        return True, ("Started a fresh deal search for your goals. It takes about 3 minutes; "
                      "then tap **Check current deals** to see new matches.")
