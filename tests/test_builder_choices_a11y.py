"""The plan builder's choices in the browser (#339) and coming back to it (#340).

#339: choosing a triathlon as the main race makes the sport triathlon (the only sport left
to choose) and the method one that fits, with one line that says why; "Geen wedstrijd"
without a method that works without a race leaves no method, says so, and Save refuses it.
#340: a page the browser threw away comes back with the open section, the scroll position
and the unsaved input. A throwaway portal with synthetic data."""

import json

import pytest
from browser_helpers import axe_script, open_section, portal_server, require_browser, run_axe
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


def _status(page) -> str:
    return page.locator("[data-builder-status]").inner_text()


def test_the_main_race_sets_the_sport_and_no_race_has_no_method_yet(runtime):
    chrome = require_browser()
    from datetime import timedelta

    from playwright.sync_api import sync_playwright

    _season(runtime)
    day = _next_monday(_today(runtime)) + timedelta(weeks=20, days=6)
    add_race(runtime.engine, "Lakeside triathlon", day, "A", sport="triathlon", id="tri-a")
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    before = prefs.load(runtime.settings.data_dir)["plan_builder"]
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-builder]").wait_for()

        # The triathlon as main race: the sport follows, with the reason.
        page.locator("[name=goal]").select_option("tri-a")
        page.wait_for_function(
            "() => document.querySelector('[name=sport]')?.value === 'triathlon'", timeout=5000
        )
        sports = page.locator("[name=sport] option").evaluate_all("os => os.map(o => o.value)")
        assert sports == ["triathlon"], sports
        assert "volgt je hoofdwedstrijd" in _status(page), _status(page)
        assert (
            "Je hoofdwedstrijd bepaalt de sport."
            in page.locator("[data-section='goal']").inner_text()
        )
        open_section(page, "method")
        method = page.locator("[name=method]")
        assert method.is_enabled()
        offered = page.locator("[name=method] option").evaluate_all("os => os.map(o => o.value)")
        assert "hansons" not in offered and method.input_value() in offered, offered
        # The three ticks are always there next to the method (#339).
        for name in ("strength", "mobility_on", "core_on"):
            assert page.locator(f"[data-section='method'] [name={name}]").count(), name
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)

        # A new main race: a whole-word triathlon name preselects the sport, any other name
        # only suggests one, without blocking (#339).
        open_section(page, "goal")
        page.locator("[name=goal]").select_option("new")
        page.locator("[name=new_name]").wait_for()
        page.locator("[name=sport]").select_option("run")
        page.locator("[name=new_name]").fill("Halve triathlon Lakeside")
        page.locator("[name=new_name]").dispatch_event("change")
        page.wait_for_function(
            "() => document.querySelector('[name=sport]')?.value === 'triathlon'", timeout=5000
        )
        assert "de naam van je hoofdwedstrijd" in _status(page), _status(page)
        page.locator("[name=new_name]").fill("Rondje Pride Run")
        page.locator("[name=new_name]").dispatch_event("change")
        page.locator("[data-name-hint]").wait_for(timeout=5000)
        assert "hardlopen" in page.locator("[data-name-hint]").inner_text().lower()
        sports = page.locator("[name=sport] option").evaluate_all("os => os.map(o => o.value)")
        assert len(sports) > 1, sports  # a name never restricts the sport

        # No race: without a method that works without one in this KB, the builder says so
        # and Save refuses (the seed's stay-fit method is not loaded here).
        open_section(page, "goal")
        page.locator("[name=goal]").select_option("none")
        page.wait_for_function(
            "() => document.querySelector('[name=method]')?.disabled", timeout=5000
        )
        assert "werkt zonder wedstrijd" in (page.locator("[data-no-method]").text_content() or "")
        page.locator("[data-builder-save]").click()
        page.wait_for_function(
            "() => document.querySelector('[data-builder-status]')"
            "?.textContent.includes('werkt zonder wedstrijd')",
            timeout=5000,
        )
        assert not page.locator("dialog.plan-preview-dialog[open]").count()
        assert prefs.load(runtime.settings.data_dir)["plan_builder"] == before
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        assert not errors, errors
        context.close()
        browser.close()


