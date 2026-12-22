"""The "texts" function of the chat on a phone (#665): the button at an activity's name and
texts opens the chat; the proposal is a card with Undo, or with Use this text when saving
would send it. Synthetic data; the model is a scripted fake."""

from urllib.parse import urlsplit

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_chat import DAY, NOW, FakeModel, enable, said, tool_use
from test_chat_functions import freeze
from test_evidence import put

from vibesynergy.coach_runner import runner
from vibesynergy.model import Activity
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import text_sync, workout_texts

pytestmark = pytest.mark.integration
CHAT = "dialog.chat-dialog[open]"
ID = "garmin:example"
NAME = "Ochtendrondje"
PUBLIC = "Lekker rondje met tegenwind op de terugweg, en daarna koffie."


@pytest.mark.parametrize("width", [375, 320])
@pytest.mark.parametrize("sent", [False, True], ids=["saved", "shown-first"])
def test_texts_card(runtime, monkeypatch, width, sent):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    put(
        runtime,
        "garmin",
        Activity("example", NOW, DAY, "running", name="Synthetic run", elapsed_s=1800),
    )
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)
    monkeypatch.setattr(text_sync, "goes_out", lambda rt, activity_id: sent)
    fake = FakeModel(
        tool_use("chat_texts_propose", {"activity_id": ID, "name": NAME, "public": PUBLIC}),
        said("Dit is mijn voorstel."),
    )
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)

    def public() -> str:
        return workout_texts.texts(runtime.engine, ID)["public"]["text"]

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": width, "height": 812}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        try:
            page.goto(f"{base}/#/activity/{ID}")
            button = page.get_by_role("button", name="Laat je AI-coach het schrijven")
            button.wait_for()
            layout_settled(page, width)
            assert run_axe(page) == []
            with page.expect_request(
                lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
            ) as asked:
                button.tap()
            assert asked.value.post_data_json["form"] == {
                "function": "texts",
                "answers": {"activity_id": ID},
            }
            card = page.locator(f"{CHAT} .chat-texts-slot .fn-card")
            card.wait_for(timeout=30000)
            assert PUBLIC in card.inner_text()
            layout_settled(page, width)
            assert run_axe(page) == []
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
            if sent:
                assert public() == ""
                card.get_by_role("button", name="Deze tekst gebruiken").tap()
                card.get_by_text("Opgeslagen. Het gaat naar").wait_for()
                assert public() == PUBLIC
            else:
                assert public() == PUBLIC
                card.get_by_text("Opgeslagen. Er wordt niets verstuurd.").wait_for()
            card.get_by_role("button", name="Ongedaan maken").tap()
            card.get_by_text("Ongedaan gemaakt.").wait_for()
            assert public() == ""
            card.locator("summary").tap()
            layout_settled(page, width)
            assert run_axe(page) == []
        finally:
            browser.close()
