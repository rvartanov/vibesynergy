"""Unsaved input survives the automatic refresh (#266), by keyboard only. The page clock runs ahead
past the refresh interval: an untouched Races page refreshes, but an open item sheet (#424 phase
b) with input stays as it is. After a reload it offers the input back ("You had unsaved changes,
restore them?" in Dutch); Terugzetten opens the sheet with it, ✕ then "Sluiten zonder opslaan"
drops it. Axe clean with the prompt shown. (The plan builder's own form with Save, which did the
same, is gone: the one plan form (#433) has no Save to forget.) A throwaway portal with
synthetic data."""

import json
import re

import pytest
from browser_helpers import (
    axe_script,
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
SHEET = "dialog.item-sheet[open]"
NAME = "() => document.activeElement?.name === 'name' && !!document.activeElement.closest('dialog')"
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

        # An untouched Races page refreshes by itself: the clock trick works.
        page.goto(f"{base}/#/planning/events")
        add = page.locator("[data-race-new]")
        add.wait_for()
        page.evaluate(MARK)
        _tick(page)
        page.wait_for_function(UNMARKED, timeout=15000)

        # Refresh by hand: "Bijgewerkt hh:mm · Vernieuwen" under the header draws the page
        # again; focus comes back to the button and the status says Bijgewerkt.
        stamp = page.locator("[data-page-refresh-time]")
        assert re.fullmatch(r"Bijgewerkt \d{1,2}:\d{2}", stamp.inner_text()), stamp.inner_text()
        now = page.locator("[data-page-refresh-now]")
        assert now.get_attribute("aria-label") == "Deze pagina vernieuwen"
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

        # The item sheet, opened and typed in, with focus on Save: no refresh.
        add = page.locator("[data-race-new]")
        add.wait_for()
        add.focus()
        page.keyboard.press("Enter")
        page.wait_for_function(NAME)
        page.keyboard.type("Synthetic Trail")
        page.locator(f"{SHEET} button[type=submit]").focus()
        page.evaluate(MARK)
        _tick(page)
        assert page.evaluate(MARKED), "the races page refreshed under an open item sheet"
        assert page.locator(f"{SHEET} input[name=name]").input_value() == "Synthetic Trail"
        assert _kept(page, "item-sheet")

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
        assert page.locator(f"{SHEET} input[name=name]").input_value() == "Synthetic Trail"
        # Toch vernieuwen: the page is drawn again and offers the input back at once.
        page.keyboard.press("Enter")
        ask.wait_for()
        page.keyboard.press("Shift+Tab")
        assert page.evaluate("() => document.activeElement?.hasAttribute('data-page-refresh-yes')")
        page.keyboard.press("Enter")
        page.wait_for_function(UNMARKED, timeout=15000)
        page.locator("[data-unsaved-restore='item-sheet']").wait_for()
        assert not page.locator(SHEET).count()

        # A reload offers it back; Terugzetten puts it in the form.
        page.reload()
        prompt = page.locator("[data-unsaved-restore='item-sheet']")
        prompt.wait_for()
        assert PROMPT in prompt.inner_text()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert tab_until(
            page,
            "() => document.activeElement?.closest(\"[data-unsaved-restore='item-sheet']\")"
            " && document.activeElement.hasAttribute('data-unsaved-yes')",
            steps=200,
        ), "Terugzetten is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function(NAME)
        assert page.locator(f"{SHEET} input[name=name]").input_value() == "Synthetic Trail"
        assert not prompt.count()

        # ✕ asks first; "Sluiten zonder opslaan" drops it: no prompt after the next reload.
        page.locator(f"{SHEET} [data-item-close]").focus()
        page.keyboard.press("Enter")
        leave = page.locator(f"{SHEET} [data-item-leave]")
        leave.wait_for()
        assert page.evaluate("() => document.activeElement?.hasAttribute('data-item-leave-no')")
        page.keyboard.press("Shift+Tab")
        assert page.evaluate("() => document.activeElement?.hasAttribute('data-item-leave-yes')")
        page.keyboard.press("Enter")
        page.wait_for_selector(SHEET, state="detached")
        assert not _kept(page, "item-sheet")
        page.reload()
        page.locator("[data-race-new]").wait_for()
        assert not page.locator("[data-unsaved-restore]").count()
        assert not errors, errors
        context.close()
        browser.close()
