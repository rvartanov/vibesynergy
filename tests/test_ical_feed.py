"""#132 / #229 phase 4: the iCal feed of the VibeSynergy plan. Valid RFC 5545 (parsed back
with the icalendar library, escaped, folded at 75 octets, stable UIDs, DTSTAMP, all-day
dates), a move and a removal, races and events, the secret address (renew, stop) and the
public route that says nothing without the right token. All data is synthetic."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from icalendar import Calendar
from tests_helpers import add_race

from vibesynergy import i18n
from vibesynergy.api.app import create_app
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import ical_feed, plan_model, plan_revision, race_events
from vibesynergy.runtime import Runtime

TODAY = date(2026, 11, 9)  # a Monday
HORIZON_END = TODAY + timedelta(days=8)
NL = i18n.Translator("nl")
HEADERS = {"x-vibesynergy": "portal"}
TEXT = (
    'Rustig; met 4 versnellingen, elk 20" — één keer \\ extra.\n\n'
    "Warmup\n- 15m Z1-Z2 HR\n\nMain set 4x\n- 20s Z5 HR\n- 1m40s Z1 HR\n\n"
    "Cooldown\n- 10m Z1 HR"
)


def _plan(runtime) -> str:
    pid = plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 20 - 1),
        reason="new season",
        author="athlete",
    )["plan_id"]
    plan_model.set_week(
        runtime.engine, week=1, note="Rustig begin, twee keer per week.", reason="r", author="a"
    )
    return pid


def _add(runtime, day: date, name: str = "Duurloop 45'") -> str:
    out = plan_revision.apply(
        runtime.engine,
        reason="season",
        author="athlete",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=HORIZON_END,
        sessions=[
            {"date": day, "name": name, "sport": "Run", "description": TEXT, "layer": "season"}
        ],
    )
    return plan_revision.get(runtime.engine, out["revision"])["changes"]["sessions"][0]["id"]


def _events(body: bytes) -> dict[str, dict]:
    calendar = Calendar.from_ical(body)
    assert calendar.name == "VCALENDAR" and not any(c.errors for c in calendar.walk())
    return {str(e["UID"]): e for e in calendar.walk("VEVENT")}


def test_the_feed_is_valid_rfc5545_with_stable_uids(runtime) -> None:
    _plan(runtime)
    near = _add(runtime, TODAY + timedelta(days=2))
    far = _add(runtime, TODAY + timedelta(weeks=12), name="Lange duurloop, rustig; 2u")
    add_race(runtime.engine, "Hometown 10K", TODAY + timedelta(weeks=6, days=6), "B")
    race_events.add(
        runtime.engine,
        {
            "kind": "camp",
            "name": "Synthetic camp",
            "date": (TODAY + timedelta(weeks=4)).isoformat(),
            "end_date": (TODAY + timedelta(weeks=4, days=3)).isoformat(),
        },
        reason="r",
        author="t",
    )
    body = ical_feed.render(
        runtime.engine, TODAY, HORIZON_END, tr=NL, portal="https://vs.example.test"
    )
    text = body.decode()
    # Every line ends in CRLF and is at most 75 octets; a folded line goes on with a space.
    assert text.endswith("\r\n") and "\n" not in text.replace("\r\n", "")
    for line in text.split("\r\n"):
        assert len(line.encode()) <= 75
    assert text.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:")
    events = _events(body)
    session = events[ical_feed.uid("session", near)]
    assert session["DTSTART"].dt == TODAY + timedelta(days=2)  # a date, no time of day
    assert session["DTEND"].dt == TODAY + timedelta(days=3)
    assert "DTSTAMP" in session and str(session["SUMMARY"]) == "Duurloop 45'"
    description = str(session["DESCRIPTION"])
    assert "Main set" in description and "één keer \\ extra" in description
    assert "Hardlopen" in description
    assert "kan nog wijzigen" not in description  # inside the horizon
    later = events[ical_feed.uid("session", far)]
    assert str(later["SUMMARY"]) == "Lange duurloop, rustig; 2u"  # escaped and read back
    assert "Gepland, kan nog wijzigen." in str(later["DESCRIPTION"])
    assert str(later["URL"]).startswith("https://vs.example.test/#/schedule?date=")
    titles = sorted(str(e["SUMMARY"]) for e in events.values())
    assert "Hometown 10K (B)" in titles and "Synthetic camp" in titles
    camp = next(e for e in events.values() if str(e["SUMMARY"]) == "Synthetic camp")
    assert (camp["DTEND"].dt - camp["DTSTART"].dt).days == 4
    assert any(str(e["SUMMARY"]).startswith("Wk 1") for e in events.values())
    # The same plan gives the same UIDs: a calendar app updates, never duplicates.
    again = _events(ical_feed.render(runtime.engine, TODAY, HORIZON_END, tr=NL))
    assert set(again) == set(events)


def test_a_moved_session_keeps_its_uid_and_a_removed_one_disappears(runtime) -> None:
    _plan(runtime)
    moved = _add(runtime, TODAY + timedelta(days=3))
    gone = _add(runtime, TODAY + timedelta(days=4), name="Intervallen")
    before = _events(ical_feed.render(runtime.engine, TODAY, HORIZON_END, tr=NL))
    plan_model.move_session(
        runtime.engine, session_id=moved, day=TODAY + timedelta(days=5), reason="r", author="a"
    )
    plan_model.skip_session(runtime.engine, session_id=gone, reason="r", author="a")
    after = _events(ical_feed.render(runtime.engine, TODAY, HORIZON_END, tr=NL))
    key = ical_feed.uid("session", moved)
    assert after[key]["DTSTART"].dt == TODAY + timedelta(days=5)
    assert int(after[key]["SEQUENCE"]) > int(before[key]["SEQUENCE"])
    assert ical_feed.uid("session", gone) in before and ical_feed.uid("session", gone) not in after


def _training_event(runtime, day: date, kind: str = "coaching_session", **values) -> str:
    out = race_events.add(
        runtime.engine,
        {
            "kind": kind,
            "name": "Training geven Synthetic Club",
            "date": day.isoformat(),
            "start_time": "19:00",
            **values,
        },
        reason="r",
        author="t",
    )
    return out["race"]["id"]


def test_a_training_with_its_workout_is_one_event_not_two(runtime) -> None:
    """A RunSynergy training is an event that links its workout, a planned session: the
    feed gives it once, as the session, with the event's time and name."""
    _plan(runtime)
    day = TODAY + timedelta(days=2)
    session = _add(runtime, day, name="Training geven 60'")
    event = _training_event(runtime, day)
    with runtime.engine.begin() as conn:
        race_events.link_workout(conn, event, session)
    events = _events(ical_feed.render(runtime.engine, TODAY, HORIZON_END, tr=NL))
    same_day = [e for e in events.values() if e["DTSTART"].dt == day]
    assert len(same_day) == 1
    only = same_day[0]
    assert str(only["UID"]) == ical_feed.uid("session", session)
    assert "Main set" in str(only["DESCRIPTION"])  # the workout is kept
    assert "19:00" in str(only["DESCRIPTION"]) and "Synthetic Club" in str(only["DESCRIPTION"])


