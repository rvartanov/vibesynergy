"""Fixed moments are repeating events since #424: the one plan form has no fixed-moment group any
more, only one line that links to Races and events, which says once that the stored moments
became repeating calendar items, with one Undo; Races lists no race for them. Axe clean at phone
width. A throwaway portal with synthetic data."""

import os

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from sqlalchemy import select
from test_replan_task import _season

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_builder
from vibesynergy.store.schema import calendar_item

pytestmark = pytest.mark.integration

SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots


def test_the_plan_form_links_to_events_and_the_events_page_says_what_became_of_them(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    stored = plan_builder.chosen_settings(runtime.settings.data_dir)
    moment = {"day": 3, "kind": "coaching", "name": "Run group", "minutes": 75}
    prefs.save(
        runtime.settings.data_dir,
        {"language": "nl", "plan_builder": {**stored, "fixed": [moment]}},
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        assert page.locator("[data-fixed], [data-fixed-add]").count() == 0
        line = page.locator("[data-plan-details] [data-builder-events]")
        assert "herhalende evenementen" in line.inner_text()
        # This read did the conversion: said once, with one Undo.
        assert "Run group" in line.inner_text()
        assert line.locator("[data-fixed-undo]").count() == 1
        assert run_axe(page) == []
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/plan-form-events-line.png", full_page=True)

        # The plan form's read did the conversion; the moment is a repeating calendar item
        # now (#424 phase b), so Races lists no race for it.
        page.goto(f"{base}/#/planning/events")
        page.locator("[data-races-tab] [data-race-new]").wait_for(timeout=20000)
        assert not page.locator(".race-card", has_text="Run group").count()
        with runtime.engine.connect() as conn:
            kinds = [
                (r.name, r.kind, bool(r.repeat))
                for r in conn.execute(
                    select(calendar_item).where(calendar_item.c.deleted_at.is_(None))
                )
            ]
        assert ("Run group", "coaching_session", True) in kinds, kinds
        assert run_axe(page) == []
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/events-converted.png", full_page=True)
        assert not errors, errors
        browser.close()
