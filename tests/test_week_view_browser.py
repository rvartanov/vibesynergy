"""The week view (#424 phase c) in a browser: the "This week" tile on Today and Plan →
Calendar · Week. The tile opens today and keeps later days closed; the days before today are
one closed line that opens. Plan against done per sport: behind is hatched, has a named icon
and bold numbers (not colour alone), and a tap on a sport filters the days. Every icon has a
name. A group training waits for an athlete, never for the trainer. Axe clean and nothing
sideways at 320 and 375 px.

The week's data is served by the test (``page.route``) so the week is fixed: Monday 07-12-2026
to Sunday 13-12-2026, today Thursday 10-12-2026, as in the design. All of it is made up."""

from __future__ import annotations

import copy
import json
import os
from urllib.parse import urlparse

import pytest
from browser_helpers import (
    axe_script,
    forget_open_parts,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
)
from test_dashboard_phone import _seed

from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots
TODAY = "2026-12-10"
START = "2026-12-07"


def _day(date: str, **extra) -> dict:
    return {"date": date, "planned": [], "done": [], "skipped": [], **extra}


def _session(sid: str, title: str, sport: str, seconds: int, status: str = "planned", done=None):
    return {
        "session_id": sid,
        "title": title,
        "sport": sport,
        "status": status,
        "planned_s": seconds,
        "done": done or [],
    }


SCHEDULE = {
    "today": TODAY,
    "editable": True,
    "weeks": [],
    "week_planned": {},
    "races": [],
    "events": [
        {
            "date": "2026-12-12",
            "title": "Run group",
            "id": "ev-group",
            "kind": "group_training",
            "start_time": "09:00",
            "runsynergy": True,
            "rs_role": "athlete",
            "origin": "runsynergy",
        },
        {
            "date": "2026-12-11",
            "title": "Not available",
            "id": "ev-away",
            "kind": "unavailable",
            "runsynergy": False,
            "rs_role": None,
            "origin": "own",
        },
    ],
    "days": [
        _day(
            "2026-12-07",
            planned=[
                _session(
                    "s1", "Long run", "running", 3600, "done", [{"id": "a1", "moving_s": 3600}]
                )
            ],
        ),
        _day("2026-12-08"),
        _day(
            "2026-12-09",
            planned=[_session("s3", "Easy ride", "cycling", 3600, "missed")],
        ),
        _day(
            TODAY,
            planned=[
                _session("s2", "Strength A", "strength", 1800),
                _session("s4", "Tempo run", "running", 3600),
            ],
        ),
        _day("2026-12-11"),
        _day("2026-12-12"),
        _day("2026-12-13", planned=[_session("s5", "Long ride", "cycling", 9000)]),
    ],
}

PROGRESS = {
    "has_plan": True,
    "totals": {
        "goal_s": 21600,
        "done_s": 3600,
        "expected_s": 7200,
        "state": "behind",
        "behind_s": 3600,
    },
    "sports": [
        {
            "family": "run",
            "goal_s": 7200,
            "done_s": 3600,
            "expected_s": 3600,
            "state": "on_track",
            "behind_s": 0,
        },
        {
            "family": "ride",
            "goal_s": 12600,
            "done_s": 0,
            "expected_s": 3600,
            "state": "behind",
            "behind_s": 3600,
        },
        {
            "family": "strength",
            "goal_s": 1800,
            "done_s": 0,
            "expected_s": 0,
            "state": "on_track",
            "behind_s": 0,
        },
    ],
}

PLANNING = {
    "plan": {"weeks": [{"start": START, "number": 50, "phase": "Base", "kind": "load"}]},
    "horizon": {
        "has_plan": True,
        "through": "2026-12-20",
        "missing": [
            {"session_id": "s2", "cause": "no_steps", "title": "Strength A", "date": TODAY}
        ],
        "outdated": [],
        "duplicates": [],
        "pending": [],
    },
}


