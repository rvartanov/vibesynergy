"""The login runs out while a dialog or the "Check and save" card is open (#1177): after logging
in again the page offers back what was typed, and it is gone once saved or cancelled. It stands
in this tab's storage under the athlete's own key only, not in the address, and another athlete
who signs in on the tab does not get it. A throwaway portal with synthetic data, at phone width.
"""

import json
import re
from dataclasses import replace
from datetime import date, timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from sqlalchemy import select
from test_login_a11y import EMAIL, GOOD, _sign_in
from test_sleep_check import _daily
from test_strength_load import BACK, _session

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth, plan_model, routes
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import plan_session

pytestmark = [pytest.mark.integration, pytest.mark.auth]

OFFER = "[data-unsaved-yes]"
CARD = "[data-say-card]"
SHEET = "dialog.item-sheet[open]"
DRAFTS = """() => Object.entries(sessionStorage)
  .filter(([key]) => key.startsWith('vs:draft:')).map(([, value]) => value).join()"""


@pytest.fixture
def signed_in(runtime):
    """(page, base, runtime, day of the planned run), signed in on Today."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    rt = Runtime.open(replace(runtime.settings, routing={"url": "https://brouter.example.test"}))
    account = auth.create_account(rt.engine, EMAIL)
    auth.set_password(rt.engine, account["id"], GOOD)
    today = today_in(rt.settings.timezone)
    _session(rt, "b1", date.today() - timedelta(days=9), [(BACK, 60.0, 5)], rpe=8)
    # Something measured, so Today has its tiles.
    _daily(rt, "hr.resting", {today - timedelta(days=n): 50.0 for n in range(3)}, unit="bpm")
    routes.add_start(rt.engine, name="Example start", latitude=50.0, longitude=5.0)
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=today - timedelta(days=2),
        end=today + timedelta(days=60),
        reason="new season",
        author="athlete",
    )
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=today,
        name="Synthetic run",
        sport="Run",
        description="Easy\n\n- 5km Z2 Pace",
        reason="r",
        author="athlete",
    )
    try:
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": 375, "height": 800}, locale="en-GB")
            context.add_init_script(axe_script())
            page = context.new_page()
            page.set_default_timeout(15000)
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(base + "/#/today")
            _sign_in(page)
            page.wait_for_url(base + "/#/today")
            yield page, base, rt, today
            assert errors == []
            browser.close()
    finally:
        rt.close()


def _log_in_again(page, *, typed: tuple[str, ...], athlete: str | None = None) -> None:
    """Through the notice's link. ``athlete``: who was signed in on this tab before."""
    page.locator(".login-notice a").click()
    page.wait_for_url(re.compile(r"/login\?next="))
    assert not any(text in page.url for text in typed)
    if athlete:
        page.evaluate("(id) => sessionStorage.setItem('vs:athlete', id)", athlete)
    _sign_in(page)
    page.wait_for_url(lambda url: "/login" not in url)


def _expire(page) -> None:
    page.context.clear_cookies()


def _open_card(page) -> None:
    page.locator("#say-text").fill("Synthetic stiff calf")
    page.get_by_role("button", name="Something hurts").click()
    page.locator(f"{CARD} [name=body_part]").select_option("calf")
    page.locator(f"{CARD} [name=pain]").select_option("3")
    page.locator(f"{CARD} [data-pattern] > summary").click()
    page.locator(f"{CARD} [name=provoking]").fill("synthetic stairs")


def test_the_check_and_save_card_comes_back_as_it_was(signed_in):
    page, _base, _rt, _today = signed_in
    _open_card(page)
    _expire(page)
    page.locator(f"{CARD} [type=submit]").click()
    _log_in_again(page, typed=("stiff", "stairs"))
    page.locator(OFFER).click()
    page.locator(CARD).wait_for()
    assert page.locator("#say-text").input_value() == "Synthetic stiff calf"
    pressed = page.locator(f"{CARD} [data-say-kind][aria-pressed=true]")
    assert pressed.get_attribute("data-say-kind") == "pain"
    assert page.locator(f"{CARD} [name=body_part]").input_value() == "calf"
    assert page.locator(f"{CARD} [name=pain]").input_value() == "3"
    assert page.locator(f"{CARD} [name=provoking]").input_value() == "synthetic stairs"
    assert page.locator(f"{CARD} [name=provoking]").is_visible()
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    # Saved: nothing is kept.
    page.locator(f"{CARD} [type=submit]").click()
    page.locator(CARD).wait_for(state="detached")
    assert "stiff" not in page.evaluate(DRAFTS) and "stairs" not in page.evaluate(DRAFTS)


