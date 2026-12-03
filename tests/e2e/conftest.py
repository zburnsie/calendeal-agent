"""End-to-end tests: start the real app (Gradio + calendar feed) and drive it in a browser with Playwright.

Run:   pytest tests/e2e            (install once: pip install -r requirements-dev.txt && playwright install chromium)
Watch: pytest tests/e2e --headed --slowmo 300
Video/screenshots of failures land in test-results/ (see pytest.ini).

The app runs offline and deterministic: no LLM key (search-only mode), no DATABASE_URL, no VirusTotal,
the committed deal snapshot, a fixed "today", user data in a temp folder, and a fake public URL so the
Google buttons render the way they do on the hosted app. Nothing here touches real calendars or accounts.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_URL = "https://calendeal.example.test"
TODAY = "2026-12-02"

# Real devices from Playwright's registry. Phones emulate touch (pointer: coarse), which is what
# the app uses to swap in the phone-only Google Calendar steps.
PHONES = ["iPhone 15", "Pixel 7"]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def app_url(tmp_path_factory) -> str:
    port = _free_port()
    env = {k: v for k, v in os.environ.items()
           if not k.endswith("_API_KEY") and k not in ("DATABASE_URL", "TWILIO_AUTH_TOKEN")}
    env.update({
        # Empty values win over .env (python-dotenv never overrides a set variable).
        "DEEPSEEK_API_KEY": "", "OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "", "VIRUSTOTAL_API_KEY": "",
        "TAVILY_API_KEY": "", "DATABASE_URL": "", "LANGSMITH_TRACING": "false",
        "CALENDEAL_USERS_DIR": str(tmp_path_factory.mktemp("users")),
        "CALENDEAL_TODAY": TODAY,
        "CALENDEAL_PUBLIC_URL": PUBLIC_URL,
        "CALENDEAL_APP_SOURCES": "sample",
        "HOST": "127.0.0.1", "PORT": str(port), "PYTHONUNBUFFERED": "1",
    })
    log = open(tmp_path_factory.mktemp("log") / "app.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "app.app"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 120
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"app exited early, see {log.name}")
        try:
            urllib.request.urlopen(url, timeout=2)
            break
        except OSError:
            time.sleep(0.5)
    else:
        proc.kill()
        raise RuntimeError(f"app did not start in 120s, see {log.name}")
    yield url
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(params=PHONES + ["Desktop Chrome"], ids=lambda d: d.replace(" ", "-").lower())
def device(request, playwright):
    return request.param, playwright.devices[request.param]


@pytest.fixture
def page_on(browser, device, app_url):
    """A fresh browser page emulating one device, already on the app."""
    name, spec = device
    context = browser.new_context(**spec)
    page = context.new_page()
    page.goto(app_url)
    page.get_by_role("tab", name="Start").wait_for()
    yield name, page
    context.close()
