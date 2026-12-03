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


def test_monitoring_goal_round_trip(page_on):
    name, page = page_on
    sign_up(page, f"E2E Monitor {name}")
    page.get_by_role("tab", name="Monitoring").click()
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


def test_demo_dropdown_hides_saved_students(page_on):
    name, page = page_on
    student = f"QA Phone One {name}"
    sign_up(page, student)
    page.reload()
    page.get_by_role("tab", name="Start").wait_for()
    page.get_by_label("Load a demo profile").click()
    options = page.get_by_role("option")
    expect(options.first).to_be_visible()
    labels = options.all_inner_texts()
    assert "Demo: Eats out" in labels, labels
    assert not any("QA Phone One" in t or "qa_phone_one" in t or "example" in t.lower() for t in labels), labels
    page.get_by_role("option", name="Demo: Eats out").click()
    expect(page.get_by_label("Your name")).to_have_value("Eats Out Emma", timeout=10_000)