def test_a_repeating_training_linked_per_date_is_one_event_per_date(runtime) -> None:
    _plan(runtime)
    first = TODAY + timedelta(days=1)
    event = _training_event(runtime, first, repeat={"freq": "weekly"})
    sessions = {}
    for week in range(2):
        day = first + timedelta(weeks=week)
        sessions[day] = _add(runtime, day, name="Training geven 60'")
        with runtime.engine.begin() as conn:
            race_events.link_workout(conn, f"{event}@{day.isoformat()}", sessions[day])
    events = _events(ical_feed.render(runtime.engine, TODAY, HORIZON_END, tr=NL))
    for day in sessions:
        assert len([e for e in events.values() if e["DTSTART"].dt == day]) == 1


def test_a_training_without_a_workout_yet_and_other_events_stay(runtime) -> None:
    _plan(runtime)
    day = TODAY + timedelta(days=2)
    _add(runtime, day, name="Duurloop 45'")
    _training_event(runtime, day)  # no workout linked, no coached session: its own item
    events = _events(ical_feed.render(runtime.engine, TODAY, HORIZON_END, tr=NL))
    assert len([e for e in events.values() if e["DTSTART"].dt == day]) == 2


def test_a_coaching_event_and_the_plans_own_training_geven_session_are_one(runtime) -> None:
    """The plan's own "Training geven" session and the coaching event of that day, not yet
    linked, are the same moment."""
    _plan(runtime)
    day = TODAY + timedelta(days=2)
    session = _add(runtime, day, name="Training geven 60'")
    _training_event(runtime, day)
    events = _events(ical_feed.render(runtime.engine, TODAY, HORIZON_END, tr=NL))
    same_day = [e for e in events.values() if e["DTSTART"].dt == day]
    assert [str(e["UID"]) for e in same_day] == [ical_feed.uid("session", session)]


