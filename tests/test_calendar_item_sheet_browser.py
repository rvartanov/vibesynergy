"""The item sheet (#424 phase b): one form for a calendar item and a race, opened from the
Calendar ("+" or a tap on the chosen day) and from Plan → Races ("+ Race"). ✕ closes, ✓ saves
with Undo; a date of a repeating item asks "Alleen deze" or "Deze en alle volgende" on save
and delete; an item from RunSynergy is read only apart from its notes and workout; a note
looks quieter in the calendar. Axe clean, no sideways scroll at 375 px, a side panel on a wide
screen. A throwaway portal with synthetic data."""

import json
import os
import re
from datetime import timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from sqlalchemy import select, update
from test_calendar_overview_browser import _plan
from test_replan_task import _season, _today

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import race_events
from vibesynergy.store.schema import calendar_item

pytestmark = pytest.mark.integration

SHEET = "dialog.item-sheet[open]"
SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots


def _shot(page, name: str, at: str | None = None) -> None:
    """A screenshot of the screen (not the whole page), with ``at`` scrolled into view."""
    if SHOTS:
        if at:
            page.locator(at).first.scroll_into_view_if_needed()
        page.screenshot(path=f"{SHOTS}/v2-{name}.png")


def _rows(runtime) -> dict[str, dict]:
    with runtime.engine.connect() as conn:
        return {r["id"]: dict(r) for r in conn.execute(select(calendar_item)).mappings()}


def _clean(page, width: int = 375) -> None:
    layout_settled(page, width)
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _open(playwright, chrome, base, width=375, height=800):
    browser = playwright.chromium.launch(executable_path=chrome, headless=True)
    context = browser.new_context(viewport={"width": width, "height": height})
    context.add_init_script(axe_script())
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return browser, page, errors


def _saved(page, text: str) -> None:
    """Wait for the notice (``text``) with Undo after a save or delete; say the sheet's
    problem when there is one."""
    try:
        page.locator("[data-item-notice]", has_text=text).locator("[data-item-undo]").wait_for(
            timeout=10000
        )
    except Exception:
        problem = page.locator(f"{SHEET} [data-item-error]")
        raise AssertionError(problem.inner_text() if problem.count() else "no notice") from None


def _add(runtime, **values):
    return race_events.add(runtime.engine, values, reason="test", author="test")["race"]["id"]


