"""Editing an event never adds a repeat, and a date of a repeating event is changed or
deleted like in a phone calendar (#424): "Alleen deze" or "Deze en alle volgende", each with
Undo. A date in the Calendar opens on Events as that date, and Vandaag in Calendar → Overview
brings today back into view. Axe clean, no sideways scroll at 375 px. A throwaway portal
with synthetic data."""

import json
from datetime import timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from sqlalchemy import select
from test_replan_task import _season, _today

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import race_events
from vibesynergy.store.schema import race

pytestmark = pytest.mark.integration

FOCUS_NAME = "() => document.activeElement?.id === 'race-name'"


def _rows(runtime) -> dict[str, dict]:
    with runtime.engine.connect() as conn:
        return {r["id"]: dict(r) for r in conn.execute(select(race)).mappings()}


def _clean(page) -> None:
    page.evaluate("window.scrollTo(0, 0)")
    layout_settled(page, 375)
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, "the page scrolls sideways at 375px"


def test_changing_the_kind_of_a_single_event_adds_no_repeat(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    today = _today(runtime)
    first = today + timedelta(days=(1 - today.weekday()) % 7 or 7)  # a Tuesday ahead
    ids = [
        race_events.add(
            runtime.engine,
            {
                "kind": "group_training",
                "name": "Run group",
                "date": first + timedelta(weeks=n),
                "start_time": "19:00",
            },
            reason="test",
            author="test",
        )["race"]["id"]
        for n in range(4)
    ]
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        bodies: list[dict] = []
        page.on(
            "request",
            lambda r: (
                bodies.append(json.loads(r.post_data or "{}"))
                if r.method == "POST" and "/api/races/" in r.url
                else None
            ),
        )
        page.goto(f"{base}/#/planning/events")
        card = page.locator("[data-race-events]")
        for ident in ids[:3]:
            row = card.locator(f"[data-race-edit='{ident}']")
            row.wait_for()
            row.click()
            page.wait_for_function(FOCUS_NAME)
            form = card.locator(f"form[data-race-form='{ident}']")
            form.locator("#race-kind").select_option("coaching_session")
            form.get_by_role("button", name="Opslaan").click()
            card.locator("[data-race-status] [data-race-undo]").wait_for()
            stored = _rows(runtime)[ident]
            assert stored["kind"] == "coaching_session"
            assert stored["repeat"] is None, stored["repeat"]
        # The form did not send a repeat it was not asked to change.
        assert bodies and not [b for b in bodies if "repeat" in b], bodies
        assert not errors, errors
        context.close()
        browser.close()


def test_a_date_of_a_repeating_event_and_the_calendar(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    today = _today(runtime)
    first = today + timedelta(days=1)
    code = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"][first.weekday()]
    series = race_events.add(
        runtime.engine,
        {
            "kind": "group_training",
            "name": "Run group",
            "date": first,
            "start_time": "19:00",
            "repeat": {"byday": [code]},
        },
        reason="test",
        author="test",
    )["race"]["id"]
    second = first + timedelta(weeks=1)
    third = first + timedelta(weeks=2)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        # The Calendar's week of that date: the event opens on Events as that date.
        page.goto(f"{base}/#/schedule?view=week&date={second.isoformat()}")
        link = page.locator(f"a[href='#/planning/events?edit={series}%40{second.isoformat()}']")
        link.wait_for()
        _clean(page)
        link.click()
        card = page.locator("[data-race-events]")
        form = card.locator("form[data-race-form][data-occurrence]")
        form.wait_for()
        assert form.get_attribute("data-race-form") == f"{series}@{second.isoformat()}"
        assert form.locator("#race-date").input_value() == second.isoformat()

        # Delete, this date only: a skipped date, with Undo.
        form.get_by_role("button", name="Verwijderen").click()
        ask = form.locator("[data-scope-ask]")
        ask.wait_for()
        assert page.evaluate("document.activeElement?.dataset.scopePick") == "one"
        _clean(page)
        ask.get_by_role("button", name="Alleen deze").click()
        card.locator("[data-race-status] [data-race-undo]").wait_for()
        assert _rows(runtime)[series]["repeat"]["exdates"] == [second.isoformat()]
        card.locator("[data-race-status] [data-race-undo]").click()
        card.locator("[data-race-status]").get_by_text("is terug").wait_for()
        assert _rows(runtime)[series]["repeat"]["exdates"] == []

        # Change, all future events: the series ends the day before, a new one starts.
        card.locator(f"[data-race-edit='{series}']").click()
        page.wait_for_function(FOCUS_NAME)
        card.locator(f"[data-occurrence-edit='{series}@{third.isoformat()}']").click()
        form = card.locator(f"form[data-race-form='{series}@{third.isoformat()}']")
        form.wait_for()
        form.locator("#race-start_time").fill("20:00")
        form.get_by_role("button", name="Opslaan").click()
        form.locator("[data-scope-ask]").get_by_role("button", name="Deze en alle volgende").click()
        card.locator("[data-race-status] [data-race-undo]").wait_for()
        rows = _rows(runtime)
        assert rows[series]["repeat"]["until"] == (third - timedelta(days=1)).isoformat()
        (new,) = [r for r in rows.values() if r["id"] != series and r["deleted_at"] is None]
        assert new["date"] == third and new["start_time"] == "20:00"
        assert new["repeat"]["byday"] == [code]

        # Calendar → Overview (the month as a list, #424): Vandaag brings today back into
        # view, also when the address already says today.
        page.goto(f"{base}/#/schedule?view=month&list=1&date={today.isoformat()}")
        today_row = page.locator(".sched-list-day[aria-current='date']")
        today_row.wait_for()
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.locator("[data-sched-today]").click()
        page.wait_for_function(
            "() => { const r = document.querySelector(\".sched-list-day[aria-current='date']\")"
            ".getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight - 40; }"
        )
        assert page.evaluate("document.activeElement.matches('.sched-list-date')")
        assert not errors, errors
        context.close()
        browser.close()
