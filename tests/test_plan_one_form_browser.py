"""The one plan form while plan templates are switched on (#1189, ``js/plan_form.js``): from the
goal through the wizard to the plan in the calendar and back, on a plan under way, with a slow or
failed answer, a double click and a reload. Clean for axe at phone and desktop width and at 200%
zoom. With the switch off the page is as it was. A throwaway portal with made-up data."""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from browser_helpers import (
    axe_at_top,
    axe_script,
    former_plan_form,
    open_plan_group,
    portal_server,
    require_browser,
    run_axe,
)
from sqlalchemy import select
from tests_helpers import add_race

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    kb_seeds,
    plan_blocks,
    plan_builder,
    plan_model,
    plan_next_block,
    plan_revision,
    release_news,
    template_season,
)
from vibesynergy.store.schema import calendar_item

pytestmark = pytest.mark.integration

STAGE = "[data-plan-form] [data-stage='{}']"
KEY = "sk-ant-api03-SYNTHETIC-one-form-browser-key"


@pytest.fixture
def season(runtime, monkeypatch):
    """A half marathon ahead and no plan yet; the clock is the real one."""
    monkeypatch.setenv(template_season.ENV, "1")
    kb_seeds.sync(runtime.engine, create_only=True)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    release_news.news(runtime.engine)
    today = today_in(runtime.settings.timezone)
    sunday = today + timedelta(days=6 - today.weekday())
    day = sunday + timedelta(weeks=20)
    return {"half": add_race(runtime.engine, "Made-up Half", day, sport="run", distance_m=21100)}


@pytest.fixture
def portal(runtime, season):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    opened = []
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:

        def open_at(width: int = 375, before: Any = None) -> Any:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            opened.append(browser)
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            page.set_default_timeout(20000)
            if before:
                before(page)
            page.goto(f"{base}/#/planning/builder")
            return page

        yield open_at
        for browser in opened:
            browser.close()


