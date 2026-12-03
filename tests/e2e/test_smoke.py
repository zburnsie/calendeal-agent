"""The main flows work end to end on every device, with no LLM key."""
from __future__ import annotations

from playwright.sync_api import expect

from .helpers import add_first_picks, sign_up


def test_sign_up_add_and_remove(page_on):
    name, page = page_on
    sign_up(page, f"E2E Flow {name}")
    expect(page.locator("#picks .deal").first).to_be_visible()
    add_first_picks(page, 1)
    page.get_by_role("tab", name="Calendar").click()
    expect(page.locator("#calendar-deals .deal")).to_have_count(1, timeout=30_000)
    page.locator("#remove-choices").get_by_role("checkbox").first.check()
    page.get_by_role("button", name="Remove selected").click()
    expect(page.get_by_text("Nothing on your CalenDeal calendar yet.")).to_be_visible(timeout=30_000)


def open_monitoring(page) -> None:
    """Open the tab and wait for its first draw, so typing isn't lost to the tab rendering."""
    page.get_by_role("tab", name="Monitoring").click()
    expect(page.get_by_text("No deal goals yet")).to_be_visible(timeout=30_000)


def test_monitoring_goal_round_trip(page_on):
    name, page = page_on
    sign_up(page, f"E2E Monitor {name}")
    open_monitoring(page)
    page.get_by_label("What should I watch for?").fill("pizza")
    page.get_by_role("button", name="Save deal goal").click()
    expect(page.locator("section.goal h3", has_text="pizza")).to_be_visible(timeout=30_000)
    expect(page.locator("section.goal .meta").first).not_to_contain_text("Â")  # no mojibake


def test_layout_fits_the_screen(page_on):
    name, page = page_on
    # Every tab is reachable without Gradio's "⋯" overflow menu (the Calendar tab holds the subscribe links)
    for tab in ("Start", "This week", "Calendar", "Monitoring", "Chat"):
        expect(page.get_by_role("tab", name=tab)).to_be_visible()
    sign_up(page, f"E2E Layout {name}")
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 1, f"page scrolls sideways by {overflow}px on {name}"


def test_monitor_add_note_shows_next_to_the_button(page_on):
    name, page = page_on
    sign_up(page, f"E2E Monitor Add {name}")
    open_monitoring(page)
    page.get_by_label("What should I watch for?").fill("laptop")  # the committed snapshot has laptop deals (and no pizza)
    page.get_by_role("button", name="Save deal goal").click()
    box = page.locator("#monitor-matches").get_by_role("checkbox").first
    expect(box).to_be_visible(timeout=30_000)
    box.check()
    page.get_by_role("button", name="Add selected matches").click()
    note = page.locator("#monitor-add-note")
    expect(note).to_contain_text("Added 1 deal(s)", timeout=30_000)
    rect = note.bounding_box()
    inner = page.evaluate("window.innerHeight")
    assert rect and rect["y"] >= 0 and rect["y"] + rect["height"] <= inner, f"note off-screen on {name}: {rect}"
