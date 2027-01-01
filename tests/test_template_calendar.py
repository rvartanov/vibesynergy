"""A plan from a template in the calendar, the season chart and Today: a club training is one
item, a holiday no load week and a test an important workout. All names and dates are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from test_template_hours import _full_life
from test_template_season import (  # noqa: F401 - fixtures
    HALF,
    MONDAY,
    _apply,
    _rows,
    _settings,
    _stamp,
    _thresholds,
    _trained,
    on,
    seeded,
)

from vibesynergy import i18n
from vibesynergy.query import (
    calendar_items,
    calendar_mirror,
    fixed_events,
    ical_feed,
    plan_model,
    race_events,
    schedule,
    season_chart,
    start_page,
    training_plan,
)

CLUB = MONDAY + timedelta(days=3)
RACE = MONDAY + timedelta(weeks=11, days=6)
AWAY = RACE - timedelta(weeks=5, days=6)


@pytest.fixture
def plan(runtime, on, seeded):  # noqa: F811
    _full_life(runtime, "10k")
    return runtime


def _calendar(rt: Any, start: date, end: date) -> dict[str, Any]:
    return schedule.calendar(rt.engine, start, end, MONDAY)


def _club(rt: Any, day: date) -> dict[str, Any]:
    """The session the plan made of the club training of ``day``."""
    (row,) = [r for r in _rows(rt) if r["date"] == day and _stamp(r)["id"] == "fixed"]
    return row


def test_a_club_training_is_one_item_of_the_calendar(plan):
    """The athlete's own moment carries the session, so the week and the month show it once."""
    found = _calendar(plan, MONDAY, MONDAY + timedelta(days=13))
    clubs = {e["date"]: e for e in found["events"] if e["kind"] == "group_training"}
    assert len(clubs) == 2
    for day, event in clubs.items():
        session = _club(plan, date.fromisoformat(day))
        assert event["id"] and event["workout_id"] == session["id"]


def test_a_club_session_moved_to_another_day_is_an_item_of_its_own(plan):
    row = _club(plan, CLUB)
    plan_model.move_session(
        plan.engine,
        session_id=row["id"],
        day=CLUB + timedelta(days=1),
        reason="made up",
        author="athlete",
    )
    events = _calendar(plan, CLUB, CLUB + timedelta(days=1))["events"]
    assert [e["workout_id"] for e in events if e["kind"] == "group_training"] == [None]
    days = {d["date"]: d["items"] for d in start_page.upcoming(plan.engine, MONDAY)["days"]}
    assert "event" in [i["kind"] for i in days[str(CLUB)]]


def test_today_names_a_club_training_once(plan):
    days = {d["date"]: d["items"] for d in start_page.upcoming(plan.engine, MONDAY)["days"]}
    name = _club(plan, CLUB)["name"]
    assert [i["kind"] for i in days[str(CLUB)] if i["title"] == name] == ["workout"]
    assert "event" not in [i["kind"] for i in days[str(CLUB)]]


def test_a_holiday_is_no_load_week(plan):
    weeks = _calendar(plan, AWAY - timedelta(weeks=2), RACE)["weeks"]
    assert [w["start"] for w in weeks if w["away"]] == [str(AWAY)]
    assert all(w["number"] and w["phase"] and w["kind"] for w in weeks)
    for found in (
        training_plan.overview(plan.engine, MONDAY)["weeks"],
        season_chart.season(plan.engine, MONDAY, data_dir=plan.settings.data_dir)["weeks"],
    ):
        assert [w["start"] for w in found if w.get("away")] == [str(AWAY)]


def test_a_week_with_a_test_has_an_important_day(runtime, on, seeded):  # noqa: F811
    plan = runtime
    _trained(plan, (1, 60), (3, 55), (5, 45), (6, 95))
    _thresholds(plan)
    _settings(plan, **{**HALF, "weeks": 18, "training_days": [1, 3, 5, 6]})
    _apply(plan)
    tests = {
        r["id"] for r in _rows(plan) if (_stamp(r).get("measured") or {}).get("role") == "test"
    }
    assert tests
    weeks = season_chart.season(plan.engine, MONDAY, data_dir=plan.settings.data_dir)["weeks"]
    marked = {s["id"] for w in weeks for s in w["sessions"] if s["key"]}
    assert tests <= marked


def _items(rt: Any, day: date) -> list[dict[str, Any]]:
    return calendar_items.items(rt.engine, day, day, MONDAY)


