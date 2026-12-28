"""Parts of the app under an answer of the AI coach on a phone (#1049): the week, the month and a
day look and work as on their own page (a workout folds open on its steps, an item opens its
sheet), and a page is a button. The model is a scripted fake; the calendar is made up."""

import json
import os
from urllib.parse import urlparse

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_activity_efforts import _run
from test_chat import DAY as TODAY
from test_chat import NOW, FakeModel, enable, said, tool_use
from test_chat_functions import freeze
from test_sleep_check import _other_night
from test_week_view_browser import PLAN_ITEM, PROGRESS

from vibesynergy.coach_runner import chat, chat_show
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import thresholds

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


@pytest.mark.parametrize(("width", "scheme"), [(375, "light"), (320, "dark")])
def test_an_activity_a_night_and_the_check_in(runtime, monkeypatch, width, scheme):
    """Each with the parts of its own page: the route and charts, laps and zones of an activity
    fold open, and an answer in the check-in is saved (#1049)."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: TODAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)
    _run(runtime, "run-1", "running", hr=[120.0 + n % 40 for n in range(600)])
    _other_night(runtime, TODAY)
    asks = [
        {"part": "activity", "id": "files:run-1"},
        {"part": "night"},
        {"part": "checkin"},
        {"part": "activity", "id": "files:run-1"},
    ]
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

        def track(route):
            """The recorded activity with a made-up route, laps and zones."""
            reply = route.fetch()
            body = reply.json()
            columns = body["data"]["stream_data"]["columns"]
            count = len(columns["elapsed_s"])
            columns["lat"] = [n / 10_000 for n in range(count)]
            columns["lon"] = [n / 10_000 for n in range(count)]
            body["data"]["laps"] = [
                {"lap_index": n, "moving_s": 300, "distance_m": 1000, "avg_speed": 3.3}
                for n in (1, 2)
            ]
            route.fulfill(response=reply, json=body)

        page.route("**/api/activity?*", track)
        shots = os.environ.get("PART_SHOT")
        try:
            page.goto(f"{base}/#/planning")
            page.locator("header .chat-open").click()
            slots = page.locator(f"{CHAT} .chat-part-slot")
            slots.nth(3).locator(".chat-part-link").wait_for(timeout=10000)
            run, night, checkin = (slots.nth(n) for n in range(3))
            assert run.locator(".facts").is_visible()
            assert run.locator("canvas, .streams").count() == 0  # small first
            run.locator("[data-activity-fold=track] > summary").tap()
            run.locator(".streams svg path").first.wait_for(state="attached")
            run.locator(".map canvas").wait_for(state="attached")
            layout_settled(page, width)
            assert run_axe(page) == []
            if shots:
                for n in range(3):
                    slots.nth(n).screenshot(path=f"{shots}/single{width}-{n}.png")
            # Another row takes its place, and the map and the charts are cleared away.
            run.locator("[data-activity-fold=laps] > summary").tap()
            assert run.locator("tbody tr").count() >= 2
            page.wait_for_function(
                "() => !document.querySelector('[data-track] .streams, [data-track] .map')"
            )
            # The colours follow the theme while the row is open.
            run.locator("[data-activity-fold=track] > summary").tap()
            run.locator(".streams svg path").first.wait_for(state="attached")
            page.evaluate("window.oldChart = document.querySelector('[data-track] .streams')")
            page.evaluate("document.documentElement.dataset.palette = 'test'")
            page.wait_for_function("() => !window.oldChart.isConnected")
            run.locator(".streams svg path").first.wait_for(state="attached")
            assert "workout-media" in run.locator("[data-workout-media]").get_attribute("class")
            # The chat closes with an open map and a half typed note: the map is cleared away,
            # the note comes back.
            run.locator("[data-note-open]").tap()
            run.locator("form [name=text]").fill("Halverwege")
            page.evaluate("window.oldTrack = document.querySelector('[data-track]')")
            page.keyboard.press("Escape")
            page.locator(CHAT).wait_for(state="hidden")
            page.locator("header .chat-open").click()
            run.locator("form [name=text]").wait_for()
            assert run.locator("form [name=text]").input_value() == "Halverwege"
            page.wait_for_function(
                "() => !window.oldTrack.isConnected && !window.oldTrack.innerHTML"
            )
            slots.nth(3).locator(".chat-part-link").wait_for()
            assert "Diep" in night.inner_text() and "7 u 30 min" in night.inner_text()
            with page.expect_response("**/api/diary/checkin*") as saved:
                checkin.locator(".ql-dot[data-field=mood][data-value='4']").tap()
            assert saved.value.ok
            assert saved.value.request.post_data_json == {"date": str(TODAY), "mood": 4}
            checkin.locator(".ok-text").wait_for()
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
            assert errors == []
        finally:
            browser.close()


@pytest.mark.parametrize(("width", "scheme"), [(375, "light"), (320, "dark")])
def test_a_measurement_and_an_activity_are_added_in_the_chat(runtime, monkeypatch, width, scheme):
    """The forms of the + button: what is typed survives closing the chat, Save says what was
    saved with Undo, and two forms do not share an id (#1049)."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: TODAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)
    parts = ("measurement", "add_activity", "measurement")
    script = [tool_use(chat_show.TOOL, {"part": p}, n) for n, p in enumerate(parts, 1)]
    chat.send(
        runtime, "Invoeren", client=FakeModel(*script, said("Vul maar in.")), background=False
    )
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
        shots = os.environ.get("PART_SHOT")
        try:
            page.goto(f"{base}/#/planning")
            page.locator("header .chat-open").click()
            slots = page.locator(f"{CHAT} .chat-part-slot")
            slots.nth(2).locator(".chat-part-link").wait_for(timeout=10000)
            measure, activity = slots.nth(0), slots.nth(1)
            ids = page.evaluate("[...document.querySelectorAll('[id]')].map((el) => el.id)")
            assert len(ids) == len(set(ids))
            assert page.evaluate("!document.activeElement.closest('.chat-part-slot')")
            layout_settled(page, width)
            assert run_axe(page) == []
            if shots:
                for n in range(2):
                    slots.nth(n).screenshot(path=f"{shots}/add{width}-{n}.png")

            # A girth is typed, the chat closes and opens again: it is still there.
            measure.locator("[name=quick_kind][value=sizes]").check(force=True)
            girth = measure.locator("[data-quick-kind=sizes] input").first
            girth.fill("81,5")
            page.evaluate("window.oldForm = document.querySelector('.chat-part-slot form')")
            page.keyboard.press("Escape")
            page.locator(CHAT).wait_for(state="hidden")
            page.locator("header .chat-open").click()
            page.wait_for_function("() => !window.oldForm.isConnected")
            page.wait_for_function(
                "() => document.querySelector('[data-quick-kind=sizes] input')?.value === '81,5'"
            )
            with page.expect_response("**/api/manual/sizes*") as sent:
                measure.locator("[type=submit]").tap()
            assert sent.value.ok
            measure.locator("[data-quick-undo]").tap()
            measure.get_by_text("Weer weggehaald.").wait_for()

            assert activity.locator("[name=date]").input_value() == str(TODAY)
            # The store checks with the real clock that an activity is not in the future.
            activity.locator("[name=date]").fill("2026-03-04")
            activity.locator("[name=minutes]").fill("40")
            with page.expect_response("**/api/manual/activity*") as sent:
                activity.locator("[type=submit]").tap()
            assert sent.value.ok
            assert sent.value.request.post_data_json["date"] == "2026-03-04"
            activity.locator("[data-quick-undo]").wait_for()
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
            assert errors == []
        finally:
            browser.close()


@pytest.mark.parametrize(("width", "scheme"), [(375, "light"), (320, "dark")])
def test_a_proposed_threshold_is_decided_in_the_chat(runtime, monkeypatch, width, scheme):
    """Take over, Undo and Ignore as on Zones & thresholds; another open proposal stays out of
    it, and Garmin only when ticked (#1049)."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: TODAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)

    def propose(sport, metric, value, unit):
        return {
            "sport": sport,
            "metric": metric,
            "value": value,
            "unit": unit,
            "summary": "Uit je test van gisteren.",
            "idempotency_key": f"made-up-{metric}",
        }

    name = "vibesynergy_coach_threshold_propose"
    script = [
        tool_use(name, propose("run", "lthr", 166, "bpm"), 1),
        tool_use(name, propose("bike", "ftp", 250, "W"), 2),
        tool_use(chat_show.TOOL, {"part": "threshold"}, 3),
        tool_use(name, propose("run", "vo2max", 52, ""), 4),
    ]
    chat.send(runtime, "Getest", client=FakeModel(*script, said("Kijk maar.")), background=False)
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
        shots = os.environ.get("PART_SHOT")
        try:
            page.goto(f"{base}/#/planning")
            page.locator("header .chat-open").click()
            slots = page.locator(f"{CHAT} .chat-part-slot")
            for n in range(4):  # each card loads by itself, in any order
                slots.nth(n).locator(".chat-part-link").wait_for(timeout=10000)
            run, bike, both = slots.nth(0), slots.nth(1), slots.nth(2)
            assert both.locator("[data-accept]").count() == 2
            bike.locator("[name=push-garmin]").check()
            assert run.locator("[data-accept]").count() == 1  # its own one only
            assert "166" in run.inner_text() and "250" not in run.inner_text()
            ids = page.evaluate("[...document.querySelectorAll('[id]')].map((el) => el.id)")
            assert len(ids) == len(set(ids))
            layout_settled(page, width)
            assert run_axe(page) == []
            if shots:
                run.screenshot(path=f"{shots}/threshold{width}-open.png")

            with page.expect_response("**/api/thresholds/*/accept*") as sent:
                run.locator("[data-accept]").tap()
            assert sent.value.ok
            assert sent.value.request.post_data_json["push"] == {
                "garmin": False,
                "intervals": False,
            }
            run.locator("[data-proposal-undo]").wait_for()
            assert "in gebruik" in run.inner_text()
            # The same proposal in another answer follows; what did not change keeps its ticks.
            both.locator("[data-proposal-undo]").wait_for()
            assert both.locator("[data-accept]").count() == 1
            assert bike.locator("[name=push-garmin]").is_checked()
            assert page.evaluate("document.activeElement.matches('[data-proposal-undo]')")
            layout_settled(page, width)
            assert run_axe(page) == []
            if shots:
                run.screenshot(path=f"{shots}/threshold{width}-used.png")
            run.locator("[data-proposal-undo]").tap()
            run.get_by_text("niet overgenomen").wait_for()
            bike.locator("[data-dismiss]").tap()
            bike.get_by_text("niet overgenomen").wait_for()
            both.get_by_text("niet overgenomen").nth(1).wait_for()
            assert both.locator("button").count() == 0
            assert bike.locator(".chat-part-link a").get_attribute("href") == "#/zones"

            # A metric without a row of its own on the page says what became of it too.
            other = slots.nth(3)
            assert "VO2max: 52" in other.inner_text() and "bpm" not in other.inner_text()
            other.locator("[data-accept]").tap()
            other.locator("[data-proposal-undo]").wait_for()
            thresholds.set_value(
                runtime.engine, sport="run", metric="vo2max", value=53, today=TODAY
            )

            # Opened again, an old answer says what became of it.
            page.reload()  # the open chat comes back by itself
            bike.get_by_text("niet overgenomen").wait_for()
            other.get_by_text("vervangen door een nieuwere waarde").wait_for()
            assert page.locator(f"{CHAT} [data-accept]").count() == 0
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
            assert errors == []
        finally:
            browser.close()


def fitness_days(rt) -> None:
    """Made-up runs with a heart rate on 20 days, so there is a form curve."""
    from datetime import UTC, datetime, timedelta

    records = []
    for age in range(1, 40, 2):
        day = TODAY - timedelta(days=age)
        start = datetime(day.year, day.month, day.day, 7, tzinfo=UTC)
        records.append(
            Activity(f"synthetic-{age}", start, day, "running", moving_s=3000,
                     distance_m=8000, avg_hr=145, max_hr=180, name=f"Synthetic {age}")
        )  # fmt: skip
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="runs",
        payload=b"x",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)


WHOLE = ("gear", "lab", "form", "bests", "progress", "events", "zones", "setup")


@pytest.mark.parametrize(("width", "scheme"), [(375, "light"), (320, "dark")])
def test_pages_stand_in_the_chat_as_they_are(runtime, monkeypatch, width, scheme):
    """Pages under an answer, with one of them behind the chat: nothing shares an id, the
    title and the address stay, a change is saved, and what is typed comes back (#1049)."""
    chrome = require_browser()
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: TODAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)
    fitness_days(runtime)
    script = [tool_use(chat_show.TOOL, {"part": p}, n) for n, p in enumerate((*WHOLE, "lab"), 1)]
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
        shots = os.environ.get("PART_SHOT")
        try:
            page.goto(f"{base}/#/gear")
            page.locator("#view [data-gear-own-open]").wait_for()
            title, address = page.title(), page.url
            page.locator("header .chat-open").click()
            slots = page.locator(f"{CHAT} .chat-part-slot")
            for n in range(len(WHOLE) + 1):
                slots.nth(n).locator(".chat-part-link").wait_for(timeout=15000)
            gear, lab, form = slots.nth(0), slots.nth(1), slots.nth(2)
            form.locator(".form-chart svg").wait_for()
            layout_settled(page, width)
            ids = page.evaluate(
                "[...document.querySelectorAll('[id]')].filter((e) => !e.closest('svg'))"
                ".map((e) => e.getAttribute('id'))"
            )
            assert sorted(i for i in set(ids) if ids.count(i) > 1) == []
            assert (page.title(), page.url) == (title, address)
            assert run_axe(page) == []
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
            if shots:
                for n, name in enumerate(WHOLE):
                    slots.nth(n).screenshot(path=f"{shots}/whole{width}-{name}.png")

            # A period is chosen in the part itself.
            with page.expect_response("**/api/training?*") as asked:
                form.locator("[name=period-preset]").select_option("last_6m")
            assert "6m" in asked.value.url
            form.locator(".form-chart svg").wait_for()
            assert page.url == address

            # Gear of your own is added; the page behind the chat keeps its charts and place.
            gear.locator("[data-gear-own-open]").tap()
            gear.locator("[name=own_name]").fill("Paddles")
            gear.locator("[data-gear-own] [type=submit]").tap()
            gear.locator(".gear-item").wait_for()
            # What you can use: a tick off and a period away, not saved yet.
            can = gear.locator("[data-available]")
            can.locator("> summary").tap()
            can.locator("[name=available][value=fins]").uncheck()
            can.locator("[data-away-open]").tap()
            can.locator("[data-away-item]").select_option("band")
            can.locator("[data-away-from]").fill("2030-03-10")
            can.locator("[data-away-to]").fill("2030-03-12")
            can.locator("[data-away-add]").tap()
            gear.locator("[name=note]").fill("Rode banden")
            # The same part in another answer, and the page behind it, keep their own.
            other = slots.nth(len(WHOLE))
            other.locator("[data-lab-add]").tap()
            other.locator("form [name=value]").fill("4,2")
            # A lab result is typed; the chat closes and opens again.
            lab.locator("[data-lab-add]").tap()
            lab.locator("form [name=value]").fill("8,5")
            # And a threshold: its sport is folded, the field behind its own button.
            zones = slots.nth(WHOLE.index("zones"))
            run = zones.locator("[data-sport-card=run]")
            run.locator("summary").first.tap()
            run.locator("[data-edit=lthr]").tap()
            run.locator("[name=value]").fill("171")
            page.evaluate("window.oldPart = document.querySelector('.chat-part-slot')")
            page.keyboard.press("Escape")
            page.locator(CHAT).wait_for(state="hidden")
            page.locator("header .chat-open").click()
            page.wait_for_function("() => !window.oldPart.isConnected")
            kept = [(gear, "note", "Rode banden"), (lab, "value", "8,5"), (other, "value", "4,2")]
            kept.append((zones, "value", "171"))
            offer = gear.locator("[data-unsaved-restore^=gear-available] [data-unsaved-yes]")
            offer.tap()
            assert not can.locator("[name=available][value=fins]").is_checked()
            assert can.locator("[data-away-list] [data-away-remove]").count() == 1
            can.locator("[type=submit]").tap()
            can.locator("[data-available-status]").get_by_text("Opgeslagen").wait_for()
            for slot, field, typed in kept:
                slot.locator("[data-unsaved-yes]").tap()
                assert slot.locator(f"form [name={field}]").first.input_value() == typed
            gear.locator("[data-gear-form] [type=submit]").tap()
            gear.get_by_text("Opgeslagen.").wait_for()
            # Cancel in one answer leaves what was typed in the other.
            layout_settled(page, width)  # the saved gear above it redraws: a tap could miss
            cancel = lab.locator("[data-lab-cancel]")
            for _ in range(3):  # a part above it can still redraw between the look and the tap
                cancel.tap()
                try:
                    cancel.wait_for(state="hidden", timeout=3000)
                    break
                except PlaywrightTimeout:
                    layout_settled(page, width)
            assert cancel.is_hidden()
            drafts = page.evaluate("JSON.stringify(Object.entries(sessionStorage))")
            assert "4,2" in drafts
            assert "8,5" not in drafts
            assert errors == []
        finally:
            browser.close()


def test_a_sheet_opens_above_the_chat_on_a_wide_screen(runtime, monkeypatch):
    """On a wide screen a sheet is a side panel; over the chat it would lie behind it (#1049)."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)
    script = [tool_use(chat_show.TOOL, {"part": "events"}, 1), said("Kijk maar.")]
    chat.send(runtime, "Laat zien", client=FakeModel(*script), background=False)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        try:
            page.goto(f"{base}/#/planning/events")
            page.locator("#view .page-head").wait_for()
            page.locator("header .chat-open").click()
            page.locator(f"{CHAT} .page-part").get_by_role("button", name="Wedstrijd").click()
            sheet = page.locator("dialog.item-sheet[open]")
            sheet.locator("[name=name]").click(timeout=10000)
            page.keyboard.type("Testloop")
            assert sheet.locator("[name=name]").input_value() == "Testloop"
            sheet.locator("[data-item-close]").click()
            sheet.locator("[data-item-leave-yes]").click()
            # On the page itself it is the side panel, as before.
            page.keyboard.press("Escape")
            page.locator(CHAT).wait_for(state="hidden")
            page.locator("#view").get_by_role("button", name="Wedstrijd").click()
            page.locator("dialog.item-panel[open]").wait_for()
        finally:
            browser.close()