def test_new_item_and_note_look_from_the_calendar(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    day = _today(runtime) + timedelta(days=2)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        page.goto(f"{base}/#/schedule?view=week&date={day.isoformat()}")
        fab = page.locator("[data-item-fab]")
        fab.wait_for()
        # The "+" sits above the fixed bottom bar, inside the screen.
        box = fab.bounding_box()
        assert box and box["x"] + box["width"] <= 375 and box["y"] + box["height"] <= 800 - 57
        fab.click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        assert page.evaluate("document.activeElement?.name") == "name"
        assert sheet.locator("input[name=date]").input_value() == day.isoformat()
        _clean(page)
        # ✕ closes without saving.
        sheet.get_by_role("button", name="Sluiten zonder opslaan").click()
        page.wait_for_selector(SHEET, state="detached")
        assert not [r for r in _rows(runtime).values() if r["kind"] != "race"]

        # A Note: no workout, quiet in the calendar.
        fab.click()
        sheet.wait_for()
        sheet.locator("input[name=name]").fill("Fysio")
        sheet.locator("select[name=kind]").select_option("other")
        assert sheet.locator("[data-workout-box]").is_hidden()
        assert "Notitie" in sheet.locator("#item-kind-hint").inner_text()
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Fysio")
        (note,) = [r for r in _rows(runtime).values() if r["kind"] == "other"]
        assert note["name"] == "Fysio" and note["date"] == day
        # In the week view (#424 phase c): a dashed bar and the note's named icon.
        item = page.locator(f".wv-day[data-day='{day.isoformat()}'] .wv-item[data-kind='other']")
        item.wait_for(state="attached")
        style = item.locator(".wv-bar").evaluate("e => getComputedStyle(e).borderLeftStyle")
        assert style == "dashed"
        icon = item.locator(".cal-ic[data-icon='other'][role=img]")
        assert icon.count() == 1 and icon.get_attribute("aria-label")

        # A new calendar item with a repeat, with "+" on the chosen day.
        fab.click()
        sheet.wait_for()
        assert sheet.locator("input[name=date]").input_value() == day.isoformat()
        sheet.locator("input[name=name]").fill("Run group")
        sheet.locator("select[name=kind]").select_option("group_training")
        sheet.locator("input[name=start_time]").fill("19:00")
        sheet.locator("input[name=end_time]").fill("20:00")
        sheet.locator("select[name=repeat_every]").select_option("1")
        _clean(page)
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Run group")
        (group,) = [r for r in _rows(runtime).values() if r["kind"] == "group_training"]
        assert group["start_time"] == "19:00" and group["duration_min"] == 60
        assert group["repeat"]["byday"]
        assert not errors, errors
        browser.close()


def test_race_from_races_tab_and_wide_panel(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        page.goto(f"{base}/#/planning/events")
        page.get_by_role("heading", name="Wedstrijden", level=1).wait_for()
        page.get_by_role("button", name="+ Wedstrijd").click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        assert not sheet.locator(".item-seg").count()  # the type is fixed: a race
        assert sheet.locator("select[name=repeat_every]").is_hidden()
        sheet.locator("input[name=name]").fill("Oudejaarsrun")
        sheet.locator("input[name=date]").fill((_today(runtime) + timedelta(days=20)).isoformat())
        sheet.get_by_role("radio", name="10 km", exact=True).click()
        sheet.locator(".item-priority", has_text="B").click()
        assert "B:" in sheet.locator("[data-priority-hint]").inner_text()
        sheet.locator("input[name=goal_time]").fill("0:45:00")
        _clean(page)
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Oudejaarsrun")
        (made,) = [r for r in _rows(runtime).values() if r["name"] == "Oudejaarsrun"]
        assert made["kind"] == "race" and made["priority"] == "B"
        assert made["distance_m"] == 10000 and made["goal_time"] == "0:45:00"
        page.locator(".race-card", has_text="Oudejaarsrun").wait_for()

        # Delete it from its sheet: at once, with Undo.
        page.locator(".race-card", has_text="Oudejaarsrun").click()
        sheet.wait_for()
        sheet.get_by_role("button", name="Verwijder wedstrijd").click()
        _saved(page, "Verwijderd: Oudejaarsrun")
        assert _rows(runtime)[made["id"]]["deleted_at"] is not None

        # On a wide screen the sheet is a 360 px panel on the right.
        page.set_viewport_size({"width": 1280, "height": 800})
        page.get_by_role("button", name="+ Wedstrijd").click()
        sheet.wait_for()
        box = sheet.bounding_box()
        assert box and abs(box["width"] - 360) <= 2 and box["x"] + box["width"] >= 1278
        _clean(page, 1280)
        page.keyboard.press("Escape")
        page.wait_for_selector(SHEET, state="detached")
        assert not errors, errors
        browser.close()


def test_repeating_item_this_only_and_all_following(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    first = _today(runtime) + timedelta(days=1)
    code = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"][first.weekday()]
    series = _add(
        runtime,
        kind="coaching_session",
        name="Training geven",
        date=first,
        start_time="19:00",
        repeat={"byday": [code]},
    )
    second, third = first + timedelta(weeks=1), first + timedelta(weeks=2)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        sheet = page.locator(SHEET)
        # Delete, only this date: a skipped date, with Undo.
        page.goto(f"{base}/#/schedule?view=week&date={second.isoformat()}")
        page.locator(f"[data-item-open='{series}@{second.isoformat()}']").click()
        sheet.wait_for()
        assert sheet.locator("input[name=date]").input_value() == second.isoformat()
        sheet.get_by_role("button", name="Verwijder item").click()
        ask = sheet.locator("[data-item-scope]")
        ask.wait_for()
        assert page.evaluate("document.activeElement?.dataset.scopePick") == "one"
        _clean(page)
        ask.get_by_role("button", name="Alleen deze").click()
        _saved(page, "Verwijderd")
        assert _rows(runtime)[series]["repeat"]["exdates"] == [second.isoformat()]
        page.locator("[data-item-notice] [data-item-undo]").click()
        page.locator("[data-item-notice]").get_by_text("is terug").wait_for()
        assert _rows(runtime)[series]["repeat"]["exdates"] == []

        # Change, this and all following: the series ends the day before.
        page.goto(f"{base}/#/schedule?view=week&date={third.isoformat()}")
        page.locator(f"[data-item-open='{series}@{third.isoformat()}']").click()
        sheet.wait_for()
        sheet.locator("input[name=start_time]").fill("20:00")
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        sheet.locator("[data-item-scope]").get_by_role(
            "button", name="Deze en alle volgende"
        ).click()
        _saved(page, "Opgeslagen")
        rows = _rows(runtime)
        assert rows[series]["repeat"]["until"] == (third - timedelta(days=1)).isoformat()
        (new,) = [r for r in rows.values() if r["id"] != series and r["kind"] != "race"]
        assert new["date"] == third and new["start_time"] == "20:00"
        assert not errors, errors
        browser.close()


def test_runsynergy_item_is_read_only_but_notes_are_yours(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    day = _today(runtime) + timedelta(days=3)
    ident = _add(runtime, kind="group_training", name="Intervallen", date=day, start_time="09:00")
    with runtime.engine.begin() as conn:
        conn.execute(
            update(calendar_item)
            .where(calendar_item.c.id == ident)
            .values(links={"runsynergy": {"key": "rs:1234567", "role": "athlete", "seen": {}}})
        )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        page.goto(f"{base}/#/schedule?view=week&date={day.isoformat()}")
        # In the week view (#424 phase c): open the day, then a tap on the item opens it.
        row = page.locator(f".wv-day[data-day='{day.isoformat()}'] > details")
        row.wait_for(state="attached")
        page.wait_for_load_state("networkidle")
        row.evaluate("(d) => { d.open = true; }")
        row.locator(f".wv-items [data-item-open='{ident}']").click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        assert sheet.get_by_text("Uit RunSynergy").count()
        assert not sheet.locator("input[name=name]").count()
        assert not sheet.get_by_role("button", name="Verwijder item").count()
        assert sheet.locator("input[name=location]").is_disabled()
        ok = sheet.get_by_role("button", name="Opslaan", exact=True)
        assert ok.is_disabled()
        _clean(page)
        sheet.locator("textarea[name=notes]").fill("Eigen notitie")
        assert ok.is_enabled()
        ok.click()
        _saved(page, "Opgeslagen: Intervallen")
        stored = _rows(runtime)[ident]
        assert stored["notes"] == "Eigen notitie"
        assert stored["name"] == "Intervallen" and stored["start_time"] == "09:00"
        # The server keeps to the same rule: no delete, no change of its own data.
        answers = page.evaluate(
            """async (id) => {
              const api = await import("./static/js/api.js");
              const out = [];
              const change = { name: "Anders", notes: "x" };
              const calls = [[`races/${id}/delete`, {}], [`races/${id}`, change]];
              for (const [path, body] of calls) {
                try { await api.post(path, body); out.push("ok"); }
                catch (e) { out.push(e.code || "error"); }
              }
              return out;
            }""",
            ident,
        )
        assert answers == ["from_source", "ok"], answers
        stored = _rows(runtime)[ident]
        assert stored["deleted_at"] is None and stored["notes"] == "x"
        assert _rows(runtime)[ident]["name"] == "Intervallen"
        assert not errors, errors
        browser.close()


def test_new_item_defaults_clock_kept_input_and_week_bars(runtime):
    """A new item is a Workout ("Workout nog toevoegen" with the three ways at once); times
    show in the region's 24-hour clock whatever the browser; typed input comes back after a
    reload, and ✕ asks first. The week's text is one closed bar on top of the week and at the
    start of every week in the month's Overview, one open at a time."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    day = _today(runtime)
    _plan(runtime, day)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        page.goto(f"{base}/#/schedule?view=week&date={day.isoformat()}")
        # The week's text: one bar, closed, its summary in a few words.
        bar = page.locator("#view details[name=sched-week][data-week-text]")
        bar.wait_for()
        assert bar.count() == 1 and bar.get_attribute("open") is None
        summary = bar.locator("summary [data-summary]").inner_text()
        assert summary.startswith("Base") and "4" in summary and "gepland" in summary, summary
        _clean(page)
        _shot(page, "calendar-week-phone", "#view details[name=sched-week]")

        page.locator("[data-item-fab]").click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        assert sheet.locator("select[name=kind]").input_value() == "workout"
        assert sheet.locator("[data-workout-todo]").inner_text() == "Workout nog toevoegen"
        assert sheet.locator("[data-workout-choose]").is_visible()
        assert sheet.locator("[data-workout-box]").evaluate(
            "e => e.classList.contains('item-workout-main')"
        )
        start = sheet.locator("input[name=start_time]").input_value()
        assert re.fullmatch(r"\d{2}:\d{2}", start), start  # 24-hour, no AM/PM
        _clean(page)
        _shot(page, "sheet-phone")
        sheet.locator("input[name=name]").fill("Duurloop")
        sheet.locator("input[name=start_time]").fill("1930")
        sheet.locator("input[name=end_time]").fill("20.30")

        # A reload offers the input back; Terugzetten opens the sheet with it.
        page.reload()
        prompt = page.locator("[data-unsaved-restore='item-sheet']")
        prompt.wait_for()
        _clean(page)
        prompt.locator("[data-unsaved-yes]").click()
        sheet.wait_for()
        assert sheet.locator("input[name=name]").input_value() == "Duurloop"
        assert sheet.locator("input[name=start_time]").input_value() == "1930"

        # ✕ with input asks first; Verder bewerken keeps it; ✓ saves the times as 19:30.
        sheet.locator("[data-item-close]").click()
        leave = sheet.locator("[data-item-leave]")
        leave.wait_for()
        _clean(page)
        leave.get_by_role("button", name="Verder bewerken").click()
        assert leave.is_hidden()
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Duurloop")
        (made,) = [r for r in _rows(runtime).values() if r["name"] == "Duurloop"]
        assert made["kind"] == "workout"
        assert made["start_time"] == "19:30" and made["duration_min"] == 60
        assert not page.evaluate("sessionStorage.getItem('vs:draft:local:item-sheet')")

        # The month's Overview: a closed bar at the start of every week, one open at a time.
        page.goto(f"{base}/#/schedule?view=month&list=1&date={day.isoformat()}")
        bars = page.locator("#view .sched-day-list > .sched-list-week details[name=sched-week]")
        bars.first.wait_for(timeout=20000)
        assert bars.count() >= 4
        assert not page.locator("#view details[name=sched-week][open]").count()
        bars.nth(0).locator("summary").click()
        bars.nth(1).locator("summary").click()
        assert page.locator("#view details[name=sched-week][open]").count() == 1
        assert bars.nth(1).get_attribute("open") is not None
        _clean(page)
        _shot(page, "calendar-overview-phone", "#view details[name=sched-week][open]")
        assert not errors, errors
        browser.close()


def test_wide_panel_leaves_the_calendar_usable(runtime):
    """Board 7: on a wide screen the sheet is a side panel and the calendar beside it stays
    usable: another day can be chosen while the panel is open."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    day = _today(runtime)
    _plan(runtime, day)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base, width=1280, height=900)
        page.goto(f"{base}/#/schedule?view=week&date={day.isoformat()}")
        page.locator("#view details[name=sched-week]").wait_for()
        _shot(page, "calendar-week-desktop", "#view .sched-nav")
        page.locator("[data-item-fab]").click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        assert not sheet.evaluate("e => e.matches(':modal')")
        panel = sheet.bounding_box()
        week = page.locator("#view .week-view.is-wide .wv-days").bounding_box()
        assert panel and week and week["x"] + week["width"] <= panel["x"] + 1, (week, panel)
        _clean(page, 1280)
        _shot(page, "sheet-desktop", "#view .sched-nav")
        # The week beside the panel stays usable: a day folds closed and open again.
        other = (day + timedelta(days=1)) if day.weekday() < 6 else (day - timedelta(days=1))
        row = page.locator(f"#view .wv-day[data-day='{other.isoformat()}'] > details")
        assert row.get_attribute("open") is not None
        row.locator("summary").click()
        assert row.get_attribute("open") is None
        assert page.locator(SHEET).count() == 1  # still open
        sheet.locator("input[name=name]").focus()
        page.keyboard.press("Escape")
        page.wait_for_selector(SHEET, state="detached")
        assert not errors, errors
        browser.close()


def test_linked_workout_opens_and_is_edited_from_the_event(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    day = _today(runtime) + timedelta(days=3)
    ident = _add(
        runtime,
        kind="group_training",
        name="Groepsloop",
        date=day,
        start_time="19:00",
        session={"sport": "run", "duration_min": 30},
    )
    race_events.make_workout(
        runtime.engine,
        ident,
        name="Rustige duurloop",
        description="Warmup\n- 10m 50-60%\n\nMain set\n- 15m 65-75%\n\nCooldown\n- 5m 50-60%",
        author="test",
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        page.goto(f"{base}/#/schedule?view=week&date={day.isoformat()}")
        row = page.locator(f".wv-day[data-day='{day.isoformat()}'] > details")
        row.wait_for(state="attached")
        page.wait_for_load_state("networkidle")
        row.evaluate("(d) => { d.open = true; }")
        row.locator(f".wv-items [data-item-open='{ident}']").click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        # The steps show, not only the name.
        assert sheet.locator("[data-workout-steps]").inner_text().strip()
        assert sheet.locator("[data-workout-editor]").is_hidden()
        sheet.locator("[data-workout-edit]").click()
        name = sheet.locator("[data-wedit-name]")
        assert name.input_value() == "Rustige duurloop"
        steps = sheet.locator("[data-wedit-steps]")
        steps.fill("Warmup\n- 10m 50-60%\n\nMain set\n- 20m 65-75%\n\nCooldown\n- 5m 50-60%")
        name.fill("Duurloop 35")
        _clean(page)
        # Nothing is saved until Save.
        assert race_events.workout_text(runtime.engine, _linked(runtime, ident)).count("15m") == 1
        sheet.locator("[data-wedit-save]").click()
        sheet.locator("[data-wedit-said]", has_text="opgeslagen").wait_for()
        stored = race_events.workout_text(runtime.engine, _linked(runtime, ident))
        assert "20m" in stored and "15m" not in stored
        assert not errors, errors
        browser.close()


def _linked(runtime, ident: str) -> str:
    return _rows(runtime)[ident]["workout_id"]


def test_the_hours_switch_saves_and_shows_what_was_chosen(runtime):
    """Also for an item from RunSynergy: how it counts is the athlete's own choice."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    day = _today(runtime) + timedelta(days=3)
    workout = {"sport": "run", "duration_min": 60}
    more = {"sport": "run", "session": workout}
    ident = _add(
        runtime, kind="coaching_session", name="Groep", date=day, start_time="19:00", **more
    )
    with runtime.engine.begin() as conn:
        conn.execute(
            update(calendar_item)
            .where(calendar_item.c.id == ident)
            .values(links={"runsynergy": {"key": "rs:1234567", "role": "trainer", "seen": {}}})
        )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        for on in (True, False):
            page.goto(f"{base}/#/schedule?view=week&date={day.isoformat()}")
            page.reload()
            row = page.locator(f".wv-day[data-day='{day.isoformat()}'] > details")
            row.wait_for(state="attached")
            page.wait_for_load_state("networkidle")
            row.evaluate("(d) => { d.open = true; }")
            row.locator(f".wv-items [data-item-open='{ident}']").first.click()
            sheet = page.locator(SHEET)
            sheet.wait_for()
            switch = sheet.get_by_role("switch", name="Telt mee in je weekuren")
            assert switch.is_checked() is on
            _shot(page, f"hours-{on}", "input[name=counts_hours]")
            _clean(page)
            if on:
                switch.click()
                sheet.get_by_role("button", name="Opslaan", exact=True).click()
                _saved(page, "Opgeslagen: Groep")
                stored = _rows(runtime)[ident]["session"]
                assert stored == {**workout, "counts_toward_hours": False}
        assert not errors, errors
        browser.close()


def test_the_end_moves_with_the_start_and_a_refusal_comes_into_view(runtime):
    """A new item moved to the evening keeps its hour, also past midnight and with another
    date; an end the person set stays, and the refusal it then gives is on the screen and has
    the focus (#1178)."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    day = _today(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        page.goto(f"{base}/#/schedule?view=week&date={day.isoformat()}")
        page.locator("[data-item-fab]").click()
        sheet = page.locator(SHEET)
        sheet.wait_for()

        def value(name: str) -> str:
            return sheet.locator(f"[name={name}]").input_value()

        def put(name: str, text: str) -> None:
            sheet.locator(f"[name={name}]").fill(text)
            sheet.locator(f"[name={name}]").dispatch_event("change")

        sheet.locator("input[name=name]").fill("Evening run")
        put("start_time", "19:00")
        assert (value("end_time"), value("end_day")) == ("20:00", day.isoformat())
        put("start_time", "23:30")
        assert value("end_time") == "00:30"
        assert value("end_day") == (day + timedelta(days=1)).isoformat()
        put("date", (day - timedelta(days=1)).isoformat())
        assert (value("end_time"), value("end_day")) == ("00:30", day.isoformat())
        put("date", day.isoformat())
        put("start_time", "12:00")
        put("end_time", "13:00")
        put("start_time", "19:00")
        assert value("end_time") == "13:00"

        sheet.get_by_role("button", name="Save", exact=True).click()
        box = sheet.locator("[data-item-error]")
        box.wait_for()
        assert box.inner_text() == "The end is before the start."
        assert box.evaluate("e => e === document.activeElement")
        # Nothing lies over it: its own middle is what a tap there meets.
        assert box.evaluate(
            """e => { const r = e.getBoundingClientRect();
              const at = [r.left + r.width / 2, r.top + r.height / 2];
              return r.top >= 0 && r.bottom <= innerHeight
                && e.contains(document.elementFromPoint(...at)); }"""
        )
        _clean(page)
        _shot(page, "sheet-refusal-phone")
        assert not errors, errors
        browser.close()
