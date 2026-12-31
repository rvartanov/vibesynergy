"""The week's "target vs. feasible" line (#679 P04) in a browser: one quiet line under the week
header with an icon that has a name, three choices (the change that fits, the target, leave it)
and the numbers behind a native "Details"; greyed with its reason where a choice cannot fit;
"leave it" and a changed target take the line away, with an undo for the target. Axe clean,
touch targets of 44 px, one row of three at 375 px and a column at 320 px, nothing sideways.

The week is served by the test (``page.route``): Monday 07-12-2026 to Sunday 13-12-2026, today
Thursday 10-12-2026. All of it is made up."""

from __future__ import annotations

import copy
import json
from urllib.parse import urlparse

import pytest
from browser_helpers import forget_open_parts, portal_server, require_browser
from test_dashboard_phone import _seed
from test_week_view_browser import (
    PLANNING,
    PROGRESS,
    SCHEDULE,
    START,
    TODAY,
    _clean,
    _open,
)

from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

LITTLE_ROOM = {
    "target_min": 720.0,
    "feasible_min": 300.0,
    "feasible_max": 630.0,
    "counted_min": 630.0,
    "non_counting_min": 40.0,
    "covers": "all",
    "reason": "maxima_below_target",
    "kept": False,
    "target_to": 630.0,
}
TOO_MUCH = {
    **LITTLE_ROOM,
    "target_min": 210.0,
    "feasible_min": 269.0,
    "feasible_max": None,
    "counted_min": 269.0,
    "reason": "minima_above_target",
    "target_to": 269.0,
}
LINE = "[data-hours-line]"


def _serve(page, detail, *, coach: bool = True, free_day: bool = False) -> dict:
    """Serve the week with ``detail`` on its plan week; the choices answer like the server."""
    state = {"detail": detail, "posts": []}
    schedule = copy.deepcopy(SCHEDULE)
    if free_day:
        schedule["events"] = []
        schedule["days"][-3]["planned"] = []  # Friday, Saturday: nothing planned
    planning = copy.deepcopy(PLANNING)

    def handle(route) -> None:
        request = route.request
        path = urlparse(request.url).path
        if path.endswith("/api/meta"):
            reply = route.fetch().json()
            reply["data"]["today"] = TODAY
            reply["data"]["coach_chat"] = coach
            route.fulfill(json=reply)
        elif path.endswith("/api/plan/week/hours-choice"):
            body = json.loads(request.post_data)
            state["posts"].append(body)
            if body["choice"] == "keep":
                state["detail"] = {**state["detail"], "kept": True}
                route.fulfill(json={"data": {"monday": START, "kept": "720|300|630"}})
            else:
                state["before"] = state["detail"]
                state["detail"] = {**state["detail"], "reason": None}
                route.fulfill(json={"data": {"monday": START, "revision": 7, "target_min": 630.0}})
        elif path.endswith("/api/plan/revisions/7/revert"):
            state["posts"].append({"undo": 7})
            state["detail"] = state["before"]
            route.fulfill(json={"data": {"reverted": 7}})
        elif path.endswith("/api/schedule"):
            now = copy.deepcopy(schedule)
            if state.get("more"):  # something came in meanwhile
                now["events"] = [*now["events"], {**SCHEDULE["events"][0], "title": "Testloop"}]
            route.fulfill(json={"data": now, "meta": {}})
        elif path.endswith("/api/schedule/progress"):
            route.fulfill(json={"data": PROGRESS, "meta": {}})
        elif path.endswith("/api/planning"):
            week = planning["plan"]["weeks"][0]
            week["hours_detail"] = state["detail"] if state["detail"].get("reason") else None
            route.fulfill(json={"data": planning, "meta": {}})
        else:
            route.continue_()

    page.route("**/api/**", handle)
    return state


def _boxes(page) -> list[dict]:
    return page.locator(f"{LINE} .wv-hours-choices > *").evaluate_all(
        "(els) => els.map((e) => { const r = e.getBoundingClientRect();"
        " const b = e.querySelector('button') || e;"
        " return { x: r.x, y: r.y, h: b.getBoundingClientRect().height }; })"
    )


