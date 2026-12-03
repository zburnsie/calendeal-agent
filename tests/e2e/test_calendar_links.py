"""Calendar linking on phones and computers (the bug: Google Calendar on a phone)."""
from __future__ import annotations

import re
import urllib.request

import pytest

from playwright.sync_api import expect

from .helpers import add_first_picks, sign_up, wait_for_app_css


def _is_phone(name: str) -> bool:
    return name != "Desktop Chrome"


def _expect_one_line(button, where):
    """A subscribe button whose main label didn't wrap: 44px tall (a wrapped label makes it ~63px)."""
    h = button.bounding_box()["height"]
    assert 44 <= h <= 46, f"{button} is {h:.0f}px tall on {where}: its label wraps"


def _expect_apple_sublabel_readable(apple, where):
    """Review 2 of calendar-linking-3: the small "iPhone · Mac" line is the same (white) color as the button's
    label, fully opaque, and doesn't overlap the label line above it."""
    m = apple.evaluate("""a => {const r = document.createRange(); r.selectNodeContents(a.firstChild);
        const small = a.querySelector('small'), s = getComputedStyle(small);
        return {label_bottom: r.getBoundingClientRect().bottom, small_top: small.getBoundingClientRect().top,
                color: s.color, link_color: getComputedStyle(a).color, opacity: s.opacity}}""")
    assert m["color"] == m["link_color"] and m["opacity"] == "1", (where, m)
    assert m["small_top"] >= m["label_bottom"], (where, m)


def _expect_apple_and_google_match(apple, toggle):
    """QA calendar-linking-3 (+ review): the phone Google toggle reads "Google Calendar", sits right under the
    Apple button and is the same size."""
    expect(toggle).to_have_text(re.compile(r"^\s*Google Calendar\s*$"))
    a, g = apple.bounding_box(), toggle.bounding_box()
    assert 0 < g["y"] - (a["y"] + a["height"]) < 24, (a, g)
    assert a["height"] >= 44 and abs(g["height"] - a["height"]) <= 1, (a, g)
    assert abs(g["width"] - a["width"]) <= 2, (a, g)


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
    copy = steps.nth(0).get_by_role("button", name=re.compile("Copy my calendar link"))
    expect(copy).to_be_visible()
    # Email and Copy line up: same left edge and width (review of calendar-linking-2)
    e, c = steps.nth(0).get_by_role("link", name=re.compile("Email the link")).bounding_box(), copy.bounding_box()
    assert abs(e["x"] - c["x"]) <= 2 and abs(e["width"] - c["width"]) <= 2, (e, c)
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
    apple = card.get_by_role("link", name="🍎 Apple Calendar iPhone · Mac")
    expect(apple).to_have_attribute("href", re.compile(r"^webcal://"))
    expect(apple.locator("small")).to_have_text("iPhone · Mac")
    _expect_one_line(apple, name)
    _expect_apple_sublabel_readable(apple, f"{name} This week")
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
        _expect_apple_and_google_match(apple, toggle)
        _expect_google_phone_steps(phone_steps)
    else:
        expect(cid_button).to_be_visible()
        expect(cid_button).to_have_attribute("href", re.compile(r"^https://calendar\.google\.com/calendar/r\?cid=https"))
        expect(phone_steps).to_be_hidden()
        _expect_one_line(cid_button, name)
        a, g = apple.bounding_box(), cid_button.bounding_box()
        assert abs(a["height"] - g["height"]) <= 1, (a, g)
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
    calendar_apple = calendar_box.get_by_role("link", name="🍎 Subscribe in Apple Calendar iPhone · Mac")
    expect(calendar_apple).to_have_attribute("href", re.compile(r"^webcal://"))
    _expect_one_line(calendar_apple, name)
    _expect_apple_sublabel_readable(calendar_apple, f"{name} Calendar tab")
    if _is_phone(name):
        # The Calendar tab's subscribe box also shows the phone steps with a copy button
        box = page.locator(".sub").filter(has_text="Get these deals").first
        _expect_google_phone_steps(box.locator(".gdet"))
        expect(box.locator("code", has_text="calendar.google.com").locator("visible=true")).to_have_count(0)


def test_ics_download_works_and_hides_user_folders(page_on, app_url):
    name, page = page_on
    sign_up(page, f"E2E Download {name}")
    add_first_picks(page, 1)
    page.get_by_role("tab", name="Calendar").click()
    page.get_by_text("One-time download instead (.ics file)").click()
    link = page.locator("a[data-testid=download-link]").first
    expect(link).to_be_visible(timeout=30_000)
    href = link.get_attribute("href")
    assert href.endswith("/calendeal.ics") and "/data/" not in href and "users" not in href  # temp copy, no user folder
    body = page.request.get(href if href.startswith("http") else app_url + href).text()
    assert body.startswith("BEGIN:VCALENDAR") and "BEGIN:VEVENT" in body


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


def test_subscribe_buttons_fit_at_375px(browser, app_url, playwright):
    """Review of calendar-linking-3: at 375px the Apple labels stay on one line and the Google toggle
    matches the Apple button, on This week and on the Calendar tab."""
    spec = {**playwright.devices["iPhone 15"], "viewport": {"width": 375, "height": 812}}
    context = browser.new_context(**spec)
    try:
        page = context.new_page()
        page.goto(app_url)
        page.get_by_role("tab", name="Start").wait_for()
        wait_for_app_css(page)
        sign_up(page, "E2E 375 Subscribe")
        card = page.locator(".sub.step")
        apple = card.get_by_role("link", name="🍎 Apple Calendar iPhone · Mac")
        _expect_one_line(apple, "375px This week")
        _expect_apple_sublabel_readable(apple, "375px This week")
        _expect_apple_and_google_match(apple, card.locator(".gdet summary"))
        page.get_by_role("tab", name="Calendar").click()
        box = page.locator(".sub").filter(has_text="Get these deals").first
        apple = box.get_by_role("link", name="🍎 Subscribe in Apple Calendar iPhone · Mac")
        _expect_one_line(apple, "375px Calendar tab")
        _expect_apple_sublabel_readable(apple, "375px Calendar tab")
        _expect_apple_and_google_match(apple, box.locator(".gdet summary"))
    finally:
        context.close()
