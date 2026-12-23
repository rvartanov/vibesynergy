"""The plan form's choices in the browser (#339, #433).

Choosing a triathlon as the main race leaves no sport to choose (the race decides it) and
greys the methods that do not fit, with the reason on the option; "no race" asks for the
sports to stay fit in. One open group at a time, axe clean, nothing sideways. Coming back
(#340): a page the browser threw away returns with the open group, the scroll position and the
unsaved choices and text, without asking; opened anew it asks first (the kept input goes when
the plan is made: tests/test_plan_chat_browser.py). A throwaway portal with synthetic data."""

import json

import pytest
from browser_helpers import axe_script, open_plan_group, portal_server, require_browser, run_axe
from test_replan_task import _next_monday, _season, _today
from tests_helpers import add_race

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

# Stands in for Chrome's document.wasDiscarded on the next load only (a test cannot make the
# browser discard a tab).
DISCARDED = """
try {
  if (sessionStorage.getItem('test-discarded')) {
    sessionStorage.removeItem('test-discarded');
    Object.defineProperty(Document.prototype, 'wasDiscarded', { get: () => true });
  }
} catch {}
"""
SAT = "[data-fn-field='days'] [data-chip-value='5']"
TESTS = "[data-plan-detail='tests'] [name='tests']"
TEXT = "[data-fn-text]"
KEY = "vs:draft:local:plan-form"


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


def _open_groups(page) -> list[str]:
    return page.evaluate(
        "() => [...document.querySelectorAll('[data-plan-request] details.fn-group[open]')]"
        ".map(d => d.dataset.fnGroup || d.dataset.planDetail)"
    )


def _load(page, base) -> None:
    page.goto(f"{base}/#/planning/builder")
    page.locator("[data-plan-details]").wait_for(timeout=20000)


def test_coming_back_keeps_the_open_group_the_scroll_and_the_input(runtime):
    """#340: the phone threw the page away while you were in another app; the next load of
    the same page puts back the open group, where you scrolled and what you chose and typed,
    without asking. Opening the page again asks first."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 700})
        # The release news card is put above the page when its request returns, which can be
        # after the scroll below and pushes the page down by its height. This test is about
        # the form coming back, so it gets no news.
        context.route(
            "**/api/releases/news*",
            lambda route: route.fulfill(json={"ok": True, "data": None}),
        )
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        _load(page, base)
        was = page.locator(SAT).get_attribute("aria-pressed")
        open_plan_group(page, "time")
        # A group that opens scrolls itself into view one frame later (accordion.js): let
        # that frame pass, or it can move the page after the scroll below.
        page.evaluate(
            "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
        )
        page.locator(SAT).click()
        flipped = "false" if was == "true" else "true"
        assert page.locator(SAT).get_attribute("aria-pressed") == flipped
        open_plan_group(page, "tests")
        page.locator(TESTS).evaluate("el => el.click()")
        ticked = page.locator(TESTS).is_checked()
        page.locator(TEXT).fill("No pool on Fridays")
        open_plan_group(page, "time")
        # Everything the page loads is in (the release news above it and the rows below the
        # form come a moment later), so nothing moves the page after the scroll below.
        page.wait_for_load_state("networkidle")
        page.wait_for_function(
            "() => { window.scrollTo(0, 300); return Math.abs(window.scrollY - 300) < 2; }"
        )

        # Another app, and the browser drops the page; coming back loads it anew. Chrome
        # says so with document.wasDiscarded, which a test can only stand in for.
        page.add_init_script(DISCARDED)
        page.evaluate("sessionStorage.setItem('test-discarded', '1')")
        page.goto("about:blank")
        _load(page, base)
        page.wait_for_function(
            f"() => document.querySelector(\"{SAT}\")?.ariaPressed === '{flipped}'",
            timeout=5000,
        )
        # The place is put back once the page is drawn, a moment after the input.
        page.wait_for_function(
            "() => document.querySelector(\"[data-fn-group='time']\")?.open", timeout=10000
        )
        assert _open_groups(page) == ["time"], _open_groups(page)
        page.wait_for_function("() => Math.abs(window.scrollY - 300) < 40", timeout=10000)
        assert page.locator(TESTS).is_checked() == ticked
        assert page.locator(TEXT).input_value() == "No pool on Fridays"
        assert not page.locator("[data-unsaved-restore]").count()

        # Opening the page again without a discard asks first; the group you opened last is
        # open on every visit (#960).
        page.goto("about:blank")
        _load(page, base)
        prompt = page.locator("[data-unsaved-restore='plan-form']")
        prompt.wait_for(timeout=5000)
        assert _open_groups(page) == ["time"], _open_groups(page)
        assert page.locator(SAT).get_attribute("aria-pressed") == was
        prompt.locator("[data-unsaved-yes]").click()
        page.wait_for_function(
            f"() => document.querySelector(\"{SAT}\")?.ariaPressed === '{flipped}'",
            timeout=5000,
        )
        assert page.locator(TEXT).input_value() == "No pool on Fridays"
        assert page.locator(TESTS).is_checked() == ticked
        assert not page.locator("[data-unsaved-restore]").count()

        # Typing in a field never draws it again under you: the restore leaves it be.
        page.locator(TEXT).focus()
        page.keyboard.type(" and no hills")
        assert page.locator(TEXT).input_value() == "No pool on Fridays and no hills"
        kept = page.evaluate(f"JSON.parse(sessionStorage.getItem('{KEY}')).value.answers.request")
        assert kept == "No pool on Fridays and no hills"
        assert not errors, errors
        context.close()
        browser.close()