def test_the_club_training_opens_with_its_session_and_can_be_skipped(plan):
    """One link, for every reader: the sheet has the steps of the session and its Skip, and the
    list of the calendar has no second item for it."""
    session = _club(plan, CLUB)
    (mine,) = [i for i in _items(plan, CLUB) if i["kind"] == "group_training"]
    assert mine["workout"]["state"] == "filled"
    assert mine["workout"]["session_id"] == session["id"] and mine["workout"]["description"]
    assert mine["can"]["skip"] is True
    assert calendar_items.plan_item_id(session["id"]) not in [i["id"] for i in _items(plan, CLUB)]
    assert calendar_items.item(plan.engine, f"plan:{session['id']}", MONDAY) is None
    assert calendar_items.owner_of(plan.engine, session["id"]) == mine["id"]
    plan_model.skip_session(plan.engine, session_id=session["id"], reason="made up", author="me")
    (mine,) = [i for i in _items(plan, CLUB) if i["kind"] == "group_training"]
    assert mine["workout"]["state"] == "empty" and mine["can"]["skip"] is False


def test_a_club_session_on_another_day_is_listed_as_an_item_of_its_own(plan):
    row, other = _club(plan, CLUB), CLUB + timedelta(days=1)
    plan_model.move_session(
        plan.engine, session_id=row["id"], day=other, reason="made up", author="athlete"
    )
    assert calendar_items.plan_item_id(row["id"]) in [i["id"] for i in _items(plan, other)]
    assert calendar_items.item(plan.engine, f"plan:{row['id']}", MONDAY) is not None
    assert calendar_items.owner_of(plan.engine, row["id"]) is None


def test_a_workout_for_the_club_training_replaces_its_session(plan):
    """It was planned a second time beside the session the plan already had."""
    session = _club(plan, CLUB)
    (mine,) = [i for i in _items(plan, CLUB) if i["kind"] == "group_training"]
    made = race_events.make_workout(
        plan.engine, mine["id"], name="Hills", description="- 50m 70%", author="athlete"
    )
    assert made["session_id"] == session["id"]
    runs = [r for r in _rows(plan) if r["date"] == CLUB and r["sport"] == "Run"]
    assert [r["name"] for r in runs] == ["Hills"]
    _apply(plan)
    runs = [r for r in _rows(plan) if r["date"] == CLUB and r["sport"] == "Run"]
    assert len(runs) == 1


def test_an_event_stays_when_its_own_workout_moves_to_another_day(plan):
    """Today, the feed and the copied calendar: each has the event on its day and the workout
    on the other."""
    other = CLUB + timedelta(days=1)
    (mine,) = [i for i in _items(plan, CLUB) if i["kind"] == "group_training"]
    made = race_events.make_workout(
        plan.engine, mine["id"], name="Hills", description="- 50m 70%", author="athlete"
    )
    ident = made["session_id"]

    def shown() -> tuple[list[Any], bool, list[Any]]:
        days = {d["date"]: d["items"] for d in start_page.upcoming(plan.engine, CLUB)["days"]}
        today = [
            (d, i["kind"])
            for d in (str(CLUB), str(other))
            for i in days[d]
            if i["title"] in ("Hills", mine["title"])
        ]
        feed = ical_feed.render(
            plan.engine, MONDAY, MONDAY + timedelta(days=14), tr=i18n.Translator("en")
        ).decode()
        feed = feed.replace("\r\n ", "")
        assert ical_feed.uid("session", ident) in feed
        wanted, _ = calendar_mirror.load_desired(plan.engine, MONDAY)
        keys = (f"vs:session:{ident}", f"vs:event:{mine['id']}")
        copied = [(str(d.day), d.origin_id) for d in wanted if d.origin_id in keys]
        return today, ical_feed.uid("event", mine["id"]) in feed, copied

    assert shown() == ([(str(CLUB), "workout")], False, [(str(CLUB), f"vs:session:{ident}")])
    plan_model.move_session(
        plan.engine, session_id=ident, day=other, reason="made up", author="athlete"
    )
    today, in_feed, copied = shown()
    assert today == [(str(CLUB), "event"), (str(other), "workout")]
    assert in_feed
    assert sorted(copied) == [
        (str(CLUB), f"vs:event:{mine['id']}"),
        (str(other), f"vs:session:{ident}"),
    ]


