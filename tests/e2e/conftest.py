"""End-to-end tests: start the real app (Gradio + calendar feed) and drive it in a browser with Playwright.

Run:   pytest tests/e2e            (install once: pip install -r requirements-dev.txt && playwright install chromium)
Watch: pytest tests/e2e --headed --slowmo 300
Video/screenshots of failures land in test-results/ (see pytest.ini).

The app runs offline and deterministic: no LLM key (search-only mode), no DATABASE_URL, no VirusTotal,
the committed deal snapshot, a fixed "today", user data in a temp folder, and a fake public URL so the
Google buttons render the way they do on the hosted app. Nothing here touches real calendars or accounts.
"""
from __future__ import annotations

import pytest

from .helpers import wait_for_app_css
from .server import PUBLIC_URL, TODAY, start  # noqa: F401  (re-exported for tests)

# Real devices from Playwright's registry. Phones emulate touch (pointer: coarse), which is what
# the app uses to swap in the phone-only Google Calendar steps.
PHONES = ["iPhone 15", "Pixel 7"]


@pytest.fixture(scope="session")
def app_url(tmp_path_factory) -> str:
    users = tmp_path_factory.mktemp("users")
    proc, url = start(users_dir=str(users), log_path=str(tmp_path_factory.mktemp("log") / "app.log"))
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
    wait_for_app_css(page)
    yield name, page
    context.close()
