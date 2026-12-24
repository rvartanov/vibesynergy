"""The text to publish under the AI coach's question, on a phone (#995). Synthetic data; the
model is a scripted fake and nothing is sent."""

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_chat import DAY, FakeModel, enable, said, send, tool_use
from test_publication import FakeProvider, ready

from vibesynergy.coach_runner import chat_publish
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import publication

pytestmark = pytest.mark.integration
CHAT = "dialog.chat-dialog[open]"


@pytest.mark.parametrize("width", [375, 320])
def test_the_exact_text_shows_under_the_question(runtime, monkeypatch, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    enable(runtime)
    ready(runtime)
    monkeypatch.setattr(publication, "provider", lambda *_: FakeProvider())
    monkeypatch.setattr(publication, "targets", lambda _rt: ["garmin"])
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    where = {"id": "garmin:1", "destination": "garmin"}
    publication.preview(runtime, *where.values())  # fills the plugin cache
    model = FakeModel(tool_use(chat_publish.PREVIEW, where), said("Zal ik dit op Garmin zetten?"))
    send(runtime, model, "Zet mijn training op Garmin")
    text = publication.preview(runtime, *where.values())["description"]
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": width, "height": 812}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(utc_now())
        try:
            page.goto(f"{base}/#/")
            page.locator(".chat-open").first.tap()
            card = page.locator(f"{CHAT} .chat-publish-slot .publication-description")
            card.wait_for(timeout=15000)
            assert card.text_content() == text
            layout_settled(page, width)
            assert run_axe(page) == []
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
        finally:
            browser.close()
