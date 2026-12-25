"""An interactive chart under an answer of the AI coach on a phone (#1046): it draws the stored
values, changes its period, survives another page behind the chat, and reads well. Synthetic
data; the model is a scripted fake."""

import os

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_chat import DAY, NOW, FakeModel, enable, said, tool_use
from test_chat_chart import METRIC, fill
from test_chat_functions import freeze

from vibesynergy.coach_runner import chat, chat_chart
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration
CHAT = "dialog.chat-dialog[open]"
LINE = ".chat-chart-plot svg path[stroke-width='2']"


@pytest.mark.parametrize(("width", "scheme"), [(375, "light"), (320, "dark")])
def test_the_chart_in_the_chat(runtime, monkeypatch, width, scheme):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    fill(runtime, 200)
    fill(runtime, 200, "hr.resting", "bpm")
    enable(runtime)
    ask = {"metrics": [METRIC, "hr.resting"], "period": "last_28d"}
    fake = FakeModel(tool_use(chat_chart.TOOL, ask), said("Je hartslagvariatie is stabiel."))
    chat.send(runtime, "Hoe gaat mijn HRV?", client=fake, background=False)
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
        try:
            page.goto(f"{base}/#/planning")
            page.locator("header .chat-open").click()
            chart = page.locator(f"{CHAT} .chat-chart")
            small = chart.locator(".chat-chart-small")
            small.wait_for(timeout=10000)
            assert small.locator("b").all_inner_texts() == ["50 ms", "50 bpm"]
            assert small.bounding_box()["height"] < 160  # small first: the chat keeps the room
            assert run_axe(page) == []
            if shots := os.environ.get("CHART_SHOT"):
                page.screenshot(path=f"{shots}/{width}s.png")
            small.tap()
            chart.locator(LINE).first.wait_for(state="attached", timeout=10000)
            assert small.get_attribute("aria-expanded") == "true"
            assert chart.locator("[data-lines] p").count() == 2
            assert "gemiddeld" in chart.inner_text()
            month = chart.get_by_role("button", name="4 weken")
            assert month.get_attribute("aria-pressed") == "true"
            layout_settled(page, width)
            assert run_axe(page) == []
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
            # A tap on a day gives its value.
            chart.locator(".chat-chart-plot").tap(position={"x": 150, "y": 90})
            chart.locator(".chat-chart-plot b").first.wait_for()
            if shots := os.environ.get("CHART_SHOT"):
                page.screenshot(path=f"{shots}/{width}.png")
            # Another period; the table follows.
            chart.get_by_role("button", name="3 maanden").tap()
            page.wait_for_function(
                "() => document.querySelector('.chat-chart [aria-pressed=true]')"
                ".textContent === '3 maanden'"
            )
            chart.locator("summary").tap()
            assert chart.locator("tbody tr").count() > 10
            # Another page behind the chat takes its own charts away, not this one.
            page.evaluate("location.hash = '#/body'")
            page.wait_for_function("() => document.title.length > 0")
            page.wait_for_timeout(500)
            if page.locator(CHAT).count():
                assert chart.locator(LINE).count() >= 1
            assert errors == []
        finally:
            browser.close()
