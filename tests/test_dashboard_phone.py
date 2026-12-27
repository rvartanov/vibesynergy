"""Phone dashboard: today's advice and plan fill the first screen, the check-in follows.

The other tiles are one row each of a one-open accordion (#168): closed, a title and one live
line of key figures; opening one closes the one that was open; nothing runs sideways.

The start page leads with today's advice (docs/design/README.md, route map): the
advice-and-plan card must fit in the first screen of a 390x844 phone, and the check-in card
comes right after it, starting inside that first screen so it is in view without searching.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.core.config import load_settings
from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import Activity, DailyMetric, PlannedItem, ZoneSet
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

RUN_NAME = "Phone easy run"
PHONE = {"width": 390, "height": 844}


def _seed(rt: Runtime) -> None:
    today = today_in(rt.settings.timezone)
    records: list = [
        ZoneSet(
            "hr",
            "running",
            today - timedelta(days=30),
            (120, 140, 155, 170, 185),
            max_value=190,
        ),
        Activity(
            "phone-run",
            datetime(today.year, today.month, today.day, 7, tzinfo=UTC),
            today,
            "running",
            moving_s=3000,
            distance_m=8000,
            avg_hr=140,
            name=RUN_NAME,
        ),
        PlannedItem(
            "plan-easy",
            today,
            "workout",
            title="Easy run",
            sport="running",
            extra={"duration": 3000, "distance": 8000, "ascent_m": 40},
        ),
        PlannedItem(
            "plan-long",
            today + timedelta(days=1),
            "workout",
            title="Long run",
            sport="running",
            extra={"duration": 5400, "distance": 16000, "ascent_m": 120},
        ),
        PlannedItem(
            "harbor",
            today + timedelta(days=40),
            "event",
            title="Harbor 10 km",
            is_race=True,
            primary=True,
        ),
    ]
    # A steady month of runs: the load is not rising, so the day is not flagged (#684 gives
    # the advice the same load flag as the dashboard) and the advice tile keeps its size.
    for age in range(2, 29, 2):
        day = today - timedelta(days=age)
        records.append(
            Activity(
                f"phone-history-{age}",
                datetime(day.year, day.month, day.day, 7, tzinfo=UTC),
                day,
                "running",
                moving_s=3000,
                distance_m=8000,
                avg_hr=140,
                name="Earlier run",
            )
        )
    for age in range(14):
        morning = today - timedelta(days=age)
        records.append(DailyMetric(morning, "sleep.duration", 8 * 3600, "s"))
        records.append(DailyMetric(morning, "hrv.night_avg", 55, "ms"))
        records.append(DailyMetric(morning, "hr.resting", 48, "bpm"))
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="phone",
        payload=b"synthetic",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)


def _open_tiles(page) -> list[str]:
    return page.eval_on_selector_all(
        "details[data-tile][open]", "els => els.map((el) => el.dataset.tile)"
    )


def test_phone_dashboard_leads_with_today(tmp_path, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    config = tmp_path / "config.toml"
    config.write_text('[user]\ntimezone = "Europe/Amsterdam"\n[sources.demo]\nenabled = true\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "data"))
    rt = Runtime.open(load_settings())
    rt.migrate()
    try:
        _seed(rt)
        # The everyday start page: the "What changed" card of a release (#140) shows once,
        # above it, and is already seen here.
        from vibesynergy.query import release_news

        release_news.news(rt.engine)
        axe = axe_script()
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport=PHONE)
            context.add_init_script(axe)
            page = context.new_page()
            page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
            page.locator(".dash-today").wait_for(timeout=20000)
            deadline = time.time() + 20
            while time.time() < deadline:
                text = page.locator("#view").inner_text()
                if "Loading…" not in text and "Laden…" not in text:
                    break
                time.sleep(0.1)
            else:
                pytest.fail("dashboard stayed on Loading")
            checkin = page.locator(".dash-checkin").bounding_box()
            today = page.locator(".dash-today").bounding_box()
            assert checkin is not None and today is not None
            first_screen = PHONE["height"]
            today_bottom = today["y"] + today["height"]
            assert today_bottom <= first_screen, (today, first_screen)
            # The check-in follows the advice and starts in the first screen; it may scroll.
            assert checkin["y"] >= today_bottom, (checkin, today)
            assert checkin["y"] + 48 <= first_screen, (
                checkin,
                first_screen,
                page.locator(".dash-today").inner_text(),
            )
            # The tab row (Today / Diary) sits above the page, as on every page.
            tabs_box = page.locator("nav.home-tabs").bounding_box()
            view_box = page.locator("#view").bounding_box()
            assert tabs_box is not None and view_box is not None
            assert tabs_box["y"] + tabs_box["height"] <= view_box["y"] + 1, (tabs_box, view_box)
            dashboard_tabs_top = tabs_box["y"]
            # The tiles in the athlete's order (#247): advice, check-in, recovery, form,
            # the week and what is coming up; complaints only with open complaints.
            tops = page.evaluate(
                """() => ['.dash-today', '.dash-checkin', '.dash-recovery', '.dash-week'].map(
                    (sel) => document.querySelector(sel)?.getBoundingClientRect().top ?? null)"""
            )
            assert None not in tops and tops == sorted(tops), tops
            # Only today's advice is open. Every other tile is closed to a title and one
            # line, the line on one row (cut, never wrapped or running sideways).
            assert _open_tiles(page) == ["advice"]
            lines = page.evaluate(
                """() => [...document.querySelectorAll('details[data-tile]:not([open])')].map(
                    (d) => {
                        const line = d.querySelector('[data-tile-line]');
                        const box = line.getBoundingClientRect();
                        const tall = parseFloat(getComputedStyle(line).lineHeight) * 1.5;
                        return [d.dataset.tile, line.textContent.trim(), box.height <= tall,
                            box.right <= window.innerWidth];
                    })"""
            )
            assert {tile for tile, *_ in lines} >= {"recovery", "form", "ahead"}
            for tile, text, one_row, inside in lines:
                assert text and one_row and inside, (tile, text, one_row, inside)
            # Ahead (#463) is one tile for the week and what comes after it; the old "This
            # week" and "Coming up" tiles and "The day in numbers" are gone from today.
            old = "details[data-tile='week'], details[data-tile='upcoming']"
            assert page.locator(old).count() == 0
            assert page.locator("details[data-tile='day']").count() == 0
            ahead = page.locator("[data-block='ahead'] [data-tile-line]")
            deadline = time.time() + 20
            while "Long run" not in ahead.inner_text() and time.time() < deadline:
                time.sleep(0.1)
            assert "Long run" in ahead.inner_text()
            # The Form tile (#230): closed, form and its zone; open, fitness, fatigue and form
            # with the six-week chart.
            form = page.locator("[data-block='form']")
            assert form.count() == 1
            assert form.locator("[data-tile-line]").inner_text().startswith("Form")
            assert not form.locator(".dash-form-numbers").is_visible()
            assert not form.locator("[data-form-chart-host]").is_visible()
            # One "Updated · Refresh" in the header (#266), no second one on the page or
            # at the bottom.
            assert page.locator("[data-dashboard-refresh]").count() == 0
            assert page.locator("[data-page-refresh-now]").count() == 1
            assert "updated" not in page.locator("#foot").inner_text().lower()
            width = page.evaluate("() => document.documentElement.scrollWidth")
            assert width <= PHONE["width"], width
            today_text = page.locator(".dash-today").inner_text()
            assert "Easy run" in today_text
            assert RUN_NAME in today_text
            violations = run_axe(page)
            assert not violations, violations
            page.keyboard.press("Tab")
            assert "skip-main" in (page.locator(":focus").get_attribute("class") or "")
            found = False
            seen: list[str] = []
            for _ in range(80):
                page.keyboard.press("Tab")
                # Read the focused element directly: the native date picker in the header
                # takes several Tab stops, and a `:focus` locator stalls on its inner button.
                text = page.evaluate("() => document.activeElement?.innerText || ''")
                seen.append(text.replace("\n", " ")[:60])
                if RUN_NAME in text:
                    found = True
                    break
            assert found, seen
            page.click("details[data-tile='form'] > summary")
            form.locator(".dash-form-chart svg").first.wait_for(timeout=20000)
            assert form.locator(".dash-form-numbers").is_visible()
            # One open at a time: the advice closed to its line, still on the first screen.
            assert _open_tiles(page) == ["form"]
            advice_line = page.locator("[data-block='advice'] [data-tile-line]")
            assert advice_line.is_visible()
            # Opening scrolls the opened tile's title into view at once.
            title = page.locator("#dash-form-title").bounding_box()
            assert title is not None and 0 <= title["y"] <= PHONE["height"], title
            width = page.evaluate("() => document.documentElement.scrollWidth")
            assert width <= PHONE["width"], width
            violations = run_axe(page)
            assert not violations, violations
            # Keyboard: Enter on a closed tile's title opens it and closes the form tile.
            page.focus("details[data-tile='recovery'] > summary")
            page.keyboard.press("Enter")
            deadline = time.time() + 10
            while _open_tiles(page) != ["recovery"] and time.time() < deadline:
                time.sleep(0.1)
            assert _open_tiles(page) == ["recovery"]
            # The name never runs under the first button; where it has no room the mark is alone.
            for wide in (360, 375, 393, 418, 424, 425, 440):
                page.set_viewport_size({"width": wide, "height": PHONE["height"]})
                name = page.locator("header.top .brand-name").bounding_box()
                first = page.locator("header.top .focus-open").bounding_box()
                assert name is not None and first is not None
                assert name["x"] + name["width"] <= first["x"], (wide, name, first)
            page.set_viewport_size(PHONE)
            # A header warning gets its own row: it used to sit on top of the name.
            page.evaluate(
                """() => {
                    const box = document.createElement('div');
                    box.className = 'header-warn-notices';
                    box.innerHTML = '<span class="header-sync-chip warn"><span>Rust vandaag.'
                        + '</span><button type="button" class="btn small">&times;</button></span>';
                    document.querySelector('header.top .brand').after(box);
                }"""
            )
            brand = page.locator("header.top .brand-name").bounding_box()
            notice = page.locator(".header-warn-notices").bounding_box()
            assert brand is not None and notice is not None
            assert notice["y"] >= brand["y"] + brand["height"], (brand, notice)
            assert notice["x"] + notice["width"] <= PHONE["width"], notice
            page.screenshot(path=str(tmp_path / "phone-header-notice.png"))
            # The Diary has its tab row in the same place: above the view, same position.
            page.evaluate("() => document.querySelector('.header-warn-notices')?.remove()")
            page.goto(base + "/#/diary", wait_until="domcontentloaded")
            page.locator("nav.home-tabs a[aria-current]").wait_for(timeout=20000)
            diary_tabs = page.locator("nav.home-tabs").bounding_box()
            diary_view = page.locator("#view").bounding_box()
            assert diary_tabs is not None and diary_view is not None
            assert diary_tabs["y"] + diary_tabs["height"] <= diary_view["y"] + 1
            assert abs(diary_tabs["y"] - dashboard_tabs_top) <= 1, (diary_tabs, dashboard_tabs_top)
            browser.close()
    finally:
        rt.close()


LONG_TITLE = "Mobility and light stabilisation with a very long title that has to wrap 15'"
LONG_DESCRIPTION = (
    "Slow and controlled, " + "x".join(["bridge"] * 12) + "\n\n"
    "[garmin]\n"
    "SQUAT/BARBELL_BACK_SQUAT sets=2 reps=12 rest=30s\n"
    'CORE/PLANK time=30s sets=4 "Plank with a long name that goes on and on and on"\n\n'
    "Main set\n"
    "- 15m free\n"
    "- 2x30s;" + "side_plank_with_leg_lift_and_rotation_" * 4 + "\n"
)
# What the plan model accepts: long unbroken words in the notes, valid steps.
PLAN_DESCRIPTION = (
    "Slow and controlled, " + "side_plank_with_leg_lift_and_rotation_" * 4 + "\n\n"
    "[garmin]\n"
    'SQUAT/GOBLET_SQUAT sets=2 reps=15 rest=75s "Goblet squat"\n\n'
    "Main set\n"
    "- 15m Z2 HR\n"
)


def _box_inside(inner: dict, outer: dict) -> bool:
    return (
        inner["x"] >= outer["x"] - 1
        and inner["x"] + inner["width"] <= outer["x"] + outer["width"] + 1
    )


def test_phone_dashboard_open_planned_row_stays_inside_card(tmp_path, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    config = tmp_path / "config.toml"
    config.write_text('[user]\ntimezone = "Europe/Amsterdam"\n[sources.demo]\nenabled = true\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "data"))
    rt = Runtime.open(load_settings())
    rt.migrate()
    try:
        _seed(rt)
        today = today_in(rt.settings.timezone)
        raw = rt.raw.put(
            source="garmin",
            dataset="synthetic",
            item_key="long",
            payload=b"synthetic",
            content_type="text/plain",
        )
        long_item = PlannedItem(
            "plan-long-text",
            today,
            "workout",
            title=LONG_TITLE,
            sport="strength",
            extra={"duration": 900, "description": LONG_DESCRIPTION},
        )
        with rt.engine.begin() as conn:
            write_records(conn, [long_item], source="garmin", raw_item_id=raw.id)
        unify.rebuild(rt.engine)
        # A plan session tomorrow, for the plan page and the day page.
        tomorrow = today + timedelta(days=1)
        plan_model.create_plan(
            rt.engine,
            name="Test plan",
            start=today,
            end=today + timedelta(days=28),
            reason="test",
            author="test",
        )
        plan_model.set_session(
            rt.engine,
            session_id=None,
            day=tomorrow,
            name=LONG_TITLE,
            sport="Strength",
            description=PLAN_DESCRIPTION,
            reason="test",
            author="test",
        )
        from vibesynergy.query import release_news

        release_news.news(rt.engine)
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            page = browser.new_context(viewport=PHONE).new_page()
            page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
            rows = page.locator(".dash-today details.dash-workout")
            rows.first.wait_for(timeout=20000)
            for index in range(rows.count()):
                row = page.locator(".dash-today details.dash-workout").nth(index)
                row.locator("> summary").click()
                assert row.evaluate("el => el.open")
                card = page.locator(".dash-today").bounding_box()
                assert card is not None
                for selector in ("", "> summary", "> summary::after", "> .plan-note"):
                    if selector.endswith("::after"):
                        continue
                    box = (row.locator(selector) if selector else row).bounding_box()
                    assert box is not None and _box_inside(box, card), (selector, box, card)
                # Everything inside the open row, down to the last word, lies in the card.
                right = row.evaluate(
                    """el => Math.max(...[...el.querySelectorAll('*')].map(
                        (n) => n.getBoundingClientRect().right))"""
                )
                assert right <= card["x"] + card["width"] + 1, (right, card)
                width = page.evaluate(
                    "() => [document.documentElement.scrollWidth,"
                    " document.documentElement.clientWidth]"
                )
                assert width[0] <= width[1], width
            # The list has one bullet per row, and the steps list its own: no doubled marks.
            marks = page.evaluate(
                """() => [...document.querySelectorAll('.dash-today .workout-steps li')].map(
                    (li) => getComputedStyle(li, '::before').content)"""
            )
            assert marks and all(m in ("none", "normal") for m in marks), marks
            # Coming up lists the days after this week (the Ahead tile's week shows the rest):
            # tomorrow's long session is there only when tomorrow starts a new week.
            if tomorrow.weekday() == 0:
                upcoming = page.locator(".dash-upcoming-card")
                upcoming.locator("summary").first.click()
                page.locator(".dash-upcoming details.workout-ref").first.wait_for(timeout=20000)
                page.locator(".dash-upcoming details.workout-ref > summary").first.click()
                tile = upcoming.bounding_box()
                assert tile is not None
                right = upcoming.evaluate(
                    """el => Math.max(...[...el.querySelectorAll('*')].map(
                        (n) => n.getBoundingClientRect().right))"""
                )
                assert right <= tile["x"] + tile["width"] + 1, (right, tile)
            # The same rows on the plan page and on the day page (they share the rendering):
            # each route must really hold an open-able workout row. A plan workout opens in
            # the item sheet (#424 phase d2), any other folds open in place; either way what
            # opens stays inside its box.
            inside = """el => Math.max(...[...el.querySelectorAll('*')].map(
                (n) => n.getBoundingClientRect().right))"""
            for route, scope in (
                ("schedule?view=week&list=1", "#view .week-view"),
                # A coming day is the calendar's Day view (#466): untimed, in its all-day band.
                (f"day/{tomorrow.isoformat()}", "#view .day-view"),
            ):
                page.goto(f"{base}/#/{route}", wait_until="domcontentloaded")
                selector = f"{scope} details.wv-workout, {scope} [data-item-open^='plan:']"
                page.locator(selector).first.wait_for(timeout=20000)
                page.wait_for_load_state("networkidle")  # the page may draw its rows once more
                rows = page.locator(selector)
                rows.first.wait_for(timeout=20000)
                for index in range(rows.count()):
                    row = page.locator(selector).nth(index)
                    if row.evaluate("el => el.tagName") == "DETAILS":
                        row.locator("> summary").click()
                        assert row.evaluate("el => el.open"), (route, index)
                        box = row.evaluate_handle(
                            "el => el.closest('.card, .week-view, .dv-allday')"
                        ).as_element()
                        target = row
                    else:
                        row.click()
                        box = page.locator("dialog.item-sheet[open]")
                        box.locator(".item-workout-main").wait_for(timeout=10000)
                        target = box
                    card_box = box.bounding_box()
                    assert card_box is not None
                    right = target.evaluate(inside)
                    assert right <= card_box["x"] + card_box["width"] + 1, (route, right, card_box)
                    width = page.evaluate(
                        "() => [document.documentElement.scrollWidth,"
                        " document.documentElement.clientWidth]"
                    )
                    assert width[0] <= width[1], (route, index, width)
                    if target is box:
                        box.locator("[data-item-close]").click()
                        page.locator("dialog.item-sheet").wait_for(state="detached")
            browser.close()
    finally:
        rt.close()
