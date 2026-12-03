"""Chat tab in search-only mode (no AI key): QA finding onboarding-picks-3."""
from __future__ import annotations

import re

from playwright.sync_api import expect

from .helpers import sign_up


def test_search_only_chat_is_honest(page_on):
    name, page = page_on
    sign_up(page, f"E2E Chat {name}")
    page.get_by_role("tab", name="Chat").click()
    # Example chips only ask for searches; nothing promises a calendar action.
    expect(page.get_by_text("Movie ticket deals?")).to_be_visible()
    expect(page.get_by_text("Add the pizza deal to my calendar")).to_have_count(0)
    expect(page.get_by_text("What's on my calendar?")).to_have_count(0)

    box = page.get_by_placeholder("Any cheap pizza deals this weekend?")
    box.fill("running shoes")
    expect(box).to_have_value("running shoes")
    box.press("Enter")
    reply = page.locator(".message", has_text="can't change your calendar").last
    expect(reply).to_be_visible(timeout=30_000)
    expect(reply).to_contain_text("save a goal on Monitoring")
    expect(reply).to_contain_text("Running")
    text = reply.inner_text()
    assert "LLM" not in text and not re.search(r"\[[0-9a-f]{16}\]", text)
