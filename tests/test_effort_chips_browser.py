"""RPE and Feel as chips (#463), by keyboard and at 390 px: a session with no value from the
watch shows a suggested chip (marked, with an accessible name "suggested") that stores nothing
until it is tapped; a tap saves and Clear takes it back; a watch value is checked without being
yours. Axe clean and no sideways scroll at 1280 and 390 px. A throwaway portal, synthetic data."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from sqlalchemy import select

from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.store.schema import activity_unified, activity_zone_own

pytestmark = pytest.mark.integration


def _seed(rt, *, watch_rpe: float | None = None) -> str:
    today = today_in(rt.settings.timezone)
    day = today - timedelta(days=1)
    record = Activity(
        "synthetic-effort-1",
        datetime(day.year, day.month, day.day, 7, tzinfo=UTC),
        day,
        "running",
        moving_s=2400,
        distance_m=6000,
        avg_hr=140,
        name="Synthetic easy run",
        extra={"rpe": watch_rpe} if watch_rpe else {},
    )
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="effort",
        payload=b"x",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, [record], source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)
    with rt.engine.begin() as conn:
        group = conn.scalar(select(activity_unified.c.group_id).limit(1))
        conn.execute(
            activity_zone_own.insert().values(
                group_id=group,
                kind="hr",
                inputs="x",
                zones={"1": 300.0, "2": 1800.0},
                computed_at=utc_now(),
            )
        )
    with rt.engine.connect() as conn:
        return conn.scalar(select(activity_unified.c.sources).limit(1))[0]


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _stored(page, key: str) -> dict:
    return page.evaluate(
        """async (key) => (await (await fetch(`/api/activity?id=${encodeURIComponent(key)}`,
          {headers: {"x-vibesynergy": "portal"}})).json()).data.effort""",
        key,
    )


def test_rpe_and_feel_chips_suggest_and_save_on_a_tap(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    key = _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 390):
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            page.goto(f"{base}/#/activity/{key}")
            group = page.locator("[data-effort-field=rpe]")
            group.wait_for(timeout=20000)
            # Ten chips, no select; the suggestion is marked and named, and not checked.
            assert page.locator("select[data-effort-field]").count() == 0
            assert group.locator("input[type=radio]").count() == 10
            assert group.locator("input:checked").count() == 0
            suggested = group.locator(".effort-chip.is-suggested input")
            assert suggested.count() == 1
            assert suggested.get_attribute("aria-label") == "3 · Easy, suggested"
            assert "Tap to confirm" in group.locator(".effort-note").inner_text()
            # Feel has no plan zone to judge by: five plain chips, no suggestion.
            assert page.locator("[data-effort-field=feel] .is-suggested").count() == 0
            # Chips are at least 24 px (WCAG 2.5.8); the group has a name.
            box = group.locator(".effort-chip").first.bounding_box()
            assert box and box["width"] >= 24 and box["height"] >= 24
            assert group.get_attribute("aria-labelledby")
            _clean(page, width)
            # The suggestion stored nothing.
            assert _stored(page, key)["rpe"]["value"] is None
            # A tap on the suggested chip confirms it; the status line says so.
            group.locator(".effort-chip.is-suggested").click()
            page.locator("[data-effort-status]", has_text="Saved.").first.wait_for()
            assert _stored(page, key)["rpe"]["value"] == 3
            assert _stored(page, key)["rpe"]["source"] == "vibesynergy"
            assert group.locator("input:checked").get_attribute("value") == "3"
            # By keyboard: arrow to the next chip changes (and saves) the value.
            group.locator("input:checked").focus()
            page.keyboard.press("ArrowRight")
            page.locator("[data-effort-status]", has_text="Saved.").first.wait_for()
            page.wait_for_function(
                "() => document.querySelector("
                "'[data-effort-field=rpe] input:checked')?.value === '4'"
            )
            # Clear takes your entry back: the suggestion is a marked chip again.
            group.locator("[data-effort-clear]").click()
            page.wait_for_function(
                "async (key) => (await (await fetch(`/api/activity?id=${encodeURIComponent(key)}`,"
                " {headers: {'x-vibesynergy': 'portal'}})).json()).data.effort.rpe.value === null",
                arg=key,
            )
            assert group.locator("input:checked").count() == 0
            assert group.locator(".effort-chip.is-suggested").count() == 1
            _clean(page, width)
            assert not errors, errors
            context.close()
        browser.close()


def test_a_watch_value_is_checked_and_a_suggestion_does_not_replace_it(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    key = _seed(runtime, watch_rpe=60.0)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        page.goto(f"{base}/#/activity/{key}")
        group = page.locator("[data-effort-field=rpe]")
        group.wait_for(timeout=20000)
        assert group.locator("input:checked").get_attribute("value") == "6"
        assert group.locator(".is-suggested").count() == 0
        assert "from your watch" in group.locator(".effort-note").inner_text()
        assert group.locator("[data-effort-clear]").is_hidden()  # nothing of yours to clear
        assert _stored(page, key)["rpe"]["source"] == "garmin"  # looking stored nothing
        _clean(page, 390)
        browser.close()


def test_the_dutch_feel_chips_hold_their_text(runtime):
    """ "Normaal" with a tick ran out of its chip on a phone (320 and 375 px wide)."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    key = _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (320, 375):
            page = browser.new_page(viewport={"width": width, "height": 900}, locale="nl-NL")
            page.goto(f"{base}/#/activity/{key}")
            chips = page.locator("[data-effort-field=feel] .effort-chip")
            chips.first.wait_for(timeout=20000)
            for state in ("is-suggested", "is-checked"):
                out = chips.evaluate_all(
                    """(chips, state) => chips.map((chip) => {
                      chip.classList.add(state);
                      const range = document.createRange();
                      range.selectNodeContents(chip.querySelector("span") || chip);
                      const text = range.getBoundingClientRect();
                      const box = chip.getBoundingClientRect();
                      chip.classList.remove(state);
                      return text.left < box.left - 0.5 || text.right > box.right + 0.5
                        || chip.scrollWidth > chip.clientWidth + 1 ? chip.textContent.trim() : "";
                    }).filter(Boolean)""",
                    state,
                )
                assert not out, (width, state, out)
            page.close()
        browser.close()
