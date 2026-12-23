"""The Training home (#247, phase 4), by keyboard: Form holds fitness, fatigue and form with
the zones in the chart's colours (#218), the volume and the time in zones, with one row of
choices and no second tab row; the former Training analysis redirects there. Performance holds
the best efforts, the race predictions, the fitness markers and a closed power curve that loads
when opened. Gear is an accordion: closed rows, one open at a time, Save instead of saving
while you type, and a new item of your own opens with focus. The activity page leads with how
it went and the charts; weather, load and sources are closed. Axe clean and no sideways scroll
at 1280 and 390 px. A throwaway portal with synthetic data."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import axe_script, forget_open_parts, portal_server, require_browser, run_axe
from sqlalchemy import select

from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import Activity, ZoneSet
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.store.schema import activity_unified

pytestmark = pytest.mark.integration


def _seed(rt) -> str:
    today = today_in(rt.settings.timezone)
    records: list = [
        ZoneSet(
            "hr",
            "running",
            today - timedelta(days=60),
            (120, 140, 155, 170, 185),
            threshold=165,
            max_value=190,
        )
    ]
    for age in range(0, 40, 2):
        day = today - timedelta(days=age)
        records.append(
            Activity(
                f"synthetic-run-{age}",
                datetime(day.year, day.month, day.day, 7, tzinfo=UTC),
                day,
                "running",
                moving_s=3000 + 60 * (age % 5),
                distance_m=8000,
                avg_hr=145,
                name=f"Synthetic run {age}",
            )
        )
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="training",
        payload=b"x",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)
    # Gear: two pairs of shoes and a bike, the way Strava's gear list arrives.
    rt.raw.put(
        source="strava",
        dataset="gear",
        item_key="current",
        payload=json.dumps(
            {
                "g1": {"name": "Synthetic trail shoes", "distance": 760_000},
                "g2": {"name": "Synthetic road shoes", "distance": 120_000},
                "b1": {"name": "Synthetic road bike", "distance": 4_000_000},
            }
        ).encode(),
        content_type="application/json",
    )
    with rt.engine.connect() as conn:
        return conn.scalar(
            select(activity_unified.c.group_id)
            .order_by(activity_unified.c.local_date.desc())
            .limit(1)
        )


def _clean(page, width: int) -> None:
    # The sticky header covers whatever is scrolled under it, such as the Refresh and Compact
    # buttons (#618); axe measures a covered target by its visible part. Check from the top.
    page.evaluate("window.scrollTo(0, 0)")
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _one_row_open(page) -> None:
    """A row closes in the toggle event of the one opened next, a task of its own."""
    page.wait_for_function("() => document.querySelectorAll('[data-gear-row][open]').length === 1")


def _focused(page, expression: str) -> bool:
    return bool(page.evaluate(f"() => Boolean({expression})"))


def test_the_training_home_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    activity = _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 390):
            forget_open_parts(runtime)
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))

            # The old Training analysis opens Form, with its sport.
            page.goto(f"{base}/#/planning/analysis?sport=run&period=last_3m")
            page.wait_for_function("() => location.hash === '#/zones/form?sport=run'")
            page.get_by_role("heading", level=1, name="Vorm").wait_for()
            # Form has no second row: Plan against done is the Progress tab (13-12-2026).
            assert page.locator("nav.home-tabs .home-subtabs").count() == 0
            # Form: the chart, the volume and the time in zones, under one row of choices.
            page.goto(f"{base}/#/zones/form")
            # The page just left (its sport, its chart) is still on screen until the router
            # draws this one: wait for the page without a sport, then for its chart's key.
            page.wait_for_function(
                "() => document.querySelector('.form-filters [name=sport]')?.value === ''"
            )
            page.locator(".form-zone-key").wait_for(timeout=20000)
            page.locator(".form-chart svg").first.wait_for(timeout=20000)
            view = page.locator("#view")
            assert page.locator(".form-zone-key").is_visible()  # the zones, named (#218)
            # The volume card draws after its own fetch: wait for it instead of counting at once.
            view.get_by_role("heading", name="Volume per week").wait_for(timeout=20000)
            assert view.get_by_role("heading", name="Volume per week").count() == 1
            assert page.locator("[data-zones]").count() == 1
            assert page.locator(".form-more").get_attribute("open") is None  # counting folded
            assert "Trainingsanalyse" not in view.inner_text()
            _clean(page, width)
            # The shared period picker (#296): 3 months -> 6 months by keyboard.
            page.locator(".form-filters [name=period-preset]").focus()
            page.keyboard.press("ArrowDown")
            page.wait_for_function("() => location.hash === '#/zones/form?period=last_6m'")
            page.locator(".form-chart svg").first.wait_for(timeout=20000)

            # Performance: best efforts, predictions, markers, and the power curve on demand.
            page.goto(f"{base}/#/zones/bests")
            page.locator("[data-curve]").wait_for()
            for name in (
                "Beste prestaties",
                "Wedstrijdvoorspelling",
                "Fitheidsindicatoren",
                "Vermogenscurve",
            ):
                assert view.get_by_role("heading", level=2, name=name).count() == 1, name
            curve = page.locator("[data-curve]")
            assert curve.get_attribute("open") is None
            assert not page.locator("[data-curve-host] *").count()  # nothing read yet
            curve.locator("summary").focus()
            page.keyboard.press("Enter")
            page.locator("[data-curve-host] .empty, [data-curve-host] table").first.wait_for(
                timeout=20000
            )
            page.locator("[data-markers] .empty, [data-markers] .facts").first.wait_for(
                timeout=20000
            )
            _clean(page, width)

            # Gear: closed rows; one open at a time; Save, not saving while typing.
            page.goto(f"{base}/#/gear")
            page.get_by_role("heading", level=1, name="Materiaal").wait_for()
            rows = page.locator("[data-gear-row]")
            rows.first.wait_for()
            names = page.locator(".gear-name").all_inner_texts()
            assert {"Synthetic trail shoes", "Synthetic road shoes", "Synthetic road bike"} <= set(
                names
            ), names
            assert not page.locator("[data-gear-row][open]").count()
            assert (
                "760 van 800 km"
                in page.locator(".gear-item", has_text="Synthetic trail shoes").inner_text()
            )
            _clean(page, width)
            first = page.locator(".gear-item", has_text="Synthetic trail shoes")
            first.locator("summary").focus()
            page.keyboard.press("Enter")
            first.locator("[name=note]").fill("Synthetic note")
            page.wait_for_timeout(800)
            assert not first.locator("[data-gear-status]").inner_text().strip()  # no autosave
            second = page.locator(".gear-item", has_text="Synthetic road bike")
            second.locator("summary").focus()
            page.keyboard.press("Enter")
            _one_row_open(page)
            assert page.locator("[data-gear-row][open]").count() == 1
            assert first.locator("[name=note]").input_value() == "Synthetic note"  # kept
            first.locator("summary").focus()
            page.keyboard.press("Enter")
            first.locator("[type=submit]").focus()
            page.keyboard.press("Enter")
            page.locator(".gear-item [data-gear-status]", has_text="Opgeslagen.").wait_for()
            _one_row_open(page)
            assert page.locator("[data-gear-row][open]").count() == 1
            _clean(page, width)

            # A new item of your own opens in the list with focus in its first field.
            page.locator("[data-gear-own-open]").focus()
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.activeElement?.id === 'gear-own-name'")
            assert _focused(page, "document.activeElement?.id === 'gear-own-name'")
            page.keyboard.type(f"Synthetic pull buoy {width}")
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.activeElement?.name === 'status'")
            _one_row_open(page)
            opened = page.locator("[data-gear-row][open]")
            assert opened.count() == 1 and f"Synthetic pull buoy {width}" in opened.inner_text()
            _clean(page, width)

            # Zones & thresholds: at most one sport open.
            page.goto(f"{base}/#/zones")
            page.get_by_role("heading", level=1, name="Zones & drempels").wait_for()
            assert page.locator("details[name=zones-sports][open]").count() <= 1
            _clean(page, width)

            # The activity: how it went and the charts first; the background folded.
            page.goto(f"{base}/#/activity/{activity}")
            page.locator(".facts-card").wait_for()
            place = page.evaluate(
                """() => {
                  const all = [...document.querySelectorAll('#view > section, #view > details')];
                  const at = (sel) => all.indexOf(document.querySelector(sel));
                  return [at('.facts-card'), at('[aria-labelledby=activity-effort-title]'),
                          at('[data-workout-media]'), at('.activity-background')];
                }"""
            )
            assert -1 not in place and place == sorted(place), place
            assert page.locator(".activity-background").get_attribute("open") is None
            _clean(page, width)

            assert not errors, errors
            context.close()
        browser.close()
