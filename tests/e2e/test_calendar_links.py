"""Calendar linking on phones and computers (the bug: Google Calendar on a phone)."""
from __future__ import annotations

import re
import urllib.request

import pytest

from playwright.sync_api import expect

from .helpers import add_first_picks, sign_up, wait_for_app_css


def _is_phone(name: str) -> bool:
    return name != "Desktop Chrome"


def _expect_google_phone_steps(block):
    """QA calendar-linking-2: one ordered list. Step 1 sends the link (Email/Copy), step 2 is the computer menu
    path, step 3 pastes. No raw addbyurl URL to read on a phone."""
    expect(block).to_be_visible()
    if block.get_attribute("open") is None:
        block.locator("summary").click()
    steps = block.locator("ol.gsteps > li")
    expect(steps).to_have_count(3)
    expect(steps.nth(0)).to_contain_text("Send yourself the link")
    expect(steps.nth(0).get_by_role("link", name=re.compile("Email the link"))).to_have_attribute(
        "href", re.compile(r"^mailto:\?"))
    expect(steps.nth(0).get_by_role("button", name=re.compile("Copy my calendar link"))).to_be_visible()
    expect(steps.nth(1)).to_contain_text("Settings")
    expect(steps.nth(1)).to_contain_text("From URL")
    expect(steps.nth(2)).to_contain_text("Paste the link")
    expect(block.locator("code", has_text="calendar.google.com").locator("visible=true")).to_have_count(0)


def test_subscribe_card_fits_the_device(page_on):
    name, page = page_on
    sign_up(page, f"E2E {name}")
    card = page.locator(".sub.step")
    expect(card.get_by_role("link", name="Apple Calendar")).to_have_attribute("href", re.compile(r"^webcal://"))
    cid_button = card.get_by_role("link", name="Google Calendar", exact=True)
    phone_steps = card.locator(".gdet")
    expect(card).to_contain_text("Google Calendar has one extra step")
    apple = card.get_by_role("link", name="🍎 Apple Calendar (iPhone, Mac)")
    expect(apple).to_have_attribute("href", re.compile(r"^webcal://"))
    if _is_phone(name):
        # The cid link is a dead end on phones (Android opens the app, which can't subscribe), so hide it
        expect(cid_button).to_be_hidden()
        # QA onboarding-picks-5: the card stays short (Google steps folded away), Apple usable without opening
        expect(phone_steps).not_to_have_attribute("open", re.compile(".*"))
        expect(apple).to_be_visible()
        height = card.bounding_box()["height"]
        assert height <= 0.5 * page.evaluate("window.innerHeight"), f"step-1 card is {height:.0f}px tall"
        # QA calendar-linking-3: Android's option is a same-size button right under Apple's
        toggle = phone_steps.locator("summary")
        expect(toggle).to_have_text(re.compile("Google Calendar \\(Android or iPhone\\)"))
        a, g = apple.bounding_box(), toggle.bounding_box()
        # right under Apple's button, full width, at least as tall (on iPhone 15 the label wraps to 2 lines)
        assert 0 < g["y"] - (a["y"] + a["height"]) < 24 and g["height"] >= a["height"] >= 44, (a, g)
        assert abs(g["width"] - a["width"]) <= 2, (a, g)
        _expect_google_phone_steps(phone_steps)
    else:
        expect(cid_button).to_be_visible()
        expect(cid_button).to_have_attribute("href", re.compile(r"^https://calendar\.google\.com/calendar/r\?cid=https"))
        expect(phone_steps).to_be_hidden()
    page.screenshot(path=f"test-results/subscribe-{name.replace(' ', '-').lower()}.png", full_page=True)


def test_feed_link_serves_a_valid_calendar_even_when_empty(page_on, app_url):
    name, page = page_on
    if _is_phone(name):
        return  # the feed is the same for every device; check it once
    sign_up(page, "E2E Empty Feed")
    href = page.locator(".sub.step").get_by_role("link", name="Apple Calendar").get_attribute("href")
    path = href.split("calendeal.example.test", 1)[1]
    body = urllib.request.urlopen(app_url + path).read().decode()
    # Google rejects a calendar with zero events ("Unable to add calendar"): an empty feed must still have one
    assert body.startswith("BEGIN:VCALENDAR") and body.count("BEGIN:VEVENT") >= 1


