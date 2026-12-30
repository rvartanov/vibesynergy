"""Quick add (+ in the header): one text line for the AI coach, then the plain ways: a
measurement (weight, blood pressure), the morning check-in and the four calendar types as
buttons (training, note, race or event, activity). Every type is created at 375 px with its
explicit Save; what was saved says so with Undo. Axe clean, no sideways scroll. The line itself
is tested in test_quick_add_say_browser.py. A throwaway portal with synthetic data."""

import json
from datetime import timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from sqlalchemy import select

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import release_news
from vibesynergy.store.schema import activity_unified, calendar_item, daily_unified

pytestmark = pytest.mark.integration

DIALOG = "dialog.quick-dialog[open]"


def _clean(page, width: int = 375) -> None:
    layout_settled(page, width)
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _items(runtime) -> list[dict]:
    with runtime.engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(calendar_item)).mappings()]


def _daily(runtime, metric: str):
    with runtime.engine.connect() as conn:
        return conn.execute(
            select(daily_unified.c.value).where(daily_unified.c.metric == metric)
        ).scalar()


@pytest.fixture
def session(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    release_news.news(runtime.engine)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/schedule?view=month")
        page.locator(".quick-add").wait_for()
        yield page, errors, today_in(runtime.settings.timezone)
        assert not errors, errors
        browser.close()


def _open_menu(page):
    page.locator(".quick-add").click()
    dialog = page.locator(DIALOG)
    dialog.wait_for()
    dialog.locator(".quick-menu").wait_for()
    dialog.locator("textarea").wait_for()
    return dialog


def _choose(dialog, name: str) -> None:
    dialog.get_by_role("button", name=name).click()


def test_menu_is_short_and_accessible(session) -> None:
    page, _, _ = session
    dialog = _open_menu(page)
    assert dialog.locator("textarea").count() == 1
    assert dialog.get_by_role("button", name="Send", exact=True).count() == 1
    names = dialog.locator(".quick-choice-t").all_inner_texts()
    assert names == ["Measurement", "Morning check-in"]
    types = dialog.locator(".quick-types button").all_inner_texts()
    assert types == ["Training", "Note", "Race or event", "Activity"]
    assert not dialog.get_by_text("Tell your AI coach").count()
    _clean(page)
    page.keyboard.press("Escape")
    page.wait_for_selector(DIALOG, state="detached")


@pytest.mark.parametrize(
    ("type_name", "kind", "title"),
    [
        ("Training", "workout", "Easy run"),
        ("Note", "other", "Physio"),
        ("Race or event", "race", "Park 10k"),
    ],
)
def test_create_calendar_item_types(session, runtime, type_name, kind, title) -> None:
    page, _, today = session
    day = today + timedelta(days=3)
    page.goto(f"{page.url.split('#')[0]}#/schedule?view=month&date={day.isoformat()}")
    dialog = _open_menu(page)
    _choose(dialog, type_name)
    sheet = page.locator("dialog.item-sheet[open]")
    sheet.wait_for()
    assert not sheet.locator(".item-seg").count()  # the type was chosen in the menu
    assert sheet.locator("input[name=date]").input_value() == day.isoformat()
    sheet.locator("input[name=name]").fill(title)
    _clean(page)
    sheet.get_by_role("button", name="Save", exact=True).click()
    page.locator("[data-item-notice]", has_text=title).locator("[data-item-undo]").wait_for()
    (row,) = [r for r in _items(runtime) if r["name"] == title]
    assert row["kind"] == kind and row["date"] == day and row["origin"] == "own"
    assert not page.locator(DIALOG).count()


def test_create_activity(session, runtime) -> None:
    page, _, today = session
    dialog = _open_menu(page)
    _choose(dialog, "Activity")
    dialog.get_by_label("Title").fill("Lunch run")
    dialog.get_by_label("Minutes").fill("40")
    dialog.get_by_label("Distance (optional) (km)").fill("7,5")
    # The date starts on the day picked in the calendar: today here.
    assert dialog.locator("input[name=date]").input_value() == today.isoformat()
    _clean(page)
    # Nothing is saved before Save is pressed.
    with runtime.engine.connect() as conn:
        assert conn.execute(select(activity_unified)).first() is None
    dialog.get_by_role("button", name="Save", exact=True).click()
    dialog.locator("[data-quick-undo]").wait_for()
    # Save is off until something changes, so the same activity is not stored twice.
    save = dialog.get_by_role("button", name="Save", exact=True)
    assert save.is_disabled()
    page.evaluate("document.querySelector('dialog[open] form').requestSubmit()")
    dialog.get_by_label("Minutes").fill("41")
    assert save.is_enabled()
    dialog.get_by_label("Minutes").fill("40")
    assert save.is_disabled()
    with runtime.engine.connect() as conn:
        row = conn.execute(select(activity_unified)).mappings().one()
    assert (row["name"], row["elapsed_s"], row["distance_m"]) == ("Lunch run", 2400.0, 7500.0)
    dialog.locator("[data-quick-undo]").click()
    dialog.get_by_text("Removed again.").wait_for()
    with runtime.engine.connect() as conn:
        assert conn.execute(select(activity_unified)).first() is None


def test_measurements(session, runtime) -> None:
    page, _, _ = session
    dialog = _open_menu(page)
    _choose(dialog, "Measurement")
    dialog.get_by_label("Weight (kg)").fill("81,4")
    _clean(page)
    dialog.get_by_role("button", name="Save", exact=True).click()
    dialog.get_by_text("Saved: 81,4 kg.").or_(dialog.get_by_text("Saved: 81.4 kg.")).wait_for()
    assert _daily(runtime, "body.weight") == 81.4
    dialog.get_by_role("radio", name="Blood pressure").check(force=True)
    dialog.get_by_label("Upper pressure (systolic)").fill("122")
    dialog.get_by_label("Lower pressure (diastolic)").fill("78")
    _clean(page)
    dialog.get_by_role("button", name="Save", exact=True).click()
    dialog.get_by_text("Saved: 122/78 mmHg.").wait_for()
    assert _daily(runtime, "bp.systolic") == 122
    dialog.locator("[data-quick-undo]").click()
    dialog.get_by_text("Removed again.").wait_for()
    assert _daily(runtime, "bp.systolic") is None
    # A wrong entry says what is missing and saves nothing.
    dialog.get_by_label("Upper pressure (systolic)").fill("")
    dialog.get_by_role("button", name="Save", exact=True).click()
    dialog.get_by_text("Fill in both pressures.").wait_for()


def test_check_in_and_back_to_the_menu(session) -> None:
    page, _, _ = session
    dialog = _open_menu(page)
    _choose(dialog, "Morning check-in")
    dialog.locator(".ql-dot").first.wait_for()
    assert not dialog.get_by_role("button", name="+ Note").count()  # no note, pain or niggle here
    assert dialog.locator(".ql-q").count() == 5
    _clean(page)
    dialog.locator(".ql-dot[data-field=mood][data-value='4']").click()
    dialog.get_by_text("Saved.").wait_for()
    dialog.get_by_role("button", name="Back to the menu").click()
    dialog.locator("textarea").wait_for()


def test_a_checkin_answer_shows_at_once_and_a_failed_save_says_so(session) -> None:
    page, _errors, _today = session
    held: list = []
    page.route("**/api/diary/checkin*", lambda route: held.append(route))
    page.goto(page.url.split("#")[0] + "#/dashboard")
    card = page.locator("[data-dash-checkin]")
    sleep, mood = (
        card.locator(f".ql-dot[data-field={f}][data-value='4']") for f in ("sleep_quality", "mood")
    )
    pressed = "(el) => el.getAttribute('aria-pressed')"
    # The server has not answered yet: both answers show, and the first reply keeps the second.
    sleep.click()
    assert sleep.evaluate(pressed) == "true"
    mood.click()
    assert mood.evaluate(pressed) == "true"
    page.wait_for_timeout(100)
    held[0].continue_()
    page.wait_for_timeout(300)
    assert mood.evaluate(pressed) == "true"
    held[1].continue_()
    card.get_by_text("Saved.").wait_for()
    assert [sleep.evaluate(pressed), mood.evaluate(pressed)] == ["true", "true"]
    # A save that fails goes back to the answer before it, with the reason.
    other = card.locator(".ql-dot[data-field=mood][data-value='2']")
    other.click()
    page.wait_for_timeout(100)
    held[2].fulfill(status=500, json={"error": "The diary is busy"})
    card.get_by_text("The diary is busy").wait_for()
    assert [mood.evaluate(pressed), other.evaluate(pressed)] == ["true", "false"]
    _clean(page)


def _focused(page, what: str) -> None:
    page.wait_for_function("(what) => document.activeElement?.matches(what)", arg=what)


def test_the_focus_stays_in_quick_add_after_save(session) -> None:
    """Save is switched off while it sends, which drops the focus: with the keyboard you would
    be back at the start of the page. It goes to Undo, to the field that was refused, and to
    Save once Undo is used."""
    page, _, _ = session
    dialog = _open_menu(page)
    _choose(dialog, "Measurement")
    dialog.get_by_label("Weight (kg)").fill("81")
    dialog.get_by_role("button", name="Save", exact=True).focus()
    page.keyboard.press("Enter")
    _focused(page, "[data-quick-undo]")
    page.keyboard.press("Enter")
    dialog.get_by_text("Removed again.").wait_for()
    _focused(page, f"{DIALOG} [type=submit]")
    dialog.get_by_label("Weight (kg)").fill("900")
    dialog.get_by_role("button", name="Save", exact=True).focus()
    page.keyboard.press("Enter")
    dialog.get_by_text("Weight: give a number from 20 to 400 kg.").wait_for()
    _focused(page, "input[name=kg]")


def test_two_quick_presses_store_one_item(session, runtime) -> None:
    page, _, _ = session
    dialog = _open_menu(page)
    _choose(dialog, "Activity")
    dialog.get_by_label("Minutes").fill("40")
    page.evaluate(
        "() => { const f = document.querySelector('dialog[open] form');"
        " f.requestSubmit(); f.requestSubmit(); }"
    )
    dialog.locator("[data-quick-undo]").wait_for()
    with runtime.engine.connect() as conn:
        assert len(conn.execute(select(activity_unified)).all()) == 1


def _back(page) -> None:
    page.evaluate("history.back()")


def _at(page, route: str) -> None:
    page.wait_for_function(
        "(route) => location.hash === route && !document.querySelector('dialog[open]')", arg=route
    )


def test_back_closes_the_dialog_and_keeps_what_was_typed(session) -> None:
    """Back is for the open dialog first (#1177), then for the page again."""
    page, _, _ = session
    page.evaluate("location.hash = '#/diary'")
    page.locator("#view[data-rendered-route='#/diary']").wait_for()
    _open_menu(page)
    _back(page)
    _at(page, "#/diary")

    # With the notice that the login ran out in it: the notice moves back to the page.
    dialog = _open_menu(page)
    page.evaluate("window.dispatchEvent(new CustomEvent('vibesynergy-login-expired'))")
    dialog.locator(".login-notice").wait_for()
    _back(page)
    _at(page, "#/diary")
    page.locator("header.top + .login-notice").wait_for()

    # Unsaved input: it stays and asks, however often you go back.
    dialog = _open_menu(page)
    _choose(dialog, "Measurement")
    dialog.locator("[name=kg]").fill("71")
    for _ in range(2):
        _back(page)
        dialog.locator("[data-back-ask]").wait_for()
        page.wait_for_function("() => history.state?.vibesynergyDialog")
        assert dialog.locator("[name=kg]").input_value() == "71"
    _clean(page)
    dialog.get_by_role("button", name="Keep editing").click()
    assert dialog.locator("[data-back-ask]").count() == 0
    _back(page)
    dialog.get_by_role("button", name="Close without saving").click()
    _at(page, "#/diary")

    # One dialog after another: the calendar sheet asks in its own way.
    dialog = _open_menu(page)
    dialog.get_by_role("button", name="Note", exact=True).click()
    sheet = page.locator("dialog.item-sheet[open]")
    sheet.locator("[name=name]").fill("A made-up note")
    page.wait_for_timeout(400)
    _back(page)
    sheet.locator("[data-item-leave]").wait_for(state="visible")
    assert sheet.locator("[name=name]").input_value() == "A made-up note"
    sheet.locator("[data-item-leave-yes]").click()
    _at(page, "#/diary")

    # Closed by hand leaves no empty step: the next Back is the page's.
    page.wait_for_function("() => !history.state?.vibesynergyDialog")
    _back(page)
    page.wait_for_function("() => location.hash.startsWith('#/schedule')")
