"""The coach screen (#1045): the status, three facts and the next sessions on top, the main chat
below, and a few buttons that fit the moment. On and off with a button, remembered on the
device; on a phone the chat gets the room. A portal with made-up data and a scripted model."""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_chat import DAY, NOW, FakeModel, enable, said
from test_chat_chart import fill
from test_chat_functions import freeze
from test_event_outcome import _activity as stored_activity
from tests_helpers import add_race

from vibesynergy.coach_runner import chat
from vibesynergy.portal import api, chat_api, prefs, start_api
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import race_events
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import calendar_item

pytestmark = pytest.mark.integration

# A phone's keyboard makes the visible part smaller and may move it; the page's own size stays.
KEYBOARD = """([height, top]) => {
  const part = window.visualViewport;
  Object.defineProperty(part, 'height', {value: height, configurable: true});
  Object.defineProperty(part, 'offsetTop', {value: top, configurable: true});
  part.dispatchEvent(new Event('resize'));
}"""


@pytest.mark.parametrize(
    ("width", "height", "scheme"),
    [(375, 812, "light"), (320, 640, "dark"), (1280, 800, "light")],
)
def test_the_coach_screen(runtime, monkeypatch, width, height, scheme):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    monkeypatch.setattr(start_api, "today_in", lambda zone=None: DAY)
    monkeypatch.setattr(chat_api, "utc_now", lambda: NOW)
    # Not a beginner: the first steps are put away.
    prefs.save(runtime.settings.data_dir, {"language": "nl", "setup_guide_dismissed": True})
    fill(runtime, 200)
    fill(runtime, 200, "hr.resting", "bpm")
    enable(runtime)
    chat.send(runtime, "Hoi", client=FakeModel(said("Goedemorgen.")), background=False)
    phone = width < 600
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": width, "height": height},
            is_mobile=phone,
            has_touch=phone,
            color_scheme=scheme,
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        shots = os.environ.get("COACH_SHOT")
        try:
            page.goto(f"{base}/#/planning")
            button = page.locator("header .focus-open[aria-label=Coachscherm]")
            button.wait_for(timeout=15000)
            header = page.locator("header.top").evaluate(
                "el => [...el.querySelectorAll('button.inbox-link, a.inbox-link, .more')]"
                ".filter(x => x.offsetParent).map(x => Math.round(x.getBoundingClientRect().top))"
            )
            assert max(header) - min(header) < 20, header  # the header's buttons stay on one line
            if shots:
                page.screenshot(path=f"{shots}/head{width}.png")
            button.click()
            page.locator(".focus-fact").first.wait_for(timeout=15000)
            page.locator(".chat-msg").last.wait_for(timeout=10000)
            assert page.locator(".focus-fact").count() == 3
            assert page.locator(".focus-row").count() == 2
            shown = page.locator(".focus-buttons .btn")
            assert 1 <= shown.count() <= 4
            assert shown.first.inner_text() == "Check-in"
            assert not page.locator("nav.homes").is_visible()
            fits = "() => document.documentElement.scrollWidth <= innerWidth"
            assert page.evaluate(fits)
            field = page.locator("#chat-pane-input").bounding_box()
            assert field["y"] + field["height"] <= height
            if shots:
                page.screenshot(path=f"{shots}/focus{width}.png")
            assert run_axe(page) == []
            # The app's own week: beside the chat on a wide screen, folded on a phone.
            parts = page.locator("[data-focus-all]")
            if phone:
                assert not page.locator("[data-focus-part]").first.is_visible()
                parts.locator("> summary").click()
                page.locator("[data-focus-part=week] > summary").click()
            parts.locator(".week-view .wv-day").first.wait_for(timeout=10000)
            assert page.evaluate(fits)
            if shots:
                page.wait_for_timeout(500)
                page.screenshot(path=f"{shots}/week{width}.png")
            assert run_axe(page) == []
            # Read again after an answer: the same week keeps its open day; a changed one shows.
            monday = parts.locator(".wv-day").first
            monday.evaluate("el => { el.dataset.mine = '1'; }")
            answered = (
                "document.querySelector('[data-focus-chat]')"
                ".dispatchEvent(new Event('chat-answered'))"
            )
            with page.expect_response("**/api/schedule?*"):
                page.evaluate(answered)
            page.wait_for_timeout(500)
            assert parts.locator("[data-mine]").count() == 1
            later = DAY + timedelta(days=6)
            race = add_race(runtime.engine, "Testloop", later, "B", sport="run")
            page.evaluate(answered)
            parts.get_by_text("Testloop").first.wait_for(state="attached", timeout=10000)
            # Deleted in the week's own sheet: the notice with Undo stays through the refresh,
            # and the overview knows of the change and of its Undo.
            tip = page.locator("[data-focus-item=next]", has_text="Testloop")
            tip.wait_for(state="attached", timeout=10000)
            parts.locator(f"[data-item-open='{race}']").first.evaluate("el => el.click()")
            sheet = page.locator("dialog.item-sheet[open]")
            sheet.locator("[data-item-delete]").click()
            tip.wait_for(state="detached", timeout=10000)
            page.wait_for_timeout(500)
            parts.locator("[data-item-notice] [data-item-undo]").click()
            parts.locator("[data-item-notice]").get_by_text("is terug").wait_for()
            tip.wait_for(state="attached", timeout=10000)
            with runtime.engine.begin() as conn:
                conn.execute(calendar_item.delete().where(calendar_item.c.name == "Testloop"))
            page.evaluate(answered)
            parts.get_by_text("Testloop").first.wait_for(state="detached", timeout=10000)
            tip.wait_for(state="detached", timeout=10000)
            page.route("**/api/chat/messages*", lambda route: route.abort())
            with page.expect_request(lambda r: r.method == "POST" and "chat/messages" in r.url):
                parts.locator("[data-week-talk]").first.click()
            assert page.locator("dialog.chat-dialog[open]").count() == 0
            page.unroute("**/api/chat/messages*")
            if phone and not parts.is_visible():
                page.locator(".focus-fold").click()
            for name in ("activities", "month"):  # one open at a time
                page.locator(f"[data-focus-part={name}] > summary").click()
                page.locator(f"[data-focus-part={name}] .chat-part-link").wait_for(timeout=10000)
                assert page.evaluate(fits)
                if shots:
                    page.screenshot(path=f"{shots}/{name}{width}.png")
            assert page.locator("[data-focus-part][open]").count() == 1
            # Deleted in the week: the month, read before, reads again. The overview's numbers
            # stay the same here, as for an earlier day of the week, so they do not tell.
            month = page.locator("[data-focus-part=month]")
            week_part = page.locator("[data-focus-part=week]")
            given = race_events.add(
                runtime.engine,
                {
                    "kind": "coaching_session",
                    "name": "Training geven",
                    "date": DAY + timedelta(days=1),
                    "start_time": "19:00",
                },
                reason="test",
                author="test",
            )["race"]["id"]
            # A day chosen in the month stays chosen when something came in meanwhile.
            other = (DAY - timedelta(days=1)).isoformat()
            month.locator(f".sched-cell[data-day='{other}']").click()
            page.evaluate(answered)
            month.get_by_text("Training geven").first.wait_for(state="attached", timeout=10000)
            chosen = month.locator(".sched-cell[aria-pressed=true]")
            assert chosen.get_attribute("data-day") == other
            assert chosen.evaluate("el => el === document.activeElement")
            # What changed on the chosen day alone shows too: the grid has no start time.
            month.locator(f".sched-cell[data-day='{DAY + timedelta(days=1)}']").click()
            month.get_by_text("19:00 Training geven").first.wait_for(state="attached")

            def later(route):
                found = route.fetch()
                route.fulfill(response=found, body=found.text().replace("19:00", "20:00"))

            page.route("**/api/schedule?*", later)
            page.evaluate(answered)
            month.get_by_text("20:00 Training geven").first.wait_for(
                state="attached", timeout=10000
            )
            page.unroute("**/api/schedule?*")
            same = page.evaluate("fetch('/api/upcoming').then((r) => r.text())")
            page.route(
                "**/api/upcoming*",
                lambda route: route.fulfill(content_type="application/json", body=same),
            )
            week_part.locator("> summary").click()
            item = week_part.locator(f"[data-item-open^='{given}']").first
            item.wait_for(state="attached", timeout=10000)
            item.evaluate("el => el.click()")
            page.locator("dialog.item-sheet[open] [data-item-delete]").click()
            week_part.locator("[data-item-notice] [data-item-undo]").wait_for(timeout=10000)
            month.locator("> summary").click()
            month.get_by_text("Training geven").first.wait_for(state="detached", timeout=10000)
            page.unroute("**/api/upcoming*")
            # A read that failed says so; opened again, the same month is back.
            page.route("**/api/calendar*", lambda route: route.abort())
            page.route("**/api/schedule*", lambda route: route.abort())
            page.evaluate(answered)
            month.get_by_text("Dit deel kon niet laden").wait_for(timeout=10000)
            page.unroute("**/api/calendar*")
            page.unroute("**/api/schedule*")
            month.locator("> summary").click()
            month.locator("> summary").click()
            month.locator(".chat-part-link").wait_for(timeout=10000)
            assert run_axe(page) == []
            # Back in the app after a while: what came in for an earlier day shows by itself.
            with page.expect_response("**/api/upcoming*"):
                page.evaluate(answered)
            page.wait_for_timeout(500)
            recent = page.locator("[data-focus-part=activities]")
            with page.expect_response("**/api/activities?*"):
                recent.locator("> summary").click()
            page.wait_for_timeout(500)
            assert not recent.get_by_text("Evening run").count()
            stored_activity(runtime, DAY - timedelta(days=1))
            page.route("**/api/chat/news*", lambda route: route.abort())  # no news from the chat
            page.clock.set_fixed_time(NOW + timedelta(minutes=2))
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            recent.get_by_text("Evening run").first.wait_for(state="attached", timeout=10000)
            page.unroute("**/api/chat/news*")
            page.clock.set_fixed_time(NOW)
            if phone:
                parts.locator("> summary").click()
            # Typing: the top folds on a phone, and the arrow brings it back.
            page.locator("#chat-pane-input").focus()
            more = page.locator("[data-focus-more]")
            if phone:
                more.wait_for(state="hidden", timeout=5000)
                log = page.locator("[data-chat-log]").bounding_box()
                assert log["height"] > height * 0.4
                if shots:
                    page.screenshot(path=f"{shots}/small{width}.png")
                assert run_axe(page) == []
                # The keyboard is open: the message field and Send stay above it.
                for part, top in [(height * 0.45, 0), (height * 0.45, 120)]:
                    page.evaluate(KEYBOARD, [part, top])
                    for name in ("#chat-pane-input", "[data-chat-send]"):
                        box = page.locator(f".focus-page {name}").bounding_box()
                        assert box["y"] >= top, name
                        assert box["y"] + box["height"] <= top + part, name
                    assert page.locator("[data-chat-log]").bounding_box()["height"] > 60
                    assert not page.locator(".focus-buttons").is_visible()
                if shots:
                    page.screenshot(path=f"{shots}/keyboard{width}.png")
                page.evaluate(KEYBOARD, [height, 0])
                page.locator("#chat-pane-input").blur()
                shown.first.wait_for(timeout=5000)
                page.locator(".focus-fold").click()
            assert more.is_visible()
            # The check-in opens over the screen and closes back to it.
            shown.first.click()
            page.locator(".focus-page dialog[open] .ql-dot").first.wait_for(timeout=10000)
            page.locator("[data-checkin-close]").click()
            # An answer can have changed what the screen is reading right now: it reads again.
            held = []
            page.route("**/api/upcoming*", lambda route: held.append(route))
            for _ in range(2):  # the second while the first is still on its way
                with page.expect_request("**/api/upcoming*", timeout=10000):
                    page.evaluate(answered)
            for route in held:
                route.continue_()
            page.unroute("**/api/upcoming*")
            page.wait_for_timeout(500)
            # A question goes out as a message; its button makes room for the next.
            sent: list[str] = []
            page.on(
                "request", lambda r: sent.append(r.post_data or "") if r.method == "POST" else None
            )
            week = page.locator("[data-suggest=week]")
            # The overview is read again while the message is on its way: the used button goes.
            waiting = []
            page.route("**/api/chat/messages*", lambda route: waiting.append(route))
            with page.expect_request("**/api/chat/messages*"):
                week.click()
            with page.expect_response("**/api/upcoming*"):
                page.evaluate(answered)
            page.wait_for_timeout(500)
            waiting[0].continue_()
            week.wait_for(state="detached", timeout=10000)
            page.unroute("**/api/chat/messages*")
            assert any("Hoe ziet mijn week eruit?" in body for body in sent)
            # The app shows the week itself, without a model (#1053), and so the recovery chart.
            last = page.locator(".focus-page .chat-msg").last
            last.locator(".week-view .wv-day").first.wait_for(timeout=10000)
            if phone:
                page.locator(".focus-fold").click()
            page.locator("[data-focus-item=recovery]").click()
            page.locator(".focus-page .chat-msg").last.locator(".chat-chart-small").wait_for()
            assert page.locator("[data-chat-about]:visible").count() == 1
            layout_settled(page, width)
            assert page.evaluate(fits)
            assert run_axe(page) == []
            if shots:
                page.screenshot(path=f"{shots}/known{width}.png")
            # The bare address opens it again; the button on the screen brings the app back.
            page.goto(f"{base}/version")
            page.goto(base)
            page.locator(".focus-close").click(timeout=15000)
            page.wait_for_function("() => location.hash === '#/dashboard'")
            page.locator("header .focus-open").wait_for(timeout=10000)
            page.goto(f"{base}/version")
            page.goto(base)
            page.locator("header .focus-open").wait_for(timeout=15000)
            assert page.locator(".focus-page").count() == 0
            assert errors == []
        finally:
            browser.close()


