"""The route of a planned run in the item sheet and the places (#315), in the browser: no
place yet, add one on the map, make a route, another one, undo, one past a place. Axe clean and
no sideways scroll at phone and laptop width, in Dutch. A fake router and made-up places."""

import json
from dataclasses import replace
from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from test_calendar_overview_browser import _plan

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import brouter, garmin_course, plan_model, route_frequent, route_wind, routes
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration


def _loop(direction: int, length: int) -> brouter.LoopRoute:
    points = [(5.0, 50.0), (5.03, 50.0), (5.03, 50.02), (5.0, 50.02), (5.0, 50.0)]
    track = "".join(f'<trkpt lon="{lon}" lat="{lat}"></trkpt>' for lon, lat in points)
    return brouter.LoopRoute(
        gpx=f"<gpx>{track}</gpx>",
        distance_m=length,
        ascent_m=35,
        surface_m={"asphalt": 7000, "gravel": 1000, "unknown": 2000},
        signals_at_m=(200,),
        repeated_share=0.1,
        direction=direction,
        out_and_back=False,
        radius_m=2000,
        attempts=1,
        within_tolerance=True,
    )


# A chat that takes every message: this install has no AI coach.
CHAT = """export async function askChat() {
  const dialog = document.createElement("dialog");
  dialog.className = "chat-dialog";
  dialog.innerHTML = '<button data-chat-stop>Stop</button>';
  dialog.firstChild.hidden = !window.answering;
  document.querySelector("dialog.chat-dialog")?.remove();
  document.body.append(dialog);
  dialog.showModal();
  return true;
}"""


