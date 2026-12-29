"""The Health home (#247, phase 5; #462), by keyboard. Recovery & sleep holds four chips and one
chart with a switch (HRV against your own normal band with each night in its range's colour,
#218) and closed rows, among them the recovery markers; the morning check-ins are in the
Diary. Body opens on the weight, with closed rows. Complaints is the one home of complaints
(#461): a message field for the AI coach, the active list with "today?" and the quick "I'm
ill", detail rows (one open at a time, the chart drawn on opening, Save instead of saving
while you type), the log with undo, the body map that filters it, and unsaved input offered
back after a reload.
The Diary holds the notes and check-ins day by day, with no pain form or complaint cards.
Axe clean and no sideways scroll at 1280 and 390 px. A throwaway portal with synthetic data."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from browser_helpers import axe_script, forget_open_parts, portal_server, require_browser, run_axe

from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import Activity, DailyMetric
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal, sleep_quality
from vibesynergy.store.schema import checkin

pytestmark = pytest.mark.integration


def _seed(rt) -> date:
    today = today_in(rt.settings.timezone)
    records: list = []
    for age in range(0, 21):
        day = today - timedelta(days=age)
        # Every fourth night below the band: the chart marks those.
        records.append(DailyMetric(day, "hrv.night_avg", 40 if age % 4 == 0 else 55, "ms"))
        records.append(DailyMetric(day, "hrv.baseline_low", 48, "ms"))
        records.append(DailyMetric(day, "hrv.baseline_high", 62, "ms"))
        records.append(DailyMetric(day, "hr.resting", 50 + age % 3, "bpm"))
        records.append(DailyMetric(day, "sleep.score", 70 + age % 5, "points"))
        records.append(DailyMetric(day, "sleep.duration", 25000 + age * 60, "s"))
        records.append(DailyMetric(day, "sleep.avg_hrv", 52, "ms"))
    for key in ("morning", "sleep", "sleep_history", "hrv", "recovery_time", "acute_load"):
        records.append(DailyMetric(today, f"recovery.readiness.{key}", 63, "pct"))
    for age in range(0, 20, 3):
        day = today - timedelta(days=age)
        records.append(
            Activity(
                f"synthetic-health-run-{age}",
                datetime(day.year, day.month, day.day, 7, tzinfo=UTC),
                day,
                "running",
                moving_s=2400,
                distance_m=6000,
                name=f"Synthetic easy run {age}",
            )
        )
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="health",
        payload=b"h",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
        conn.execute(
            checkin.insert().values(
                subject_id=1,
                date=today - timedelta(days=1),
                sleep_quality=4,
                mood=3,
                note="Synthetic check-in",
                updated_at=datetime.now(UTC),
            )
        )
    unify.rebuild(rt.engine)
    for part, side, pain in (("calf", "left", 4), ("shoulder", "right", 2)):
        journal.log_injury(
            rt.engine,
            today=today,
            body_part=part,
            side=side,
            kind="niggle",
            pain=pain,
            when=today - timedelta(days=3),
        )
    journal.add_note(rt.engine, text="Synthetic note about a busy week.", start=today)
    sleep_quality.set_override(rt.engine, today, "incomplete")
    return today


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def test_the_health_home_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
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
            view = page.locator("#view")

            # Recovery & sleep (#462): chips, one chart with a switch, closed rows.
            page.goto(f"{base}/#/recovery")
            page.get_by_role("heading", level=1, name="Herstel & slaap").wait_for()
            page.locator(".rec-hrv svg").first.wait_for(timeout=20000)
            assert page.locator(".health-chip").count() == 4
            assert page.locator(".rec-band-key").is_visible()
            assert "onder je normale band" in page.locator(".rec-band-key").inner_text()
            assert view.locator("[data-health-row]").count() >= 1
            assert not page.locator("[data-health-row][open]").count()
            assert "Ochtend-check-ins" not in view.inner_text()
            assert view.locator("a[href='#/diary']").count() == 1
            _clean(page, width)
            # The switch: Resting heart rate by keyboard; the address keeps the choice.
            rhr = page.locator("[data-chips='health-chart'] [data-chip-value=rhr]")
            rhr.focus()
            page.keyboard.press("Enter")
            page.locator(".rec-rhr svg").first.wait_for(timeout=20000)
            assert rhr.get_attribute("aria-pressed") == "true"
            assert "chart=rhr" in page.url
            page.wait_for_timeout(600)  # the chip's colour transition
            _clean(page, width)
            # Sleep chart, then the closed row with the bedtime chart opens by keyboard.
            page.locator("[data-chips='health-chart'] [data-chip-value=sleep]").click()
            page.locator(".sleep-stages svg").first.wait_for(timeout=20000)
            # Readiness has no data in this seed: greyed, with its reason said when pressed.
            ready = page.locator("[data-chips='health-chart'] [data-chip-value=ready]")
            assert ready.get_attribute("aria-disabled") == "true"
            ready.focus()
            page.keyboard.press("Enter")
            assert "Geen paraatheid" in page.locator("[data-health-say]").inner_text()
            assert ready.get_attribute("aria-pressed") == "false"
            # This morning's readiness (#125): what a badly measured night does not touch counts.
            row = view.locator("[data-health-row=readiness] > summary")
            row.focus()
            page.keyboard.press("Enter")
            assert page.locator("[data-health-row][open]").count() == 1
            assert "Telt niet mee" in page.locator("[data-part=sleep]").inner_text()
            assert page.locator("[data-part=acute_load]").inner_text().endswith("63%")
            page.wait_for_timeout(600)
            _clean(page, width)

            # Zones & thresholds no longer holds the recovery markers; one line points home.
            page.goto(f"{base}/#/zones")
            page.get_by_role("heading", level=1, name="Zones & drempels").wait_for()
            assert view.get_by_text("Herstelwaarden", exact=True).count() == 0
            assert view.locator("a[href='#/recovery']").count() == 1

            # The former Sleep page opens Recovery & sleep on the Sleep chart.
            page.goto(f"{base}/#/sleep")
            page.get_by_role("heading", level=1, name="Herstel & slaap").wait_for()
            page.wait_for_function("() => location.hash.includes('chart=sleep')")
            _clean(page, width)

            # Body: the weight chart is open, composition and blood pressure are closed rows.
            page.goto(f"{base}/#/body")
            page.get_by_role("heading", level=1, name="Lichaam").wait_for()
            assert page.locator("[data-body-row]").count() == 3
            assert not page.locator("[data-body-row][open]").count()
            _clean(page, width)

            # Complaints (#461): the message field, the active list (worst first) with
            # "today?", detail rows (one open at a time, the chart drawn on opening), the log.
            page.goto(f"{base}/#/injuries")
            page.get_by_role("heading", level=1, name="Klachten").wait_for()
            rows = page.locator("[data-complaint-row]")
            rows.first.wait_for()
            assert rows.count() >= 2
            assert not page.locator("[data-complaint-row][open]").count()
            assert page.locator("#complaint-ask-text").is_visible()
            first = page.locator(".complaint-item", has_text="Kuit links")
            second = page.locator(".complaint-item", has_text="Schouder rechts")
            assert "/10" in first.inner_text() and "sinds" in first.inner_text()
            assert not page.locator(".complaint-pain, [data-complaint-add]").count()  # no form
            _clean(page, width)

            # "today?" is one tap and saves at once: the trend shows, the log gets an entry.
            first.locator("[data-today=worse]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-now-status]", has_text="Opgeslagen:").wait_for()
            assert first.locator(".complaint-trend.worse").count() == 1
            assert page.evaluate("() => document.activeElement?.dataset.today === 'worse'")
            assert page.locator(".complaint-entry", has_text="Kuit links").count() >= 1
            _clean(page, width)

            # A detail row opens by keyboard; what is typed in it is kept, never autosaved.
            first.locator("[data-complaint-row] > summary").focus()
            page.keyboard.press("Enter")
            first.locator("[data-complaint-chart] svg").first.wait_for(timeout=20000)
            first.locator("[name=notes]").fill("Synthetic physio note")
            page.wait_for_timeout(800)
            assert not first.locator("[data-complaint-status]").inner_text().strip()
            second.locator("[data-complaint-row] > summary").focus()
            page.keyboard.press("Enter")
            assert page.locator("[data-complaint-row][open]").count() == 1
            assert first.locator("[name=notes]").input_value() == "Synthetic physio note"
            _clean(page, width)

            # "I'm ill": four choices, one saves at once; the entry shows in the log.
            page.locator("[data-ill-open]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-ill-choice=cold]").focus()
            _clean(page, width)
            page.keyboard.press("Enter")
            page.locator("[data-now-status]", has_text="Vastgelegd: Verkoudheid").wait_for()
            assert page.locator(".complaint-item", has_text="Verkoudheid").count() == 1
            assert page.locator(".complaint-entry", has_text="Verkoudheid").count() == 1
            assert page.locator("[data-ill]").is_hidden()

            # The body map is a closed row; a spot filters the log.
            assert not page.locator("[data-map-row][open]").count()
            page.locator("[data-map-row] > summary").focus()
            page.keyboard.press("Enter")
            part, side = ("calf", "left")
            page.locator(f".body-dot[data-part={part}][data-side={side}]").first.focus()
            page.keyboard.press("Enter")
            assert page.locator(".complaint-entry", has_text="Verkoudheid").count() == 0
            assert page.locator(".complaint-entry", has_text="Kuit links").count() >= 1
            _clean(page, width)
            page.locator("[data-spot-clear]").focus()
            page.keyboard.press("Enter")
            assert page.locator(".complaint-entry", has_text="Verkoudheid").count() == 1

            # An entry can be taken back.
            page.locator(".complaint-entry", has_text="Verkoudheid").locator(
                "[data-entry-undo]"
            ).click()
            page.locator("[data-log-status]", has_text="ongedaan").wait_for()
            assert page.locator(".complaint-item", has_text="Verkoudheid").count() == 0

            # "Something hurts" opens the short form of Today and saves the complaint itself.
            page.locator("#complaint-ask-text").fill("Knee on the stairs")
            page.locator("form[data-complaint-ask] [data-hurts]").click()
            card = page.locator("[data-say-card]")
            card.wait_for()
            assert card.locator("[data-say-kind]").count() == 2  # a complaint or an illness
            card.locator("[name=body_part]").select_option("knee")
            card.locator("[name=side]").select_option("right")
            card.locator("[name=pain]").select_option("4")
            _clean(page, width)
            card.locator("[type=submit]").click()
            page.locator("[data-now-status]", has_text="4/10").wait_for()
            assert page.locator(".complaint-item", has_text="Knie rechts").count() == 1
            assert page.locator("#complaint-ask-text").input_value() == ""
            assert page.locator("[data-say-card], dialog.chat-dialog[open]").count() == 0

            # What you type survives a reload: offered back, restored on request.
            page.locator("#complaint-ask-text").fill("Synthetic unsaved words")
            page.reload()
            restore = page.get_by_role("button", name="Terugzetten")
            restore.wait_for()
            _clean(page, width)
            restore.focus()
            page.keyboard.press("Enter")
            assert page.locator("#complaint-ask-text").input_value() == "Synthetic unsaved words"
            page.locator("#complaint-ask-text").fill("")

            # No AI coach set up: sending opens the chat with the set-up notice and the words
            # stay in the field, so nothing is lost.
            page.locator("#complaint-ask-text").fill("Synthetic words for the coach")
            page.locator("#complaint-ask-text").press("Tab")
            page.locator("form[data-complaint-ask] [type=submit]").click()
            page.locator("dialog.chat-dialog [data-chat-state] a").wait_for()
            page.keyboard.press("Escape")
            page.locator("dialog.chat-dialog[open]").wait_for(state="detached")
            assert (
                page.locator("#complaint-ask-text").input_value() == "Synthetic words for the coach"
            )
            page.locator("#complaint-ask-text").fill("")

            # Diary: notes and check-ins day by day; no pain form, no complaint cards.
            page.goto(f"{base}/#/diary")
            page.get_by_role("heading", level=1, name="Dagboek").wait_for()
            assert view.get_by_role("heading", level=2, name="Dag voor dag").count() == 1
            assert not page.locator(".body-map, .injury-chart, .diary-checkin").count()
            days = page.locator("[data-diary-days]")
            assert "Synthetic check-in" in days.inner_text()
            assert "Synthetic note about a busy week." in days.inner_text()
            assert view.locator("a[href='#/injuries']").count() == 1
            _clean(page, width)
            # A note is said first (#463): the say-it box, then its card with the plain fields.
            page.locator("#diary-text").focus()
            page.keyboard.type(f"Synthetic diary entry {width}")
            page.locator("[data-diary-say] [type=submit]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-diary-say] [data-say-card]").wait_for()
            _clean(page, width)
            page.locator("[data-diary-say] [data-say-card] button[type=submit]").click()
            page.locator(".flash .notice").wait_for()
            assert f"Synthetic diary entry {width}" in days.inner_text()
            assert page.locator("[data-diary-say] [data-say-card]").count() == 0
            # The search is More → Search; the Diary has none of its own (#463).
            assert page.locator("[data-diary-search]").count() == 0

            assert not errors, errors
            context.close()
        browser.close()