def _clean(page, name: str = "") -> None:
    violations = (run_axe if page.locator("dialog[open]").count() else axe_at_top)(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, "the page scrolls sideways"
    if name and (folder := os.environ.get("VIBESYNERGY_SCREENSHOTS")):
        dialog = page.locator("dialog[open]")
        path = Path(folder) / f"{name}-{page.viewport_size['width']}.png"
        if dialog.count():
            dialog.first.evaluate("(d) => { d.style.maxHeight = 'none'; }")
            dialog.first.screenshot(path=path)
            dialog.first.evaluate("(d) => { d.style.maxHeight = ''; }")
        else:
            page.screenshot(path=path, full_page=True)


def _stage(page, name: str) -> Any:
    found = page.locator(STAGE.format(name))
    found.wait_for()
    return found


def _through_the_wizard(page, hours: str = "", days: tuple[int, ...] = (), long: str = "") -> None:
    """Every question with "I don't know" or as it stands, up to the last choice. ``hours``,
    ``days`` and ``long`` (the day of the long session) are filled in on their screen."""
    _stage(page, "wizard")
    for _ in range(12):
        if page.locator(STAGE.format("make")).count():
            return
        ask = page.locator("[data-step]")
        if ask.get_attribute("data-step") == "summary":
            page.locator("[data-save]").click()
            _stage(page, "make")
            return
        for box in ask.locator("[data-dont]").all():
            box.check()
        if ask.get_attribute("data-step") == "days":
            if hours:
                ask.locator("#wizard-hours").fill(hours)
            for chip in ask.locator("[data-chips=days] [data-chip-value]").all() if days else ():
                on = chip.get_attribute("aria-pressed") == "true"
                if on != (int(chip.get_attribute("data-chip-value")) in days):
                    chip.click()
            if long:
                ask.locator(f"[data-chips=long-run] [data-chip-value='{long}']").click()
        page.locator("[data-wizard] button[type=submit]").click()
    raise AssertionError("the wizard has no end")


def _under_way(rt, season) -> dict[str, Any]:
    """A plan from a template for the half marathon that began three weeks ago."""
    today = today_in(rt.settings.timezone)
    began = today - timedelta(weeks=3)
    chosen = {
        "goal": {"race": season["half"]},
        "sport": "run",
        "distance": "half",
        "type": "road",
        "method": "pyramidal",
        "hours_max": 8,
        "builder": "template",
        "starting_point": {"day": began.isoformat(), "run": {"longest": 60, "week": 150}},
    }
    prefs.save(rt.settings.data_dir, {"plan_builder": chosen})
    end = today + timedelta(weeks=22)
    plan_model.create_plan(
        rt.engine, name="Season", start=began, end=end, reason="new season", author="athlete"
    )
    plan_builder.apply(rt.engine, rt.settings.data_dir, began, reason="built", author="athlete")
    return chosen


def _made_by(rt) -> str:
    return template_season.stored(rt.engine, plan_model.current_plan_id(rt.engine))["kind"]


def _sent(page, path: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    page.on(
        "request",
        lambda r: found.append(r.post_data_json) if r.method == "POST" and path in r.url else None,
    )
    return found


@pytest.mark.parametrize("width", [375, 640, 1280])
def test_from_the_goal_to_the_calendar_and_back(runtime, portal, season, width):
    page = portal(width)
    goal = _stage(page, "goal")
    goal.locator(f"input[value='{season['half']}']").check()
    assert goal.locator("input[name='plan-method']:checked").count() == 1
    assert goal.locator("input[name='plan-method']:disabled").count() > 0
    # The methods without a template wait in a closed row, so "Next" stays near.
    assert not goal.locator("input[name='plan-method']:disabled").first.is_visible()
    goal.locator("details[name='plan-methods'] summary").click()
    assert goal.locator("input[name='plan-method']:disabled").first.is_visible()
    goal.locator("details[name='plan-methods'] summary").click()
    goal.locator("input[value='pyramidal']").check()
    _clean(page, "form-1-goal")
    goal.locator("button[type=submit]").press("Enter")
    _stage(page, "wizard")
    _clean(page, "form-2-wizard")
    _through_the_wizard(page)
    make = _stage(page, "make")
    assert page.evaluate("document.activeElement.tagName") == "H2"
    assert "direct gemaakt" in make.inner_text()  # no AI coach is on
    _clean(page, "form-3-make")
    before = prefs.load(runtime.settings.data_dir).get("plan_builder") or {}
    make.locator("[data-make]").click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.wait_for()
    text = preview.inner_text()
    for said in ("Waar je begint", "Je doel", "De eerste weken"):
        assert said in text
    chart = "[data-season-chart]:has([data-sc-plot])"  # the season chart, once (#1191)
    assert preview.locator("[data-season-chart]").count() == 1
    assert preview.locator(chart).is_visible()
    rows = preview.locator(".wv-items > .wv-item[data-sport='run']")
    assert rows.count() > 4 and rows.first.locator("svg").count() == 1
    assert preview.locator("#plan-preview-summary > ul li ul").count() == 0
    dots = "e => getComputedStyle(e.closest('ul')).listStyleType"
    assert rows.first.evaluate(dots) == "none"
    # Each sport its own colour on the edge.
    edge = "e => getComputedStyle(e.querySelector('.wv-bar')).backgroundColor"
    strength = preview.locator(".wv-items > .wv-item[data-sport='strength']")
    assert strength.first.evaluate(edge) != rows.first.evaluate(edge)
    _clean(page, "form-4-preview")
    # A look stores nothing.
    assert (prefs.load(runtime.settings.data_dir).get("plan_builder") or {}) == before
    preview.get_by_role("button", name="Zet in kalender").click()
    done = _stage(page, "done")
    assert _made_by(runtime) == "template"
    done.locator(chart).wait_for()
    assert page.locator("[data-stage=done] [data-season-chart]").count() == 1
    assert page.evaluate("document.activeElement.tagName") == "H2"
    _clean(page, "form-5-done")
    done.locator("[data-undo]").dblclick()
    make = _stage(page, "make")
    page.get_by_text("Ongedaan gemaakt. Je kalender is zoals hij was.").wait_for()
    assert (prefs.load(runtime.settings.data_dir).get("plan_builder") or {}) == before


@pytest.mark.parametrize(
    ("width", "metres", "chip"), [(375, 15000, "15 km"), (1280, 16093.44, "16,1 km")]
)
def test_fifteen_kilometres_and_ten_miles_go_from_the_race_to_the_calendar(
    runtime, portal, season, width, metres, chip
):
    day = today_in(runtime.settings.timezone) + timedelta(weeks=17)
    race = add_race(runtime.engine, "Made-up Run", day, sport="run", distance_m=metres)
    page = portal(width)
    page.goto(page.url.split("#")[0] + "#/planning/events")
    page.locator(".race-card", has_text="Made-up Run").click()
    sheet = page.locator("dialog.item-sheet[open]")
    assert sheet.get_by_role("radio", name=chip, exact=True).is_checked()
    _clean(page, "form-15k-race")
    page.keyboard.press("Escape")
    page.goto(page.url.split("#")[0] + "#/planning/builder")
    goal = _stage(page, "goal")
    goal.locator(f"input[value='{race}']").check()
    for method in ("pyramidal", "polarised", "8020"):
        assert goal.locator(f"input[name='plan-method'][value='{method}']").is_enabled()
    goal.locator("button[type=submit]").click()
    _through_the_wizard(page)
    _stage(page, "make").locator("[data-make]").click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.locator(".plan-preview-template").wait_for()
    _clean(page, "form-15k-preview")
    preview.get_by_role("button", name="Zet in kalender").click()
    _stage(page, "done")
    assert _made_by(runtime) == "template"


def test_the_form_works_without_the_season_chart(runtime, portal):
    """The chart does not load: the plan is made all the same, and its place says so."""
    page = portal(before=lambda p: p.route("**/season_chart.js*", lambda route: route.abort()))
    goal = _stage(page, "goal")
    goal.locator("input[value='pyramidal']").check()
    goal.locator("button[type=submit]").click()
    _through_the_wizard(page)
    _stage(page, "make").locator("[data-make]").click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.wait_for()
    assert not preview.locator("[data-season-chart]").is_visible()
    preview.get_by_role("button", name="Zet in kalender").click()
    done = _stage(page, "done")
    done.locator("[data-season-retry]").wait_for()
    assert _made_by(runtime) == "template"
    page.unroute("**/season_chart.js*")
    done.locator("[data-season-retry]").click()
    done.locator("[data-sc-plot]").wait_for()
    done.locator("[data-undo]").click()
    _stage(page, "make")


def test_a_goal_without_a_template_is_grey_and_a_season_it_cannot_hold_says_so(
    runtime, portal, season
):
    day = today_in(runtime.settings.timezone) + timedelta(weeks=34)
    late = add_race(runtime.engine, "Made-up Ultra", day, sport="run", distance_m=80000)
    first = today_in(runtime.settings.timezone) + timedelta(weeks=12)
    add_race(runtime.engine, "Made-up First", first, "A", sport="run", distance_m=10000)
    page = portal()
    goal = _stage(page, "goal")
    assert goal.locator(f"input[value='{late}']").is_disabled()
    goal.locator(f"input[value='{season['half']}']").check()
    goal.get_by_text("een andere wedstrijd vóór je hoofdwedstrijd").wait_for()
    assert "nog geen schemasjabloon" in goal.inner_text()
    _clean(page, "form-0-grey")
    goal.locator("button[type=submit]").click()
    _through_the_wizard(page)
    _stage(page, "make").locator("[data-make]").click()
    blocked = _stage(page, "blocked")
    assert page.evaluate("document.activeElement.tagName") == "H2"
    assert "een andere wedstrijd vóór je hoofdwedstrijd" in blocked.inner_text()
    _clean(page, "form-13-blocked")
    assert plan_model.current_plan_id(runtime.engine) is None
    # Knowingly the former way: the preview comes, and nothing says it follows the answers.
    blocked.locator("[data-former]").click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.locator("[data-preview-apply]").wait_for()
    assert "Waar je begint" not in preview.inner_text()
    hours = preview.locator("[data-sc-metric=hours]")
    assert hours.get_attribute("aria-pressed") == "true"
    preview.get_by_role("button", name="Terug").click()
    blocked.locator("[data-leave]").click()
    preview.locator(".plan-preview-template").wait_for()
    assert "uit je schema weggelaten" in preview.inner_text()
    _clean(page, "form-14-left-out")
    preview.get_by_role("button", name="Zet in kalender").click()
    _stage(page, "done")
    assert _made_by(runtime) == "template"


@pytest.mark.parametrize("width", [375, 1280])
def test_a_ride_asks_its_kind_and_too_few_hours_are_changed_on_the_spot(
    runtime, portal, season, width
):
    today = today_in(runtime.settings.timezone)
    day = today + timedelta(days=6 - today.weekday(), weeks=20)
    with runtime.engine.begin() as conn:
        conn.execute(calendar_item.delete().where(calendar_item.c.id == season["half"]))
    ride = add_race(runtime.engine, "Made-up Hills", day, sport="ride", distance_m=100 * 1000)
    page = portal(width)
    goal = _stage(page, "goal")
    goal.locator(f"input[value='{ride}']").check()
    first = goal.locator("input[name=plan-kind]:checked")
    assert first.get_attribute("value") == "road_race"
    first.focus()
    page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement.value") == "gran_fondo"
    assert goal.locator("input[name=plan-method]:checked").count() == 1
    _clean(page, "form-15-kind")
    goal.locator("button[type=submit]").click()
    _through_the_wizard(page, hours="5")
    _stage(page, "make").locator("[data-make]").click()
    blocked = _stage(page, "blocked")
    assert page.evaluate("document.activeElement.tagName") == "H2"
    assert "Je gaf hoogstens 5 uur op." in blocked.inner_text()
    _clean(page, "form-16-hours")
    assert plan_model.current_plan_id(runtime.engine) is None
    blocked.locator("[data-hours]").click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.locator(".plan-preview-template").wait_for()
    _clean(page, "form-17-ride")
    preview.get_by_role("button", name="Zet in kalender").click()
    _stage(page, "done")
    stored = plan_builder.chosen_settings(runtime.settings.data_dir)
    assert stored["distance"] == "gran_fondo" and stored["hours_max"] > 5
    assert _made_by(runtime) == "template"


@pytest.mark.parametrize("width", [375, 1280])
def test_a_ride_that_is_too_soon_can_be_one_of_another_kind(runtime, portal, season, width):
    today = today_in(runtime.settings.timezone)
    day = today + timedelta(days=6 - today.weekday(), weeks=8)
    with runtime.engine.begin() as conn:
        conn.execute(calendar_item.delete().where(calendar_item.c.id == season["half"]))
    add_race(runtime.engine, "Made-up Hills", day, sport="ride", distance_m=160 * 1000)
    page = portal(width)
    _stage(page, "goal").locator("input[name=plan-method][value=coggan]").check()
    _to_the_plan(page)
    other = _stage(page, "short").locator("[data-other-kind]")
    _clean(page, "form-18-other-kind")
    other.click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.locator(".plan-preview-template").wait_for()
    preview.get_by_role("button", name="Zet in kalender").click()
    _stage(page, "done")
    stored = plan_builder.chosen_settings(runtime.settings.data_dir)
    assert stored["distance"] in ("time_trial", "road_race")
    assert _made_by(runtime) == "template"


def _too_soon(rt, season, weeks: int = 6) -> None:
    """The half marathon is so many weeks away: not enough time for who starts with care."""
    today = today_in(rt.settings.timezone)
    day = today + timedelta(days=6 - today.weekday(), weeks=weeks)
    with rt.engine.begin() as conn:
        conn.execute(
            calendar_item.update().where(calendar_item.c.id == season["half"]).values(date=day)
        )


def _to_the_plan(page) -> None:
    _stage(page, "goal").locator("button[type=submit]").click()
    _through_the_wizard(page)
    _stage(page, "make").locator("[data-make]").click()


@pytest.mark.parametrize("width", [375, 1280])
def test_without_enough_time_the_athlete_chooses_what_happens(runtime, portal, season, width):
    _too_soon(runtime, season)
    page = portal(width)
    _to_the_plan(page)
    short = _stage(page, "short")
    assert page.evaluate("document.activeElement.tagName") == "H2"
    assert "te weinig tijd voor dit doel" in short.inner_text()
    _clean(page, "form-10-short")
    assert plan_model.current_plan_id(runtime.engine) is None
    short.locator("[data-anyway]").click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.locator(".notice[data-outlook=not_enough]").wait_for()
    assert "Dit schema haalt je doel niet." in preview.inner_text()
    _clean(page, "form-11-anyway")
    assert plan_model.current_plan_id(runtime.engine) is None
    # Back is back at the choice.
    preview.get_by_role("button", name="Terug").click()
    short.locator("[data-anyway]").click()
    preview.get_by_role("button", name="Zet in kalender").click()
    done = _stage(page, "done")
    done.locator(".sc-short").wait_for()
    assert "haalt je doel niet" in done.locator(".sc-short").inner_text()
    _clean(page, "form-12-short-done")
    assert "short_of_goal" not in plan_builder.chosen_settings(runtime.settings.data_dir)


def test_a_later_race_or_a_shorter_one_is_changed_by_the_athlete(runtime, portal, season):
    _too_soon(runtime, season)
    page = portal()
    _to_the_plan(page)
    _stage(page, "short").locator("[data-later]").click()
    sheet = page.locator("dialog.item-sheet[open]")
    sheet.wait_for()
    filled = sheet.locator("input[name=date]").input_value()
    with runtime.engine.connect() as conn:
        dates = select(calendar_item.c.date).where(calendar_item.c.id == season["half"])
        assert str(conn.execute(dates).scalar()) < filled  # shown, not stored
    _clean(page, "form-10-later")
    sheet.locator("button[type=submit]").click()
    # Saved: the plan for the race on its new day, with the same answers.
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.locator(".plan-preview-template").wait_for()
    assert not preview.locator("[data-outlook=not_enough]").count()
    with runtime.engine.connect() as conn:
        assert str(conn.execute(dates).scalar()) == filled
    assert plan_model.current_plan_id(runtime.engine) is None


def test_who_cannot_run_yet_goes_to_the_first_steps_with_the_answers_kept(runtime, portal, season):
    _too_soon(runtime, season)
    page = portal()
    _stage(page, "goal").locator("button[type=submit]").click()
    _stage(page, "wizard")
    for part in ("h", "m"):
        page.locator(f"[data-part={part}]").first.fill("0")
    page.locator("[data-wizard] button[type=submit]").click()
    _through_the_wizard(page, days=(1, 3, 6))
    _stage(page, "make").locator("[data-make]").click()
    _stage(page, "short").locator("[data-first-steps]").click()
    ready = page.locator("[data-ready-plan] form")
    ready.locator("input[name='ready-plan'][value='run-start']:checked").wait_for()
    days = ready.locator("input[name=days]:checked").evaluate_all(
        "(all) => all.map((e) => e.value)"
    )
    assert days == ["1", "3", "6"]
    assert page.locator("input[value='ready:run-start']").is_checked()
    _clean(page, "form-10-first-steps")
    # Back to the race: the answers are still there.
    page.locator(f"input[name='plan-goal'][value='{season['half']}']").check()
    _stage(page, "goal").locator("button[type=submit]").click()
    _stage(page, "wizard")
    assert page.locator("[data-step]").get_attribute("data-step") == "summary"


def test_going_back_from_the_preview_stores_nothing_and_a_double_click_asks_once(portal, runtime):
    page = portal()
    asked = _sent(page, "/functions/plan/settings")
    _stage(page, "goal").locator("button[type=submit]").dblclick()
    _through_the_wizard(page)
    _stage(page, "make").locator("[data-make]").dblclick()
    page.get_by_role("button", name="Terug", exact=True).click()
    assert len(asked) == 1
    assert plan_model.current_plan_id(runtime.engine) is None
    assert _stage(page, "make").is_visible()


def test_a_plan_under_way_says_that_answers_change_nothing(runtime, portal, season):
    chosen = _under_way(runtime, season)
    page = portal()
    asked = _sent(page, "/functions/plan/settings")
    _stage(page, "goal").locator("button[type=submit]").click()
    _through_the_wizard(page)
    make = _stage(page, "make")
    assert "veranderen er niets aan, tenzij je opnieuw begint" in make.inner_text()
    # Nothing is chosen beforehand; without a choice nothing is worked out.
    assert make.locator("input[name='run']:checked").count() == 0
    make.locator("[data-make]").click()
    make.locator("[data-error]:not(:empty)").wait_for()
    assert page.evaluate("document.activeElement.name") == "run" and not asked
    _clean(page, "form-6-under-way")
    make.locator("input[value='again']").check()
    make.locator("[data-make]").click()
    page.locator("dialog.plan-preview-dialog[open] .plan-preview-template").wait_for()
    assert "in de plaats van je schema" in page.locator("dialog[open]").inner_text()
    _clean(page, "form-7-again")
    page.get_by_role("button", name="Terug", exact=True).click()
    make.locator("input[value='on']").check()
    make.locator("[data-make]").click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.wait_for()
    # Nothing would change, so nothing is offered but the way back.
    assert preview.locator("[data-preview-apply]").is_hidden()
    assert "Zet in kalender" not in preview.inner_text()
    _clean(page, "form-7-nothing-changes")
    again, on = (a["answers"].get("details", {}).get("settings", {}) for a in asked)
    assert again["starting_point"]["again"] and "starting_point" not in on
    now = plan_builder.chosen_settings(runtime.settings.data_dir)
    assert now["starting_point"] == chosen["starting_point"]


def test_going_on_with_a_plan_says_so_and_its_undo_takes_the_settings_back(runtime, portal, season):
    _under_way(runtime, season)
    before = plan_builder.chosen_settings(runtime.settings.data_dir)
    page = portal()
    _stage(page, "goal").locator("button[type=submit]").click()
    _through_the_wizard(page, hours="5", days=(0, 2, 4, 6))
    make = _stage(page, "make")
    make.locator("input[value='on']").check()
    make.locator("[data-make]").click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.wait_for()
    _clean(page, "form-7-go-on")
    preview.get_by_role("button", name="Zet in kalender").click()
    done = _stage(page, "done")
    assert "hetzelfde schema" in done.inner_text() and "Het begint op" not in done.inner_text()
    done.locator("[data-sc-plot]").wait_for()
    # The dialog's entry leaves the history a moment later; the page stays at its heading.
    page.wait_for_function("() => !history.state?.vibesynergyDialog")
    page.wait_for_timeout(300)
    assert page.evaluate("[scrollY, history.scrollRestoration]") == [0, "auto"]
    _clean(page, "form-7-gone-on")
    assert plan_builder.chosen_settings(runtime.settings.data_dir)["hours_max"] == 5
    done.locator("[data-undo]").click()
    page.get_by_text("Ongedaan gemaakt. Je kalender is zoals hij was.").wait_for()
    assert plan_builder.chosen_settings(runtime.settings.data_dir) == before


def test_a_day_changed_in_another_window_stays(runtime, portal, season):
    chosen = _under_way(runtime, season)
    page = portal()
    _stage(page, "goal").locator("button[type=submit]").click()
    _stage(page, "wizard")
    other = {"long_ride_days": [2], "swim_days": [1]}
    prefs.save(runtime.settings.data_dir, {"plan_builder": {**chosen, "preferences": other}})
    asked = _sent(page, "/plan/preview")
    _through_the_wizard(page, long="5")
    make = _stage(page, "make")
    make.locator("input[value='on']").check()
    make.locator("[data-make]").click()
    page.locator("dialog.plan-preview-dialog[open]").wait_for()
    settings = asked[0]["edits"][0]["settings"]
    assert settings["preferences"] == {**other, "long_run_days": [5]}


def test_a_reload_loses_nothing(portal):
    page = portal()
    _stage(page, "goal").locator("button[type=submit]").click()
    _stage(page, "wizard")
    page.locator("[data-part=h]").first.press_sequentially("3")  # and nothing after it
    page.reload()
    page.locator("[data-plan-form] [data-unsaved-restore] button").first.click()
    _stage(page, "wizard")
    assert page.locator("[data-part=h]").first.input_value() == "3"


def test_both_forms_of_the_page_keep_their_own_input(portal):
    """The form with every choice stands below this one: a reload keeps the input of each."""
    page = portal()
    text = former_plan_form(page).locator("[data-fn-text]")
    text.fill("No pool on Fridays")
    _stage(page, "goal").locator("button[type=submit]").click()
    _stage(page, "wizard")
    page.locator("[data-part=h]").first.press_sequentially("3")
    page.reload()
    page.locator("[data-plan-form] [data-unsaved-yes]").click()
    _stage(page, "wizard")
    assert page.locator("[data-part=h]").first.input_value() == "3"
    former_plan_form(page).locator("[data-unsaved-yes]").click()
    assert text.input_value() == "No pool on Fridays"


def test_the_open_group_of_the_form_below_comes_back_without_the_server(portal):
    """The form below arrives after the page is put back, and what you opened last may not have
    reached the server when the browser drops the page."""

    def unsent(route):
        return route.abort() if route.request.method == "POST" else route.continue_()

    page = portal(before=lambda page: page.route("**/api/open-parts*", unsent))
    former_plan_form(page)
    open_plan_group(page, "time")
    page.reload()
    page.wait_for_function("() => document.querySelector(\"[data-fn-group='time']\")?.open")
    assert page.locator("[data-fn-group][open]").count() == 1


def test_a_failed_request_is_said_and_can_be_done_again(portal):
    broken = {"form": True, "answers": True}

    def fail(name: str):
        def answer(route):
            if broken[name]:
                return route.fulfill(status=500, json={"detail": "Internal Server Error"})
            return route.continue_()

        return answer

    def before(page):
        page.route("**/api/plan/form*", fail("form"))
        page.route("**/api/plan/start-answers*", fail("answers"))

    page = portal(before=before)
    again = page.locator("[data-plan-form] [data-again]")
    again.wait_for()
    broken["form"] = False
    again.click()
    goal = _stage(page, "goal")
    goal.locator("button[type=submit]").click()
    goal.locator("[data-error]:not(:empty)").wait_for()
    broken["answers"] = False
    goal.locator("button[type=submit]").click()
    _stage(page, "wizard")


def test_the_plans_without_a_race_are_a_goal_too(portal):
    page = portal()
    goal = _stage(page, "goal")
    goal.locator("input[value='ready:run-start']").check()
    ready = page.locator("[data-plan-form] [data-ready-plan]")
    ready.locator("input[name='ready-plan']").wait_for()
    assert goal.locator("[data-next]").is_hidden()
    assert ready.locator("input[name='ready-plan']").count() == 1
    assert ready.locator("input[value='run-start']").is_checked()  # from a start date
    _clean(page, "form-8-without-a-race")


def _with_a_coach(rt) -> tuple[list[dict[str, Any]], Any]:
    """An AI coach that is on; the messages the page sends it, and what catches them."""
    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    sent: list[dict[str, Any]] = []

    def before(page):
        def answer(route):
            sent.append(route.request.post_data_json)
            route.fulfill(status=503, json={"detail": "synthetic"})

        page.route(
            "**/api/chat/messages*",
            lambda r: answer(r) if r.request.method == "POST" else r.continue_(),
        )

    return sent, before


def test_the_ai_coach_gets_no_request_before_the_athlete_knows_the_time(runtime, portal, season):
    _too_soon(runtime, season)
    # A race after it does not stand in the way of the coach, and does not hide the question.
    later = today_in(runtime.settings.timezone) + timedelta(weeks=12)
    add_race(runtime.engine, "Made-up Later", later, "C", sport="run", distance_m=10 * 1000)
    sent, before = _with_a_coach(runtime)
    page = portal(before=before)
    goal = _stage(page, "goal")
    goal.locator(f"input[value='{season['half']}']").check()
    goal.locator("button[type=submit]").click()
    _through_the_wizard(page)
    make = _stage(page, "make")
    make.locator("input[value='coach']").check()
    make.locator("[data-make]").click()
    short = _stage(page, "short")
    assert not sent
    short.locator("[data-anyway]").click()
    page.wait_for_timeout(2500)
    (message,) = sent
    settings = message["form"]["answers"]["details"]["settings"]
    assert settings["short_of_goal"].startswith("run:half:") and settings["builder"] == "template"
    assert plan_model.current_plan_id(runtime.engine) is None


def test_with_an_ai_coach_the_answers_go_along(runtime, portal, season):
    sent, before = _with_a_coach(runtime)
    page = portal(before=before)
    _stage(page, "goal").locator("button[type=submit]").click()
    _through_the_wizard(page)
    make = _stage(page, "make")
    make.locator("input[value='coach']").check()
    make.locator("textarea").fill("Made-up wish")
    _clean(page, "form-9-coach")
    make.locator("[data-make]").click()
    page.wait_for_timeout(5000)
    (message,) = sent
    answers = message["form"]["answers"]
    assert answers["goal"] == season["half"] and answers["request"] == "Made-up wish"
    assert answers["details"]["settings"]["builder"] == "template"


def test_switched_off_the_page_is_as_it_was(portal, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")
    page = portal()
    page.locator("details[data-ready]").wait_for()
    page.locator("[data-plan-request] [data-fn-group], [data-plan-request] form").first.wait_for()
    assert page.locator("[data-plan-form], [data-all-settings]").count() == 0


# Without a race (#1226) -----------------------------------------------------------------------


@pytest.mark.parametrize("width", [375, 1280])
def test_a_plan_without_a_race_goes_from_the_form_to_the_calendar_and_back(runtime, portal, width):
    page = portal(width)
    goal = _stage(page, "goal")
    # The race is chosen first; who has none says what the plan is for, and the sport.
    goal.locator("input[value='block:fit']").check()
    goal.locator("input[name='plan-kind'][value='swim']").check()
    assert goal.locator("input[name='plan-method']:checked").input_value() == "stayfit"
    goal.locator("input[name='plan-kind'][value='run']").check()
    assert goal.locator("input[name='plan-method']:checked").input_value() == "stayfit"
    goal.locator("details[name='plan-methods'] summary").click()
    assert "ergens naartoe te werken" in goal.inner_text()
    goal.locator("details[name='plan-methods'] summary").click()
    _clean(page, "block-1-goal")
    goal.locator("button[type=submit]").click()
    _through_the_wizard(page)
    make = _stage(page, "make")
    assert "tot en met" in make.inner_text()
    make.locator("[data-make]").click()
    preview = page.locator("dialog.plan-preview-dialog[open]")
    preview.wait_for()
    text = preview.inner_text()
    assert "Je blok" in text and "Er volgt niets vanzelf" in text
    assert "Je doel" not in text and "wedstrijd" not in text
    _clean(page, "block-2-preview")
    preview.get_by_role("button", name="Zet in kalender").click()
    done = _stage(page, "done")
    assert _made_by(runtime) == "template"
    assert "Het blok eindigt op" in done.inner_text()
    done.locator("[data-season-chart]:has([data-sc-plot])").wait_for()
    assert "Je blok eindigt" in done.locator(".sc-legend").last.inner_text()
    _clean(page, "block-3-done")
    end = plan_blocks.last_day_of(runtime.engine, plan_model.current_plan_id(runtime.engine))
    origin = page.url.split("#")[0]
    page.goto(f"{origin}#/schedule?view=week&date={end}")
    page.locator(".wv-item", has_text="Je blok eindigt").first.wait_for()
    _clean(page, "block-4-last-week")
    page.goto(f"{origin}#/schedule?view=month&date={end}")
    page.locator(f"[data-day='{end}']").first.wait_for()
    _clean(page, "block-5-last-month")


def _ended(rt) -> date:
    """A block to stay fit that ended last Sunday, without an answer yet."""
    today = today_in(rt.settings.timezone)
    until = today - timedelta(days=today.weekday() + 1)
    first = until - timedelta(weeks=12, days=-1)
    chosen = {
        "goal": {"none": True, "block": "fit", "until": until.isoformat()},
        "sport": "run",
        "method": "stayfit",
        "hours_max": 6,
        "builder": "template",
    }
    prefs.save(rt.settings.data_dir, {"plan_builder": chosen})
    began = first - timedelta(days=3)
    plan_model.create_plan(
        rt.engine, name="Season", start=began, end=until, reason="a block", author="athlete"
    )
    plan_builder.apply(rt.engine, rt.settings.data_dir, began, reason="built", author="athlete")
    with rt.engine.begin() as conn:  # no race: what comes next is a block
        conn.execute(calendar_item.delete())
    plan_next_block.sync(rt.engine, rt.settings.data_dir, today)
    return until


@pytest.mark.parametrize("width", [375, 1280])
def test_the_next_block_is_one_decision_and_can_be_looked_at_first(runtime, portal, width):
    until = _ended(runtime)
    page = portal(width)
    offer = _stage(page, "goal").locator("[data-offer]")
    assert "Je blok eindigde op" in offer.inner_text()
    _clean(page, "next-1-form")
    origin = page.url.split("#")[0]
    page.goto(f"{origin}#/inbox")
    row = page.locator("[data-plan-proposal]")
    row.wait_for()
    assert row.count() == 1 and "AI-coach" not in row.inner_text()
    _clean(page, "next-2-inbox")
    row.get_by_role("link", name="Eerst mijn antwoorden aanpassen").click()
    _stage(page, "wizard")
    _clean(page, "next-3-wizard")
    _through_the_wizard(page)
    assert "Fit blijven: hardlopen" in _stage(page, "make").inner_text()
    page.goto(f"{origin}#/inbox")
    row.wait_for()
    row.locator("[data-proposal-approve]").dblclick()
    row.wait_for(state="detached")
    plan_id = plan_model.current_plan_id(runtime.engine)
    assert plan_blocks.last_day_of(runtime.engine, plan_id) > until
    revisions = plan_revision.latest(runtime.engine, 10)
    assert len(revisions) == 2  # the block that ended, and the next: one change
