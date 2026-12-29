"""A planned workout in plain words at phone width: on Today and in the item sheet it says what
to do, how it should feel and the athlete's own heart rate and pace, with the plan's own
notation behind a tap. Axe clean and nothing sideways at 375 and 320 px. A throwaway portal
with synthetic data."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest
from browser_helpers import (
    axe_at_top,
    axe_script,
    describe_violations,
    portal_server,
    require_browser,
)

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model, thresholds

SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots
RUN = (
    "Gelijkmatig tempo.\n\nWarmup\n- 15m Z1 HR intensity=warmup\n\nMain set\n4x\n"
    "- 8m 95-100% LTHR\n- 2m Z1 HR intensity=recovery\n\n"
    "Cooldown\n- 10m Z1 HR intensity=cooldown"
)

pytestmark = pytest.mark.integration


def test_a_workout_reads_in_plain_words(runtime) -> None:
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
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=today,
        name="Drempelintervallen 4x8'",
        sport="Run",
        description=RUN,
        reason="test",
        author="athlete",
    )
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=164.0)
    thresholds.set_value(runtime.engine, sport="run", metric="threshold_pace", value=312.0)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (375, 320):
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            page.goto(f"{base}/#/dashboard?section=week")
            row = page.locator("[data-item-open]", has_text="Drempelintervallen, 4 keer 8 minuten")
            row.first.wait_for(timeout=20000)
            row.first.click()
            sheet = page.locator("dialog[open] .workout-text").first
            sheet.wait_for()
            text = sheet.inner_text()
            assert "Rustig inlopen" in text and "Gevoel 7 van 10" in text
            assert "156 tot 164 slagen per minuut" in text and "per km" in text
            assert "LTHR" not in text
            assert sheet.locator(".wr-bar i").count() == 10
            violations = axe_at_top(page)
            assert not violations, describe_violations(violations)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, width
            if SHOTS:
                page.screenshot(path=f"{SHOTS}/read-{width}.png")
            sheet.locator("summary", has_text="Zones en percentages").click()
            assert "LTHR" in sheet.inner_text()
            assert not errors, errors
            context.close()
        browser.close()
