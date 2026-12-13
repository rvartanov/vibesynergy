"""Settings → Publishing and sync → "Send missing activities" (#559): the Garmin switch is
greyed with its reason while Garmin is not linked, then works by keyboard with the ledger list
behind a tap and Undo for what was sent; axe clean and no sideways scroll at 390 px. A
throwaway portal with synthetic data."""

import json
from datetime import UTC, datetime

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import garmin_rides
from vibesynergy.store.schema import garmin_upload_ledger

pytestmark = pytest.mark.integration

WHEN = datetime(2026, 12, 9, 19, 30, tzinfo=UTC)


def _ledger(runtime) -> None:
    rows = (
        ("r1", "sent", 7001, "Example ride"),
        ("strava:1", "no_file", None, "Example run"),
        ("files:fit-1", "skipped", None, "Example swim"),
    )
    with runtime.engine.begin() as conn:
        for key, state, garmin_id, name in rows:
            conn.execute(
                garmin_upload_ledger.insert().values(
                    icu_activity_id=key,
                    state=state,
                    garmin_activity_id=garmin_id,
                    name=name,
                    start_utc=WHEN,
                    elapsed_s=3600.0,
                    created_at=WHEN,
                    updated_at=WHEN,
                )
            )


def test_the_send_missing_part_at_phone_width(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    garmin_rides.set_enabled(runtime.settings.data_dir, True, WHEN)
    _ledger(runtime)
    removed: list[str] = []
    monkeypatch.setattr(
        garmin_rides, "remove", lambda engine, key, api_for: removed.append(key) or True
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        page.on("dialog", lambda dialog: dialog.accept())
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/settings/sync")
        part = page.locator("[data-send-missing]")
        part.wait_for()
        switch = part.get_by_label("Send activities that are missing on Garmin")
        # Garmin is not linked in this portal: greyed, with its reason.
        assert switch.is_disabled()
        assert "Connect Garmin first" in part.inner_text()
        assert "09-12-2026" in part.inner_text() and "1 sent · 2 skipped" in part.inner_text()
        part.locator("summary").click()
        assert "No original file" in part.inner_text()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1

        # With Garmin linked the switch works and Undo is for the sent item only.
        monkeypatch.setattr(garmin_rides, "garmin_ready", lambda rt: True)
        page.reload()
        page.wait_for_load_state("networkidle")
        part = page.locator("[data-send-missing]")
        part.wait_for()
        if not part.locator("details").evaluate("e => e.open"):  # kept open over the reload
            part.locator("summary").click()
        switch = part.get_by_label("Send activities that are missing on Garmin")
        assert switch.is_enabled() and switch.is_checked()
        assert part.locator("[data-ride-remove]").count() == 1
        switch.focus()
        page.keyboard.press("Space")
        part.get_by_text("Saved.").wait_for()
        assert not garmin_rides.enabled(runtime.settings.data_dir)
        # Strava-only activities: a second box, usable only with the switch on.
        strava = part.get_by_label("Also send activities that are only on Strava")
        assert strava.is_disabled() and not strava.is_checked()
        switch.focus()
        page.keyboard.press("Space")
        part.get_by_text("Saved. Only activities from now on are sent.").wait_for()
        assert strava.is_enabled()
        strava.focus()
        page.keyboard.press("Space")
        status = part.locator("[data-send-missing-status]")
        expect(status).to_have_text("Saved.")
        assert garmin_rides.strava_enabled(runtime.settings.data_dir)
        part.locator("[data-ride-remove]").click()
        part.get_by_text("Removed from Garmin.").wait_for()
        assert removed == ["r1"]
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert not errors, errors
        browser.close()
