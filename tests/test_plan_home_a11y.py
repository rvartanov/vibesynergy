"""The Plan home (#247, phase 3; #424), by keyboard: the former Week tab opens the calendar's
week view, whose list (Overview) has the sessions with Move and Skip and no races or trend;
Events holds the races and events as an accordion (one row open at a time, a new one opens
with focus in its name, unsaved input asks before another row opens), and the former Season
address leads there; Calendar opens on the week on a phone and on the month on a laptop,
without the day's measurements. Axe clean and no sideways scroll at 1280 and 390 px. A
throwaway portal with synthetic data."""

import json
from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from sqlalchemy import select
from test_replan_task import _season, _today
from tests_helpers import add_race

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model
from vibesynergy.store.schema import plan_session

pytestmark = pytest.mark.integration

FOCUS_NAME = "() => document.activeElement?.id === 'race-name'"


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _open_row(page, ident: str) -> None:
    row = page.locator(f"[data-race-edit='{ident}']")
    row.focus()
    page.keyboard.press("Enter")


def test_the_plan_home_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    today = _today(runtime)
    day = today + timedelta(days=2)
    monday = day - timedelta(days=day.weekday())
    session = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name="Synthetic easy run",
        sport="Run",
        description="- 30m Z2 HR",
        reason="test",
        author="athlete",
    )["session_id"]
    race = add_race(
        runtime.engine, "Synthetic 10K", today + timedelta(days=40), "B", kind="race", sport="run"
    )
    camp = add_race(runtime.engine, "Synthetic camp", today + timedelta(days=60), kind="camp")
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 390):
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))

            # The former Week tab opens the calendar's week view (#424); as a list (Overview)
            # each day holds its sessions with Move and Skip, and nothing of Events or the trend.
            page.goto(f"{base}/#/planning?week={monday.isoformat()}")
            page.wait_for_function(
                f"() => location.hash.startsWith('#/schedule?view=week&date={monday.isoformat()}')"
            )
            page.goto(f"{base}/#/schedule?view=week&list=1&date={day.isoformat()}")
            days = page.locator("[data-sched-list]")
            days.get_by_text("Synthetic easy run").first.wait_for()
            assert days.locator(f"[data-move='{session}']").count() == 1
            assert days.locator(f"[data-skip='{session}']").count() == 1
            assert page.locator("nav.home-tabs a[data-tab=schedule][aria-current]").count() == 1
            assert not page.locator("nav.home-tabs a[data-tab=planning]").count()
            assert not page.locator("[data-race-events]").count()
            assert not page.locator(".planning-trend").count()
            _clean(page, width)

            # Events (the former Season address leads there): the races and events as an
            # accordion; the weeks are in Calendar → Overview, the downloads on Build a plan.
            page.goto(f"{base}/#/planning/season")
            page.wait_for_function("() => location.hash === '#/planning/events'")
            card = page.locator("[data-race-events]")
            card.locator(".race-row").first.wait_for()
            assert page.locator("nav.home-tabs a[data-tab=events][aria-current]").count() == 1
            assert card.locator(".race-row").count() == 2
            assert not card.locator("form[data-race-form]").count()  # all rows closed
            assert not page.locator(".season-weeks, [data-plan-download]").count()
            _clean(page, width)

            _open_row(page, race)
            page.wait_for_function(FOCUS_NAME)
            row = card.locator(f"[data-race-edit='{race}']")
            assert row.get_attribute("aria-expanded") == "true"
            assert page.locator("#race-name").input_value() == "Synthetic 10K"
            page.keyboard.press("End")
            page.keyboard.type(" changed")  # unsaved input

            # Another row while the form holds input: asked first; Verder bewerken keeps it.
            _open_row(page, camp)
            leave = card.locator("[data-race-leave]")
            leave.wait_for()
            assert "Sluiten zonder opslaan?" in leave.inner_text()
            assert page.evaluate("() => document.activeElement?.hasAttribute('data-race-leave-no')")
            _clean(page, width)
            page.keyboard.press("Enter")
            page.wait_for_function(FOCUS_NAME)
            assert leave.is_hidden()
            assert page.locator("#race-name").input_value() == "Synthetic 10K changed"

            # Sluiten zonder opslaan: the other row opens, and only that one.
            _open_row(page, camp)
            leave.wait_for()
            page.keyboard.press("Shift+Tab")
            assert page.evaluate(
                "() => document.activeElement?.hasAttribute('data-race-leave-yes')"
            )
            page.keyboard.press("Enter")
            page.wait_for_function(FOCUS_NAME)
            assert page.locator("#race-name").input_value() == "Synthetic camp"
            assert card.locator(".race-row[aria-expanded='true']").count() == 1
            assert card.locator("form[data-race-form]").count() == 1

            # Escape on an untouched form closes it; focus goes back to its row.
            page.keyboard.press("Escape")
            page.wait_for_function(f"() => document.activeElement?.dataset.raceEdit === '{camp}'")
            assert not card.locator("form[data-race-form]").count()

            # A new one opens with focus in its name.
            add = card.locator("[data-race-add]")
            add.focus()
            page.keyboard.press("Enter")
            page.wait_for_function(FOCUS_NAME)
            assert add.get_attribute("aria-expanded") == "true"
            assert page.locator("#race-name").input_value() == ""
            assert card.locator("form[data-race-form]").count() == 1
            _clean(page, width)
            page.locator("[data-race-cancel]").focus()
            page.keyboard.press("Enter")
            assert not card.locator("form[data-race-form]").count()

            # Calendar: the week on a phone, the month on a laptop when no view was kept;
            # no day measurements.
            page.evaluate("localStorage.removeItem('vibesynergy-calendar-view')")
            page.goto(f"{base}/#/schedule")
            page.locator(".sched-panel").wait_for()
            is_week = page.locator(".sched-grid[role=group].is-week").count() == 1
            assert is_week == (width < 600)
            assert not page.locator(".sched-wellness").count()
            _clean(page, width)
            assert not errors, errors
            context.close()

        # Move from the calendar's week list: the session goes to another day.
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.goto(f"{base}/#/schedule?view=week&list=1&date={day.isoformat()}")
        box = page.locator("[data-sched-list] .sched-edit").first
        box.wait_for()
        box.locator("summary").focus()
        page.keyboard.press("Enter")
        later = (today + timedelta(days=3)).isoformat()
        box.locator("[data-move-date]").fill(later)
        box.locator(f"[data-move='{session}']").focus()
        page.keyboard.press("Enter")
        box.locator("[data-edit-status]").get_by_text("Verplaatst").wait_for()
        with runtime.engine.connect() as conn:
            moved = conn.execute(
                select(plan_session.c.date).where(plan_session.c.id == session)
            ).scalar_one()
        assert str(moved)[:10] == later
        context.close()
        browser.close()
