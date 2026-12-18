"""Zones & thresholds (#463): the data's own value comes with "Use this" (a max heart rate per
sport, the heart rates under About you) that applies at once with Undo; what Garmin and
intervals.icu hold sits behind one line "Differs from your watch". Keyboard and 390 px, axe
clean, no sideways scroll. A throwaway portal with synthetic data."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from sqlalchemy import select

from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import Activity, DailyMetric, ZoneSet
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import thresholds
from vibesynergy.store.schema import activity_unified

pytestmark = pytest.mark.integration


def _seed(rt) -> None:
    today = today_in(rt.settings.timezone)
    records: list = [
        # The watch holds an LTHR of 150 for running; the plan below says 165.
        ZoneSet(
            "hr",
            "running",
            today - timedelta(days=60),
            (120, 140, 155, 170, 185),
            threshold=150,
            max_value=190,
        )
    ]
    for age, peak in enumerate((188, 181, 176)):
        day = today - timedelta(days=10 + age * 7)
        records.append(
            Activity(
                f"synthetic-run-{age}",
                datetime(day.year, day.month, day.day, 7, tzinfo=UTC),
                day,
                "running",
                moving_s=3000,
                distance_m=8000,
                avg_hr=145,
                max_hr=peak,
                name=f"Synthetic run {age}",
            )
        )
    for age in range(30):
        records.append(DailyMetric(today - timedelta(days=age), "hr.resting", 49 + age % 3, "bpm"))
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="zones",
        payload=b"x",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)
    with rt.engine.connect() as conn:
        assert conn.scalar(select(activity_unified.c.group_id).limit(1))
    thresholds.set_value(rt.engine, sport="run", metric="max_hr", value=180, today=today)
    thresholds.set_value(rt.engine, sport="run", metric="lthr", value=165, today=today)


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _plan_max_hr(page) -> float | None:
    return page.evaluate(
        """async () => {
          const reply = await (
            await fetch("/api/thresholds", {headers: {"x-vibesynergy": "portal"}})
          ).json();
          const run = reply.data.sports.find((s) => s.sport === "run");
          return run.metrics.find((m) => m.metric === "max_hr").plan?.value ?? null;
        }"""
    )


def test_use_this_applies_with_undo_and_the_watch_values_sit_behind_one_line(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 390, 320):
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            page.goto(f"{base}/#/zones")
            card = page.locator("[data-sport-card=run]")
            card.wait_for(timeout=20000)
            page.wait_for_function(
                "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
            )
            # The derived max heart rate, marked and named, with the tap to use it.
            line = card.locator(".zones-derived li")
            assert line.count() == 1
            text = line.inner_text()
            assert "188 bpm" in text and "from your data" in text, text
            # The two platform columns are gone: one closed line says it differs from the watch.
            compare = card.locator("details.zones-compare")
            assert compare.count() == 1 and compare.get_attribute("open") is None
            assert compare.locator("summary").inner_text().strip() == "Differs from your watch"
            assert card.locator("table.zones-values th", has_text="intervals.icu").count() == 1
            assert not card.locator("table.zones-values th", has_text="intervals.icu").is_visible()
            _clean(page, width)
            compare.locator("summary").click()
            assert compare.locator(".zones-mismatch li").count() >= 1
            _clean(page, width)
            compare.locator("summary").click()

            # Use this: applies at once, says so with Undo (focused), and the tile redraws.
            assert _plan_max_hr(page) == 180
            card.locator("[data-use-derived]").click()
            applied = page.locator("[data-zones-applied]")
            applied.wait_for()
            assert "Maximum heart rate is now 188 bpm." in applied.inner_text()
            assert _plan_max_hr(page) == 188
            assert page.evaluate(
                "() => document.activeElement?.hasAttribute('data-undo-threshold')"
            )
            assert page.locator("[data-sport-card=run] .zones-derived").count() == 0
            _clean(page, width)
            # Undo brings the old value back, with a line that says so, and the offer returns.
            page.keyboard.press("Enter")
            page.wait_for_function(
                "() => document.querySelector('[data-zones-applied]')"
                "?.textContent.includes('Back to 180')"
            )
            assert _plan_max_hr(page) == 180
            assert page.locator("[data-sport-card=run] .zones-derived li").count() == 1
            assert page.evaluate("() => document.activeElement?.hasAttribute('data-zones-applied')")

            # The suggestion names the activity it came from, with a link to it (#695).
            source = card.locator(".zones-derived-source")
            assert "Running" in source.inner_text()
            assert source.locator("a").inner_text() == "Synthetic run 0"
            assert "#/activity/" in source.locator("a").get_attribute("href")
            # Ignore: hidden at once, logged with Undo (focused); Undo offers it again.
            card.locator("[data-ignore-derived]").click()
            page.wait_for_function(
                "() => document.querySelector('[data-zones-applied]')"
                "?.textContent.includes('Ignored')"
            )
            assert _plan_max_hr(page) == 180
            assert page.locator("[data-sport-card=run] .zones-derived").count() == 0
            assert page.evaluate(
                "() => document.activeElement?.hasAttribute('data-undo-threshold')"
            )
            _clean(page, width)
            page.keyboard.press("Enter")
            page.wait_for_function(
                "() => document.querySelector('[data-zones-applied]')"
                "?.textContent.includes('is back')"
            )
            assert page.locator("[data-sport-card=run] .zones-derived li").count() == 1

            # About you: the resting heart rate from the data, a value to confirm.
            about = page.locator("#about-you")
            about.locator("#athlete-resting-hr").wait_for()
            derived = about.locator("#athlete-resting_hr-derived")
            assert "from your data" in derived.inner_text()
            assert about.locator("#athlete-resting-hr").input_value() == ""
            derived.locator("[data-athlete-use]").click()
            page.wait_for_function(
                "() => document.querySelector('[data-athlete-status]')?.textContent === 'Saved.'"
            )
            assert about.locator("#athlete-resting-hr").input_value() != ""
            assert page.evaluate("() => document.activeElement?.hasAttribute('data-athlete-undo')")
            page.keyboard.press("Enter")
            page.wait_for_function(
                "() => document.querySelector('#athlete-resting-hr')?.value === ''"
            )
            derived.wait_for(state="visible")  # the offer returns once the undo is saved
            _clean(page, width)
            assert not errors, errors
            context.close()
        browser.close()