def test_the_line_names_the_gap_and_offers_three_choices(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        for width in (375, 320):
            forget_open_parts(runtime)
            browser, page, errors = _open(playwright, chrome, width)
            _serve(page, LITTLE_ROOM, free_day=True)
            page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
            line = page.locator(LINE)
            line.wait_for(timeout=20000)

            # The conclusion first, in words; the icon has a name; nothing says "week 50" twice.
            text = line.inner_text()
            assert "Your target is 12 h" in text and "10 h 30" in text, text
            icon = line.locator(".cal-ic")
            assert icon.get_attribute("role") == "img" and icon.get_attribute("aria-label")
            # The week header comes first, the line right under it, before the days.
            order = page.evaluate(
                """() => { const q = (s) => document.querySelector(s).getBoundingClientRect().top;
                return [q('[data-week-text]'), q('[data-hours-line]'), q('.wv-days')]; }"""
            )
            assert order == sorted(order), order

            # Three buttons: the change that fits, the target, leave it; 44 px high; one row at
            # 375 px, a column at 320 px.
            names = [b.inner_text() for b in line.locator(".wv-hours-choices button").all()]
            assert names == ["Add a day", "Lower the target", "Leave it"], names
            boxes = _boxes(page)
            assert all(b["h"] >= 44 for b in boxes), boxes
            rows = {round(b["y"]) for b in boxes}
            assert (len(rows) == 1) if width == 375 else (len(rows) == 3), (width, boxes)

            # The numbers are behind a closed native disclosure.
            details = line.locator("details.wv-hours-details")
            assert details.get_attribute("open") is None
            details.locator("summary").click()
            body = details.inner_text()
            for word in ("Target", "Feasible", "Counted", "Not counted", "maximum"):
                assert word in body, (word, body)
            _clean(page, width)
            assert not errors, errors
            browser.close()


def test_a_choice_that_cannot_fit_is_greyed_with_its_reason(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 375)
        _serve(page, LITTLE_ROOM)  # every coming day holds something: no free day
        page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
        page.locator(LINE).wait_for(timeout=20000)
        off = page.locator(f"{LINE} [data-hours-off='fit-day']")
        assert off.get_attribute("aria-disabled") == "true"
        assert "No free day this week." in page.locator(f"{LINE} .wv-hours-off").inner_text()
        off.click(force=True)  # greyed: nothing happens
        assert page.locator(LINE).count() == 1
        _clean(page, 375)
        browser.close()

        # Without an AI coach the change that fits is greyed with that reason, never hidden.
        browser, page, errors = _open(playwright, chrome, 375)
        _serve(page, TOO_MUCH, coach=False)
        page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
        page.locator(LINE).wait_for(timeout=20000)
        names = [b.inner_text() for b in page.locator(f"{LINE} .wv-hours-choices button").all()]
        assert names == ["Shorter sessions", "Raise the target", "Leave it"], names
        assert "Your target is 3 h 30" in page.locator(LINE).inner_text()
        assert "from 4 h 29, no upper limit" not in page.locator(LINE).inner_text()  # in Details
        assert page.locator(f"{LINE} [data-hours-off='fit-short']").count() == 1
        assert "An AI coach is needed" in page.locator(f"{LINE} .wv-hours-off").inner_text()
        _clean(page, 375)
        assert not errors, errors
        browser.close()


def test_leave_it_and_a_changed_target_take_the_line_away(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 375)
        state = _serve(page, LITTLE_ROOM, free_day=True)
        page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
        page.locator(LINE).wait_for(timeout=20000)

        # The target moves at once, no "are you sure"; the line says what happened, with undo.
        page.locator(f"{LINE} [data-hours-choice='target']").click()
        page.locator(f"{LINE}[data-state='done']").wait_for()
        assert (
            "Target of this week is now 10 h 30 min (was 12 h 00 min)."
            in page.locator(LINE).inner_text()
        )
        assert state["posts"] == [{"monday": START, "choice": "target"}]
        _clean(page, 375)
        page.locator("[data-hours-undo='7']").click()
        page.locator(f"{LINE}[data-reason]").wait_for()
        assert state["posts"][-1] == {"undo": 7}

        # "Leave it" is remembered for the week: the line does not come back.
        page.locator(f"{LINE} [data-hours-choice='keep']").click()
        page.locator(LINE).wait_for(state="detached")
        assert state["posts"][-1] == {"monday": START, "choice": "keep"}
        assert page.locator("[data-week-text] > summary").count() == 1
        assert not errors, errors
        browser.close()


def test_the_notice_with_undo_and_the_filter_stay_when_the_coach_screen_reads_again(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    answered = (
        "document.querySelector('[data-focus-chat]').dispatchEvent(new Event('chat-answered'))"
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 1280)
        state = _serve(page, LITTLE_ROOM, free_day=True)
        page.goto(f"{base}/#/focus")
        week = page.locator("[data-focus-part=week]")
        week.locator(LINE).wait_for(timeout=20000)
        with page.expect_response("**/api/upcoming*"):  # the overview hears of the change
            week.locator(f"{LINE} [data-hours-choice='target']").click()
        done = week.locator(f"{LINE}[data-state='done']")
        done.wait_for()
        # Opened by hand and nothing clicked in it after that: it stays open too, like a day.
        text = week.locator("[data-week-text]")
        text.locator("> summary").click()
        day = week.locator(".wv-day:not(.is-today) > details").last
        day.locator("> summary").click()
        state["more"] = True
        with page.expect_response("**/api/planning*"):
            page.evaluate(answered)
        week.get_by_text("Testloop").first.wait_for(state="attached")
        assert text.get_attribute("open") is not None and day.get_attribute("open") is not None
        # Failed a few times in CI only: say then where the focus is and which day is meant.
        focus = "document.activeElement.outerHTML.slice(0, 200)"
        found = day.locator("> summary").evaluate(
            f"el => el === document.activeElement ? '' : `${{el.ariaLabel}}: ${{{focus}}}`"
        )
        assert found == ""
        state["more"] = False
        week.locator("[data-wv-filter]:not([data-wv-filter=''])").first.click()
        name = week.locator(".wv-filter").inner_text()
        for changed in (False, True):  # the same week, then one that changed meanwhile
            if changed:
                state["more"] = True
            with page.expect_response("**/api/planning*"):
                page.evaluate(answered)
            page.wait_for_timeout(500)
            assert done.count() == 1
            assert text.get_attribute("open") is not None
            assert week.locator(".wv-filter").inner_text() == name
        assert week.get_by_text("Testloop").count()
        week.locator("[data-hours-undo='7']").click()
        week.locator(f"{LINE}[data-reason]").wait_for()
        assert state["posts"][-1] == {"undo": 7}
        assert not errors, errors
        browser.close()


def test_a_filter_chosen_while_the_coach_screen_reads_the_week_stays(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 1280)
        state = _serve(page, LITTLE_ROOM)
        page.goto(f"{base}/#/focus")
        week = page.locator("[data-focus-part=week]")
        week.locator(LINE).wait_for(timeout=20000)
        week.locator("[data-week-text] > summary").click()
        held = []
        page.route("**/api/schedule?*", held.append)
        state["more"] = True  # the week that comes back differs, so it is drawn again
        with page.expect_request("**/api/schedule?*"):
            page.evaluate(
                "document.querySelector('[data-focus-chat]')"
                ".dispatchEvent(new Event('chat-answered'))"
            )
        week.locator("[data-wv-filter]:not([data-wv-filter=''])").first.click()
        name = week.locator(".wv-filter").inner_text()
        page.unroute("**/api/schedule?*")
        for route in held:
            route.fallback()
        week.get_by_text("Testloop").first.wait_for(state="attached")
        assert week.locator(".wv-filter").count() == 1
        assert week.locator(".wv-filter").inner_text() == name
        assert not errors, errors
        browser.close()


def test_a_week_that_agrees_shows_no_line(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 375)
        _serve(page, {**LITTLE_ROOM, "reason": None})
        page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
        page.locator("[data-week-text]").wait_for(timeout=20000)
        assert page.locator(LINE).count() == 0
        assert not errors, errors
        browser.close()


def test_a_revision_row_shows_the_same_line_without_the_choices(runtime):
    from datetime import timedelta

    from test_replan_task import _next_monday, _season, _today

    from vibesynergy.query import plan_revision

    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    today = _today(runtime)
    monday = _next_monday(today) + timedelta(weeks=3)
    revision = plan_revision.apply(
        runtime.engine,
        reason="Synthetic change",
        author="client:coach-runner",
        cause={"kind": "race"},
        today=today,
        horizon_end=today + timedelta(days=8),
        weeks=[{"monday": monday, "hours": {"run": 12.0}, "hours_detail": LITTLE_ROOM}],
    )["revision"]
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        for width in (375, 320):
            forget_open_parts(runtime)
            browser, page, errors = _open(playwright, chrome, width)
            page.goto(f"{base}/#/planning/builder?revision={revision}")
            article = page.locator(f"#season-revision-{revision}")
            article.wait_for(timeout=20000)
            info = article.locator("[data-hours-info]")
            assert "Your target is 12 h" in info.inner_text()
            assert info.locator(".cal-ic").get_attribute("role") == "img"
            assert info.locator("details.wv-hours-details").count() == 1
            assert article.locator("[data-hours-choice]").count() == 0
            _clean(page, width)
            assert not errors, errors
            browser.close()


def test_the_season_below_follows_another_target(runtime):
    """The season chart under the week (#1191) is read again after the target moved and after
    its undo, and stands there once."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 375)
        _serve(page, LITTLE_ROOM)
        season = "**/api/season-chart*"
        with page.expect_response(season):
            page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
        chart = page.locator("[data-season-host] [data-season-chart]")
        chart.wait_for(timeout=20000)
        first = chart.get_attribute("data-season-chart")
        with page.expect_response(season):
            page.locator(f"{LINE} [data-hours-choice=target]").click()
        page.locator(
            f"[data-season-host] [data-season-chart]:not([data-season-chart='{first}'])"
        ).wait_for()
        with page.expect_response(season):
            page.locator(f"{LINE} [data-hours-undo]").click()
        chart.wait_for()
        assert chart.count() == 1 and not errors
        browser.close()