def test_coming_back_keeps_the_open_section_the_scroll_and_the_input(runtime):
    """#340: the phone threw the page away while you were in another app; the next load of
    the same page puts back the open section, where you scrolled and what you typed,
    without asking."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 700})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-builder]").wait_for()
        open_section(page, "hours")
        # A section that opens scrolls itself into view one frame later (accordion.js):
        # let that frame pass, or it can move the page after the scroll below.
        page.evaluate(
            "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
        )
        page.locator("[data-chips='training_days'] [data-chip-value='5']").click()
        assert "Nog niet opgeslagen" in _status(page)
        # Scroll until it holds: the page may still be growing under the first attempt, and
        # the browser stops a scroll at the end of the page.
        page.wait_for_function(
            "() => { window.scrollTo(0, 300); return Math.abs(window.scrollY - 300) < 2; }"
        )

        # Another app, and the browser drops the page; coming back loads it anew. Chrome
        # says so with document.wasDiscarded, which a test can only stand in for.
        page.add_init_script(DISCARDED)
        page.evaluate("sessionStorage.setItem('test-discarded', '1')")
        page.goto("about:blank")
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-builder]").wait_for()
        page.wait_for_function(
            "() => document.querySelector(\"[data-section='hours']\")?.open", timeout=5000
        )
        opened = page.evaluate(
            "() => [...document.querySelectorAll('details.builder-section[open]')]"
            ".map(d => d.dataset.section)"
        )
        assert opened == ["hours"], opened
        page.wait_for_function("() => Math.abs(window.scrollY - 300) < 40", timeout=5000)
        chip = page.locator("[data-chips='training_days'] [data-chip-value='5']")
        page.wait_for_function(
            "() => document.querySelector(\"[data-chips='training_days'] [data-chip-value='5']\")"
            "?.getAttribute('aria-pressed') === 'false'",
            timeout=5000,
        )
        assert chip.get_attribute("aria-pressed") == "false"
        assert not page.locator("[data-unsaved-restore]").count()

        # Opening the page again without a discard asks first, and the sections start
        # as drawn.
        page.locator("[data-chips='training_days'] [data-chip-value='3']").click()
        page.goto("about:blank")
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-unsaved-restore='plan-builder']").wait_for(timeout=5000)
        opened = page.evaluate(
            "() => [...document.querySelectorAll('details.builder-section[open]')]"
            ".map(d => d.dataset.section)"
        )
        assert opened == ["goal"], opened
        assert not errors, errors
        context.close()
        browser.close()


def test_input_kept_over_other_settings_or_from_before_339_asks_first(runtime):
    """#340: a discard brings input back without asking only when the saved settings are
    still the ones it was typed over; input kept before #339 (rest days) comes back as
    training days, after asking."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script(DISCARDED)
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-builder]").wait_for()
        open_section(page, "hours")
        page.locator("[data-chips='training_days'] [data-chip-value='5']").click()
        page.evaluate(
            """() => {
              const key = 'vibesynergy-unsaved:plan-builder';
              const kept = JSON.parse(sessionStorage.getItem(key));
              const { training_days, ...settings } = kept.value.settings;
              kept.value.settings = { ...settings, rest_days: [0, 5] };
              delete kept.value.base;  // kept before #339/#340
              sessionStorage.setItem(key, JSON.stringify(kept));
              sessionStorage.setItem('test-discarded', '1');
            }"""
        )
        page.goto("about:blank")
        page.goto(f"{base}/#/planning/builder/settings")
        prompt = page.locator("[data-unsaved-restore='plan-builder']")
        prompt.wait_for(timeout=5000)
        prompt.locator("[data-unsaved-yes]").click()
        days = page.evaluate(
            "() => [...document.querySelectorAll(\"[data-chips='training_days'] "
            "[aria-pressed='true']\")].map(b => b.dataset.chipValue)"
        )
        assert days == ["1", "2", "3", "4", "6"], days
        context.close()
        browser.close()
