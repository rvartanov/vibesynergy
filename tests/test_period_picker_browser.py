"""One period picker for every chart page (#296), on a phone (390 px): Training → Form and
Health → Sleep show the same picker with the same choices, it works by keyboard and keeps
focus, a choice survives leaving the page and coming back, and the picker (with its custom
dates open) fits without sideways scrolling. Axe clean. A throwaway portal without data."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import DailyMetric, SleepSession
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

CHOICES = [
    "7 days",
    "This week",
    "2 weeks",
    "Month",
    "3 months",
    "6 months",
    "Year to date",
    "12 months",
    "All time",
    "Year",
    "Custom range",
]
PICKER = "#view [data-period-picker=period]"
PRESET = f"{PICKER} [name=period-preset]"


def _go(page, base: str, route: str, name: str) -> None:
    """Open a page and wait for its own picker. Going from one page to another is only a
    change of the address, so the picker of the page just left is still there, and the same
    selector, until the router replaces it: wait for the page named in `data-page`."""
    page.goto(f"{base}/#/{route}")
    page.locator(
        f"#view[data-page={name}] [data-period-picker=period] [name=period-preset]"
    ).wait_for(timeout=20000)


def _fits(page) -> None:
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, "the page scrolls sideways at 390px"
    right = page.evaluate(
        f"() => Math.max(...[...document.querySelectorAll('{PICKER} *')]"
        ".map((el) => el.getBoundingClientRect().right))"
    )
    assert right <= 390, f"the period picker reaches {right}px"


def _clean(page) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)


def test_one_period_picker_on_a_phone(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 844}, locale="en-GB")
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        # Training → Form: the shared picker, its labelled choices, its default.
        _go(page, base, "zones/form", "zones")
        view = page.locator("#view")
        assert view.get_by_role("combobox", name="Period", exact=True).count() == 1
        assert page.locator(f"{PRESET} option").all_inner_texts() == CHOICES
        assert page.locator(PRESET).input_value() == "last_3m"
        assert not page.locator("#form-range").count()  # the old range select is gone
        _fits(page)
        _clean(page)

        # By keyboard: 3 months -> 6 months; the page redraws and focus stays on the picker.
        page.locator(PRESET).focus()
        page.keyboard.press("ArrowDown")
        page.wait_for_function("() => location.hash === '#/zones/form?period=last_6m'")
        page.wait_for_function(
            "() => document.activeElement && document.activeElement.name === 'period-preset'"
        )
        assert page.locator(PRESET).input_value() == "last_6m"

        # Health → Recovery & sleep: the same picker with the same choices.
        _go(page, base, "recovery", "recovery")
        assert page.locator(f"{PRESET} option").all_inner_texts() == CHOICES
        assert page.locator(PRESET).input_value() == "last_1m"  # the page's own default
        # The custom range opens two labelled dates and Apply, still within the phone.
        page.locator(PRESET).select_option("custom")
        page.locator(f"{PICKER} [name=period-start]").wait_for()
        assert view.get_by_label("From", exact=True).count() == 1
        assert view.get_by_label("To", exact=True).count() == 1
        _fits(page)
        _clean(page)
        page.locator(PRESET).select_option("last_12m")
        page.wait_for_function(
            "() => location.hash.startsWith('#/recovery?')"
            " && location.hash.includes('period=last_12m')"
        )

        # Leaving and coming back: each page opens on its own last choice.
        _go(page, base, "zones/form", "zones")
        assert page.locator(PRESET).input_value() == "last_6m"
        _go(page, base, "recovery", "recovery")
        assert page.locator(PRESET).input_value() == "last_12m"
        assert not errors, errors
        browser.close()


@pytest.mark.parametrize(
    "stored", ['{"period":"all"}', '{"start":"2020-01-01","end":"2026-01-01"}'], ids=["all", "own"]
)
def test_a_remembered_long_period_opens(runtime, stored) -> None:
    """A browser that remembered "All time" (or long dates of its own) for Recovery opens the
    page on it, also without any data; own dates over the limit are refused at the picker."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport={"width": 375, "height": 844}).new_page()
        page.goto(f"{base}/#/dashboard")
        page.evaluate("v => localStorage.setItem('vibesynergy.period.recovery', v)", stored)
        _go(page, base, "recovery", "recovery")
        assert page.locator(PRESET).input_value() == ("all" if "all" in stored else "custom")
        page.locator(PRESET).select_option("custom")
        page.locator(f"{PICKER} [name=period-start]").fill("1950-01-01")
        page.locator(f"{PICKER} [data-apply=period]").click()
        page.get_by_text("Choose at most 15000 days.").wait_for()
        assert not page.locator("#view > .notice.error").count()
        browser.close()


