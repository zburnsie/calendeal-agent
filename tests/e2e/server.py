"""Start the app the way the browser tests (and QA agents) use it: offline and repeatable.

    python -m tests.e2e.server            # prints the URL, Ctrl+C to stop
    python -m tests.e2e.server --port 7870

No LLM key (search-only mode), no database, no VirusTotal, a fixed "today", user data in a temp
folder, and a fake public URL so the Google buttons render like on the hosted app. Nothing here
can touch a real calendar, account, or the team's database.
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_URL = "https://calendeal.example.test"
TODAY = "2026-12-02"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def offline_env(port: int, users_dir: str) -> dict:
    env = {k: v for k, v in os.environ.items()
           if not k.endswith("_API_KEY") and k not in ("DATABASE_URL", "TWILIO_AUTH_TOKEN")}
    env.update({
        # Empty values win over .env (python-dotenv never overrides a set variable).
        "DEEPSEEK_API_KEY": "", "OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "", "VIRUSTOTAL_API_KEY": "",
        "TAVILY_API_KEY": "", "DATABASE_URL": "", "LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false",
        "CALENDEAL_USERS_DIR": users_dir,
        "CALENDEAL_CHROMA_DIR": "",  # in-memory index: never share data/chroma with unit tests or a dev app
        "CALENDEAL_TODAY": TODAY,
        "CALENDEAL_PUBLIC_URL": PUBLIC_URL,
        "CALENDEAL_APP_SOURCES": "sample",
        "HOST": "127.0.0.1", "PORT": str(port), "PYTHONUNBUFFERED": "1",
        # Placeholder Twilio settings so the Start tab shows "Text reminders" (hidden when a server can't
        # send texts, D24). The app never sends a text; only scripts/send_reminders.py --send does.
        "TWILIO_ACCOUNT_SID": "ACtest", "TWILIO_AUTH_TOKEN": "test", "TWILIO_FROM_NUMBER": "+15005550006",
    })
    return env


def start(port: int | None = None, users_dir: str | None = None, log_path: str | None = None):
    """Start the app; returns (process, url). Raises if it doesn't come up in 120 s."""
    port = port or free_port()
    users_dir = users_dir or tempfile.mkdtemp(prefix="calendeal-users-")
    log = open(log_path or os.path.join(users_dir, "app.log"), "w")
    proc = subprocess.Popen([sys.executable, "-m", "app.app"], cwd=ROOT, env=offline_env(port, users_dir),
                            stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 120
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"app exited early, see {log.name}")
        try:
            urllib.request.urlopen(url, timeout=2)
            return proc, url
        except OSError:
            time.sleep(0.5)
    proc.kill()
    raise RuntimeError(f"app did not start in 120s, see {log.name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=7870)
    args = ap.parse_args()
    proc, url = start(args.port)
    print(f"CalenDeal test server: {url}  (offline, temp user data; Ctrl+C to stop)", flush=True)
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
