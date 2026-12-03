from __future__ import annotations

from playwright.sync_api import Page, expect


def wait_for_app_css(page: Page) -> None:
    """Gradio injects our custom CSS with JS after the first render; layout checks must wait for it."""
    page.wait_for_function("""() => [...document.querySelectorAll('style')].some(s => s.textContent.includes('--blue'))
                               && document.fonts.status === 'loaded'""")


def sign_up(page: Page, name: str, categories: tuple[str, ...] = ("🍕 Food & restaurants",),
            interests: str = "pizza", auto: bool = False) -> None:
    """Fill the Start tab and save. Lands on This week with picks."""
    page.get_by_label("Your name").fill(name)
    for c in categories:
        page.get_by_label(c).check()
    page.get_by_label("Anything specific?").fill(interests)
    if auto:
        page.get_by_label("Add automatically").check()
    page.get_by_role("button", name="Save & find my deals").click()
    expect(page.get_by_role("tab", name="This week")).to_have_attribute("aria-selected", "true", timeout=60_000)
    expect(page.get_by_role("button", name="Add checked deals to my calendar")).to_be_visible(timeout=60_000)
    # The click chain ends by restoring the button label; wait for it so nothing still runs.
    # (it sits on the Start tab, hidden now, so include hidden elements)
    expect(page.get_by_role("button", name="Save & find my deals", include_hidden=True)).to_be_enabled(timeout=60_000)


def add_first_picks(page: Page, n: int = 2) -> None:
    group = page.locator("#pick-choices")
    boxes = group.get_by_role("checkbox")
    expect(boxes.first).to_be_checked()  # picks start selected ("tap to un-select")
    for i in range(boxes.count()):
        if i >= n:
            boxes.nth(i).uncheck()
    page.get_by_role("button", name="Add checked deals to my calendar").click()
    expect(page.get_by_text("Added", exact=False).first).to_be_visible(timeout=30_000)
