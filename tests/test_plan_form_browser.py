"""The plan form at 390 px (#417, #433): ONE form on Plan bouwen. The choices (goal, sports,
days and time, method) and the plan settings (tests and starting point, rhythm and taper,
preferences, other races; then a line linking to the events) are one accordion, one group
open at a time, each
prefilled from the saved settings with a one-line summary; then the free text and ONE primary
button. Opening the form announces nothing: a saved choice that no longer fits only shows
greyed with its reason on the option. After the athlete's own change one plain line by the
field says where a choice moved. The former settings address goes to the form. axe finds
nothing; nothing goes sideways.

A throwaway portal with synthetic data in Chrome's phone emulation; nothing leaves the test.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from browser_helpers import (
    axe_script,
    open_plan_group,
    portal_server,
    require_browser,
    run_axe,
)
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
GROUPS = "[data-plan-request] details.fn-group"


def _open(rt, monkeypatch, builder, *, coach=True):
    freeze(monkeypatch)
    _workout_kb(rt)
    _method_kb(rt)
    if coach:
        runner_settings.set_api_key(rt, KEY)
        runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "nl", "plan_builder": builder})


def _page(playwright, chrome):
    browser = playwright.chromium.launch(executable_path=chrome, headless=True)
    context = browser.new_context(
        viewport=PHONE, is_mobile=True, has_touch=True, reduced_motion="reduce"
    )
    context.add_init_script(axe_script())
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return browser, page, errors


def _summaries(page) -> dict[str, str]:
    return page.evaluate(
        """() => Object.fromEntries([...document.querySelectorAll(
          '[data-plan-request] details.fn-group')].map((d) => [
            d.dataset.fnGroup || d.dataset.planDetail,
            d.querySelector('summary [data-summary]').textContent.trim()]))"""
    )


def test_one_form_prefilled_from_the_saved_settings(runtime, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = runtime
    tri = add_race(
        rt.engine,
        "Example full tri",
        DAY + timedelta(weeks=40),
        "A",
        sport="triathlon",
        distance_m=226000.0,
    )
    _open(
        rt,
        monkeypatch,
        {
            "goal": {"race": tri},
            "sport": "triathlon",
            "distance": "full",
            "type": "road",
            "method": "friel",
            "hours_min": 6.0,
            "hours_max": 19.5,
            "training_days": list(range(7)),
            "strength": True,
            "rhythm": "2:1",
            "taper_weeks": 3,
            "fixed": [
                {
                    "day": 1,
                    "kind": "run",
                    "name": "Run group",
                    "minutes": 60,
                    "time": "evening",
                    "frequency": "weekly",
                    "load": "moderate",
                }
            ],
        },
    )
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        main = page.locator("main")
        # Exactly one form and one primary button; no settings link, no Save, no draft card.
        assert page.locator("[data-plan-request]").count() == 1
        assert main.locator(".btn.primary").count() == 1
        assert main.locator(".btn.primary").inner_text() == "Maak mijn schema"
        assert (
            page.locator("[data-builder], [data-builder-save], [data-builder-draft]").count() == 0
        )
        assert page.locator("[data-plan-settings-link]").count() == 0
        assert "Schema-instellingen" not in main.inner_text()
        # Every group, choices and settings, in one accordion in this order, each prefilled.
        found = _summaries(page)
        assert list(found) == [
            "goal",
            "sports",
            "time",
            "method",
            "tests",
            "rhythm",
            "prefs",
            "equipment",
            "races",
        ]
        assert "Example full tri" in found["goal"]
        assert "elke dag" in found["time"] and "meer dan 12" in found["time"]
        assert found["method"].startswith("Friel")
        assert "2:1" in found["rhythm"] and "afbouw 3 weken" in found["rhythm"]
        assert "Kracht" in found["sports"]
        # Fixed moments are repeating events since #424: one line links to them.
        line = page.locator("[data-plan-details] [data-builder-events]")
        assert "herhalende evenementen" in line.inner_text()
        assert line.locator('a[href="#/planning/events"]').count() == 1
        assert not any("AI-coach zoekt het uit" in v for v in found.values())
        assert page.locator(f"{GROUPS}[open]").count() == 1
        page.locator('details[data-plan-detail="prefs"] > summary').click()
        assert page.locator(f"{GROUPS}[open]").count() == 1  # one open at a time
        assert page.locator('details[data-plan-detail="prefs"]').get_attribute("open") is not None
        # The free text comes after every group, then the one button.
        order = page.evaluate(
            """() => {
              const all = [...document.querySelectorAll('[data-plan-request] details.fn-group,'
                + ' [data-plan-request] [data-fn-text], [data-plan-request] [data-fn-send]')];
              return all.map((x) => x.matches('[data-fn-text]') ? 'text'
                : x.matches('[data-fn-send]') ? 'send' : 'group');
            }"""
        )
        assert order[-2:] == ["text", "send"] and set(order[:-2]) == {"group"}
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []

        # The former settings address goes to the one form.
        page.goto(f"{base}/#/planning/builder/settings")
        page.wait_for_function("() => location.hash === '#/planning/builder'", timeout=10000)
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        assert page.locator("[data-plan-request]").count() == 1
        assert not errors, errors
        browser.close()


def test_strength_equipment_follows_the_strength_choice(runtime, monkeypatch) -> None:
    """What the strength exercises need is a group of its own under What you can use (#256):
    greyed with its reason without strength training, live once it is chosen."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = runtime
    _open(
        rt,
        monkeypatch,
        {
            "goal": {"none": True},
            "sport": "run",
            "distance": "half",
            "method": "friel",
            "hours_min": 4.0,
            "hours_max": 6.0,
            "strength": False,
            "equipment": {"off": ["barbell"]},
        },
    )
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        open_plan_group(page, "equipment")
        riding = page.locator("fieldset.equipment-ticks").filter(has_text="Vermogensmeter")
        assert riding.locator("legend").inner_text() == "Fietsen"
        assert riding.locator('input[value="power_meter"]').is_disabled()  # a running plan
        lifting = page.locator("fieldset.equipment-ticks").filter(has_text="Halterstang")
        assert lifting.locator("legend").inner_text() == "Kracht"
        assert lifting.locator('input[value="barbell"]').is_disabled()
        assert "zodra er kracht in je schema staat" in lifting.inner_text()
        assert not lifting.locator('input[value="barbell"]').is_checked()
        page.locator('[data-chips="req-extras"]').evaluate(
            "(x) => { x.closest('details').open = true; }"
        )
        page.locator('[data-chips="req-extras"] [data-chip-value="strength"]').click()
        open_plan_group(page, "equipment")
        assert lifting.locator('input[value="barbell"]').is_enabled()
        lifting.locator('input[value="pull_up_bar"]').uncheck()
        assert _summaries(page)["equipment"] == "2 niet beschikbaar"
        # The mobility and core exercises' own group, live once either of the two is chosen.
        light = page.locator("fieldset.equipment-ticks").filter(has_text="Weerstandsband")
        assert light.locator("legend").inner_text() == "Mobiliteit en core"
        assert light.locator('input[value="band"]').is_disabled()
        page.evaluate("document.activeElement.blur()")
        page.locator('[data-chips="req-extras"] [data-chip-value="core"]').evaluate(
            "(x) => x.click()"
        )
        light.locator('input[value="band"]:enabled').wait_for(state="attached")
        light.locator('input[value="foam_roller"]').uncheck()
        assert _summaries(page)["equipment"] == "3 niet beschikbaar"
        # What both need is ticked once: here only while the plan has no strength.
        chip = page.locator('[data-chips="req-extras"] [data-chip-value="strength"]')
        page.evaluate("document.activeElement.blur()")
        chip.evaluate("(x) => x.click()")
        light.locator('input[value="dumbbells"]:enabled').wait_for(state="attached")
        assert page.locator('input[name="equipment"][value="dumbbells"]').count() == 1
        chip.evaluate("(x) => x.click()")
        lifting.locator('input[value="dumbbells"]:enabled').wait_for(state="attached")
        assert light.locator('input[value="dumbbells"]').count() == 0
        dumbbells = lifting.locator('input[name="own_dumbbells"]')
        dumbbells.fill("4  7,5, 10")
        lifting.locator('input[name="own_plate"]').fill("1,25")
        page.evaluate("document.activeElement.blur()")
        strength = page.locator('[data-chips="req-extras"] [data-chip-value="strength"]')
        # Another choice draws the group again: what was typed is still there.
        strength.evaluate("(x) => x.click()")
        lifting.locator('input[value="barbell"]:disabled').wait_for(state="attached")
        strength.evaluate("(x) => x.click()")
        lifting.locator('input[value="barbell"]:enabled').wait_for(state="attached")
        assert dumbbells.input_value() == "4  7,5  10"
        assert lifting.locator('input[name="own_plate"]').input_value() == "1,25"
        assert not lifting.locator('input[value="barbell"]').is_checked()
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()


def test_nothing_announced_on_open_and_one_line_after_an_own_change(runtime, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = runtime
    run = add_race(rt.engine, "Example city run", DAY + timedelta(weeks=9), "A", sport="run")
    # Saved: no race, and a method that works only with one.
    _open(rt, monkeypatch, {"goal": {"none": True}, "sport": "run", "method": "friel"})
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        form = page.locator("[data-plan-request]")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        page.wait_for_timeout(400)
        # Nothing announced: no notice, no moved line, an empty status.
        lines = form.locator("[data-fn-change]").all_inner_texts()
        assert all(not x.strip() for x in lines)
        assert form.locator("[data-fn-notice]").count() == 0
        assert form.locator("[data-fn-status]").inner_text() == ""
        # The saved method shows greyed with its reason on the option itself.
        friel = form.locator('[data-fn-field="method"] [data-chip-value="friel"]')
        assert friel.get_attribute("aria-disabled") == "true"
        assert friel.get_attribute("aria-pressed") == "false"
        assert "Kan alleen met een wedstrijd" in friel.text_content()
        assert run_axe(page) == []

        # His own change: the race, "up to the race", Friel; then no race again. One plain
        # line by each field that moved.
        form.locator(f'[data-fn-field="goal"] [data-chip-value="{run}"]').click()
        page.wait_for_function(
            """() => document.querySelector('[data-plan-request] [data-fn-field="method"]'
              + ' [data-chip-value="friel"]')?.getAttribute('aria-disabled') !== 'true'""",
            timeout=10000,
        )
        form.locator('details[data-fn-group="method"] > summary').click()
        with page.expect_response(lambda r: "/fit" in r.url):
            friel.click()
        form.locator('details[data-fn-group="goal"] > summary').click()
        with page.expect_response(lambda r: "/fit" in r.url):
            form.locator('[data-fn-field="goal"] [data-chip-value="none"]').click()
        line = form.locator('[data-fn-change="method"]')
        line.filter(has_text="kiest nu").wait_for(timeout=10000)
        assert line.get_attribute("role") == "status"
        assert form.locator('[data-fn-change="period"]').inner_text().startswith("Periode")
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()


def test_without_an_ai_coach_the_same_form_and_one_line(runtime, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = runtime
    add_race(rt.engine, "Example city run", DAY + timedelta(weeks=12), "A", sport="run")
    _open(rt, monkeypatch, {"method": "friel"}, coach=False)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        main = page.locator("main")
        assert main.locator(".btn.primary").count() == 1
        assert page.locator("[data-builder]").count() == 0  # no second form
        assert page.locator("[data-fn-coachless] a").inner_text() == "AI-coach instellen"
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()


def test_a_preferred_day_that_is_a_rest_day_is_warned_from_the_days_chips(
    runtime, monkeypatch
) -> None:
    """The days you pick in "Days and time" decide the rest days; a day preference on one of
    them is warned in Preferences, and the warning goes when the day is a training day again."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = runtime
    race = add_race(rt.engine, "Example city run", DAY + timedelta(weeks=20), "A", sport="run")
    _open(
        rt,
        monkeypatch,
        {
            "goal": {"race": race},
            "sport": "run",
            "distance": "marathon",
            "type": "road",
            "method": "daniels",
            "training_days": list(range(7)),
            "preferences": {"long_run_days": [5]},
        },
    )
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        warning = "[data-pref-conflict-list]"
        assert not page.locator(warning).count()
        open_plan_group(page, "time")
        saturday = page.locator("[data-fn-field='days'] [data-chip-value='5']")
        saturday.click()
        page.wait_for_function(f"() => document.querySelector('{warning}')", timeout=5000)
        assert "rustdag (za)" in (page.locator(warning).text_content() or "")
        saturday.click()
        page.wait_for_function(f"() => !document.querySelector('{warning}')", timeout=5000)
        assert not errors, errors
        browser.close()


def test_a_method_sets_the_test_weeks_tick_and_the_summary(runtime, monkeypatch) -> None:
    """Choosing a method fills in its defaults: one that has no test weeks clears the tick
    and the summary says so; one that has them ticks it again."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = runtime
    race = add_race(rt.engine, "Example city run", DAY + timedelta(weeks=20), "A", sport="run")
    _open(
        rt,
        monkeypatch,
        {
            "goal": {"race": race},
            "sport": "run",
            "distance": "marathon",
            "type": "road",
            "method": "daniels",
            "tests": True,
            "training_days": list(range(7)),
        },
    )
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        summary = page.locator("[data-detail-summary='tests']")
        tick = page.locator("[name='tests']")
        assert tick.is_checked() and summary.inner_text().startswith("Testweken")
        open_plan_group(page, "method")
        page.locator("[data-fn-field='method'] [data-chip-value='pfitzinger']").click()
        page.wait_for_function("() => !document.querySelector(\"[name='tests']\").checked")
        assert summary.inner_text().startswith("Geen testweken"), summary.inner_text()
        page.locator("[data-fn-field='method'] [data-chip-value='daniels']").click()
        page.wait_for_function("() => document.querySelector(\"[name='tests']\").checked")
        assert summary.inner_text().startswith("Testweken"), summary.inner_text()
        assert not errors, errors
        browser.close()


def test_a_power_meter_tick_keeps_the_focus(runtime, monkeypatch) -> None:
    """The form is drawn again for the methods; the focus stays on the same tick (#256)."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = runtime
    _open(
        rt,
        monkeypatch,
        {"goal": {"none": True}, "sport": "ride", "hours_min": 4.0, "hours_max": 6.0},
    )
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        open_plan_group(page, "equipment")
        tick = page.locator('input[name="equipment"][value="power_meter"]')
        tick.focus()
        page.keyboard.press("Space")
        assert not tick.is_checked()
        assert page.evaluate("document.activeElement.value") == "power_meter"
        assert errors == []
        browser.close()


def test_without_a_race_and_ai_coach_the_way_to_the_ready_made_plans(runtime, monkeypatch) -> None:
    """The builder makes no plan without a race (#1179): it says so, the button is off with that
    reason, and the link opens the ready-made plans on the same page."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = runtime
    _open(rt, monkeypatch, {"goal": {"none": True}, "sport": "run"}, coach=False)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        send = page.locator("[data-fn-send]")
        assert send.is_disabled()
        why = page.locator(f"#{send.get_attribute('aria-describedby')}")
        assert "Zonder wedstrijd" in why.inner_text()
        assert run_axe(page) == []
        assert page.evaluate(SIDEWAYS) <= 0
        why.locator("a").click()
        page.locator("[data-ready] .ready-plan").first.wait_for()
        page.goto(f"{base}/#/planning")
        page.goto(f"{base}/#/planning/builder?ready=1")  # the same link from another page
        page.locator("[data-ready] .ready-plan").first.wait_for()
        assert not errors, errors
        browser.close()