def _serve_week(page, *, role: str = "athlete", note: str = "", key: str = "") -> None:
    """Serve the made-up week, and today as Thursday 10-12-2026."""
    schedule = copy.deepcopy(SCHEDULE)
    if note:
        schedule["weeks"] = [{"start": START, "note": note, "targets": []}]
    schedule["events"][0]["rs_role"] = role
    for day in schedule["days"]:
        for planned in day["planned"]:
            planned["key"] = planned["session_id"] == key
    payloads = {
        "/api/schedule": schedule,
        "/api/schedule/progress": PROGRESS,
        "/api/planning": PLANNING,
    }

    def handle(route) -> None:
        path = urlparse(route.request.url).path
        if path.endswith("/api/meta"):
            reply = route.fetch().json()
            reply["data"]["today"] = TODAY
            route.fulfill(json=reply)
            return
        for end, data in payloads.items():
            if path.endswith(end):
                route.fulfill(json={"data": data, "meta": {}})
                return
        route.continue_()

    page.route("**/api/**", handle)


def _clean(page, width: int) -> None:
    layout_settled(page, width)
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _names_on_every_icon(page, scope: str) -> None:
    """Every icon of the view says what it is, to a screen reader and as a tooltip."""
    nameless = page.evaluate(
        """(scope) => [...document.querySelectorAll(`${scope} .cal-ic:not([aria-hidden=true])`)]
          .filter((el) => el.getAttribute('role') !== 'img' || !el.getAttribute('aria-label')
            || el.getAttribute('title') !== el.getAttribute('aria-label'))
          .map((el) => el.outerHTML.slice(0, 120))""",
        scope,
    )
    assert not nameless, nameless
    assert page.locator(f"{scope} .cal-ic").count() > 5


def _shot(page, name: str) -> None:
    """The view itself (without the release news), when VS_SHOTS names a folder."""
    if SHOTS:
        if page.locator("[data-release-news-close]").count():
            page.locator("[data-release-news-close]").first.click()
        tile = page.locator("#view .dash-week")
        target = tile if tile.count() else page.locator("#view")
        target.screenshot(path=f"{SHOTS}/{name}.png")


def _open(playwright, chrome, width: int, height: int = 800):
    browser = playwright.chromium.launch(executable_path=chrome, headless=True)
    context = browser.new_context(viewport={"width": width, "height": height})
    context.add_init_script(axe_script())
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return browser, page, errors


