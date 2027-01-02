"""Charts coloured by range (#218) in a browser: a value past a limit is drawn in the danger
colour of the theme with a triangle, the key names the limit, and the pages stay axe clean
in light and dark, at 1280 and 390 px. A throwaway portal with synthetic data."""

import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from browser_helpers import axe_script, forget_open_parts, portal_server, require_browser, run_axe

from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import BodyMeasurement, DailyMetric, SleepSession
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal

pytestmark = pytest.mark.integration

# Whether an element of the chart is filled with the theme's danger colour (as charts.js
# reads it from the role token) — the colour of a value past its strictest limit.
DANGER_FILL = """(selector) => {
  const root = getComputedStyle(document.documentElement);
  const danger = root.getPropertyValue('--msg-danger').trim().toLowerCase();
  const fills = [...document.querySelectorAll(`${selector} svg path, ${selector} svg rect`)]
    .map((el) => (el.getAttribute('fill') || '').toLowerCase());
  return Boolean(danger) && fills.includes(danger);
}"""


def _seed(rt) -> None:
    today = today_in(rt.settings.timezone)
    tz = ZoneInfo(rt.settings.timezone)
    records: list = []
    for age in range(0, 40):
        day = today - timedelta(days=age)
        # Resting heart rate around 50; on three recent days well above that norm.
        records.append(DailyMetric(day, "hr.resting", 60 if age in (2, 5, 9) else 50, "bpm"))
        # Readiness fine, but on one recent morning at the floor's low score.
        records.append(DailyMetric(day, "recovery.readiness", 20 if age == 4 else 70, "score"))
    for age in range(0, 14):
        morning = today - timedelta(days=age)
        short = age == 3  # one short night
        start = datetime.combine(morning - timedelta(days=1), time(23, 0), tzinfo=tz)
        asleep = 4 * 3600 if short else 7 * 3600
        records.append(
            SleepSession(
                f"synthetic-night-{age}",
                morning,
                start_utc=start.astimezone(UTC),
                end_utc=(start + timedelta(seconds=asleep + 1800)).astimezone(UTC),
                duration_s=asleep,
                deep_s=asleep * 0.2,
                light_s=asleep * 0.55,
                rem_s=asleep * 0.25,
                awake_s=1800,
                score=50 if short else 80,
            )
        )
        nightly = {
            "sleep.duration": asleep,
            "sleep.deep": asleep * 0.2,
            "sleep.light": asleep * 0.55,
        }
        nightly |= {"sleep.rem": asleep * 0.25, "sleep.awake": 1800}
        records.extend(
            DailyMetric(morning, metric, value, "s") for metric, value in nightly.items()
        )
        records.append(DailyMetric(morning, "sleep.score", 50 if short else 80, "score"))
    for age, (sys, dia) in enumerate(((118, 76), (150, 95), (121, 78))):
        at = datetime.combine(today - timedelta(days=age * 3), time(8, 0), tzinfo=tz)
        for metric, value, unit in (("bp.systolic", sys, "mmHg"), ("bp.diastolic", dia, "mmHg")):
            records.append(
                BodyMeasurement(f"synthetic-bp-{age}", at.astimezone(UTC), metric, value, unit)
            )
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="ranges",
        payload=b"r",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)
    journal.log_injury(
        rt.engine,
        today=today,
        body_part="calf",
        side="left",
        kind="niggle",
        pain=8,
        when=today - timedelta(days=2),
    )


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def test_values_past_a_limit_are_drawn_in_danger(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for theme, width in (("light", 1280), ("dark", 390)):
            forget_open_parts(runtime)
            context = browser.new_context(
                viewport={"width": width, "height": 900}, color_scheme=theme
            )
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))

            # Recovery: resting heart rate over the floor's limit above your own norm.
            page.goto(f"{base}/#/recovery?chart=rhr")
            page.locator(".rec-rhr svg").first.wait_for(timeout=20000)
            assert page.evaluate(DANGER_FILL, ".rec-rhr")
            key = page.locator(".rec-rhr + .limit-key")
            assert "Rusthartslag duidelijk boven je gewone" in key.inner_text()
            assert "▲" in key.inner_text()  # never colour alone
            page.locator("[data-chip-value=ready]").click()  # one chart at a time (#462)
            page.locator(".rec-ready svg").first.wait_for(timeout=20000)
            assert page.evaluate(DANGER_FILL, ".rec-ready")
            assert "Lage paraatheid" in page.locator(".rec-ready + .limit-key").inner_text()
            page.wait_for_timeout(600)  # the chip colour transition
            _clean(page, width)

            # The day in numbers (Health → Recovery & sleep, #463): the readiness tile's trend
            # line marks the same morning.
            page.goto(f"{base}/#/recovery")
            page.wait_for_function(
                "() => document.querySelector('#view').dataset.renderedRoute === '#/recovery'"
            )
            page.locator("details[data-health-row='day'] > summary").click()  # a closed row
            spark = '[data-spark="recovery.readiness"]'
            page.locator(f"{spark} svg").first.wait_for(state="attached", timeout=20000)
            page.wait_for_function(DANGER_FILL, arg=spark, timeout=20000)
            _clean(page, width)

            # Sleep: the short night gets a triangle in danger over its bar.
            page.goto(f"{base}/#/sleep")
            page.locator(".sleep-stages svg").first.wait_for(timeout=20000)
            assert page.evaluate(DANGER_FILL, ".sleep-stages")
            assert "Korte nacht" in page.locator(".limit-key").first.inner_text()
            _clean(page, width)

            # Body: the reading in stage 2 is danger; the stages come from the server.
            page.goto(f"{base}/#/body")
            page.wait_for_function(  # a click while the page is still drawn can be undone by it
                "() => document.querySelector('#view').dataset.renderedRoute === '#/body'"
            )
            page.locator("[data-body-row=bp] > summary").click()  # a closed row (#462)
            page.locator(".body-bp svg").first.wait_for(timeout=20000)
            assert page.evaluate(DANGER_FILL, ".body-bp")
            assert "vanaf 140/90" in page.locator(".limit-key").inner_text()
            _clean(page, width)

            # Complaints: pain 8 is past the strictest pain limit.
            page.goto(f"{base}/#/injuries")
            page.wait_for_function(
                "() => document.querySelector('#view').dataset.renderedRoute === '#/injuries'"
            )
            row = page.locator("[data-complaint-row]").first
            row.wait_for()
            row.locator("> summary").click()
            page.locator("[data-complaint-chart] svg").first.wait_for(timeout=20000)
            assert page.evaluate(DANGER_FILL, "[data-complaint-chart]")
            assert "Pijn: rust of heel rustig" in page.locator(".limit-key").first.inner_text()
            _clean(page, width)

            assert not errors, errors
            context.close()
        browser.close()