def _seed_nights(rt, days: int) -> None:
    """A night a day of 7 hours from 23:30, with the day's recovery values, without those of
    days 100 to 120 ago. The last day has values of its own."""
    today, tz = today_in(rt.settings.timezone), ZoneInfo(rt.settings.timezone)
    records: list = []
    for age in range(days):
        if 100 <= age <= 120:
            continue
        day = today - timedelta(days=age)
        bed = datetime.combine(day - timedelta(days=1), time(23, 30), tzinfo=tz).astimezone(UTC)
        records.append(
            SleepSession(
                f"night-{day}",
                day,
                start_utc=bed,
                end_utc=bed + timedelta(hours=7, minutes=30),
                duration_s=7 * 3600,
                score=80,
            )
        )
        parts = {"duration": 7, "deep": 1.5, "light": 4, "rem": 1.5, "awake": 0.5}
        records.extend(DailyMetric(day, f"sleep.{k}", h * 3600, "s") for k, h in parts.items())
        records.append(DailyMetric(day, "sleep.score", 80, "score"))
        daily = {"hrv.night_avg": 50, "hrv.baseline_low": 45, "hrv.baseline_high": 60}
        daily |= {"hr.resting": 48, "recovery.readiness": 70, "recovery.body_battery.max": 90}
        if age == 0:
            daily |= {"hrv.night_avg": 40, "hr.resting": 55}
        records.extend(DailyMetric(day, metric, value, "") for metric, value in daily.items())
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="nights",
        payload=b"n",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)


@pytest.mark.parametrize(("width", "scheme"), [(320, "dark"), (1280, "light")])
def test_more_than_a_year_is_shown_per_week(runtime, width, scheme) -> None:
    """Over a year ("All time") every chart of Recovery & sleep shows averages per week and the
    page says so; the tooltips and the table name the week and its days or nights, the chips
    keep the latest day. Up to a year each day is shown as before."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed_nights(runtime, 400)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(
            viewport={"width": width, "height": 900}, locale="en-GB", color_scheme=scheme
        )
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        _go(page, base, "recovery?chart=hrv&period=all", "recovery")
        note = page.locator("[data-by-week]")
        assert note.inner_text() == "Averages per week; a shorter period shows each day."
        chips = page.locator(".health-chips").inner_text()
        assert "40 ms" in chips and "below band" in chips and "55 bpm" in chips
        # HRV, resting heart rate and readiness: a week and its days, nothing judged.
        for chip, name, count, value in (
            ("HRV", "Average HRV per week with your normal band", "7 nights", "HRV 50 ms"),
            ("Resting heart rate", "Average resting heart rate per week", "7 days", "48 bpm"),
            ("Readiness", "Average readiness and highest Body Battery", "7 days", "Readiness 70"),
        ):
            page.locator("[data-chips=health-chart]").get_by_role(
                "button", name=chip, exact=True
            ).click()
            line = page.get_by_role("img", name=name)
            line.scroll_into_view_if_needed()
            box = line.bounding_box()
            assert box
            page.mouse.move(box["x"] + box["width"] * 0.4, box["y"] + 60)
            line.get_by_text(count).wait_for()
            text = line.inner_text()
            assert "Week of" in text and value in text, text
            assert "your normal band" not in text
            assert not page.locator("[data-health-chart] .limit-key, .rec-band-key").count()
        page.locator("[data-chips=health-chart]").get_by_role(
            "button", name="Sleep", exact=True
        ).click()
        chart = page.get_by_role("img", name="Average time in each sleep stage per week")
        chart.scroll_into_view_if_needed()
        box = chart.bounding_box()
        assert box
        page.mouse.move(box["x"] + box["width"] * 0.4, box["y"] + 60)
        chart.get_by_text("7 nights").wait_for()
        assert "Week of" in chart.inner_text()
        tip = chart.get_by_text("7 nights").locator("xpath=..").bounding_box()
        assert tip and tip["x"] >= 0 and tip["x"] + tip["width"] <= width

        # The row and its table open by keyboard; a week without nights says so with dashes.
        page.locator("[data-health-row=sleep] > summary").focus()
        page.keyboard.press("Enter")
        times = page.get_by_role("img", name="Average bedtime to wake time per week")
        times.locator("svg").wait_for()
        page.locator("[data-sleep-weeks] > summary").focus()
        page.keyboard.press("Enter")
        rows = page.locator("[data-sleep-weeks] tbody tr")
        cells = [row.split("\t") for row in rows.all_inner_texts()]
        assert all(c[0].startswith("Week of ") for c in cells)
        assert ["0", "—", "—", "—", "—"] in [c[1:] for c in cells]
        assert ["7", "7 h 00 min", "80", "23:30", "07:00"] in [c[1:] for c in cells], cells[3]
        _clean(page)
        wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert wide <= 1, f"the page scrolls sideways at {width}px"

        _go(page, base, "recovery?chart=sleep&period=last_12m", "recovery")
        page.get_by_role("img", name="Time in each sleep stage per night").wait_for()
        assert not note.count() and not page.locator("[data-sleep-weeks]").count()
        assert not errors, errors
        browser.close()
