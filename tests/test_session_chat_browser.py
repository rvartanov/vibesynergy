"""A planned session opens its AI coach function from the sheet (#382).

Synthetic sessions, frozen clocks and a scripted coach; no real model is called.
The phone flow works by touch and keyboard and both dialogs pass axe.
"""

from datetime import timedelta
from urllib.parse import urlsplit

import pytest
from browser_helpers import (
    axe_script,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_calendar_overview_browser import _plan
from test_chat import DAY, KEY, NOW, FakeModel, said, tool_use
from test_chat_functions import freeze
from test_replan_task import _today

from vibesynergy.coach_runner import runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model

pytestmark = pytest.mark.integration

PHONE = {"width": 375, "height": 812}
SHEET = "dialog.item-sheet[open]"
CHAT = "dialog.chat-dialog[open]"
BUTTON = f"{SHEET} [data-session-talk]"


@pytest.fixture
def session_page(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    monkeypatch.setattr("test_replan_task.utc_now", lambda: NOW)
    today = _today(runtime)
    _plan(runtime, today - timedelta(days=1))
    sessions = {}
    for offset in (-1, 0, 2):
        day = today + timedelta(days=offset)
        made = plan_model.set_session(
            runtime.engine,
            session_id=None,
            day=day,
            name="Synthetic easy run",
            sport="Run",
            description="Easy run\n\nMain set\n- 30m Z2 HR",
            reason="Synthetic session",
            author="athlete",
        )
        sessions[offset] = (day, made["session_id"])
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(runtime, {"enabled": True})
    fake = FakeModel(
        tool_use(
            "chat_function_start",
            {"function": "session", "ask": ["action", "request"]},
        ),
        said("Wil je deze sessie verplaatsen, ruilen of overslaan?"),
    )
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        page.clock.set_fixed_time(NOW)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            yield page, base, sessions, fake
            assert not errors, errors
        finally:
            browser.close()


def _open_sheet(page, base, session):
    day, ident = session
    page.goto(f"{base}/#/schedule?view=week&list=1&date={day.isoformat()}")
    page.wait_for_function(
        "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash",
        timeout=20000,
    )
    opener = page.locator(f"#view [data-item-open='plan:{ident}']")
    opener.wait_for(state="attached", timeout=10000)
    # Overview keeps past days collapsed; expose that day's row before tapping it.
    # The calendar's week has no folded days; the tile on Today folds past ones.
    day_row = page.locator(f".wv-day[data-day='{day.isoformat()}'] > details")
    if day_row.count() and day_row.get_attribute("open") is None:
        day_row.locator(":scope > summary").click()
    opener.evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    opener.tap()
    page.locator(SHEET).wait_for(timeout=10000)
    assert page.locator(f"{SHEET} [data-plan-item]").get_attribute("data-plan-item") == (
        f"plan:{ident}"
    )
    layout_settled(page, PHONE["width"])


def _session_form(page):
    page.locator(SHEET).wait_for(state="detached", timeout=10000)
    page.locator(CHAT).wait_for(timeout=10000)
    form = page.locator(f'{CHAT} .chat-ask[data-function="session"]')
    form.locator("[data-chat-ask-send]").wait_for(timeout=30000)
    assert (
        "Met je keuzes voor \u2018Een geplande sessie aanpassen\u2019"
        in page.locator(f"{CHAT} .chat-mine").inner_text()
    )
    assert form.locator('[data-fn-field="action"]').is_visible()
    return form


def test_tap_opens_session_function_with_the_selected_session(session_page):
    page, base, sessions, fake = session_page
    _open_sheet(page, base, sessions[2])
    button = page.locator(BUTTON)
    assert button.is_visible()
    with page.expect_request(
        lambda request: (
            request.method == "POST" and urlsplit(request.url).path.endswith("/api/chat/messages")
        )
    ) as sent:
        button.tap()
    assert sent.value.post_data_json["form"] == {
        "function": "session",
        "answers": {"session_id": sessions[2][1]},
    }
    _session_form(page)
    assert len(fake.requests) == 2


@pytest.mark.parametrize("offset", [-1, 0], ids=["past", "today"])
def test_past_and_today_have_no_session_chat_button(session_page, offset):
    page, base, sessions, fake = session_page
    _open_sheet(page, base, sessions[offset])
    assert page.locator(BUTTON).count() == 0
    assert page.locator(CHAT).count() == 0
    assert not fake.requests


def test_keyboard_opens_session_chat_and_keeps_focus_inside(session_page):
    page, base, sessions, _ = session_page
    _open_sheet(page, base, sessions[2])
    assert tab_until(page, "() => document.activeElement?.matches('[data-session-talk]')")
    page.keyboard.press("Enter")
    _session_form(page)
    page.wait_for_function(
        "() => document.querySelector('dialog.chat-dialog[open]')"
        "?.contains(document.activeElement)",
        timeout=10000,
    )


def test_session_sheet_and_chat_function_form_are_axe_clean(session_page):
    page, base, sessions, _ = session_page
    _open_sheet(page, base, sessions[2])
    assert page.locator(BUTTON).is_visible()
    assert run_axe(page) == []
    page.locator(BUTTON).tap()
    _session_form(page)
    layout_settled(page, PHONE["width"])
    assert run_axe(page) == []
