"""The events editor for repeating events (#424), like an item in a phone calendar: a new
event starts with name, kind, date, time and duration; "Herhalen" is one closed row whose
summary says the pattern and opens the days and the end only when asked (one open row at a
time); the kind picker says in one line what the kind does to the plan; every event saves
at once with undo and leaves the plan as it is, and after a camp, a challenge, a group
training or "Niet beschikbaar" one quiet line offers "Laat de AI-coach het aanpassen" (the
chat opens with the request for those weeks written out, not sent). An open repeating
event lists its next dates, each with Wijzigen (Save and Delete ask: only this date, or this
one and all future ones) and, while its workout is empty, Maak er een (sport, minutes and
one line; it plans the workout on that day) and Vraag de AI-coach (the chat opens with the
request written out, not sent). Axe clean and no sideways scroll at 1280 and 390 px. A
throwaway portal with synthetic data."""

import json
from datetime import timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from sqlalchemy import select
from test_chat_overlay_browser import KEY
from test_replan_task import _season, _today

from vibesynergy.coach_runner import runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import race_events
from vibesynergy.store.schema import plan_session, race

pytestmark = pytest.mark.integration

FOCUS_NAME = "() => document.activeElement?.id === 'race-name'"
CODES = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def _clean(page, width: int) -> None:
    # From the top, as the other phone tests do: a row that scrolled under the sticky header
    # counts as covered for axe's target size.
    page.evaluate("window.scrollTo(0, 0)")
    layout_settled(page, width)
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _rows(runtime) -> list[dict]:
    with runtime.engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(race)).mappings()]


def _press(page, locator) -> None:
    locator.focus()
    page.keyboard.press("Enter")


def _never(*_args, **_kwargs):
    raise AssertionError("the request to the AI coach was sent")


