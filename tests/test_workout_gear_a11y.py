"""The workout's gear and the gear mapping (#114, phase 5): keyboard only, axe clean, NL and
EN, light and dark, desktop and phone width. Link the suggested gear with one key press,
pick other gear in the picker, use the suggested Garmin matches on the Gear page and add
swim gear of your own, all without a mouse.

A throwaway portal on synthetic data; nothing leaves the test.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe, tab_until
from test_evidence import START, put
from test_workout_gear import _snapshots

from vibesynergy.model import Activity
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import gear_map, workout_gear

pytestmark = pytest.mark.integration

COPY = {
    "nl": {
        "saved": "Opgeslagen.",
        "linked": "Gekoppeld: Speedgoat 5.",
        "none": "Geen materiaal",
        "what": "Vul in wat het onderhoud is",
    },
    "en": {
        "saved": "Saved.",
        "linked": "Linked: Speedgoat 5.",
        "none": "No gear",
        "what": "Say what the maintenance is",
    },
}


def _act(rt, sid, start, gear_id=None, source="strava"):
    extra = {"gear_id": gear_id} if gear_id else {}
    put(
        rt,
        source,
        Activity(
            sid,
            start,
            start.date(),
            "running",
            name=f"Run {sid}",
            distance_m=8000.0,
            moving_s=2400,
            elapsed_s=2400,
            extra=extra,
        ),
    )
    return f"{source}:{sid}"


def test_workout_gear_and_mapping_by_keyboard_and_axe(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _snapshots(runtime)
    _act(runtime, "r1", START - timedelta(days=2), "g2")
    group = _act(runtime, "r2", START, source="garmin")
    with portal_server(create_portal_app(runtime)) as base:
        axe = axe_script()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for language, theme, width in [
                ("nl", "light", 1280),
                ("nl", "dark", 390),
                ("en", "light", 390),
            ]:
                # Start each pass with nothing linked and nothing matched.
                workout_gear.set_gear(
                    runtime.engine, runtime.raw, group, main=None, extras=[], today=START.date()
                )
                with runtime.engine.begin() as conn:
                    from vibesynergy.store.schema import gear_map as gear_map_table

                    conn.execute(gear_map_table.delete())
                copy = COPY[language]
                context = browser.new_context(
                    viewport={"width": width, "height": 900},
                    locale="nl-NL" if language == "nl" else "en-GB",
                    color_scheme=theme,
                )
                context.add_init_script(axe)
                page = context.new_page()
                errors: list[str] = []
                page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
                page.goto(f"{base}/#/activity/{group}")
                page.locator("[data-workout-gear] [data-wg-link]").wait_for()
                # The reason is said in words and tied to the button.
                assert page.locator("#wg-reason").inner_text().strip()
                assert (
                    page.locator("[data-wg-link]").get_attribute("aria-describedby") == "wg-reason"
                )
                # One tap: the suggested gear, by keyboard.
                assert tab_until(
                    page, "() => document.activeElement?.hasAttribute('data-wg-link')", steps=200
                )
                page.keyboard.press("Enter")
                page.locator("[data-wg-status]").get_by_text(copy["saved"], exact=True).wait_for()
                assert page.evaluate("document.activeElement?.hasAttribute('data-wg-linked')")
                assert page.locator("[data-wg-linked]").inner_text().strip() == copy["linked"]
                assert workout_gear.current(runtime.engine, group)["main"] == "strava:g2"
                assert page.locator("[data-wg-link]").count() == 0  # nothing left to suggest
                # The picker: open it, choose "no gear", save, all with the keyboard.
                assert tab_until(
                    page, "() => document.activeElement?.matches('[data-wg-picker] summary')"
                )
                page.keyboard.press("Enter")
                assert tab_until(page, "() => document.activeElement?.id === 'wg-main'")
                page.keyboard.press("End")
                assert page.locator("#wg-main").evaluate("s => s.value") == "none"
                assert tab_until(page, "() => document.activeElement?.hasAttribute('data-wg-save')")
                page.keyboard.press("Enter")
                page.locator("[data-wg-status]").get_by_text(copy["saved"], exact=True).wait_for()
                assert page.evaluate("document.activeElement?.hasAttribute('data-wg-save')")
                now = workout_gear.current(runtime.engine, group)
                assert now["main"] is None and now["how"] == "own"
                for summary in page.locator("[data-workout-gear] summary").all():
                    if not summary.evaluate("s => s.parentElement.open"):
                        summary.focus()
                        page.keyboard.press("Enter")
                page.evaluate("window.scrollTo(0, 0)")
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

                # The Gear page: use the suggested Garmin matches, add swim gear of your own.
                page.goto(f"{base}/#/gear")
                page.locator("[data-gear-map-accept]").wait_for()
                assert tab_until(
                    page,
                    "() => document.activeElement?.hasAttribute('data-gear-map-accept')",
                    steps=300,
                )
                page.keyboard.press("Enter")
                page.locator("[data-gear-map-status]").get_by_text(
                    copy["saved"], exact=True
                ).wait_for()
                assert gear_map.garmin_of(runtime.engine)["strava:g1"] == "u-peg"
                assert page.evaluate("document.activeElement?.hasAttribute('data-gear-map-ref')")
                # Gear of your own (#247): the button opens the form with focus in its name;
                # the new item then opens in the list with focus in its first field.
                page.locator("[data-gear-own-open]").focus()
                page.keyboard.press("Enter")
                assert page.evaluate("document.activeElement?.id === 'gear-own-name'")
                page.keyboard.type(f"Pullbuoy {language} {theme}")
                page.keyboard.press("Enter")
                page.wait_for_function("() => document.activeElement?.name === 'status'")
                assert (
                    f"Pullbuoy {language} {theme}"
                    in page.locator("[data-gear-row][open]").inner_text()
                )
                # Maintenance without a name asks for one, in a sentence.
                own = page.locator("[data-gear-row][open]").last
                own.locator("[data-service-add]").click()
                own.locator("[data-service-status]", has_text=copy["what"]).wait_for()
                assert page.evaluate("document.activeElement?.name === 'svc_what'")
                names = [i["name"] for i in gear_map.own_items(runtime.engine)]
                assert f"Pullbuoy {language} {theme}" in names
                page.evaluate("window.scrollTo(0, 0)")
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert not errors
                context.close()
            browser.close()


def test_what_you_can_use_by_keyboard_and_axe(runtime):
    """The row under Training → Gear (#256): closed with a summary; ticks and a period saved
    with one button, the coming days adapted, and one Undo for both."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    from vibesynergy.core.timeutil import user_today
    from vibesynergy.query import plan_builder, plan_revision, workout_library, workout_rerender
    from vibesynergy.query.workout_method import load

    today = user_today()
    day = today + timedelta(days=3)
    built = [
        workout_library.render(name, "nl", load(None), on=day)
        for name in ("strength_ms", "swim_endurance")
    ]
    plan_revision.apply(
        runtime.engine,
        reason="made-up plan",
        author="athlete",
        cause={"kind": "build"},
        today=today,
        horizon_end=today + timedelta(days=13),
        plan_id="made-up",
        new_plan={"name": "Made up", "start": today, "end": today + timedelta(days=27)},
        sessions=[
            {
                "date": day,
                "name": done["name"],
                "sport": done["type"],
                "description": done["text"],
                "template": workout_rerender.stamp(done, load(None), "nl"),
            }
            for done in built
        ],
    )

    def stored() -> dict:
        return plan_builder.chosen_settings(runtime.settings.data_dir).get("equipment") or {}

    with portal_server(create_portal_app(runtime)) as base:
        axe = axe_script()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": 390, "height": 844}, locale="nl-NL")
            context.add_init_script(axe)
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(f"{base}/#/gear")
            card = page.locator("[data-available]")
            card.wait_for()
            summary = card.locator("[data-available-summary]")
            assert summary.inner_text() == "Alles"
            assert not card.evaluate("(x) => x.open")
            card.locator("summary").focus()
            page.keyboard.press("Enter")
            card.locator('input[value="barbell"]').focus()
            page.keyboard.press("Space")
            assert not card.locator("[data-away-from]").is_visible()  # only when asked for
            card.locator("[data-away-open]").focus()
            page.keyboard.press("Enter")
            card.locator("[data-away-item]").select_option("band")
            card.locator("[data-away-from]").fill((today + timedelta(days=5)).isoformat())
            card.locator("[data-away-to]").fill(today.isoformat())
            card.locator("[data-away-add]").click()
            assert "laatste dag" in card.locator("[data-away-error]").inner_text()
            card.locator("[data-away-to]").fill((today + timedelta(days=9)).isoformat())
            card.locator("[data-away-add]").click()
            assert card.locator("[data-away-remove]").count() == 1
            assert run_axe(page) == []
            assert (
                page.evaluate(
                    "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                )
                <= 0
            )
            assert stored() == {}  # nothing saves by itself
            card.locator("[type=submit]").click()
            undo = card.locator("[data-available-status] button")
            undo.wait_for()
            status = card.locator("[data-available-status]")
            assert "1 training in de komende 14 dagen aangepast." in status.inner_text()
            assert summary.inner_text() == "1 niet beschikbaar · 1 tijdelijk weg"
            assert stored()["off"] == ["barbell"] and len(stored()["away"]) == 1
            undo.click()
            page.wait_for_function(
                "() => document.querySelector('[data-available-status]').textContent"
                " === 'Ongedaan gemaakt.'"
            )
            assert summary.inner_text() == "Alles"
            assert card.locator('input[value="barbell"]').is_checked()
            assert not stored().get("off") and not stored().get("away")
            card.locator('input[value="pool"]').uncheck()
            card.locator("[type=submit]").click()
            undo.wait_for()
            assert "1 zwemtraining vervalt." in status.inner_text()
            card.locator('input[value="pool"]').check()
            card.locator("[type=submit]").click()
            page.get_by_text("1 zwemtraining staat weer in je schema.").wait_for()
            # The length of the pool: a usual one, or typed; one that does not fit is not saved.
            length = card.get_by_label("Badlengte")
            typed = card.get_by_label("Lengte in meters")
            assert length.input_value() == "25" and not typed.is_visible()
            length.select_option("")
            typed.fill("5")
            card.locator("[type=submit]").click()
            assert "10 tot 100 meter" in card.locator("[data-pool-error]").inner_text()
            assert typed.evaluate("(x) => x === document.activeElement")
            assert run_axe(page) == []
            typed.fill("30")
            card.locator("[type=submit]").click()
            undo.wait_for()
            assert "1 training in de komende 14 dagen aangepast." in status.inner_text()
            assert stored()["pool_m"] == 30
            undo.click()
            page.wait_for_function(
                "() => document.querySelector('[data-available-status]').textContent"
                " === 'Ongedaan gemaakt.'"
            )
            assert length.input_value() == "25" and not typed.is_visible()
            assert not stored().get("pool_m")
            assert run_axe(page) == []
            assert not errors, errors
            browser.close()
