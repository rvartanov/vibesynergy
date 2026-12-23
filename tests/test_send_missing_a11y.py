"""Settings → Publishing and sync → "Send missing activities" (#559): the Garmin and Strava
switches are greyed with their reason while the service is not linked, then work by keyboard
with the ledger list behind a tap and Undo for what was sent (Strava also greyed when it may not
add activities, with the button that grants it); axe clean and no sideways scroll at 390 px. A
throwaway portal with synthetic data."""

import json
from datetime import UTC, datetime

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import garmin_rides, intervals_uploads, strava_uploads
from vibesynergy.store.schema import garmin_upload_ledger, sync_upload_ledger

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
        part = page.locator("[data-send-missing][data-target=garmin]")
        part.wait_for()
        switch = part.get_by_label("Send activities that are missing on Garmin")
        # Garmin is not linked in this portal: greyed, with its reason.
        assert switch.is_disabled()
        assert "Connect Garmin first" in part.inner_text()
        # Strava is not linked either: greyed, with its own reason.
        strava = page.locator("[data-send-missing][data-target=strava]")
        assert strava.get_by_label("Send activities that are missing on Strava").is_disabled()
        assert "Connect Strava first" in strava.inner_text()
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
        part = page.locator("[data-send-missing][data-target=garmin]")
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


def test_the_strava_target_asks_for_permission_and_undo_points_to_strava(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with runtime.engine.begin() as conn:
        conn.execute(
            sync_upload_ledger.insert().values(
                target="strava",
                activity_key="garmin:9001",
                state="sent",
                remote_id="555001",
                name="Example ride",
                start_utc=WHEN,
                elapsed_s=3600.0,
                created_at=WHEN,
                updated_at=WHEN,
            )
        )
    strava_uploads.set_enabled(runtime.settings.data_dir, True, WHEN)
    monkeypatch.setattr(strava_uploads, "connected", lambda rt: True)
    monkeypatch.setattr(strava_uploads, "may_write", lambda secrets_dir: False)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 320, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        page.on("dialog", lambda dialog: dialog.accept())
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/settings/sync")
        part = page.locator("[data-send-missing][data-target=strava]")
        part.wait_for()
        assert part.get_by_label("Send activities that are missing on Strava").is_disabled()
        assert "Strava needs permission to add activities" in part.inner_text()
        assert part.get_by_role("button", name="Allow adding activities").is_visible()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1

        monkeypatch.setattr(strava_uploads, "may_write", lambda secrets_dir: True)
        page.reload()
        page.wait_for_load_state("networkidle")
        part = page.locator("[data-send-missing][data-target=strava]")
        part.wait_for()
        switch = part.get_by_label("Send activities that are missing on Strava")
        assert switch.is_enabled() and switch.is_checked()
        assert part.get_by_role("button", name="Allow adding activities").count() == 0
        if not part.locator("details").evaluate("e => e.open"):
            part.locator("summary").click()
        part.get_by_role("button", name="Undo").click()
        part.get_by_text("Taken off the list. Delete the activity on Strava yourself.").wait_for()
        link = part.get_by_role("link", name="Open it on Strava")
        assert link.get_attribute("href") == "https://www.strava.com/activities/555001"
        assert strava_uploads.LEDGER.one(runtime.engine, "garmin:9001")["state"] == "removed"
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert not errors, errors
        browser.close()


def test_the_intervals_target_is_greyed_then_undo_deletes_there(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    from vibesynergy.sources.intervals_icu import client as icu_client

    deleted: list[str] = []

    class FakeIcu:
        def delete_activity(self, ident):
            deleted.append(ident)

    monkeypatch.setattr(
        icu_client.IntervalsIcuClient, "from_env", classmethod(lambda c, **k: FakeIcu())
    )
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with runtime.engine.begin() as conn:
        conn.execute(
            sync_upload_ledger.insert().values(
                target="intervals",
                activity_key="garmin:9001",
                state="sent",
                remote_id="i555",
                name="Example ride",
                start_utc=WHEN,
                elapsed_s=3600.0,
                created_at=WHEN,
                updated_at=WHEN,
            )
        )
    intervals_uploads.set_enabled(runtime.settings.data_dir, True, WHEN)
    monkeypatch.setattr(intervals_uploads, "connected", lambda rt: False)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 320, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        page.on("dialog", lambda dialog: dialog.accept())
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/settings/sync")
        part = page.locator("[data-send-missing][data-target=intervals]")
        part.wait_for()
        assert part.get_by_label("Send activities that are missing on intervals.icu").is_disabled()
        assert "Connect intervals.icu first" in part.inner_text()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1

        monkeypatch.setattr(intervals_uploads, "connected", lambda rt: True)
        page.reload()
        page.wait_for_load_state("networkidle")
        part = page.locator("[data-send-missing][data-target=intervals]")
        part.wait_for()
        assert part.get_by_label("Send activities that are missing on intervals.icu").is_enabled()
        if not part.locator("details").evaluate("e => e.open"):
            part.locator("summary").click()
        part.get_by_role("button", name="Remove from intervals.icu").click()
        part.get_by_text("Removed from intervals.icu.").wait_for()
        assert deleted == ["i555"]
        assert intervals_uploads.LEDGER.one(runtime.engine, "garmin:9001")["state"] == "removed"
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert not errors, errors
        browser.close()


def test_the_plan_copy_switch_on_the_intervals_card(runtime, monkeypatch):
    """#207: on by default, saved at once by keyboard, and it says what happens."""
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    from vibesynergy.query import plan_model

    data_dir = runtime.settings.data_dir
    prefs.save(data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 320, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/settings/sources")
        card = page.locator("section.card[data-source=intervals_icu]")
        switch = card.get_by_label("Copy my plan to intervals.icu")
        switch.wait_for()
        assert switch.is_checked()
        switch.focus()
        page.keyboard.press("Space")
        card.get_by_text("Saved. It takes effect once intervals.icu is connected.").wait_for()
        assert not plan_model.copy_enabled(data_dir)
        page.keyboard.press("Space")
        expect(switch).to_be_checked()
        page.wait_for_function(
            "fetch('/api/prefs').then(r => r.json())"
            ".then(r => r.data['intervals_icu.plan_copy'] === true)"
        )
        # Connected: the line says when the copies go and come back.
        switch.evaluate("e => { e.dataset.connected = ''; }")
        page.keyboard.press("Space")
        card.get_by_text("Saved. The copies from tomorrow on are removed").wait_for()
        page.keyboard.press("Space")
        card.get_by_text("Saved. Your plan is copied within a few minutes.").wait_for()
        assert plan_model.copy_enabled(data_dir)
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1
        assert not errors, errors
        browser.close()
