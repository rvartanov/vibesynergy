"""The notice after a move of the public address (#530) goes away with its button and stays
away after a reload. Made-up addresses; nothing leaves the test."""

from __future__ import annotations

import json

import pytest
from browser_helpers import portal_server, require_browser

from vibesynergy.core import public_address
from vibesynergy.core.config import load_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration
OLD = "https://old.example.test"
NEW = "https://new.example.test"


def test_the_notice_stays_away_after_dismissing_it(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    path = runtime.settings.config_path
    path.write_text(path.read_text() + f'\n[server]\npublic_url = "{NEW}"\n')
    runtime.settings = load_settings(path)
    data = runtime.settings.data_dir
    prefs.save(data, {"language": "en"})
    (data / public_address.FILE).write_text(json.dumps({"seen": NEW, "changed_from": OLD}))
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(f"{base}/#/settings/sources")
        notice = page.locator("[data-address-notice]")
        expect(notice).to_contain_text(f"{NEW}/mcp")
        # Without a restart waiting: the button must not depend on that banner.
        expect(page.locator(".settings-restart")).to_have_count(0)
        notice.get_by_role("button", name="Dismiss").click()
        expect(notice).to_have_count(0)
        assert public_address.changed(runtime.settings) is None
        page.reload()
        page.locator('section.card[data-source="garmin"]').wait_for()
        expect(notice).to_have_count(0)
        browser.close()