def test_only_a_workout_that_can_go_is_offered_to_be_removed(plan):
    """Of a fixed moment of the plan form the plan's session comes back at the next build."""
    (mine,) = [i for i in _items(plan, CLUB) if i["kind"] == "group_training"]
    series = mine["id"].split("@")[0]

    def can() -> bool:
        row = race_events.get(plan.engine, mine["id"])
        assert row is not None
        state = race_events.session_states(plan.engine, [row])[mine["id"]]
        return race_events.can_remove(plan.engine, row, state)

    assert can() is True  # an event of the calendar
    fixed_events._link(plan.engine, series, {"kind": "run"})
    assert can() is False
    race_events.make_workout(
        plan.engine, mine["id"], name="Hills", description="- 50m 70%", author="athlete"
    )
    assert can() is True  # the workout made for it


def test_an_event_without_its_workout_is_not_planned_again(plan):
    """The session the plan once made of it gives the event no workout back."""
    (mine,) = [i for i in _items(plan, CLUB) if i["kind"] == "group_training"]
    # An event of the calendar, not one that took over a fixed moment of the plan form.
    fixed_events._link(plan.engine, mine["id"].split("@")[0], None)
    assert race_events.session_states(plan.engine, [race_events.get(plan.engine, mine["id"])])
    race_events.change(
        plan.engine, mine["id"], {"session": {}}, reason="made up", author="me", scope="one"
    )
    (mine,) = [i for i in _items(plan, CLUB) if i["kind"] == "group_training"]
    assert mine["workout"] is None
    assert str(CLUB) not in [m["from"] for m in fixed_events.moments(plan.engine, CLUB, CLUB)]
    _apply(plan)
    assert not [r for r in _rows(plan) if r["date"] == CLUB and _stamp(r).get("id") == "fixed"]


def test_the_feed_and_the_copied_calendar_have_a_club_training_once(plan):
    session = _club(plan, CLUB)
    feed = ical_feed.render(
        plan.engine, MONDAY, MONDAY + timedelta(days=14), tr=i18n.Translator("en")
    ).decode()
    feed = feed.replace("\r\n ", "")
    (mine,) = [i for i in _items(plan, CLUB) if i["kind"] == "group_training"]
    # The session keeps the id that subscribers have; the moment is in its description.
    assert ical_feed.uid("session", session["id"]) in feed
    assert ical_feed.uid("event", mine["id"]) not in feed
    wanted, _ = calendar_mirror.load_desired(plan.engine, MONDAY)
    ids = [d.origin_id for d in wanted if d.day == CLUB]
    assert f"vs:session:{session['id']}" in ids
    assert not [i for i in ids if i.startswith("vs:event:")]


def test_today_knows_an_easy_run_with_strides_by_its_workout(plan):
    strides = {r["id"] for r in _rows(plan) if _stamp(r).get("id") == "run_strides"}
    assert strides
    rows = {r["id"]: r for r in _rows(plan)}
    days = sorted({rows[i]["date"] for i in strides})
    shown = start_page.upcoming(plan.engine, days[0])["days"][0]["items"]
    named = {i["title"]: i["strides"] for i in shown if i["kind"] == "workout"}
    for ident, row in rows.items():
        if row["date"] == days[0]:
            assert named[row["name"]] is (ident in strides)


def _club_event(rt: Any, day: date) -> dict[str, Any]:
    (event,) = [e for e in _calendar(rt, day, day)["events"] if e["kind"] == "group_training"]
    return event


def _ahead(rt: Any, day: date) -> list[dict[str, Any]]:
    days = {d["date"]: d["items"] for d in start_page.upcoming(rt.engine, CLUB)["days"]}
    return [i for i in days[str(day)] if i["sport"] in (None, "running", "run")]


def test_a_skipped_club_training_is_not_ahead_any_more(plan):
    row, title = _club(plan, CLUB), _club_event(plan, CLUB)["title"]
    assert _club_event(plan, CLUB)["away"] is None
    plan_model.skip_session(plan.engine, session_id=row["id"], reason="made up", author="portal")
    assert _club_event(plan, CLUB)["away"] == {"state": "skipped"}
    assert title not in [i["title"] for i in _ahead(plan, CLUB)]
    plan_model.put_back_session(
        plan.engine, session_id=row["id"], reason="made up", author="portal", today=MONDAY
    )
    assert _club_event(plan, CLUB)["away"] is None
    assert _ahead(plan, CLUB)


def test_a_club_training_says_where_its_workout_went(plan):
    other = CLUB + timedelta(days=1)
    row, title = _club(plan, CLUB), _club_event(plan, CLUB)["title"]
    plan_model.move_session(
        plan.engine, session_id=row["id"], day=other, reason="made up", author="portal"
    )
    assert _club_event(plan, CLUB)["away"] == {"state": "moved", "date": str(other)}
    (event,) = [i for i in _ahead(plan, CLUB) if i["title"] == title]
    assert event["kind"] == "event" and event["training_on"] == str(other)
