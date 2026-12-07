"""The plan form's choices in the browser (#339, #433).

Choosing a triathlon as the main race leaves no sport to choose (the race decides it) and
greys the methods that do not fit, with the reason on the option; "no race" asks for the
sports to stay fit in. One open group at a time, axe clean, nothing sideways. (#340, the
unsaved input that came back after the browser threw a page away, belonged to the former
settings form with its Save button; the one plan form has neither.) A throwaway portal with
synthetic data."""

import json

import pytest
from browser_helpers import axe_script, open_plan_group, portal_server, require_browser, run_axe
from test_replan_task import _next_monday, _season, _today
from tests_helpers import add_race

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration


def test_the_main_race_sets_the_sport_and_no_race_asks_for_sports(runtime):
    chrome = require_browser()
    from datetime import timedelta

    from playwright.sync_api import sync_playwright

    _season(runtime)
    day = _next_monday(_today(runtime)) + timedelta(weeks=20, days=6)
    add_race(runtime.engine, "Lakeside triathlon", day, "A", sport="triathlon", id="tri-a")
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        sports = page.locator("[data-fn-field='sports']")

        # The triathlon as main race: the race decides the sport, so none is asked.
        open_plan_group(page, "goal")
        page.locator("[data-fn-field='goal'] [data-chip-value='tri-a']").click()
        page.wait_for_function(
            "() => document.querySelector(\"[data-fn-field='sports']\")?.hidden", timeout=5000
        )
        assert sports.is_hidden()
        open_plan_group(page, "method")
        pressed = page.locator("[data-fn-field='method'] [aria-pressed='true']")
        assert pressed.count() <= 1
        assert page.locator("[data-fn-field='method'] [data-chip-value]").count() > 1
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)

        # No race: the sports to stay fit in are asked.
        open_plan_group(page, "goal")
        page.locator("[data-fn-field='goal'] [data-chip-value='none']").click()
        page.wait_for_function(
            "() => !document.querySelector(\"[data-fn-field='sports']\")?.hidden", timeout=5000
        )
        open_plan_group(page, "sports")
        assert sports.is_visible()
        assert page.locator("details.fn-group[open]").count() == 1  # one open at a time
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        assert not errors, errors
        context.close()
        browser.close()