def test_the_tile_opens_today_and_folds_the_days_before(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        for width in (375, 320):
            browser, page, errors = _open(playwright, chrome, width)
            _serve_week(page)
            page.goto(f"{base}/#/dashboard?section=week")
            tile = page.locator("#view .dash-week")
            view = tile.locator(".week-view.is-compact")
            view.wait_for(timeout=20000)
            assert tile.locator("details.dash-fold").get_attribute("open") is not None

            # The week's text is a closed bar; the conclusion comes first in words.
            bar = view.locator("details[data-week-text]")
            assert bar.get_attribute("open") is None
            assert "Week 50" in bar.locator("summary").inner_text()
            assert view.locator(".wv-conclusion").inner_text().startswith("Behind schedule.")

            # Monday to Wednesday in one closed line, today open, the later days closed.
            days = view.locator(".wv-days > .wv-day")
            assert days.count() == 5
            past = days.nth(0)
            assert "is-past" in (past.get_attribute("class") or "")
            assert "\u2013" in past.locator(".wv-day-name").inner_text()  # an en dash: Mon to Wed
            assert past.locator("> details").get_attribute("open") is None
            today = view.locator(f'.wv-day[data-day="{TODAY}"]')
            assert today.get_attribute("aria-current") == "date"
            assert today.locator("> details").get_attribute("open") is not None
            assert "Tempo run" in today.inner_text()
            for later in ("2026-12-11", "2026-12-12", "2026-12-13"):
                row = view.locator(f'.wv-day[data-day="{later}"] > details')
                assert row.get_attribute("open") is None, later
            # The fixed bottom bar must not sit over a row: bring the bars to the middle first.
            tile.locator(".wv-sports").evaluate("e => e.scrollIntoView({ block: 'center' })")
            _clean(page, width)
            _shot(page, f"tile-{width}")

            # The line before today opens on its days; one day open at a time.
            past.locator("summary").click()
            assert past.locator("> details").get_attribute("open") is not None
            assert "Long run" in past.inner_text() and "Easy ride" in past.inner_text()
            assert today.locator("> details").get_attribute("open") is None
            tile.locator(".wv-sports").evaluate("e => e.scrollIntoView({ block: 'center' })")
            _clean(page, width)
            assert not errors, errors
            browser.close()


def test_plan_against_done_shows_behind_without_colour_and_filters(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 375)
        _serve_week(page)
        page.goto(f"{base}/#/dashboard?section=week")
        view = page.locator("#view .dash-week .week-view")
        view.wait_for(timeout=20000)

        # One row per sport with a plan, and the total; ride is behind.
        rows = view.locator("button.wv-sport")
        assert rows.count() == 3
        assert view.locator(".wv-sport.is-total[role=img]").count() == 1
        ride = view.locator('button.wv-sport[data-wv-filter="bike"]')
        assert ride.get_attribute("data-state") == "behind"
        assert "behind schedule" in (ride.get_attribute("aria-label") or "")
        assert ride.locator('.cal-ic[data-icon="behind"][role=img]').count() == 1
        look = ride.evaluate(
            """(el) => ({
              fill: getComputedStyle(el.querySelector('.wv-fill')).backgroundImage,
              weight: Number(getComputedStyle(el.querySelector('.wv-num')).fontWeight),
            })"""
        )
        assert "repeating-linear-gradient" in look["fill"], look
        assert look["weight"] >= 700, look
        run = view.locator('button.wv-sport[data-wv-filter="run"]')
        assert run.get_attribute("data-state") == "on_track"
        assert run.locator('.cal-ic[data-icon="behind"]').count() == 0
        # The tick sits where the plan expects you now: half of the run's week.
        assert run.locator(".wv-tick").get_attribute("style") == "left:50.0%"

        # A tap on a sport filters the days to it; the chip puts every sport back.
        ride.click()
        page.locator('#view .dash-week button.wv-sport[data-wv-filter="bike"]').wait_for()
        ride = view.locator('button.wv-sport[data-wv-filter="bike"]')
        assert ride.get_attribute("aria-pressed") == "true"
        sports = view.locator(".wv-item").evaluate_all("(els) => els.map((e) => e.dataset.sport)")
        assert sports and set(sports) == {"bike"}, sports
        assert "Tempo run" not in view.inner_text()
        chip = view.locator('.wv-filter [data-wv-filter=""]')
        assert chip.is_visible()
        _clean(page, 375)
        chip.click()
        view.locator('button.wv-sport[aria-pressed="true"]').wait_for(state="detached")
        assert "Tempo run" in view.inner_text()
        assert not errors, errors
        browser.close()


def test_icons_have_names_and_the_watch_and_group_rows_wait_for_the_athlete(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 375)
        _serve_week(page, role="athlete")
        page.goto(f"{base}/#/dashboard?section=week")
        view = page.locator("#view .dash-week .week-view")
        view.wait_for(timeout=20000)
        _names_on_every_icon(page, "#view .dash-week")
        # The kind is a colour bar plus an icon with a name, never a word chip (#459); a
        # workout's sport icon says it already.
        group_kind = '.wv-item[data-kind="group_training"] .cal-kind[data-icon="group_training"]'
        kind = view.locator(group_kind).first
        assert kind.get_attribute("role") == "img"
        assert kind.get_attribute("aria-label") == "Group training"
        assert view.locator('.wv-item[data-kind="workout"] .cal-kind').count() == 0
        assert "Event" not in view.inner_text()

        # The watch check: one closed line that opens on what to fix.
        watch = view.locator("details.wv-watch")
        assert watch.count() == 1 and watch.get_attribute("open") is None
        assert "Watch: 1 to check" in watch.locator("summary").inner_text()
        watch.locator("summary").click()
        assert "Strength A" in watch.inner_text()
        assert watch.locator("[data-garmin-steps='s2']").is_visible()

        # The athlete's group training waits: the row and the item's status icon.
        group = view.locator("[data-wv-group]")
        assert "Run group" in group.inner_text()
        assert "Coming? Let RunSynergy know." in group.inner_text()
        assert view.locator('.wv-item[data-status="waiting"] [data-icon="waiting"]').count() == 1
        _clean(page, 375)
        assert not errors, errors
        browser.close()

        # The trainer gives the training: nothing waits.
        browser, page, errors = _open(playwright, chrome, 375)
        _serve_week(page, role="trainer")
        page.goto(f"{base}/#/dashboard?section=week")
        view = page.locator("#view .dash-week .week-view")
        view.wait_for(timeout=20000)
        assert view.locator("[data-wv-group]").count() == 0
        assert view.locator('.wv-item[data-status="waiting"]').count() == 0
        assert view.locator('.wv-day[data-day="2026-12-12"] .wv-item').count() == 1
        assert not errors, errors
        browser.close()


def test_calendar_week_grid_overview_and_wide(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        for width in (375, 320):
            forget_open_parts(runtime)
            browser, page, errors = _open(playwright, chrome, width)
            _serve_week(page)
            # Grid on a phone: every day on its own row, today open, the legend behind ⓘ.
            page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
            view = page.locator("#view .week-view")
            view.wait_for(timeout=20000)
            assert "is-compact" not in (view.get_attribute("class") or "")
            days = view.locator(".wv-days > .wv-day")
            assert days.count() == 7
            opened = view.locator(".wv-day > details[open]")
            assert opened.count() == 1
            assert opened.first.evaluate("(d) => d.parentElement.dataset.day") == TODAY
            # Plan against done and the icon key are in the week's note, one closed row above the
            # days on a phone (#463, #617).
            view.locator("details[data-week-text] > summary").click()
            legend = view.locator("details.wv-legend")
            assert legend.get_attribute("open") is None
            legend.locator("summary").click()
            assert "From RunSynergy" in legend.inner_text()
            _names_on_every_icon(page, "#view")
            # Back to the top: a row scrolled under the calendar's sticky controls counts as
            # covered for axe.
            page.evaluate("window.scrollTo(0, 0)")
            _clean(page, width)
            _shot(page, f"calendar-week-grid-{width}")

            # Overview: every day of the week open as a block, none folded (13-12-2026).
            page.goto(f"{base}/#/schedule?view=week&list=1&date={TODAY}")
            page.wait_for_function(
                "() => document.querySelectorAll('#view .wv-day.is-flat').length === 7",
                timeout=20000,
            )
            assert view.locator(".wv-day > details").count() == 0
            _clean(page, width)
            _shot(page, f"calendar-week-overview-{width}")
            assert not errors, errors
            browser.close()

        # A wide screen: seven columns, every day open.
        browser, page, errors = _open(playwright, chrome, 1280, 900)
        _serve_week(page)
        page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
        view = page.locator("#view .week-view.is-wide")
        view.wait_for(timeout=20000)
        assert view.locator(".wv-day > details[open]").count() == 7
        tops = view.locator(".wv-days > .wv-day").evaluate_all(
            "(els) => els.map((e) => Math.round(e.getBoundingClientRect().top))"
        )
        assert len(set(tops)) == 1, tops
        _clean(page, 1280)
        _shot(page, "calendar-week-grid-1280")
        page.goto(f"{base}/#/dashboard?section=week")
        page.locator("#view .dash-week .week-view").wait_for(timeout=20000)
        _clean(page, 1280)
        _shot(page, "tile-1280")
        assert not errors, errors
        browser.close()


# One item model (#424 phase d2): a plan workout opens the item sheet.
PLAN_ITEM = {
    "id": "plan:s4",
    "kind": "workout",
    "origin": "plan",
    "title": "Tempo run",
    "date": TODAY,
    "end_date": None,
    "start_time": None,
    "duration_min": 60,
    "sport": "run",
    "plan_week": 50,
    "series_id": None,
    "runsynergy": None,
    "can": {"move": True, "skip": True, "delete": False},
    "workout": {
        "state": "filled",
        "session_id": "s4",
        "name": "Tempo run",
        "sport": "run",
        "plan_sport": "Run",
        "duration_s": 3600,
        "distance_m": 12000,
        "description": "Warmup\n- 15m Z1 HR\n\nMain set\n- 30m Z3 HR\n\nCooldown\n- 15m Z1 HR",
    },
    "today": TODAY,
}


def _serve_plan_item(page) -> None:
    """The week as above, and the plan item behind a tap on the tempo run."""
    _serve_week(page)

    def item(route) -> None:
        route.fulfill(json={"data": PLAN_ITEM, "meta": {}})

    page.route("**/api/calendar-items/**", item)


def _check_plan_sheet(page, opener: str, width: int) -> None:
    """By keyboard: Enter opens the sheet (focus on ✕), with the origin line, the date, the
    workout and Skip, and none of Repeat, the race fields or the kind; Escape closes it and
    the focus goes back to the workout."""
    page.locator(opener).focus()
    page.keyboard.press("Enter")
    sheet = page.locator("dialog.item-sheet[open]")
    sheet.locator(".item-workout-main").wait_for(timeout=10000)
    assert page.evaluate("() => document.activeElement?.hasAttribute('data-item-close')")
    assert sheet.locator("#item-sheet-title").inner_text() == "Tempo run"
    assert sheet.locator("[data-item-origin]").inner_text() == "From your plan, week 50"
    assert sheet.locator("input[name=date]").input_value() == TODAY
    assert sheet.locator("input[name=date]").get_attribute("min") == TODAY
    assert "Easy running to warm up" in sheet.locator(".item-workout-main").inner_text()
    assert sheet.locator("[data-plan-skip]").is_visible()
    for gone in ("[name=repeat_every]", "[name=kind]", "[name=priority]", "[data-item-delete]"):
        assert sheet.locator(gone).count() == 0, gone
    # Every control of the sheet is at least 24 by 24 px (WCAG 2.5.8).
    small = sheet.evaluate(
        """(d) => [...d.querySelectorAll('button:not([hidden]), input')]
          .filter((el) => el.offsetParent && el.closest('[hidden]') === null)
          .map((el) => el.getBoundingClientRect())
          .filter((r) => r.width < 24 || r.height < 24).length"""
    )
    assert small == 0
    _clean(page, width)
    # Skip asks first, in the sheet; Cancel puts the focus back on Skip.
    sheet.locator("[data-plan-skip]").focus()
    page.keyboard.press("Enter")
    ask = sheet.locator("[data-plan-skip-ask]")
    ask.wait_for()
    assert page.evaluate("() => document.activeElement?.hasAttribute('data-plan-skip-no')")
    page.keyboard.press("Enter")
    assert ask.is_hidden()
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog.item-sheet", state="detached")
    assert page.evaluate("(sel) => document.activeElement === document.querySelector(sel)", opener)


def test_a_plan_workout_opens_the_item_sheet_in_week_and_month(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        for width in (375, 320):
            browser, page, errors = _open(playwright, chrome, width)
            _serve_plan_item(page)
            # The week: the tempo run is a button that opens its sheet, not a fold.
            page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
            opener = "#view .week-view [data-item-open='plan:s4']"
            page.locator(opener).wait_for(timeout=20000)
            assert page.locator("#view .week-view details.wv-workout").count() == 0
            _check_plan_sheet(page, opener, width)

            # The month: today's panel lists the tempo run, which opens the same sheet.
            page.goto(f"{base}/#/schedule?view=month&date={TODAY}")
            opener = "#view .sched-panel [data-item-open='plan:s4']"
            page.locator(opener).wait_for(timeout=20000)
            _check_plan_sheet(page, opener, width)
            assert not errors, errors
            browser.close()


WEEK_NOTE = """# Adjusted base week
Easy build-up; Tuesday is the busy day.

## Totals
- Bike 5h
- Run 3h50

## Per day
### Tue
- Strength 40' early
- Run group session 1h30
  - Z1-Z2, easy
### Sun
- Run long run 1h30

## Watch out
! Tired? Drop the Tuesday blocks.

## Next
- Review at the end of the week. <script>window.pwned = 1</script>"""


def test_the_week_text_is_an_ordered_card(runtime):
    """#501: the week's text shows as blocks with a heading, indented lines, a day block per
    day, the warning in its own block and the rest behind "More"; coach text is escaped."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        for width in (375, 320):
            forget_open_parts(runtime)
            browser, page, errors = _open(playwright, chrome, width)
            _serve_week(page, note=WEEK_NOTE)
            page.goto(f"{base}/#/dashboard?section=week")
            view = page.locator("#view .dash-week .week-view")
            view.wait_for(timeout=20000)
            bar = view.locator("details[data-week-text]")
            bar.locator("> summary").click()
            card = bar.locator(".rich-text")
            assert card.locator(".rt-title").inner_text() == "Adjusted base week"
            assert card.locator(".rt-section").count() >= 2
            watch = card.locator(".rt-watch")
            assert watch.locator(".rt-warn-icon[aria-label]").count() == 1
            assert page.evaluate("window.pwned") is None
            # The lines of a block sit one level in from its heading.
            head_x = card.locator(".rt-section .rt-head").first.bounding_box()["x"]
            line_x = card.locator(".rt-section .rt-line").first.bounding_box()["x"]
            assert line_x > head_x
            more = card.locator("details.rt-more")
            assert more.get_attribute("open") is None
            more.locator("summary").click()
            assert more.locator(".rt-daily").count() == 2
            assert "<script>" in more.inner_text()  # shown as text, never run
            assert more.locator(".zone-badge").count() == 2  # Z1-Z2
            _clean(page, width)
            if SHOTS:
                bar.screenshot(path=f"{SHOTS}/week-text-{width}.png")
            assert not errors, errors
            browser.close()


def test_a_key_workout_shows_a_key_icon_with_its_name(runtime):
    """#609: a key session of the plan has a quiet key icon with the name "Key workout" in
    the week tile; the other sessions have none. Axe clean, nothing sideways at 320 and 375."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        for width in (375, 320):
            browser, page, errors = _open(playwright, chrome, width)
            _serve_week(page, key="s4")
            page.goto(f"{base}/#/dashboard?section=week")
            view = page.locator("#view .dash-week .week-view")
            view.wait_for(timeout=20000)
            tempo = view.locator(".wv-item", has_text="Tempo run")
            icon = tempo.locator('.cal-ic[data-icon="key"]')
            assert icon.count() == 1
            assert icon.get_attribute("role") == "img"
            assert icon.get_attribute("aria-label") == "Key workout"
            assert (
                view.locator(".wv-item", has_text="Strength A").locator('[data-icon="key"]').count()
                == 0
            )
            view.locator(".wv-sports").evaluate("e => e.scrollIntoView({ block: 'center' })")
            _clean(page, width)
            assert not errors, errors
            browser.close()