def test_a_cancelled_card_is_gone_and_another_athlete_gets_nothing(signed_in):
    page, _base, _rt, _today = signed_in
    _open_card(page)
    page.locator("[data-say-cancel]").click()
    assert "stairs" not in page.evaluate(DRAFTS)
    _open_card(page)
    assert "stairs" in page.evaluate(DRAFTS)
    _expire(page)
    page.locator(f"{CARD} [type=submit]").click()
    _log_in_again(page, typed=("stiff", "stairs"), athlete="someone-else")
    page.locator("#say-text").wait_for()
    assert page.locator(OFFER).count() == 0
    assert "stiff" not in page.evaluate("() => JSON.stringify(sessionStorage)")
    assert "stairs" not in page.evaluate("() => JSON.stringify(sessionStorage)")


def test_the_starting_weight_sheet_comes_back(signed_in):
    page, base, _rt, _today = signed_in
    page.goto(base + "/#/zones")
    page.locator("details.sw-body > summary").click()
    page.locator(".sw-row", has_text="Back squat").click()
    sheet = page.locator("dialog.sw-sheet[open]")
    sheet.locator("#sw-weight").fill("62.5")
    sheet.locator("#sw-reps").fill("7")
    sheet.locator("[name=hard][value=medium]").check(force=True)
    _expire(page)
    sheet.locator("[type=submit]").click()
    _log_in_again(page, typed=("62.5",))
    page.locator(OFFER).click()
    sheet.wait_for()
    assert "Back squat" in sheet.locator("#sw-title").inner_text()
    assert sheet.locator("#sw-weight").input_value() == "62.5"
    assert sheet.locator("#sw-reps").input_value() == "7"
    assert sheet.locator("[name=hard][value=medium]").is_checked()
    sheet.locator("[type=submit]").click()
    sheet.wait_for(state="detached")
    row = page.locator(".sw-row", has_text="Back squat")
    row.wait_for()
    row.locator("[data-source=baseline]").wait_for()  # the row's own load follows from it
    assert "62.5" not in page.evaluate(DRAFTS) and page.locator(OFFER).count() == 0
    # Closed without saving: gone too.
    row.click()
    assert re.search(r"62[.,]5 kg . 7", sheet.locator(".sw-history").text_content())
    sheet.locator("#sw-weight").fill("71")
    assert "71" in page.evaluate(DRAFTS)
    sheet.locator("[data-sw-close]").click()
    assert page.evaluate(DRAFTS) == ""


@pytest.mark.parametrize("place", ["today", "calendar"])
def test_the_plan_item_sheet_comes_back_where_it_was_open(signed_in, place):
    page, base, rt, today = signed_in
    if place == "calendar":
        page.goto(f"{base}/#/schedule?view=week&list=1&date={today.isoformat()}")
    else:
        page.locator("[data-tile=ahead] > summary").click()
    opener = page.locator("#view [data-item-open^='plan:']:visible").first
    opener.click()
    sheet = page.locator(SHEET)
    later = (today + timedelta(days=4)).isoformat()
    sheet.locator("[name=date]").fill(later)
    sheet.locator("#route-wish").fill("synthetic flat loop")
    _expire(page)
    sheet.locator("[type=submit]").click()
    _log_in_again(page, typed=("synthetic", later))
    page.locator(OFFER).click()
    sheet.wait_for()
    assert sheet.locator("[name=date]").input_value() == later
    sheet.locator("#route-wish").wait_for()
    assert sheet.locator("#route-wish").input_value() == "synthetic flat loop"
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    # Closed without saving: nothing is offered or kept any more.
    sheet.locator("[data-item-close]").click()
    sheet.locator("[data-item-leave-yes]").click()
    sheet.wait_for(state="detached")
    assert page.evaluate(DRAFTS) == ""
    # Saved: the move is stored and nothing is kept.
    page.locator("#view [data-item-open^='plan:']:visible").first.click()
    sheet.locator("[name=date]").fill(later)
    sheet.locator("[type=submit]").click()
    sheet.wait_for(state="detached")
    assert page.evaluate(DRAFTS) == ""
    with rt.engine.connect() as conn:
        assert [str(day) for day in conn.execute(select(plan_session.c.date)).scalars()] == [later]
