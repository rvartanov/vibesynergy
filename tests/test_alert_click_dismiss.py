"""A notice at the top goes away once its link is clicked, as with its close button.

The notice is made up."""

from __future__ import annotations

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.core.config import load_settings
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

ALERTS = {
    "data": {
        "open": [
            {
                "key": "made-up:notice",
                "kind": "notice",
                "level": "warn",
                "text": "A made-up notice",
                "link": "#/settings",
            }
        ],
        "recent": [],
    }
}


def test_clicking_a_notice_link_hides_the_notice(tmp_path, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    config = tmp_path / "config.toml"
    config.write_text('[user]\ntimezone = "Europe/Amsterdam"\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "data"))
    rt = Runtime.open(load_settings())
    rt.migrate()
    try:
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            page = browser.new_page()
            page.route(
                "**/alerts",
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body=json.dumps(ALERTS)
                ),
            )
            page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
            notice = page.locator(".header-warn-notices a", has_text="A made-up notice")
            notice.wait_for(timeout=20000)
            notice.click()
            page.wait_for_function("location.hash.startsWith('#/settings')", timeout=10000)
            page.locator(".header-warn-notices").wait_for(state="detached", timeout=10000)
            stored = page.evaluate("localStorage.getItem('vibesynergy-dismissed-alerts')")
            assert "made-up:notice" in stored
            # Still gone after a reload: the dismissal is remembered on this device.
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            assert page.locator(".header-warn-notices").count() == 0
            browser.close()
    finally:
        rt.close()


def test_a_workout_that_is_not_on_garmin_stays_at_the_top(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    text = "Not right on your Garmin: made-up core (Mon 09-11-2026). See why and try again."
    others = [
        {"key": f"made-up:{n}", "kind": "notice", "level": "warn", "text": f"Other {n}"}
        for n in (1, 2)
    ]
    delivery = {
        "key": "garmin_delivery",
        "kind": "garmin_delivery",
        "level": "warn",
        "text": text,
        "link": "#/schedule?view=week",
    }
    shown = {"data": {"open": [*others, delivery], "recent": []}}
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.add_init_script(axe_script())
        page.route("**/alerts", lambda route: route.fulfill(json=shown))
        page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
        first = page.locator(".header-warn-notices > *").first
        expect(first).to_contain_text(text, timeout=20000)
        expect(first.get_by_role("button")).to_have_count(0)
        assert run_axe(page) == []
        first.get_by_role("link").click()
        page.wait_for_url("**/#/schedule?view=week")
        expect(first).to_contain_text(text)
        shown["data"]["open"] = others  # solved
        page.evaluate("window.dispatchEvent(new Event('vibesynergy-alerts'))")
        expect(first).to_contain_text("Other 1")
        browser.close()
