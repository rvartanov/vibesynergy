"""The Plan home (#247, phase 3; #424), by keyboard: the former Week tab opens the calendar's week
view, whose list (Overview) has the sessions, each opening the item sheet (#424 phase d2: moved
there by keyboard, through the plan), and no races or trend; Races
holds the races as cards that open the item sheet (#424 phase b: focus in its title, Escape with
unsaved input asks first), and the former Season address leads there; Calendar opens on the week
on a phone and on the month on a laptop, without the day's measurements. Axe clean and no
sideways scroll at 1280 and 390 px. A throwaway portal with synthetic data."""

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

SHEET = "dialog.item-sheet[open]"
# A closed sheet leaves the page at once, not in a later close event (that one could pull the
# focus out of the next sheet).
GONE = "dialog.item-sheet"
FOCUS_NAME = (
    "() => document.activeElement?.name === 'name' && !!document.activeElement.closest('dialog')"
)


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _open_card(page, ident: str) -> None:
    row = page.locator(f"[data-race-open='{ident}']")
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
    add_race(runtime.engine, "Synthetic camp", today + timedelta(days=60), kind="camp")
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 390):
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))

            # The former Week tab opens the calendar's week view (#424); as a list (Overview)
            # each day holds its sessions, each opening the item sheet (#424 phase d2), and
            # nothing of Events or the trend.
            page.goto(f"{base}/#/planning?week={monday.isoformat()}")
            page.wait_for_function(
                f"() => location.hash.startsWith('#/schedule?view=week&date={monday.isoformat()}')"
            )
            page.goto(f"{base}/#/schedule?view=week&list=1&date={day.isoformat()}")
            days = page.locator("#view [data-week-view]")
            days.get_by_text("Synthetic easy run").first.wait_for()
            assert days.locator(f"[data-item-open='plan:{session}']").count() == 1
            assert page.locator("nav.home-tabs a[data-tab=schedule][aria-current]").count() == 1
            assert not page.locator("nav.home-tabs a[data-tab=planning]").count()
            assert not page.locator("[data-races-tab]").count()
            assert not page.locator(".planning-trend").count()
            _clean(page, width)

            # Races (the former Season address leads there; #424 phase b): the races as
            # cards, each opening the item sheet; the camp is a calendar item, not here.
            page.goto(f"{base}/#/planning/season")
            page.wait_for_function("() => location.hash === '#/planning/events'")
            card = page.locator("[data-races-tab]")
            card.locator(".race-card").first.wait_for()
            assert page.locator("nav.home-tabs a[data-tab=events][aria-current]").count() == 1
            assert card.locator(".race-card").count() == 1
            assert not card.locator(".race-card", has_text="Synthetic camp").count()
            assert not page.locator(SHEET).count()
            assert not page.locator(".season-weeks, [data-plan-download]").count()
            _clean(page, width)

            _open_card(page, race)
            page.wait_for_function(FOCUS_NAME)
            sheet = page.locator(SHEET)
            assert sheet.locator("input[name=name]").input_value() == "Synthetic 10K"
            page.keyboard.press("End")
            page.keyboard.type(" changed")  # unsaved input

            # Escape with input: asked first; Verder bewerken keeps it.
            page.keyboard.press("Escape")
            leave = sheet.locator("[data-item-leave]")
            leave.wait_for()
            assert "Sluiten zonder opslaan?" in leave.inner_text()
            assert page.evaluate("() => document.activeElement?.hasAttribute('data-item-leave-no')")
            _clean(page, width)
            page.keyboard.press("Enter")
            page.wait_for_function(FOCUS_NAME)
            assert leave.is_hidden()
            assert sheet.locator("input[name=name]").input_value() == "Synthetic 10K changed"

            # Sluiten zonder opslaan: closed, nothing saved, focus back on its card.
            page.keyboard.press("Escape")
            leave.wait_for()
            page.keyboard.press("Shift+Tab")
            assert page.evaluate(
                "() => document.activeElement?.hasAttribute('data-item-leave-yes')"
            )
            page.keyboard.press("Enter")
            page.wait_for_selector(GONE, state="detached")
            page.wait_for_function(f"() => document.activeElement?.dataset.raceOpen === '{race}'")
            assert "changed" not in card.locator(".race-card").first.inner_text()

            # Escape on an untouched sheet closes it at once; focus goes back to its card.
            _open_card(page, race)
            page.wait_for_function(FOCUS_NAME)
            page.keyboard.press("Escape")
            page.wait_for_selector(GONE, state="detached")
            page.wait_for_function(f"() => document.activeElement?.dataset.raceOpen === '{race}'")

            # A new race opens with focus in its title, the type fixed.
            add = card.locator("[data-race-new]")
            add.focus()
            page.keyboard.press("Enter")
            page.wait_for_function(FOCUS_NAME)
            assert sheet.locator("input[name=name]").input_value() == ""
            assert not sheet.locator(".item-seg").count()
            if width >= 900:
                # The side panel starts below the header: its buttons stay in view and tappable.
                for button in (".top .chat-open", ".top .more-toggle"):
                    assert page.evaluate(
                        """(selector) => {
                          const el = document.querySelector(selector);
                          const box = el.getBoundingClientRect();
                          const x = box.x + box.width / 2, y = box.y + box.height / 2;
                          const hit = document.elementFromPoint(x, y);
                          return el.contains(hit) && box.width >= 24 && box.height >= 24;
                        }""",
                        button,
                    ), button
            _clean(page, width)
            sheet.locator("input[name=name]").focus()
            page.keyboard.press("Escape")
            page.wait_for_selector(GONE, state="detached")

            # Calendar: the week on a phone, the month on a laptop when no view was kept;
            # no day measurements.
            page.evaluate("localStorage.removeItem('vibesynergy-calendar-view')")
            page.goto(f"{base}/#/schedule")
            page.locator(".sched-panel, .week-view").first.wait_for()
            is_week = page.locator("#view .week-view").count() == 1
            assert is_week == (width < 600)
            assert not page.locator(".sched-wellness").count()
            _clean(page, width)
            assert not errors, errors
            context.close()

        # Move from the calendar's week list, by keyboard: the session opens in the item sheet
        # (#424 phase d2); a new date and ✓ move it through the plan.
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.goto(f"{base}/#/schedule?view=week&list=1&date={day.isoformat()}")
        opener = page.locator(f"#view [data-week-view] [data-item-open='plan:{session}']")
        opener.focus()
        page.keyboard.press("Enter")
        sheet = page.locator(SHEET)
        sheet.locator("[data-item-origin]").wait_for()
        assert sheet.locator("[data-item-origin]").inner_text().startswith("Uit je schema")
        later = (today + timedelta(days=3)).isoformat()
        sheet.locator("input[name=date]").fill(later)
        sheet.locator("button[type=submit]").focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(GONE, state="detached")
        page.locator("[data-item-notice]").get_by_text("Verplaatst").wait_for()
        with runtime.engine.connect() as conn:
            moved = conn.execute(
                select(plan_session.c.date).where(plan_session.c.id == session)
            ).scalar_one()
        assert str(moved)[:10] == later
        context.close()
        browser.close()