@pytest.mark.parametrize(("width", "scheme"), [(375, "light"), (320, "dark")])
def test_a_beginner_does_the_first_steps_here(runtime, monkeypatch, width, scheme):
    """Nothing measured yet: the first steps are the overview. Zones open in the conversation
    without a model, a saved threshold ticks the step, and the guide can be put away (#1049)."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    off = {name: {"enabled": False} for name in runtime.settings.sources}
    rt = Runtime.open(replace(runtime.settings, sources=off))
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(rt)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": width, "height": 812},
            is_mobile=True,
            has_touch=True,
            color_scheme=scheme,
        )
        page.add_init_script(axe_script())
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        shots = os.environ.get("COACH_SHOT")
        try:
            page.goto(f"{base}/#/focus")
            guide = page.locator(".focus-page [data-setup-guide]")
            guide.locator(".setup-step").first.wait_for(timeout=15000)
            assert guide.locator(".setup-step").count() == 4
            before = guide.locator(".is-done").count()
            layout_settled(page, width)
            field = page.locator("#chat-pane-input").bounding_box()
            assert field["y"] + field["height"] <= 812  # the steps leave room for the chat
            if shots:
                page.screenshot(path=f"{shots}/first{width}.png")
            assert run_axe(page) == []
            guide.locator("[data-show=zones]").tap()
            run = page.locator(".chat-part-slot [data-sport-card=run]")
            run.locator("summary").first.tap(timeout=15000)
            run.locator("[data-edit=lthr]").tap()
            run.locator("[name=value]").fill("171")
            run.locator("[data-edit-form] [type=submit]").tap()
            page.wait_for_function(
                "(n) => document.querySelectorAll('.focus-page .setup-step.is-done').length > n",
                arg=before,
            )
            assert run_axe(page) == []
            page.locator(".focus-fold").tap()
            guide.locator("[data-setup-dismiss]").tap()
            guide.wait_for(state="detached")
            assert errors == []
        finally:
            browser.close()
            rt.close()