def test_folding_never_splits_a_character() -> None:
    line = "DESCRIPTION:" + "é" * 80
    folded = ical_feed.fold(line)
    parts = folded.split("\r\n ")
    assert "".join(parts) == line
    assert all(len(p.encode()) <= 75 for p in parts)
    assert ical_feed.escape("a;b,c\\d\ne") == "a\\;b\\,c\\\\d\\ne"


@pytest.fixture
def public(runtime):
    settings = replace(runtime.settings, server={"public_url": "https://public.example.test"})
    opened = Runtime.open(settings)
    yield opened
    opened.close()


def test_the_secret_address_renew_stop_and_nothing_without_the_token(public, monkeypatch) -> None:
    # The feed shows the last PAST_DAYS from the real today; pin it to this test's day.
    monkeypatch.setattr("vibesynergy.api.app.today_in", lambda _tz: TODAY)
    _plan(public)
    _add(public, TODAY + timedelta(days=2))
    app = TestClient(create_app(public, with_mcp=False), base_url="https://public.example.test")
    assert ical_feed.address(public.settings) is None
    assert app.get("/vibesynergy/calendar/anything.ics").status_code == 404
    first = ical_feed.renew(public.settings)
    url = ical_feed.address(public.settings)
    assert url == f"https://public.example.test/vibesynergy/calendar/{first}.ics"
    for path in (f"/vibesynergy/calendar/{first}.ics", f"/calendar/{first}.ics"):
        reply = app.get(path)
        assert reply.status_code == 200, path
        assert reply.headers["content-type"].startswith("text/calendar")
        assert b"BEGIN:VEVENT" in reply.content
    wrong = app.get(f"/vibesynergy/calendar/{first[:-2]}xx.ics")
    assert wrong.status_code == 404 and b"VEVENT" not in wrong.content
    assert app.get(f"/vibesynergy/calendar/{first}").status_code == 404  # no .ics
    # Renewing: the old address stops working at once.
    second = ical_feed.renew(public.settings)
    assert second != first
    assert app.get(f"/vibesynergy/calendar/{first}.ics").status_code == 404
    assert app.get(f"/vibesynergy/calendar/{second}.ics").status_code == 200
    ical_feed.stop(public.settings)
    assert app.get(f"/vibesynergy/calendar/{second}.ics").status_code == 404


def test_settings_shows_renews_and_stops_the_feed(public) -> None:
    portal = TestClient(create_portal_app(public), base_url="http://localhost")
    shown = portal.get("/api/ical_feed", headers=HEADERS).json()["data"]
    assert shown == {"url": None, "active": False, "public_address": True}
    made = portal.post("/api/ical_feed/renew", json={}, headers=HEADERS).json()["data"]
    assert made["active"] and made["url"].endswith(".ics")
    again = portal.post("/api/ical_feed/renew", json={}, headers=HEADERS).json()["data"]
    assert again["url"] != made["url"]
    off = portal.post("/api/ical_feed/stop", json={}, headers=HEADERS).json()["data"]
    assert off["active"] is False and off["url"] is None


def test_without_a_public_address_there_is_no_link(runtime) -> None:
    portal = TestClient(create_portal_app(runtime), base_url="http://localhost")
    shown = portal.get("/api/ical_feed", headers=HEADERS).json()["data"]
    assert shown["public_address"] is False and shown["url"] is None