def test_each_calendar_deal_has_a_google_button_that_works_on_phones(page_on):
    name, page = page_on
    sign_up(page, f"E2E Add {name}")
    add_first_picks(page, 2)
    page.get_by_role("tab", name="Calendar").click()
    links = page.locator("#calendar-deals .deal a.gcal")
    expect(links).to_have_count(2, timeout=30_000)
    href = links.first.get_attribute("href")
    assert href.startswith("https://calendar.google.com/calendar/render?action=TEMPLATE")
    assert re.search(r"dates=\d{8}%2F\d{8}", href)
    expect(links.first).to_be_visible()
    calendar_box = page.locator(".sub").filter(has_text="Get these deals").first
    expect(calendar_box.get_by_role("link", name="🍎 Subscribe in Apple Calendar (iPhone, Mac)")).to_have_attribute(
        "href", re.compile(r"^webcal://"))
    if _is_phone(name):
        # The Calendar tab's subscribe box also shows the phone steps with a copy button
        box = page.locator(".sub").filter(has_text="Get these deals").first
        _expect_google_phone_steps(box.locator(".gdet"))
        expect(box.locator("code", has_text="calendar.google.com").locator("visible=true")).to_have_count(0)


def _copy_page(browser, device, app_url, **context_args):
    _, spec = device
    context = browser.new_context(**spec, **context_args)
    page = context.new_page()
    page.goto(app_url)
    page.get_by_role("tab", name="Start").wait_for()
    wait_for_app_css(page)
    return context, page


def _copy_buttons(page):
    """(This week copy button, Calendar tab copy button), with the Google block opened on each."""
    week = page.locator(".sub.step .gdet")
    if week.get_attribute("open") is None:
        week.locator("summary").click()
    expect(week.get_by_role("button", name=re.compile("Copy my calendar link"))).to_be_visible()
    yield week.locator("button[data-url]")  # by attribute: the name changes to "✅ Link copied"
    page.get_by_role("tab", name="Calendar").click()
    cal = page.locator(".sub").filter(has_text="Get these deals").first.locator(".gdet")
    if cal.get_attribute("open") is None:
        cal.locator("summary").click()
    expect(cal.get_by_role("button", name=re.compile("Copy my calendar link"))).to_be_visible()
    yield cal.locator("button[data-url]")


def test_copy_link_works_when_the_clipboard_is_allowed(browser, device, app_url):
    name, _ = device
    if not _is_phone(name):
        return
    context, page = _copy_page(browser, device, app_url, permissions=["clipboard-read", "clipboard-write"])
    try:
        sign_up(page, f"E2E Copy OK {name}")
        button = next(_copy_buttons(page))
        url = button.get_attribute("data-url")
        assert url and "/feed/" in url
        button.click()
        expect(button).to_have_text("✅ Link copied")
        assert page.evaluate("navigator.clipboard.readText()") == url
        expect(page.locator(".copyfail:visible")).to_have_count(0)
    finally:
        context.close()


@pytest.mark.parametrize("why", ["permission-denied", "no-clipboard"])
def test_copy_link_shows_the_link_when_copy_fails(browser, device, app_url, why):
    """QA calendar-linking-1: copying is denied, or there's no clipboard at all (in-app browsers, http) ->
    a visible message + the link in a selectable box, on This week and on the Calendar tab."""
    name, _ = device
    if not _is_phone(name):
        return
    context, page = _copy_page(browser, device, app_url)  # no clipboard-write permission: writeText rejects
    if why == "no-clipboard":
        page.add_init_script("delete Navigator.prototype.clipboard")
        page.reload()
        page.get_by_role("tab", name="Start").wait_for()
        wait_for_app_css(page)
    try:
        if why == "no-clipboard":
            assert page.evaluate("navigator.clipboard === undefined")
        sign_up(page, f"E2E Copy Fail {name}")
        for where, button in zip(("This week", "Calendar tab"), _copy_buttons(page)):
            url = button.get_attribute("data-url")
            button.click()
            fail = button.locator("xpath=following-sibling::div[1]")
            expect(fail).to_be_visible()
            expect(fail).to_contain_text("Couldn't copy automatically.")
            box = fail.get_by_role("textbox", name="Your calendar link")
            expect(box).to_have_value(url)
            expect(box).to_be_focused()
            assert box.evaluate("i => i.selectionStart === 0 && i.selectionEnd === i.value.length"), where
        page.screenshot(path=f"test-results/copy-{why}-{name.replace(' ', '-').lower()}.png", full_page=True)
    finally:
        context.close()