@pytest.mark.parametrize(("width", "language"), [(375, "nl"), (1280, "nl"), (320, "en")])
def test_a_route_in_the_item_sheet(runtime, monkeypatch, width, language):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    made = []

    def fake(settings, latitude, longitude, target_m, **kwargs):
        made.append((latitude, longitude, target_m, kwargs))
        return [_loop(90, 10_000 + 1000 * len(made))]

    def fake_past(settings, start, place, target_m, **kwargs):
        return fake(settings, *start, target_m, place=place, **kwargs)

    monkeypatch.setattr(brouter, "suggest_routes", fake)
    monkeypatch.setattr(brouter, "suggest_past", fake_past)
    often = {"latitude": 50.0, "longitude": 5.0, "times": 7}
    monkeypatch.setattr(
        route_frequent,
        "suggested_start",
        lambda rt, day: None if routes.starts(rt.engine) else often,
    )
    wind = {"wind_ms": 8.0, "blocks": "against", "out": "against", "back": "behind"}
    monkeypatch.setattr(route_wind, "on_route", lambda rt, session_id: wind)
    on_garmin = {"sent": None}

    def send(rt, session_id):
        on_garmin.update(sent="this", name="24-12 Synthetic intervals", queued=True)

    monkeypatch.setattr(garmin_course, "connected", lambda rt: True)
    monkeypatch.setattr(garmin_course, "state", lambda engine, session_id: dict(on_garmin))
    monkeypatch.setattr(garmin_course, "send", send)
    monkeypatch.setattr(
        garmin_course, "take_off", lambda rt, session_id: on_garmin.update(sent=None)
    )
    settings = replace(runtime.settings, routing={"url": "https://brouter.example.test"})
    rt = Runtime.open(settings)
    day = today_in(settings.timezone) + timedelta(days=1)
    _plan(rt, day - timedelta(days=2))
    session = plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name="Synthetic intervals",
        sport="Run",
        description="Intervals\n\nWarmup\n- 2km Z2 Pace\n\n"
        "Main set 3x\n- 1km Z4 Pace\n- 1km Z1 Pace",
        reason="Synthetic session",
        author="athlete",
    )["session_id"]
    prefs.save(settings.data_dir, {"language": language})
    sheet = "dialog.item-sheet[open]"
    try:
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            page.route("**/tiles/**", lambda route: route.fulfill(status=204))  # no network
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def clean() -> None:
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
                assert wide <= 1, f"the page scrolls sideways at {width}px"

            # A start point, chosen on the map by keyboard, then named and saved.
            page.goto(f"{base}/#/routes")
            card = page.locator("#route-starts")
            card.locator("[data-start-suggest]").click()  # the place they often start from
            card.locator(".maplibregl-marker").wait_for(timeout=15000)
            assert "7" in card.locator("[data-start-suggested]").inner_text()
            clean()
            card.locator("[data-start-cancel]").click()
            card.locator("[data-start-add]").click()
            card.locator("[data-start-map] canvas").wait_for(timeout=15000)
            card.locator("[type=submit]").click()
            assert card.locator("[data-start-status]").inner_text()  # says what is missing
            card.locator("[data-start-map] canvas").press("Enter")
            card.locator(".maplibregl-marker").wait_for()
            clean()
            card.locator("[name=name]").fill("Home")
            card.locator("[type=submit]").click()
            card.locator("[data-start-edit]").wait_for()
            assert [s["name"] for s in routes.starts(rt.engine)] == ["Home"]
            card.locator("[data-start-suggested]").wait_for(state="hidden")
            clean()

            page.goto(f"{base}/#/schedule?view=week&list=1&date={day.isoformat()}")
            opener = page.locator(f"#view [data-item-open='plan:{session}']")
            opener.wait_for(state="attached", timeout=15000)
            opener.click()
            box = page.locator(f"{sheet} [data-session-route]")
            box.locator("[data-route-make]").click()
            box.locator("[data-route-map] canvas").wait_for(timeout=15000)
            assert "11" in box.locator(".session-route-text .sub").first.inner_text()
            box.locator("[data-route-wind]:not([hidden])").wait_for()
            box.locator("[data-route-watch] summary").click()  # how it gets on the watch
            assert "Garmin" in box.locator("[data-route-watch] p").inner_text()
            assert box.locator("[data-route-unsend]").count() == 0
            box.locator("[data-route-send]").click()
            box.locator("[data-route-unsend]").wait_for()
            assert "Synthetic intervals" in box.locator("[data-route-garmin]").inner_text()
            clean()
            box.locator("[data-route-unsend]").click()
            box.locator("[data-route-unsend]").wait_for(state="detached")
            clean()
            box.locator("[data-route-other]").click()
            box.locator("[name=route-shape][value=back]").check(force=True)
            box.locator("[name=route-prefer][value=near_water]").check(force=True)
            box.locator("[name=route-hills][value=hilly]").check(force=True)
            box.locator("[data-route-make]").click()
            box.locator("[data-route-undo]").wait_for()
            assert made[-1][3]["out_and_back"] is True
            assert made[-1][3]["near_water"] is True and made[-1][3]["hills"] == "hilly"
            assert routes.current(rt.engine, session)["distance_m"] == 12_000
            box.locator("[data-route-undo]").click()
            page.wait_for_function(
                "() => document.querySelector('.session-route-text .sub')?.innerText.includes('11')"
            )
            with page.expect_download() as download:
                box.locator("a[download]").click()
            assert download.value.suggested_filename == "route.gpx"
            # Past a saved place, and past a spot tapped on the map for this once.
            routes.add_start(rt.engine, name="Park", latitude=50.01, longitude=5.01)
            page.locator(f"{sheet} [data-item-close]").click()
            page.locator("dialog.item-sheet").wait_for(state="detached")
            on_garmin.update(sent=None, why="skipped")
            opener.click()
            told = box.locator("[data-route-garmin]")
            told.wait_for(timeout=15000)
            assert ("skipped" if language == "en" else "overgeslagen") in told.inner_text()
            assert box.locator("[data-route-send]").is_disabled()
            clean()
            del on_garmin["why"]
            box.locator("[data-route-other]").click()
            assert box.locator("[name=route-via][disabled]").count() == 1  # the start itself
            box.locator("[name=route-via]").nth(2).check(force=True)
            assert box.locator("[data-route-spot]").is_hidden()
            box.locator("[data-route-make]").click()
            box.locator("[data-route-undo]").wait_for()
            assert made[-1][3]["place"] == (50.01, 5.01)
            assert "Park" in box.locator(".session-route-text .sub").first.inner_text()
            box.locator("[data-route-other]").click()
            box.locator("[name=route-via][value=map]").check(force=True)
            box.locator("[data-route-spot-map] canvas").wait_for(timeout=15000)
            asked = len(made)
            box.locator("[data-route-make]").click()  # no spot yet: it says so
            assert box.locator("[data-route-spot-status]").inner_text()
            assert box.locator("[data-route-undo]").count() == 1  # the hint leaves it there
            box.locator("[data-route-spot-map] canvas").press("ArrowRight")
            page.wait_for_timeout(500)  # the map glides
            box.locator("[data-route-spot-map] canvas").press("Enter")
            box.locator("[data-route-spot-map] .maplibregl-marker").wait_for()
            clean()
            assert len(made) == asked
            box.locator("[data-route-make]").click()
            box.locator("[data-route-undo]").wait_for()
            latitude, longitude = made[-1][3]["place"]
            assert latitude == pytest.approx(50.0, abs=0.001) and 5.001 < longitude < 5.1
            assert routes.current(rt.engine, session)["params"]["via_on_map"] is True
            box.locator("[data-route-other]").click()  # the spot is still there
            box.locator("[data-route-spot-map] .maplibregl-marker").wait_for(timeout=15000)
            # The choices are no edit of the session: closing asks nothing.
            page.locator(f"{sheet} [data-item-close]").click()
            page.locator("dialog.item-sheet").wait_for(state="detached")
            # All routes on one page, and a new one without a workout (#1000).
            page.route(
                "**/js/chat.js*",
                lambda route: route.fulfill(content_type="text/javascript", body=CHAT),
            )
            page.goto(f"{base}/#/routes")
            page.locator("[data-route-row]").wait_for()
            page.locator("[data-new]").click()
            page.locator("#new-length").fill("8")
            clean()
            page.locator("[data-new-ask]").click()  # nothing said yet: to the field
            assert page.evaluate("document.activeElement.id") == "new-wish"
            page.locator("#new-wish").fill("8 km along the water")
            page.keyboard.press("Enter")
            page.locator("dialog.chat-dialog[open]").wait_for()
            loop = routes.add_own(rt.engine, name="Coach loop", sport="Run")  # by the coach
            routes.copy(rt.engine, loop, session, params={}, author="synthetic")
            page.keyboard.press("Escape")
            row = page.locator("[data-route-row][open]")
            row.locator("summary", has_text="Coach loop").wait_for()  # open, instead of the form
            assert page.locator("[data-new-form]").count() == 0
            # The coach is still writing when the chat closes: the change shows when it is done,
            # with the name you are typing kept.
            row.locator("#route-name").fill("Typed")
            row.locator("[data-route-other]").click()
            row.locator("#route-wish").fill("flatter")
            page.evaluate("window.answering = true")
            row.locator("[data-route-ask]").click()
            page.locator("dialog.chat-dialog[open]").wait_for()
            # The read that starts when the chat closes comes back late, with the old name: the
            # one after the change is a read of its own.
            page.evaluate(
                """() => { const ask = window.fetch; window.fetch = async (...a) => {
                const reply = await ask(...a); window.asked = true;
                await new Promise((go) => setTimeout(go, 700)); return reply; }; }"""
            )
            page.keyboard.press("Escape")
            page.wait_for_function("() => window.asked")
            routes.change_own(rt.engine, loop, name="Renamed loop")
            page.evaluate("document.querySelector('[data-chat-stop]').hidden = true")
            row.locator("summary", has_text="Renamed loop").wait_for()
            page.wait_for_function("() => document.querySelector('#route-name')?.value === 'Typed'")
            routes.change_own(rt.engine, loop, removed=True)
            page.reload()
            page.locator("[data-routes-deleted] summary").click()
            page.locator("[data-routes-deleted] [data-own-restore]").wait_for()
            clean()
            page.locator("[data-new]").click()
            page.locator("#new-length").fill("8")
            page.locator("[data-new-form] [type=submit]").click()
            view = page.locator("[data-new-view]")
            view.locator("[data-route-make]").wait_for()
            assert view.locator("#route-length").input_value() == "8"
            clean()
            view.locator("[data-route-make]").click()
            row = page.locator("[data-route-row][open]")
            row.locator("[data-route-map] canvas").wait_for(timeout=15000)
            assert made[-1][2] == 8000 and page.locator("[data-route-row]").count() == 2
            assert row.locator("[data-route-remove], [data-route-pick]").count() == 0
            clean()
            row.locator("#route-name").fill("Synthetic loop")
            row.locator("[data-own-save]").click()
            page.locator("summary", has_text="Synthetic loop").wait_for()
            before = routes.current(rt.engine, session)["id"]
            row.locator("[data-own-use]").click()
            row.locator("[data-own-session]").click()
            page.wait_for_function("() => document.querySelector('[data-own-status]')?.textContent")
            clean()
            assert routes.current(rt.engine, session)["id"] != before
            row.locator("[data-own-undo]").click()
            row.locator("[data-own-undo]").wait_for(state="detached")
            assert routes.current(rt.engine, session)["id"] == before
            page.locator("[data-new]").click()  # one route open at a time
            page.locator("[data-new-form]").wait_for()
            assert page.locator("[data-route-row][open]").count() == 0
            page.locator("[data-route-row] summary", has_text="Synthetic loop").click()
            row.locator("[data-route-map] canvas").wait_for(timeout=15000)
            assert page.locator("[data-new-form]").count() == 0
            row.locator("[data-own-delete]").click()
            page.locator("[data-routes-status] [data-own-restore]").click()
            row.locator("[data-route-map] canvas").wait_for(timeout=15000)
            assert not errors, errors
            browser.close()
    finally:
        rt.close()
