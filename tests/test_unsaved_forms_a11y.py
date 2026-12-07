"""Unsaved input survives the automatic refresh (#266), by keyboard only. The page clock runs
ahead past the refresh interval: an untouched Planning page refreshes, but an open race form
with input and a filled-in plan builder (focus on a button, not in a field) stay as they are.
After a reload both offer the input back ("You had unsaved changes, restore them?" in
Dutch); Terugzetten puts it back, Annuleren and Opslaan als concept drop it. Axe clean with
the prompt shown. A throwaway portal with synthetic data."""

import json
import re

import pytest
from browser_helpers import (
    axe_script,
    open_section,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_replan_task import _season

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

PROMPT = "Je had niet-opgeslagen wijzigingen \u2013 terugzetten?"
MARK = "() => document.querySelector('#view').firstElementChild.dataset.unsavedTest = '1'"
MARKED = "() => document.querySelector('#view').firstElementChild?.dataset.unsavedTest === '1'"
UNMARKED = "() => document.querySelector('#view').firstElementChild?.dataset.unsavedTest !== '1'"


def _tick(page) -> None:
    """Run the page clock past the refresh interval, then let the refresh finish."""
    page.clock.fast_forward("06:00")
    page.wait_for_timeout(1500)


def _kept(page, key: str):
    return page.evaluate("k => sessionStorage.getItem('vibesynergy-unsaved:' + k)", key)


def test_unsaved_input_survives_refresh_and_reload(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl", "refresh_min": 5})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.clock.install()

        # An untouched Season page refreshes by itself: the clock trick works.
        page.goto(f"{base}/#/planning/season")
        add = page.locator("[data-race-add]")
        add.wait_for()
        page.evaluate(MARK)
        _tick(page)
        page.wait_for_function(UNMARKED, timeout=15000)

        # Refresh by hand: "Bijgewerkt hh:mm · Vernieuwen" under the header draws the page
        # again; focus comes back to the button and the status says Bijgewerkt.
        stamp = page.locator("[data-page-refresh-time]")
        assert re.fullmatch(r"Bijgewerkt \d{1,2}:\d{2}", stamp.inner_text()), stamp.inner_text()
        now = page.locator("[data-page-refresh-now]")
        assert now.inner_text() == "Vernieuwen"
        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-page-refresh-now')", steps=40
        ), "Vernieuwen is not reached by Tab"
        page.evaluate(MARK)
        page.keyboard.press("Enter")
        page.wait_for_function(UNMARKED, timeout=15000)
        page.wait_for_function(
            "() => document.activeElement?.hasAttribute('data-page-refresh-now')"
            " && document.querySelector('[data-page-refresh-status]').textContent === 'Bijgewerkt'"
        )
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)

        # The race form, opened and typed in, with focus on Save: no refresh.
        add = page.locator("[data-race-add]")
        add.wait_for()
        add.focus()
        page.keyboard.press("Enter")
        page.wait_for_function("() => document.activeElement?.id === 'race-name'")
        page.keyboard.type("Synthetic Trail")
        page.locator("form[data-race-form] button[type=submit]").focus()
        page.evaluate(MARK)
        _tick(page)
        assert page.evaluate(MARKED), "the season page refreshed over an open race form"
        assert page.locator("#race-name").input_value() == "Synthetic Trail"
        assert _kept(page, "race-event")

        # Vernieuwen asks first while the form has input; Annuleren (Escape) keeps it all.
        now.focus()
        page.keyboard.press("Enter")
        ask = page.locator("[data-page-refresh-ask]")
        ask.wait_for()
        assert "Je hebt niet-opgeslagen wijzigingen. Toch vernieuwen?" in ask.inner_text()
        assert page.evaluate("() => document.activeElement?.hasAttribute('data-page-refresh-no')")
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        page.keyboard.press("Escape")
        assert ask.is_hidden()
        assert page.evaluate("() => document.activeElement?.hasAttribute('data-page-refresh-now')")
        assert page.evaluate(MARKED)
        assert page.locator("#race-name").input_value() == "Synthetic Trail"
        # Toch vernieuwen: the page is drawn again and offers the input back at once.
        page.keyboard.press("Enter")
        ask.wait_for()
        page.keyboard.press("Shift+Tab")
        assert page.evaluate("() => document.activeElement?.hasAttribute('data-page-refresh-yes')")
        page.keyboard.press("Enter")
        page.wait_for_function(UNMARKED, timeout=15000)
        page.locator("[data-unsaved-restore='race-event']").wait_for()
        assert not page.locator("form[data-race-form]").count()

        # A reload offers it back; Terugzetten puts it in the form.
        page.reload()
        prompt = page.locator("[data-unsaved-restore='race-event']")
        prompt.wait_for()
        assert PROMPT in prompt.inner_text()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert tab_until(
            page,
            "() => document.activeElement?.closest(\"[data-unsaved-restore='race-event']\")"
            " && document.activeElement.hasAttribute('data-unsaved-yes')",
            steps=200,
        ), "Terugzetten is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function("() => document.activeElement?.id === 'race-name'")
        assert page.locator("#race-name").input_value() == "Synthetic Trail"
        assert not prompt.count()

        # Annuleren drops it: no prompt after the next reload.
        page.locator("[data-race-cancel]").focus()
        page.keyboard.press("Enter")
        assert not _kept(page, "race-event")
        page.reload()
        page.locator("[data-race-add]").wait_for()
        assert not page.locator("[data-unsaved-restore]").count()

        # The plan builder: hours changed, focus on Save, the clock past the interval.
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-builder]").wait_for()
        open_section(page, "hours")  # the builder's sections are closed rows (#270)
        hours = page.locator("[name=hours_max]")
        hours.wait_for()
        assert hours.input_value() != "17"
        hours.focus()
        page.keyboard.press("Control+A")
        page.keyboard.type("17")
        page.keyboard.press("Tab")
        page.locator("[data-builder-save]").focus()
        page.evaluate(MARK)
        _tick(page)
        page.clock.fast_forward("24:00:00")  # past midnight too
        page.wait_for_timeout(1500)
        assert page.evaluate(MARKED), "the builder was drawn again over unsaved input"
        assert hours.input_value() == "17"

        # A reload offers it back, by keyboard; axe clean with the prompt.
        page.reload()
        prompt = page.locator("[data-unsaved-restore='plan-builder']")
        prompt.wait_for()
        assert PROMPT in prompt.inner_text()
        assert page.locator("[name=hours_max]").input_value() != "17"
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-unsaved-yes')", steps=200
        ), "Terugzetten is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function("() => document.activeElement?.closest('[data-builder]')")
        assert page.locator("[name=hours_max]").input_value() == "17"
        assert "staan er weer" in page.locator("[data-builder-status]").inner_text()

        # Opslaan als concept drops what was kept.
        page.locator("[data-builder-save]").focus()
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.activeElement?.id === 'plan-preview-title'", timeout=20000
        )
        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-preview-draft')", steps=10
        )
        page.keyboard.press("Enter")
        page.get_by_text("Opgeslagen als concept").wait_for()
        assert not _kept(page, "plan-builder")
        page.reload()
        page.locator("[data-builder]").wait_for()
        assert not page.locator("[data-unsaved-restore]").count()
        assert not errors, errors
        context.close()
        browser.close()
