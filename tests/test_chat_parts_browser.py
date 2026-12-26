"""Parts of the app under an answer of the AI coach on a phone (#1049): the week, the month and a
day look and work as on their own page (a workout folds open on its steps, an item opens its
sheet), and a page is a button. The model is a scripted fake; the calendar is made up."""

import json
import os
from urllib.parse import urlparse

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_chat import DAY as TODAY
from test_chat import NOW, FakeModel, enable, said, tool_use
from test_chat_functions import freeze
from test_week_view_browser import PLAN_ITEM, PROGRESS

from vibesynergy.coach_runner import chat, chat_show
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration
CHAT = "dialog.chat-dialog[open]"
DAY = "2030-03-04"
STEPS = "Main set\n- 10m Z1 HR\n- 20m Z3 HR\n\n"


def schedule(start: str, end: str) -> dict:
    """Made-up days from ``start`` to ``end`` with one workout on ``DAY``."""
    from datetime import date, timedelta

    first, last = date.fromisoformat(start), date.fromisoformat(end)
    days = []
    for n in range((last - first).days + 1):
        day = str(first + timedelta(days=n))
        planned = (
            [
                {
                    "session_id": "s1",
                    "title": "Tempo run",
                    "sport": "running",
                    "status": "planned",
                    "planned_s": 1800,
                    "description": STEPS,
                    "done": [],
                }
            ]
            if day == DAY
            else []
        )
        days.append({"date": day, "planned": planned, "done": [], "skipped": []})
    base = {"today": DAY, "editable": True, "weeks": [], "week_planned": {}}
    return {**base, "races": [], "events": [], "days": days}


@pytest.mark.parametrize(("width", "scheme"), [(375, "light"), (320, "dark")])
def test_parts_of_the_app_in_the_chat(runtime, monkeypatch, width, scheme):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: TODAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)
    asks = [{"part": "week"}, {"part": "month"}, {"part": "day"}, {"part": "activities"}]
    asks.append({"part": "page", "page": "gear"})
    script = [tool_use(chat_show.TOOL, a, n) for n, a in enumerate(asks, 1)]
    chat.send(runtime, "Laat zien", client=FakeModel(*script, said("Kijk maar.")), background=False)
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

        def days(route):
            if urlparse(route.request.url).path != "/api/schedule":
                return route.fallback()
            ask = dict(p.split("=") for p in urlparse(route.request.url).query.split("&"))
            body = {"data": schedule(ask["start"], ask["end"]), "meta": {}}
            route.fulfill(content_type="application/json", body=json.dumps(body))

        page.route("**/api/schedule?*", days)
        done = {"data": PROGRESS, "meta": {}}
        page.route("**/api/schedule/progress*", lambda route: route.fulfill(json=done))
        item = {"data": {**PLAN_ITEM, "date": DAY, "today": DAY}, "meta": {}}
        page.route("**/api/calendar-items/**", lambda route: route.fulfill(json=item))
        page.route("**/api/plan/session/skip*", lambda route: route.fulfill(json={"data": {}}))
        shots = os.environ.get("PART_SHOT")
        try:
            page.goto(f"{base}/#/planning")
            page.locator("header .chat-open").click()
            slots = page.locator(f"{CHAT} .chat-part-slot")
            slots.nth(4).locator("a").wait_for(timeout=10000)
            assert slots.count() == 5
            assert slots.nth(4).locator("a").get_attribute("href") == "#/gear"
            slots.nth(0).locator(".wv-item").first.wait_for()
            slots.nth(1).locator(".sched-cell").first.wait_for()
            slots.nth(3).locator(".chat-part-link").wait_for()
            address = page.url
            workout = slots.nth(2).locator(".sched-details")
            workout.locator("summary").tap()
            workout.locator(".workout-steps li").first.wait_for()
            layout_settled(page, width)
            assert run_axe(page) == []
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
            if shots:
                for n in range(5):
                    slots.nth(n).screenshot(path=f"{shots}/part{width}-{n}.png")

            # With an AI coach, the week offers to talk it over, as in the calendar.
            assert slots.nth(0).locator("[data-week-talk]").count() == 1
            # A filter redraws the week only: its title and link stay.
            sport = slots.nth(0).locator(".wv-sport[data-wv-filter]").first
            sport.evaluate("el => el.click()")  # its row is inside the closed week bar
            slots.nth(0).locator(".wv-filter").wait_for()
            assert slots.nth(0).locator(".chat-part-title").count() == 1
            assert slots.nth(0).locator(".chat-part-link").count() == 1
            slots.nth(0).locator(".wv-filter button").tap()

            # Another day of the month shows below the grid; the address stays as it was.
            slots.nth(1).locator(".sched-cell[data-day='2030-03-06']").tap()
            assert "06-03-2030" in slots.nth(1).locator("[data-sched-day] h2").inner_text()
            assert page.url == address
            # A tap on an item opens the calendar's own sheet, above the chat.
            slots.nth(0).locator("[data-item-open]").first.tap()
            sheet = page.locator("dialog.item-sheet[open]")
            sheet.locator("[data-plan-skip]").tap()
            sheet.locator("[data-plan-skip-yes]").tap()
            # The part draws itself again and says what happened, with the way back.
            slots.nth(0).locator("[data-item-notice] [data-plan-put-back]").wait_for()
            assert page.locator(CHAT).count() == 1 and page.url == address
            assert errors == []
        finally:
            browser.close()
