"""Exercise drawings under an answer of the AI coach on a phone (#1046): a row per exercise with
its drawings, a tap opens the explanation. The model is a scripted fake."""

import os

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_chat import NOW, FakeModel, enable, said, tool_use
from test_chat_functions import freeze

from vibesynergy.coach_runner import chat, chat_show
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import exercise_library, exercise_pictures

pytestmark = pytest.mark.integration
CHAT = "dialog.chat-dialog[open]"
LOADED = (
    "() => [...document.querySelectorAll('.chat-exercise > summary img')]"
    ".every(i => i.naturalWidth > 0)"
)


@pytest.mark.parametrize(("width", "scheme"), [(375, "light"), (320, "dark")])
def test_the_drawings_in_the_chat(runtime, monkeypatch, width, scheme):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)
    sets = exercise_pictures.shown(None)
    entries = exercise_library.load(None).entries
    bare = next(k for k in entries if not exercise_pictures.pictures(sets, k, "nl"))
    ask = {"part": "exercises", "exercises": ["glute_bridge", bare]}
    fake = FakeModel(tool_use(chat_show.TOOL, ask), said("Doe ze rustig."))
    chat.send(runtime, "Leg de oefeningen uit", client=fake, background=False)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": width, "height": 812},
            is_mobile=True,
            has_touch=True,
            color_scheme=scheme,
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        shots = os.environ.get("EXERCISE_SHOT")
        try:
            page.goto(f"{base}/#/planning")
            page.locator("header .chat-open").click()
            rows = page.locator(f"{CHAT} .chat-exercise")
            rows.first.wait_for(timeout=10000)
            assert rows.count() == 2
            page.wait_for_function(LOADED)
            assert rows.nth(0).locator("summary img").count() == 2
            assert rows.nth(1).locator("summary img").count() == 0
            assert rows.nth(0).bounding_box()["height"] < 90  # small first
            assert page.locator(f"{CHAT} .chat-exercises-slot > .sub a").count() >= 1  # licence
            assert run_axe(page) == []
            if shots:
                page.screenshot(path=f"{shots}/exercise{width}s.png")
            rows.nth(0).locator("summary").tap()
            rows.nth(0).locator(".exercise-cue").wait_for()
            layout_settled(page, width)
            assert run_axe(page) == []
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
            if shots:
                page.screenshot(path=f"{shots}/exercise{width}.png")
            assert errors == []
        finally:
            browser.close()
