"""Today → Diary, a long period: the newest month first and "Load more" for the month before,
by keyboard, without a jump, said to a screen reader; synthetic data."""

from datetime import timedelta

import pytest
from browser_helpers import (
    axe_script,
    describe_violations,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
)
from test_chat import DAY, NOW
from test_chat_functions import freeze

from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal

pytestmark = pytest.mark.integration
ENTRIES = ".diary-history > li"
DRAWN = "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
BOX = "[data-diary-say] [data-say-box]"
CARD = "[data-diary-say] [data-say-card]"
MORE = "[data-diary-more] button"
SHOWN = "[data-diary-shown]"


@pytest.fixture
def diary_page(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    # A note every other day for two months, then nothing until one of long before.
    for back in [*range(0, 60, 2), 300]:
        day = DAY - timedelta(days=back)
        journal.add_note(runtime.engine, text=f"Made-up note {back}.", start=day)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 320, "height": 700}, color_scheme="dark")
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        page.base = base
        try:
            yield page
        finally:
            browser.close()


def opened(page, address):
    page.goto(f"{page.base}/{address}")
    page.wait_for_function(DRAWN)
    page.locator(ENTRIES).first.wait_for()


def more_than(page, n):
    page.wait_for_function(f"(n) => document.querySelectorAll('{ENTRIES}').length > n", arg=n)


def test_load_more_adds_the_month_before(diary_page):
    page = diary_page
    opened(page, "#/diary")  # a month: as it always was
    assert not page.locator(MORE).is_visible() and page.locator(SHOWN).inner_text() == ""

    opened(page, "#/diary?period=all")
    first = page.locator(ENTRIES).count()
    assert 14 <= first <= 16
    assert page.locator(SHOWN).inner_text().startswith("Getoond vanaf ")
    button = page.get_by_role("button", name="Meer laden")
    button.focus()
    layout_settled(page, 320)
    violations = run_axe(page)
    assert violations == [], describe_violations(violations)
    y = page.evaluate("() => window.scrollY")
    assert y > 0
    page.keyboard.press("Enter")
    more_than(page, first)
    second = page.locator(ENTRIES).count()
    assert page.evaluate("() => window.scrollY") == y
    assert page.locator(SHOWN).get_attribute("role") == "status"
    said = page.locator(SHOWN).inner_text()
    assert said.startswith(f"{second - first} dagen toegevoegd. Getoond vanaf ")
    focused = (
        "(n) => document.activeElement === document.querySelectorAll('.diary-history > li')[n]"
    )
    assert page.evaluate(focused, first)
    layout_settled(page, 320)

    # Deleting a note leaves the loaded months.
    remove = page.locator("[data-delete-note]").nth(1)
    remove.click()
    remove.click()
    page.locator(".flash .notice").wait_for()
    assert page.locator(ENTRIES).count() == second - 1

    # So does a new one.
    page.locator("#diary-text").fill("Another made-up note")
    page.get_by_role("button", name="Toevoegen", exact=True).click()
    page.locator(f"{CARD} button[type=submit]").click()
    more_than(page, second - 1)
    assert page.locator(ENTRIES).count() == second

    # And so does a reload, which puts you back where you were.
    # (the made-up clock hides how the page was loaded, so the test says it)
    page.add_init_script("performance.getEntriesByType = () => [{ type: 'reload' }]")
    page.reload()
    page.wait_for_function(DRAWN)
    more_than(page, first)
    assert page.locator(ENTRIES).count() == second

    # The next months are empty: one press reaches the note of long before, the last one.
    page.get_by_role("button", name="Meer laden").click()
    more_than(page, second)
    said = "() => document.querySelector('[data-diary-shown]').textContent"
    while "toegevoegd" not in page.evaluate(said):
        page.wait_for_timeout(50)
    rest = page.locator(ENTRIES).count()
    if page.locator(MORE).is_visible():
        page.get_by_role("button", name="Meer laden").click()
        more_than(page, rest)
    page.locator("[data-diary-more]").wait_for(state="hidden")
    assert page.locator(ENTRIES).last.inner_text().find("Made-up note 300.") >= 0
    assert page.locator(SHOWN).inner_text() == "1 dag toegevoegd. De hele periode staat er nu."
    assert page.evaluate("() => document.activeElement?.closest('.diary-history') !== null")
