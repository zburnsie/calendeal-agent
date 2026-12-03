"""The main flows work end to end on every device, with no LLM key."""
from __future__ import annotations

import re

from playwright.sync_api import expect

from .helpers import add_first_picks, sign_up, wait_for_app_css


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
    # Compare with the device width: phone browsers widen innerWidth to fit content that's too wide,
    # so scrollWidth - innerWidth alone can't see an overflow (review of layout-a11y-2).
    width = page.viewport_size["width"]

    def fits(where):
        page_width = page.evaluate("Math.max(document.documentElement.scrollWidth, window.innerWidth)")
        assert page_width <= width + 1, f"page is {page_width}px wide on a {width}px screen ({name}, {where})"

    fits("Start")
    sign_up(page, f"E2E Layout {name}")
    expect(page.locator(".sub.step")).to_be_visible(timeout=30_000)
    fits("This week")
    for tab, ready in (("Calendar", ".sub"), ("Monitoring", "text=Save a goal")):
        page.get_by_role("tab", name=tab).click()
        expect(page.get_by_role("tab", name=tab)).to_have_attribute("aria-selected", "true")
        expect(page.locator(ready).locator("visible=true").first).to_be_visible(timeout=30_000)
        fits(tab)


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


def _expect_error_then_ready(page, message):
    """The toast shows and the Save button is usable again right away (QA onboarding-picks-1)."""
    page.get_by_role("button", name="Save & find my deals").click()
    expect(page.get_by_text(message).first).to_be_visible(timeout=10_000)
    save = page.get_by_role("button", name="Save & find my deals")
    expect(save).to_be_visible(timeout=3_000)
    expect(save).to_be_enabled(timeout=3_000)
    expect(page.get_by_role("tab", name="Start")).to_have_attribute("aria-selected", "true")


def test_save_button_recovers_after_errors(page_on):
    name, page = page_on
    _expect_error_then_ready(page, "Add your name first.")
    page.get_by_label("Your name").fill(f"E2E Errors {name}")
    _expect_error_then_ready(page, "Tell us at least one thing")                         # no categories or interests
    page.get_by_label("🍕 Food & restaurants").check()
    page.get_by_text("Text reminders (optional)").click()
    page.get_by_label("Text me reminders").check()
    page.get_by_label("Your mobile number").fill("12345")
    _expect_error_then_ready(page, "phone number doesn't look right")
    page.get_by_label("Text me reminders").uncheck()
    # retry works without a reload
    page.get_by_role("button", name="Save & find my deals").click()
    expect(page.get_by_role("tab", name="This week")).to_have_attribute("aria-selected", "true", timeout=60_000)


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


TABS = ("Start", "This week", "Calendar", "Monitoring", "Chat")


def _header_is_one_clear_row(page, where):
    """All 5 tab pills on one row, nothing hidden in a "More tabs" menu, and the status line above them
    (QA layout-a11y-1, layout-a11y-2)."""
    boxes = [page.get_by_role("tab", name=t).bounding_box() for t in TABS]
    assert all(boxes), f"a tab isn't rendered on {where}"
    assert len({round(b["y"]) for b in boxes}) == 1, f"tabs wrap onto 2 rows on {where}: {[b['y'] for b in boxes]}"
    expect(page.get_by_role("button", name="More tabs")).to_be_hidden()
    status = page.locator(".block.status").bounding_box()
    assert status["y"] + status["height"] <= min(b["y"] for b in boxes), f"status line overlaps the tabs on {where}"
    size = page.locator(".block.status p").evaluate("p => parseFloat(getComputedStyle(p).fontSize)")
    assert size >= 12, f"status text is {size}px on {where}"
    # Compare with the device width, not innerWidth: a phone browser widens its layout viewport to fit
    # content that's too wide, so innerWidth alone would hide an overflow.
    width = page.viewport_size["width"]
    page_width = page.evaluate("Math.max(document.documentElement.scrollWidth, window.innerWidth)")
    assert page_width <= width + 1, f"page is {page_width}px wide on a {width}px screen ({where})"
    assert max(b["x"] + b["width"] for b in boxes) <= width, f"last tab runs off the screen on {where}"


def test_header_tabs_one_row_status_clear(page_on):
    name, page = page_on
    _header_is_one_clear_row(page, name)


def test_header_tabs_one_row_at_375px(browser, app_url, playwright):
    for width in (375, 360):
        spec = {**playwright.devices["iPhone 15"], "viewport": {"width": width, "height": 812}}
        context = browser.new_context(**spec)
        try:
            page = context.new_page()
            page.goto(app_url)
            page.get_by_role("tab", name="Start").wait_for()
            wait_for_app_css(page)
            _header_is_one_clear_row(page, f"{width}px")
        finally:
            context.close()


def _all_at_least_44(locator, what, where):
    n = locator.count()
    assert n, f"no {what} found on {where}"
    for i in range(n):
        el = locator.nth(i)
        if el.is_visible():
            h = el.bounding_box()["height"]
            assert h >= 44, f"{what} #{i} is {h:.0f}px tall on {where}"


def test_tap_targets_are_44px(page_on):
    """QA layout-a11y-3: tabs, category chips, per-deal buttons and subscribe buttons are thumb-sized."""
    name, page = page_on
    if name == "Desktop Chrome":
        return  # the 44px rules are for touch screens
    _all_at_least_44(page.get_by_role("tab"), "tab", name)
    _all_at_least_44(page.locator("label").filter(has=page.locator("input[type=checkbox]")), "checkbox label", name)
    sign_up(page, f"E2E Taps {name}")
    expect(page.locator(".sub.step")).to_be_visible(timeout=30_000)
    _all_at_least_44(page.locator(".sub.step .subbtn"), "subscribe button", name)
    add_first_picks(page, 1)
    page.get_by_role("tab", name="Calendar").click()
    expect(page.locator("#calendar-deals .deal")).to_have_count(1, timeout=30_000)
    _all_at_least_44(page.locator("#calendar-deals .deal .gcal"), "+ Google Calendar", name)
    go = page.locator("#calendar-deals .deal .go")
    if go.count():
        _all_at_least_44(go, "Get deal", name)
    _all_at_least_44(page.locator(".sub .subbtn"), "subscribe button", name)


def test_week_checklist_reads_like_the_cards(page_on):
    """QA onboarding-picks-4: hint above the list, end dates like the cards, button says "checked"."""
    name, page = page_on
    sign_up(page, f"E2E Checklist {name}")
    group = page.locator("#pick-choices")
    expect(group).to_contain_text("Ready to add to my calendar")
    hint = group.get_by_text("All checked. Tap to un-select any you don't want.")
    expect(hint).to_be_visible()
    boxes = group.locator("label")
    assert hint.bounding_box()["y"] < boxes.first.bounding_box()["y"], "hint should sit above the checklist"
    for text in boxes.all_inner_texts():
        assert re.search(r"\((Ends|Starts) ", text), text
        assert not re.search(r"\([A-Z][a-z]{2} \d{2}\)$", text.strip()), text   # no "(Dec 01)" start date
    expect(page.get_by_role("button", name="Add checked deals to my calendar")).to_be_visible()
    expect(page.get_by_text("Tap to un-select anything you don't want, then add.")).to_have_count(0)
