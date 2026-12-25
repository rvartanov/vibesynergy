"""Start page tiles in Chrome (#247): the athlete's order, reorder with the keyboard only,
hide and show a tile, reset, open and close a tile (one open at a time, a closed one keeps one
live line, #168; the open tile kept for every visit, #960), workout context
on diary notes in The day in numbers, a filled-in check-in moving to the bottom, and no axe
violations (WCAG 2.x A/AA) in English and Dutch, with the arrange panel open. And the Today
card's edge: always the current colour, also once the day is done; neutral without one
(#217)."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import (
    axe_at_top,
    axe_script,
    describe_violations,
    portal_server,
    require_browser,
)
from sqlalchemy import insert
from tests_helpers import add_race

from vibesynergy.core.config import load_settings
from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.derive import unify
from vibesynergy.model import Activity, DailyMetric, PlannedItem
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import coach_decision_log

pytestmark = pytest.mark.integration


def _seed(rt: Runtime) -> None:
    today = today_in(rt.settings.timezone)
    records: list = [
        Activity(
            "start-run",
            datetime(today.year, today.month, today.day, 7, tzinfo=UTC),
            today,
            "running",
            moving_s=3000,
            distance_m=8000,
            name="Harbour loop",
        ),
        PlannedItem(
            "plan-tomorrow", today + timedelta(days=1), "workout", title="Long run", sport="running"
        ),
        PlannedItem("plan-today", today, "workout", title="Easy swim", sport="swimming"),
    ]
    for age in range(0, 60, 3):
        records.append(DailyMetric(today - timedelta(days=age), "body.weight", 79 + age / 30, "kg"))
    records.append(DailyMetric(today - timedelta(days=1), "body.fat_pct", 14.5, "pct"))
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="start",
        payload=b"s",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)
    # Races live in VibeSynergy's own list since #111, not in the planned items.
    add_race(rt.engine, "Dune 15 km", today + timedelta(days=4), priority="A")
    with rt.engine.connect() as conn:
        group = conn.exec_driver_sql(
            "select group_id from activity_unified where name = 'Harbour loop'"
        ).scalar()
    journal.add_note(
        rt.engine,
        text="Strong finish on the hill.",
        start=today,
        activity_id=group,
        source="strava",
        source_ref="s-start",
    )


def _blocks(page) -> list[str]:
    return page.eval_on_selector_all("[data-block]", "els => els.map((el) => el.dataset.block)")


def _open_tiles(page) -> list[str]:
    return page.eval_on_selector_all(
        "details[data-tile][open]", "els => els.map((el) => el.dataset.tile)"
    )


def _wait(predicate, what: str, seconds: float = 15) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.1)
    pytest.fail(f"timed out waiting for {what}")


def _tab_to(page, test, limit: int = 250) -> None:
    for _ in range(limit):
        page.keyboard.press("Tab")
        if page.evaluate("() => document.activeElement && document.activeElement.outerHTML"):
            html = page.evaluate("() => document.activeElement.outerHTML.slice(0, 300)")
            if test(html):
                return
    pytest.fail("could not reach the control with Tab")


def test_start_page_blocks_by_keyboard(tmp_path, monkeypatch) -> None:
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
        axe = axe_script()
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            context.add_init_script(axe)
            page = context.new_page()
            page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
            _ahead_ready(page)
            default = _blocks(page)
            assert default[:3] == ["advice", "checkin", "recovery"]
            # One Ahead tile (#463) replaces This week and Coming up; today's numbers are under
            # Health, so The day in numbers is not on Today.
            assert "ahead" in default
            assert not {"week", "upcoming", "day"} & set(default)
            assert "complaints" not in default  # only with open complaints
            # Gone from Today: body, best efforts, the diary and the full calendar (#247).
            for gone in ("body", "bests", "diary", "noted", "numbers", "sleep", "timeline"):
                assert gone not in default
            # Closed, Ahead is one line: the week's status and the next day with something planned.
            ahead_line = page.locator("[data-block='ahead'] [data-tile-line]")
            _wait(lambda: "Long run" in ahead_line.inner_text(), "Ahead's line")
            assert "Dune 15 km" not in page.locator("[data-block='ahead']").inner_text()
            # Today's plan shows once, in the advice block, not again under Ahead.
            assert "Easy swim" not in page.locator("[data-block='ahead']").inner_text()
            assert "Easy swim" in page.locator("[data-block='advice']").inner_text()
            # Only today's advice is open. Opened, Ahead closes the advice to its own line.
            assert _open_tiles(page) == ["advice"]
            page.click("details[data-tile='ahead'] > summary")
            _wait(lambda: _open_tiles(page) == ["ahead"], "one tile open")
            assert page.locator("[data-block='advice'] [data-tile-line]").is_visible()
            assert "dashboard_expanded" not in prefs.load(rt.settings.data_dir)

            # Two real columns (#1032). CSS `columns` stay away: Safari hangs on them.
            columns = page.evaluate(
                """() => ({
                  multicol: [...document.querySelectorAll("*")].filter((el) => {
                    const style = getComputedStyle(el);
                    return style.columnCount !== "auto" || style.columnWidth !== "auto";
                  }).length,
                  lefts: [...document.querySelectorAll(".dash-col")]
                    .map((el) => el.getBoundingClientRect().left),
                  filled: [...document.querySelectorAll(".dash-col")]
                    .every((el) => el.children.length > 0),
                })"""
            )
            assert columns["multicol"] == 0
            assert columns["filled"] and columns["lefts"][0] < columns["lefts"][1]

            # Open the arrange panel with the keyboard.
            _tab_to(page, lambda html: "data-arrange-toggle" in html)
            page.keyboard.press("Enter")
            assert page.locator("#dash-arrange").is_visible()
            assert page.get_attribute("[data-arrange-toggle]", "aria-expanded") == "true"
            hint = page.locator("#dash-arrange").inner_text()
            assert "The week against your plan" in hint
            violations = axe_at_top(page)
            assert not violations, describe_violations(violations)

            # Move "Ahead" up twice with the keyboard; focus stays on it.
            _tab_to(page, lambda html: 'data-move="-1" data-id="ahead"' in html)
            before = default.index("ahead")
            page.keyboard.press("Enter")
            _wait(lambda: _blocks(page).index("ahead") == before - 1, "ahead moved up")
            page.keyboard.press("Enter")
            _wait(lambda: _blocks(page).index("ahead") == before - 2, "ahead moved up twice")
            focused = page.evaluate("() => document.activeElement.dataset.id")
            assert focused == "ahead"
            status = page.locator("[data-arrange-status]").inner_text()
            assert "Ahead" in status
            saved = prefs.load(rt.settings.data_dir)
            assert saved["dashboard_order"].index("ahead") < saved["dashboard_order"].index(
                default[before - 2]
            )

            # Hide Recovery with Space, then show it again.
            page.focus("input[data-show='recovery']")
            page.keyboard.press("Space")
            _wait(lambda: "recovery" not in _blocks(page), "recovery hidden")
            assert prefs.load(rt.settings.data_dir)["dashboard_hidden"] == ["recovery"]
            page.keyboard.press("Space")
            _wait(lambda: "recovery" in _blocks(page), "recovery shown again")
            _wait(
                lambda: page.evaluate("() => document.activeElement?.dataset?.show") == "recovery",
                "focus back on the Recovery checkbox",
            )

            # Reset to the default layout.
            page.focus("[data-arrange-reset]")
            page.keyboard.press("Enter")
            _wait(lambda: _blocks(page) == default, "default order")
            assert "dashboard_order" not in prefs.load(rt.settings.data_dir)

            # The reset drew the page again and kept the open tile. Closed, the advice keeps
            # its line; open it again.
            _ahead_ready(page)
            assert _open_tiles(page) == ["ahead"]
            assert not page.locator("[data-block='advice'] .dash-plan").is_visible()
            page.click("details[data-tile='advice'] > summary")
            _wait(lambda: _open_tiles(page) == ["advice"], "advice open")
            assert page.locator("[data-block='advice'] [data-dash-main]").is_visible()
            # Ahead opens with the keyboard.
            page.focus("details[data-tile='ahead'] > summary")
            page.keyboard.press("Enter")
            _wait(lambda: _open_tiles(page) == ["ahead"], "Ahead open")
            # A link can open a tile; the former names (calendar, week, coming up) open Ahead.
            page.goto(base + "/#/dashboard?section=calendar", wait_until="domcontentloaded")
            _wait(lambda: _open_tiles(page) == ["ahead"], "the link's tile open")

            # Filled in for today, the check-in moves to the bottom (02-12-2026).
            journal.set_checkin(
                rt.engine,
                today_in(rt.settings.timezone),
                sleep_quality=4,
                soreness=2,
                mood=4,
                stress=2,
                motivation=4,
            )
            page.reload(wait_until="domcontentloaded")
            _ahead_ready(page)
            assert _blocks(page)[-1] == "checkin"
            # Filled in, the check-in is a tile whose line gives the answers.
            assert (
                "Checked in" in page.locator("[data-block='checkin'] [data-tile-line]").inner_text()
            )

            # Dutch, on a phone, with the panel open: still no violations.
            page.evaluate("() => localStorage.setItem('vibesynergy-language', 'nl')")
            page.set_viewport_size({"width": 390, "height": 844})
            page.reload(wait_until="domcontentloaded")
            _ahead_ready(page)
            assert "Vooruit" in page.locator("[data-block='ahead']").inner_text()
            # Kept for every visit and device (#960): Ahead was the last tile opened by hand.
            visit = browser.new_context().new_page()
            visit.set_viewport_size({"width": 390, "height": 844})
            visit.goto(base + "/#/dashboard", wait_until="domcontentloaded")
            _ahead_ready(visit)
            _wait(lambda: _open_tiles(visit) == ["ahead"], "the last opened tile on a new visit")
            visit.close()
            page.click("[data-arrange-toggle]")
            violations = axe_at_top(page)
            assert not violations, describe_violations(violations)
            width = page.evaluate("() => document.documentElement.scrollWidth")
            assert width <= 390
            browser.close()
    finally:
        rt.close()


def _ahead_ready(page) -> None:
    """Ahead has loaded: its closed line is no longer "Loading…"."""
    page.wait_for_function(
        """() => {
          const line = document.querySelector("[data-block='ahead'] [data-tile-line]");
          const text = line ? line.textContent : "Loading";
          return !text.includes("Loading") && !text.includes("Laden");
        }""",
        timeout=20000,
    )


def _done_advice(rt: Runtime) -> None:
    """An AI coach's advice for today, amber, that marks today's only session done: the
    start page says "Done for today"."""
    today = today_in(rt.settings.timezone)
    meta = {
        "safety": {"level": "ease", "colour": "amber", "reasons": ["Made-up reason for a test"]},
        "author_name": "AI coach (API)",
        "harness": {
            "version": 3,
            "via": "runner",
            "task": "morning",
            "target": today.isoformat(),
            "trigger": "schedule",
        },
        "sessions": [{"title": "Easy swim", "decision": "done"}],
    }
    with rt.engine.begin() as conn:
        conn.execute(
            insert(coach_decision_log).values(
                subject_id=1,
                at=utc_now(),
                kind="coach",
                author="client:coach-runner",
                entry_type="morning",
                idempotency_key="test-done-advice",
                for_date=today,
                text="The swim is done; nothing more today.",
                meta=meta,
            )
        )


# The card's left edge against the colour a token resolves to, both as the browser
# computes them.
_EDGE = """([selector, token]) => {
  const card = document.querySelector(selector);
  const probe = document.createElement("span");
  probe.style.color = `var(${token})`;
  document.body.append(probe);
  const want = getComputedStyle(probe).color;
  probe.remove();
  return { edge: getComputedStyle(card).borderLeftColor, want, classes: card.className };
}"""


def _edge(page, selector: str, token: str) -> dict:
    return page.evaluate(_EDGE, [selector, token])


def test_today_card_always_shows_the_status_colour(tmp_path, monkeypatch) -> None:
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
        _done_advice(rt)
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            card = ".card.dash-today.verdict"

            # A done day keeps its colour on the edge; "Done for today" stays as text.
            page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
            page.locator(f"{card} [data-advice-state='done']").wait_for(timeout=20000)
            assert "Done for today" in page.locator(card).inner_text()
            found = _edge(page, card, "--msg-warning-border")
            assert "amber" in found["classes"].split() and "done" not in found["classes"]
            assert found["edge"] == found["want"], found
            assert page.locator(f"{card} [data-advice-no-colour]").count() == 0

            # The Coach page no longer repeats the card (#463): today's advice is on Today.
            page.goto(base + "/#/coach", wait_until="domcontentloaded")
            page.locator("[data-coach-feed]").wait_for(timeout=20000)
            assert page.locator("[data-advice-state]").count() == 0

            # No colour known (daily advice off): a neutral edge, never green, with a line.
            prefs.save(rt.settings.data_dir, {"daily_advice": "off"})
            page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
            page.locator(f"{card} [data-advice-off]").wait_for(timeout=20000)
            found = _edge(page, card, "--line")
            assert not {"green", "amber", "red"} & set(found["classes"].split()), found
            assert found["edge"] == found["want"], found
            assert found["edge"] != _edge(page, card, "--msg-success")["want"]
            browser.close()
    finally:
        rt.close()
