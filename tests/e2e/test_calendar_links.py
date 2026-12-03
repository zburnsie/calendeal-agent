"""Calendar linking on phones and computers (the bug: Google Calendar on a phone)."""
from __future__ import annotations

import re
import urllib.request

from playwright.sync_api import expect

from .helpers import add_first_picks, sign_up


def _is_phone(name: str) -> bool:
    return name != "Desktop Chrome"


def test_subscribe_card_fits_the_device(page_on):
    name, page = page_on
    sign_up(page, f"E2E {name}")
    card = page.locator(".sub.step")
    expect(card.get_by_role("link", name="Apple Calendar")).to_have_attribute("href", re.compile(r"^webcal://"))
    cid_button = card.get_by_role("link", name="Google Calendar", exact=True)
    phone_steps = card.locator(".gphone")
    if _is_phone(name):
        # The cid link is a dead end on phones (Android opens the app, which can't subscribe), so hide it
        expect(cid_button).to_be_hidden()
        expect(phone_steps).to_be_visible()
        expect(phone_steps.get_by_role("link", name=re.compile("Email the link"))).to_have_attribute(
            "href", re.compile(r"^mailto:\?"))
        expect(phone_steps).to_contain_text("settings/addbyurl")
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
    if _is_phone(name):
        # The Calendar tab's subscribe box also shows the phone steps with a copy button
        box = page.locator(".sub").filter(has_text="Get these deals").first
        expect(box.locator(".gphone")).to_be_visible()
        expect(box.get_by_role("button", name=re.compile("Copy my calendar link"))).to_be_visible()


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
