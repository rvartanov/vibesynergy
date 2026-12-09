"""A session without steps, at phone width (#445): the week view's watch line (#424 phase c,
in the "This week" tile on Today and in the calendar's week) is one closed line "Watch: 1 to
check" that opens on the session in plain words with "Let the AI coach make the steps", which
opens the chat; Try again says in one line what it did, the sessions it could not send under
Details. Axe clean and nothing sideways at 375 px. A throwaway portal with synthetic data."""

from __future__ import annotations

import json
import os
from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from sqlalchemy import update
from test_garmin_strength import BLOCK

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model
from vibesynergy.store.schema import plan_session

SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots

pytestmark = pytest.mark.integration

PHONE = {"width": 375, "height": 812}


def _clean(page) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, "the page scrolls sideways at 375px"


def test_a_session_without_steps_asks_the_ai_coach(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    today = today_in(runtime.settings.timezone)
    plan_model.create_plan(
        runtime.engine,
        name="Example 27",
        start=today - timedelta(days=7),
        end=today + timedelta(days=60),
        reason="new season",
        author="athlete",
    )
    ident = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=today + timedelta(days=1),
        name="Kracht A",
        sport="WeightTraining",
        description=BLOCK,
        reason="test",
        author="athlete",
    )["session_id"]
    with runtime.engine.begin() as conn:  # old data: the block is gone
        conn.execute(
            update(plan_session)
            .where(plan_session.c.id == ident)
            .values(description="Squats en planks.", workout={"steps": [], "garmin_block": ""})
        )
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    monkeypatch.setattr(runtime.registry, "source_enabled", lambda source: True)

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        # The same week view on the calendar and in the tile on Today: one watch line each.
        page.goto(f"{base}/#/schedule?view=week")
        page.locator("#view .week-view details.wv-watch").wait_for(timeout=20000)
        assert page.locator("#view details.wv-watch").count() == 1
        page.goto(f"{base}/#/dashboard?section=week")
        card = page.locator("#view .dash-week details.wv-watch")
        card.wait_for(timeout=20000)
        assert page.locator("#view details.wv-watch").count() == 1
        assert card.get_attribute("open") is None
        assert "nakijken" in card.locator("> summary").inner_text()
        card.locator("> summary").click()
        if SHOTS:
            card.scroll_into_view_if_needed()
            page.screenshot(path=f"{SHOTS}/v2-today-watch-phone.png")
            page.set_viewport_size({"width": 1280, "height": 900})
            card.scroll_into_view_if_needed()
            page.screenshot(path=f"{SHOTS}/v2-today-watch-desktop.png")
            page.set_viewport_size(PHONE)
        assert "Kracht A" in card.inner_text()
        assert "Niet op je horloge: deze training heeft geen stappen." in card.inner_text()
        ask = card.locator(f"[data-garmin-steps='{ident}']")
        assert ask.inner_text() == "Laat de AI-coach de stappen maken"
        assert ask.is_visible()
        _clean(page)

        # The button opens the chat (with the request written out once an AI coach is set).
        ask.focus()
        page.keyboard.press("Enter")
        page.locator("dialog.chat-dialog[open]").wait_for()
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('dialog.chat-dialog[open]')")

        # Try again: one line, the session it could not send under Details.
        card.locator("[data-garmin-retry]").click()
        status = card.locator("[data-garmin-retry-status]")
        status.locator("details").wait_for()
        assert "1 niet verstuurd" in status.inner_text()
        status.locator("summary").click()
        assert "Kracht A" in status.inner_text()
        _clean(page)
        assert not errors, errors
        browser.close()
