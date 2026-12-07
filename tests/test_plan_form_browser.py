"""The plan form at 390 px (#417): one form, the choices in closed groups, one open at a
time, the free text below them. Choosing a triathlon greys the methods not made for it, with
the reason in a line the chip is described by (not colour alone), and a greyed chip never
turns on. The option state comes from the server after every choice; while it refreshes the
text typed in the bottom field and its focus stay. A choice cleared because an earlier one
changed gets a notice that stays until it is closed. Nothing sideways; axe finds nothing.

A throwaway portal with synthetic data in Chrome's phone emulation; nothing leaves the test.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from test_chat_functions import DAY, freeze
from test_plan_methods import _method_kb, _workout_kb
from tests_helpers import add_race

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}
KEY = "sk-ant-api03-SYNTHETIC-plan-form-browser-key"
SIDEWAYS = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
# Every call for the option state waits a moment, so typing goes on while it refreshes.
SLOW_FIT = """() => {
  const plain = window.fetch;
  window.fetch = (url, options) => String(url).includes('/fit')
    ? new Promise((done) => setTimeout(done, 800)).then(() => plain(url, options))
    : plain(url, options);
}"""


def test_a_triathlon_greys_the_methods_not_made_for_it_and_the_text_stays(
    runtime, monkeypatch
) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = runtime
    freeze(monkeypatch)
    _workout_kb(rt)
    _method_kb(rt)
    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    tri = add_race(rt.engine, "Example lake tri", DAY + timedelta(weeks=20), "A", sport="triathlon")
    run = add_race(rt.engine, "Example city run", DAY + timedelta(weeks=12), "B", sport="run")
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(
            viewport=PHONE, is_mobile=True, has_touch=True, reduced_motion="reduce"
        )
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder")
        form = page.locator("[data-plan-request]")
        form.locator("[data-fn-send]").wait_for(timeout=20000)
        assert page.evaluate(SIDEWAYS) <= 0

        # The triathlon as the goal: the methods not made for it turn grey at once.
        form.locator(f'[data-fn-field="goal"] [data-chip-value="{tri}"]').click()
        hansons = form.locator('[data-fn-field="method"] [data-chip-value="hansons"]')
        page.wait_for_function(
            """() => document.querySelector('[data-plan-request] [data-fn-field="method"]'
              + ' [data-chip-value="hansons"]')?.getAttribute('aria-disabled') === 'true'""",
            timeout=10000,
        )
        form.locator('details[data-fn-group="method"] > summary').click()
        assert form.locator("details[data-fn-group][open]").count() == 1  # one open at a time
        assert hansons.is_visible()  # greyed, not hidden
        why = hansons.get_attribute("aria-describedby")
        assert "Niet gemaakt voor een triatlon" in page.locator(f"#{why}").inner_text()
        assert page.locator(f"#{why}").is_visible()  # the reason is visible text too
        friel = form.locator('[data-fn-field="method"] [data-chip-value="friel"]')
        assert friel.get_attribute("aria-disabled") is None  # made for a triathlon: open
        hansons.click(force=True)  # Playwright waits for an enabled one otherwise
        assert hansons.get_attribute("aria-pressed") == "false"  # never turns on
        assert "Niet gemaakt voor een triatlon" in form.locator("[data-fn-status]").inner_text()
        # Keyboard: the greyed chip is reached by Tab, so its reason is heard.
        hansons.focus()
        assert page.evaluate("() => document.activeElement.dataset.chipValue") == "hansons"
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []

        # The bottom field: typing goes on while the option state refreshes.
        box = form.locator("[data-fn-text]")
        box.fill("Op vrijdag kan ik niet zwemmen")
        page.evaluate(SLOW_FIT)
        form.locator('details[data-fn-group="time"] > summary').click()
        with page.expect_response(lambda r: "/fit" in r.url):
            form.locator('[data-fn-field="hours"] [data-chip-value="8"]').click()
            box.focus()
            box.press_sequentially(", dinsdag de gym")
        page.wait_for_timeout(300)
        assert box.input_value() == "Op vrijdag kan ik niet zwemmen, dinsdag de gym"
        assert page.evaluate("() => document.activeElement.matches('[data-fn-text]')")
        summary = form.locator('details[data-fn-group="time"] [data-fn-group-summary]')
        summary.filter(has_text="6\u20138").wait_for(timeout=10000)  # after the slow answer
        assert run_axe(page) == []

        # A choice that no longer fits is cleared with a notice in a polite live region; it
        # stays through the next choice until it is closed.
        form.locator('details[data-fn-group="method"] > summary').click()
        form.locator('[data-fn-field="method"] [data-chip-value="css"]').click()
        form.locator('details[data-fn-group="goal"] > summary').click()
        with page.expect_response(lambda r: "/fit" in r.url):
            form.locator(f'[data-fn-field="goal"] [data-chip-value="{run}"]').click()
        notice = form.locator("[data-fn-notice]")
        notice.filter(has_text="past niet meer").wait_for(timeout=10000)
        assert notice.get_attribute("role") == "status"
        close = form.locator("[data-fn-notice-close]")
        assert close.is_visible()
        form.locator('details[data-fn-group="time"] > summary').click()
        with page.expect_response(lambda r: "/fit" in r.url):
            form.locator('[data-fn-field="hours"] [data-chip-value="8"]').click()
        page.wait_for_timeout(300)
        assert "past niet meer" in notice.inner_text()  # not wiped by a choice that clears nothing
        assert run_axe(page) == []
        close.click()
        assert notice.inner_text() == "" and not close.is_visible()
        assert page.evaluate(SIDEWAYS) <= 0
        assert not errors, errors
        browser.close()