def test_the_events_editor(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(runtime, {"enabled": True})
    monkeypatch.setattr(runner, "_client", _never)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    today = _today(runtime)
    first = today + timedelta(days=1)
    series = race_events.add(
        runtime.engine,
        {
            "kind": "group_training",
            "name": "Run group training",
            "date": first,
            "start_time": "18:30",
            "duration_min": 75,
            "repeat": {"byday": [CODES[first.weekday()]]},
            "session": {"sport": "ride", "duration_min": 60},
        },
        reason="weekly",
        author="test",
    )["race"]["id"]
    second = first + timedelta(weeks=1)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (390, 1280):
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            posts: list[str] = []
            page.on(
                "request",
                lambda r, posts=posts: posts.append(r.url) if r.method == "POST" else None,
            )
            page.goto(f"{base}/#/planning/events")
            card = page.locator("[data-race-events]")
            card.locator(".race-row").first.wait_for()
            row = card.locator(f"[data-race-edit='{series}']")
            assert "Elke" in row.inner_text()  # the summary says the pattern

            # The open series: its pattern, minutes and next dates, each with Wijzigen and,
            # while the workout is empty, Zelf maken and Vraag de AI-coach.
            _press(page, row)
            page.wait_for_function(FOCUS_NAME)
            panel = card.locator(f"#race-panel-{series}")
            assert "75 min" in panel.locator(".race-details").inner_text()
            assert panel.locator("[data-occurrence-edit]").count() >= 2
            assert panel.locator("[data-workout-make]").count() >= 2
            assert not panel.locator("details[data-repeat-box][open]").count()
            assert panel.locator("[data-race-delete]").inner_text() == "Alle datums verwijderen"
            _clean(page, width)
            if width == 1280:
                assert not errors, errors
                context.close()
                continue

            # Vraag de AI-coach: the chat opens with the request written out, not sent.
            sent = len(posts)
            _press(page, panel.locator(f"[data-workout-ask='{series}@{second.isoformat()}']"))
            page.wait_for_function("() => document.activeElement?.id === 'chat-input'")
            asked = page.locator("#chat-input").input_value()
            assert "Run group training" in asked and "60" in asked
            assert not [u for u in posts[sent:] if "/chat" in u], posts[sent:]
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.querySelector('dialog.chat-dialog[open]')")

            # Maak er een: a small form with the sport, the minutes and one line.
            make = panel.locator(f"[data-workout-make='{series}@{first.isoformat()}']")
            # A click, not focus and Enter: the closing chat hands focus back to its opener,
            # which could take the Enter key on a slow machine.
            make.click()
            made = panel.locator("form[data-workout-form]")
            made.wait_for()
            assert made.locator("select[name=sport]").input_value() == "ride"
            assert made.locator("input[name=duration_min]").input_value() == "60"
            _clean(page, width)
            made.locator("input[name=description]").fill("Easy ride with the group")
            _press(page, made.get_by_role("button", name="Opslaan"))
            card.locator("[data-race-status]").get_by_text("Training gemaakt").wait_for()
            with runtime.engine.connect() as conn:
                (planned,) = conn.execute(
                    select(plan_session).where(plan_session.c.slot == "event")
                ).mappings()
            assert planned["date"] == first and planned["sport"] == "Ride"

            # Wijzigen on one date: its own form, which dates, no Herhalen row.
            _press(page, row)
            page.wait_for_function(FOCUS_NAME)
            assert not panel.locator(f"[data-workout-make='{series}@{first.isoformat()}']").count()
            _press(page, panel.locator(f"[data-occurrence-edit='{series}@{second.isoformat()}']"))
            form = panel.locator("form[data-race-form][data-occurrence]")
            form.wait_for()
            page.wait_for_function(FOCUS_NAME)
            assert "wijzigen" in form.locator("#race-form-title").inner_text()
            assert not form.locator("[data-repeat-box]").count()
            assert form.locator("[data-scope-ask]").is_hidden()
            _clean(page, width)
            form.locator("#race-start_time").fill("19:00")
            _press(page, form.get_by_role("button", name="Opslaan"))
            # Like a phone calendar: only this date, or this one and all future ones.
            form.locator("[data-scope-ask]").wait_for()
            _press(page, form.get_by_role("button", name="Alleen deze"))
            card.locator("[data-race-status]").get_by_text("Opgeslagen").wait_for()
            moved = {r["id"]: r for r in _rows(runtime)}[f"{series}@{second.isoformat()}"]
            assert moved["start_time"] == "19:00" and moved["series_id"] == series

            # A new one: name, kind, date, time and duration first; Herhalen closed, its
            # days and end only when asked; one row open at a time.
            _press(page, card.locator("[data-race-add]"))
            page.wait_for_function(FOCUS_NAME)
            form = card.locator("form[data-race-form]")
            form.locator("#race-name").fill("Strength class")
            form.locator("#race-kind").select_option("group_training")
            day = today + timedelta(days=3)
            form.locator("#race-date").fill(day.isoformat())
            form.locator("#race-start_time").fill("07:00")
            form.locator("#race-duration_min").fill("45")
            repeat = form.locator("details[data-repeat-box]")
            assert "Herhaalt niet" in repeat.locator("summary").inner_text()
            _press(page, repeat.locator("summary"))
            assert repeat.evaluate("d => d.open")
            assert form.locator("[data-repeat-more]").is_hidden()
            form.locator("#race-repeat_every").select_option("2")
            assert form.locator("[data-repeat-more]").is_visible()
            assert form.locator("[data-end-date]").is_hidden()
            chips = form.locator("[data-chips] [aria-pressed='true']")
            assert chips.count() == 1  # the date's own weekday
            other = (day.weekday() + 2) % 7
            form.locator(f"[data-chips] [data-chip-value='{other}']").click()
            assert chips.count() == 2
            form.locator("input[name=repeat_ends][value=on]").check()
            until = day + timedelta(weeks=8)
            form.locator("#race-repeat_until").fill(until.isoformat())
            summary = repeat.locator("[data-repeat-summary]").inner_text()
            assert "2 weken" in summary and until.strftime("%d-%m-%Y") in summary
            session_box = form.locator("details[data-session-box]")
            _press(page, session_box.locator("summary"))
            assert session_box.evaluate("d => d.open") and not repeat.evaluate("d => d.open")
            # The control sits right before its label, at the start (#424).
            check = form.locator("input[name=session_on]").bounding_box()
            label = form.locator("label:has(> input[name=session_on])").bounding_box()
            assert check and label and check["x"] - label["x"] < 8
            assert abs(check["y"] + check["height"] / 2 - (label["y"] + label["height"] / 2)) < 8
            _clean(page, width)
            # An event that is no race saves at once, with undo: no preview, plan untouched.
            with runtime.engine.connect() as conn:
                sessions = conn.execute(select(plan_session)).all()
            _press(page, form.get_by_role("button", name="Opslaan"))
            card.locator("[data-race-status] [data-race-undo]").wait_for()
            assert not page.locator("dialog.plan-preview-dialog[open]").count()
            with runtime.engine.connect() as conn:
                assert conn.execute(select(plan_session)).all() == sessions
            card.locator(".race-row", has_text="Strength class").wait_for()
            (added,) = [r for r in _rows(runtime) if r["name"] == "Strength class"]
            assert added["repeat"]["interval"] == 2 and len(added["repeat"]["byday"]) == 2
            assert added["repeat"]["until"] == until.isoformat()
            assert added["duration_min"] == 45 and added["end_date"] is None
            _clean(page, width)

            # Niet beschikbaar: the name is an optional reason; it saves at once too, the
            # plan stays, and one quiet line offers the AI coach to fit the week around it.
            with runtime.engine.connect() as conn:
                planned = conn.execute(
                    select(plan_session.c.date).where(
                        plan_session.c.status == "planned", plan_session.c.date > today
                    )
                ).all()
            away = min(d for (d,) in planned)
            _press(page, card.locator("[data-race-add]"))
            page.wait_for_function(FOCUS_NAME)
            form = card.locator("form[data-race-form]")
            hint = form.locator("#race-kind-hint")
            form.locator("#race-kind").select_option("coaching_session")
            assert hint.inner_text().startswith("Training geven: jij bent de coach")
            form.locator("#race-kind").select_option("unavailable")
            assert hint.inner_text() == "Niet beschikbaar: je wordt op deze dagen niet ingepland."
            assert form.locator("label[for=race-name]").inner_text() == "Reden (niet verplicht)"
            assert form.locator("details[data-session-box]").is_hidden()
            form.locator("#race-date").fill(away.isoformat())
            _clean(page, width)
            _press(page, form.get_by_role("button", name="Opslaan"))
            line = card.locator("[data-race-status] [data-race-adjust-line]")
            line.wait_for()
            assert not page.locator("dialog.plan-preview-dialog[open]").count()
            week = away.isocalendar()[1]
            assert f"Je schema voor week {week} kan dit beter opvangen." in line.inner_text()
            card.locator(".race-row", has_text="Niet beschikbaar").wait_for()
            with runtime.engine.connect() as conn:
                left = conn.execute(
                    select(plan_session.c.date).where(plan_session.c.status == "planned")
                ).all()
            assert away in {d for (d,) in left}  # the plan is untouched
            _clean(page, width)
            sent = len(posts)
            _press(page, line.get_by_role("button", name="Laat de AI-coach het aanpassen"))
            page.wait_for_function("() => document.activeElement?.id === 'chat-input'")
            asked = page.locator("#chat-input").input_value()
            assert f"week {week} van mijn schema" in asked and "schemaconcept" in asked
            assert not [u for u in posts[sent:] if "/chat" in u], posts[sent:]
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.querySelector('dialog.chat-dialog[open]')")
            assert not errors, errors
            context.close()
        browser.close()
