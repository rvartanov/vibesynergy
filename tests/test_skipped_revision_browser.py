"""A skipped session links to its revision at phone width, by keyboard (#557).

Synthetic plan, fixed server and browser clocks; the real schedule and revision APIs.
"""

import json
from datetime import timedelta

import pytest
from browser_helpers import (
    axe_script,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_put_back_skipped import FROZEN_NOW, _plan, freeze_clock

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_revision

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("undoable", [True, False])
def test_skipped_session_opens_its_revision_by_keyboard(runtime, monkeypatch, undoable):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze_clock(monkeypatch)
    today = FROZEN_NOW.date()
    day = today + timedelta(days=1)
    session = _plan(runtime, day=day)
    revision = plan_revision.apply(
        runtime.engine,
        reason="A shorter training week",
        author="coach",
        cause={"kind": "disruption"},
        today=today,
        horizon_end=today + timedelta(days=14),
        sessions=[{"id": session, "remove": True}],
    )["revision"]
    if not undoable:
        from sqlalchemy import update

        from vibesynergy.store.schema import plan_session

        with runtime.engine.begin() as conn:
            conn.execute(
                update(plan_session).where(plan_session.c.id == session).values(name="Edited ride")
            )
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 812})
        context.add_init_script(axe_script())
        page = context.new_page()
        page.clock.set_fixed_time(FROZEN_NOW)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/schedule?view=month&date={day.isoformat()}")
        page.wait_for_function(
            "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
        )
        link = page.locator("[data-sched-day]").get_by_role("link", name="Bekijk die wijziging")
        link.wait_for()
        assert link.get_attribute("href") == f"#/planning/builder?revision={revision}"
        assert tab_until(
            page,
            "() => document.activeElement?.textContent === 'Bekijk die wijziging'",
            steps=120,
        )
        layout_settled(page, 375)
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
        )
        target = page.locator(f"#season-revision-{revision}")
        target.wait_for()
        page.wait_for_function(
            "id => document.activeElement?.id === id", arg=f"season-revision-{revision}"
        )
        assert target.locator("details").first.get_attribute("open") is not None
        assert "A shorter training week" in target.inner_text()
        assert "Duurrit" in target.inner_text()  # the removed session in the diff
        undo = target.get_by_role("button", name="Herstellen", exact=True)
        assert undo.is_visible()
        if undoable:
            assert undo.is_enabled()
            assert tab_until(
                page, "() => document.activeElement?.hasAttribute('data-change-revert')"
            )
        else:
            assert undo.is_disabled()
            assert "Herstellen kan niet" in target.inner_text()
        layout_settled(page, 375)
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        assert not errors, errors
        browser.close()
