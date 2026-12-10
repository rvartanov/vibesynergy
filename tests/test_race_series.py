"""Repeating events (#424, part 1): one series row whose dates are worked out on read, with
a date skipped or changed on its own, "this and following" and "all"; every reader sees the
dates inside its window, an open-ended series stays bounded (reads and the intervals.icu
mirror), the kind decides the effect, an empty workout is never sent, and the AI coach's
tool makes one series. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_coach_roles import RIDE
from test_coach_roles import rt as rt
from test_mcp_today import call
from test_race_events import HEADERS, FakeIcu, _icu

from vibesynergy.coach_runner import replan
from vibesynergy.core.timeutil import Window, today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    calendar_mirror,
    ical_feed,
    plan,
    plan_changes,
    plan_model,
    race_events,
    race_mirror,
    race_series,
    races,
)
from vibesynergy.store.schema import calendar_item, plan_session

TUESDAY = ["TU"]


def _today(runtime) -> date:
    return today_in(runtime.settings.timezone)


def _next(day: date, weekday: int) -> date:
    return day + timedelta(days=(weekday - day.weekday()) % 7)


def _rows(runtime) -> list[dict[str, Any]]:
    with runtime.engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(calendar_item)).mappings()]


def _series(runtime, *, start: date, rule: dict[str, Any], **extra: Any) -> str:
    values = {
        "kind": "group_training",
        "name": "Run group training",
        "date": start,
        "start_time": "18:30",
        "duration_min": 75,
        "repeat": rule,
        **extra,
    }
    return race_events.add(runtime.engine, values, reason="weekly", author="test")["race"]["id"]


# The rule and its dates (no database) -----------------------------------------------------


def _series_row(start: date, rule: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "id": "s",
        "kind": "group_training",
        "name": "Run group training",
        "date": start,
        "end_date": None,
        "start_time": "18:30",
        "repeat": race_series.check(rule, start),
        "series_id": None,
        "occurrence": None,
        "links": {},
        "deleted_at": None,
        **extra,
    }


def test_weekly_dates_keep_their_day_and_time_across_summer_time() -> None:
    # Summer time starts on the last Sunday of March in many time zones: dates and the
    # local start time do not move.
    start = date(2027, 3, 16)  # a Tuesday
    row = _series_row(start, {"byday": TUESDAY, "until": "2027-04-13"})
    found = race_series.expand([row], start, date(2027, 4, 30), start)
    assert [r["date"] for r in found] == [date(2027, 3, d) for d in (16, 23, 30)] + [
        date(2027, 4, 6),
        date(2027, 4, 13),
    ]
    assert {r["start_time"] for r in found} == {"18:30"}
    assert {r["date"].weekday() for r in found} == {1}
    assert found[0]["id"] == "s@2027-03-16" and found[0]["series_id"] == "s"


def test_every_other_week_over_the_year_end_with_a_skip_and_a_moved_date() -> None:
    start = date(2027, 12, 21)  # a Tuesday
    rule = {"byday": ["TU", "TH"], "interval": 2, "exdates": ["2028-01-04"]}
    row = _series_row(start, rule)
    moved = {
        **row,
        "id": "s@2028-01-06",
        "series_id": "s",
        "occurrence": date(2028, 1, 6),
        "date": date(2028, 1, 7),
        "start_time": "19:00",
        "repeat": None,
    }
    found = race_series.expand([row, moved], start, date(2028, 1, 31), start)
    got = [(r["date"], r["id"], r["start_time"]) for r in found]
    assert got == [
        (date(2027, 12, 21), "s@2027-12-21", "18:30"),
        (date(2027, 12, 23), "s@2027-12-23", "18:30"),
        # 2028-01-04 is skipped; the Thursday of that week moved to Friday at 19:00
        (date(2028, 1, 7), "s@2028-01-06", "19:00"),
        (date(2028, 1, 18), "s@2028-01-18", "18:30"),
        (date(2028, 1, 20), "s@2028-01-20", "18:30"),
    ]
    assert found[2]["changed"] is True and found[0]["changed"] is False
    assert race_series.text(row["repeat"]) == "FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,TH"


def test_the_rule_is_checked() -> None:
    start = date(2027, 1, 5)
    assert race_series.check(None, start) is None and race_series.check({}, start) is None
    assert race_series.check({"byday": [1, "th"]}, start)["byday"] == ["TU", "TH"]
    assert race_series.check({}, start) is None
    assert race_series.check({"interval": "1"}, start)["byday"] == ["TU"]  # its own weekday
    for bad, words in (
        ({"freq": "MONTHLY"}, "weekly"),
        ({"interval": 0}, "1 to 52"),
        ({"byday": ["XX"]}, "MO, TU"),
        ({"until": "2026-12-31"}, "before the first"),
        ("weekly", "object"),
    ):
        with pytest.raises(race_series.RepeatError, match=words):
            race_series.check(bad, start)
    rule = {"byday": TUESDAY, "until": "2027-06-29"}
    assert race_series.text(race_series.check(rule, start)) == "FREQ=WEEKLY;BYDAY=TU;UNTIL=20270629"
    # A new rule from a form keeps the skipped dates; {} stops the repeat.
    current = race_events.validate(
        {"kind": "other", "name": "C", "date": start, "repeat": {**rule, "exdates": ["2027-01-12"]}}
    )
    kept = race_events.validate({"repeat": {"byday": ["TU", "TH"]}}, current)
    assert kept["repeat"]["exdates"] == ["2027-01-12"]
    assert race_events.validate({"repeat": {}}, current)["repeat"] is None
    with pytest.raises(race_events.RaceError, match="does not repeat"):
        race_events.validate({"name": "R", "date": start, "sport": "run", "repeat": rule})
    with pytest.raises(race_events.RaceError, match="lasts one day"):
        race_events.validate(
            {"kind": "camp", "name": "C", "date": start, "end_date": "2027-01-07", "repeat": rule}
        )
    with pytest.raises(race_events.RaceError, match="minutes"):
        race_events.validate(
            {"kind": "other", "name": "C", "date": start, "session": {"sport": "run"}}
        )


def test_an_open_ended_series_is_bounded() -> None:
    today = date(2027, 1, 4)
    row = _series_row(date(2020, 1, 7), {"byday": TUESDAY})
    found = race_series.expand([row], today, None, today)
    assert len(found) in (52, 53)
    assert found[-1]["date"] <= today + timedelta(days=race_series.READ_DAYS)
    every_day = _series_row(date(1990, 1, 1), {"byday": list(race_series.WEEKDAYS)})
    assert len(
        race_series.dates(every_day["repeat"], date(1990, 1, 1), date(1990, 1, 1), today)
    ) == (race_series.MAX_OCCURRENCES)
    mirrored = race_series.mirror_rows([row], set(), today)
    assert len(mirrored) == 8
    assert max(r["date"] for r in mirrored) <= today + timedelta(days=race_series.MIRROR_DAYS)


# The AI coach's tool and every reader ------------------------------------------------------


def test_the_coach_tool_makes_one_series_and_every_reader_sees_its_dates(rt) -> None:
    today = _today(rt)
    tuesday = _next(today + timedelta(days=1), 1)
    out = call(
        rt,
        "vibesynergy_event_add",
        reason="Every Tuesday I give a training",
        kind="group_training",
        name="Run group training",
        date=tuesday.isoformat(),
        start_time="18:30",
        duration_min=75,
        repeat={"byday": TUESDAY},
        session={"sport": "run", "duration_min": 60},
    )["data"]
    ident = out["race"]["id"]
    assert out["race"]["rrule"] == "FREQ=WEEKLY;BYDAY=TU"
    assert [r["id"] for r in _rows(rt)] == [ident]  # one row, not one per date
    # MCP listing: one item with its dates in the window.
    listed = call(rt, "vibesynergy_races", end=(tuesday + timedelta(days=21)).isoformat())
    (item,) = listed["data"]["items"]
    assert [o["date"] for o in item["occurrences"]] == [
        (tuesday + timedelta(weeks=n)).isoformat() for n in range(4)
    ]
    assert item["next"] == tuesday.isoformat()
    assert item["effect"]["counts_as_load"] is True and item["effect"]["blocks_day"] is False
    assert item["occurrences"][0]["session"]["state"] == "empty"
    # The AI coach's state: the event once.
    state = call(rt, "vibesynergy_coach_state")["data"]
    assert [e["name"] for e in state["events"]] == ["Run group training"]
    # Calendar rows (plan views, Today, the builder): one per Tuesday in the window.
    rows = races.event_rows(rt.engine, tuesday, tuesday + timedelta(days=20), today=today)
    assert [r["date"] for r in rows] == [tuesday + timedelta(weeks=n) for n in range(3)]
    assert rows[1]["source_id"] == f"{ident}@{(tuesday + timedelta(weeks=1)).isoformat()}"
    assert rows[0]["effect"]["duration_min"] == 60 and rows[0]["session"]["state"] == "empty"
    shown = plan.plan(rt.engine, Window(tuesday, tuesday + timedelta(days=13)), today)
    events = [i for i in shown["items"] if i["kind"] == "event"]
    assert [e["date"] for e in events] == [
        tuesday.isoformat(),
        (tuesday + timedelta(weeks=1)).isoformat(),
    ]
    # The calendar feed and the CalDAV mirror: a date each, within their bound.
    feed = ical_feed.render(rt.engine, today, today + timedelta(days=14), tr=lambda s, **k: s)
    assert feed.count(b"SUMMARY:Run group training") in (52, 53)
    desired, _ = calendar_mirror.load_desired(rt.engine, today)
    keys = [d.origin_id for d in desired if "event:" in d.origin_id]
    assert keys and all(f"{ident}@" in k for k in keys)
    # An event that is no race never rebuilds the plan (#424): not in the replan's
    # fingerprint.
    assert ident not in replan._races(replan._race_rows(rt, today))  # pyright: ignore[reportPrivateUsage]


def test_the_mirror_copies_eight_weeks_and_removes_a_skipped_date(rt) -> None:
    _icu(rt, [])
    today = _today(rt)
    tuesday = _next(today + timedelta(days=1), 1)
    ident = _series(
        rt, start=tuesday, rule={"byday": TUESDAY}, session={"sport": "run", "duration_min": 60}
    )
    client = FakeIcu()
    out = race_mirror.mirror(rt.engine, client, today=today)
    wanted = [
        f"{ident}@{(tuesday + timedelta(weeks=n)).isoformat()}"
        for n in range(10)
        if tuesday + timedelta(weeks=n) <= today + timedelta(days=race_series.MIRROR_DAYS)
    ]
    assert out["created"] == wanted and out["errors"] == []
    # An empty workout is never sent as a workout: each date is a note.
    assert {e["category"] for e in client.events.values()} == {"NOTE"}
    assert all("workout_doc" not in e and "steps" not in e for e in client.events.values())
    client.calls.clear()
    assert race_mirror.mirror(rt.engine, client, today=today)["unchanged"] == len(wanted)
    assert client.calls == []
    # Skip only the second date: its copy goes, the others stay.
    race_events.delete(rt.engine, wanted[1], reason="no training", author="t", scope="one")
    out = race_mirror.mirror(rt.engine, client, today=today)
    assert out["removed"] == [wanted[1]] and out["created"] == []
    # Change only the third date's time: that copy follows.
    race_events.change(
        rt.engine, wanted[2], {"start_time": "19:00"}, reason="later", author="t", scope="one"
    )
    out = race_mirror.mirror(rt.engine, client, today=today)
    assert out["updated"] == [wanted[2]]
    # Delete the whole series: every copy goes.
    race_events.delete(rt.engine, ident, reason="stopped", author="t")
    out = race_mirror.mirror(rt.engine, client, today=today)
    assert sorted(out["removed"]) == sorted(w for w in wanted if w != wanted[1])
    assert client.events == {}


def test_only_this_one_this_and_following_and_all_with_undo(rt) -> None:
    today = _today(rt)
    tuesday = _next(today + timedelta(days=1), 1)
    ident = _series(rt, start=tuesday, rule={"byday": TUESDAY})
    second, third = (f"{ident}@{(tuesday + timedelta(weeks=n)).isoformat()}" for n in (1, 2))
    window = (tuesday, tuesday + timedelta(weeks=5))

    def dates() -> list[tuple[str, str | None]]:
        rows = races.event_rows(rt.engine, *window, today=today)
        return [(r["date"].isoformat(), r["extra"].get("start_time")) for r in rows]

    with pytest.raises(race_events.RaceError, match="scope"):
        race_events.change(rt.engine, second, {"start_time": "19:00"}, reason="x", author="t")
    # Only this one: a row of its own, the series is untouched.
    one = race_events.change(
        rt.engine, second, {"start_time": "19:00"}, reason="later", author="t", scope="one"
    )
    assert one["race"]["id"] == second and _rows(rt)[0]["repeat"]["exdates"] == []
    assert dates()[1] == ((tuesday + timedelta(weeks=1)).isoformat(), "19:00")
    # Undo gives the date back to the series.
    race_events.revert(rt.engine, one["audit_id"], reason="undo", author="t")
    assert dates()[1][1] == "18:30"
    # All: the series itself; moving every date goes through the days.
    with pytest.raises(race_events.RaceError, match="repeat days"):
        race_events.change(
            rt.engine,
            second,
            {"date": (tuesday + timedelta(days=8)).isoformat()},
            reason="x",
            author="t",
            scope="all",
        )
    race_events.change(
        rt.engine, second, {"start_time": "18:00"}, reason="earlier", author="t", scope="all"
    )
    assert {t for _, t in dates()} == {"18:00"}
    # This and following: the series ends the day before, a new one carries the change.
    split = race_events.change(
        rt.engine,
        third,
        {"name": "Run group training (summer)", "start_time": "20:00"},
        reason="summer",
        author="t",
        scope="following",
    )
    assert split["ended"] == ident and len(split["audit_ids"]) == 2
    rows = races.event_rows(rt.engine, *window, today=today)
    assert [r["title"] for r in rows][:3] == ["Run group training"] * 2 + [
        "Run group training (summer)"
    ]
    assert len(rows) == 6
    # Delete this and following on the new series' second date; then skip one date.
    new = split["race"]["id"]
    fourth = f"{new}@{(tuesday + timedelta(weeks=3)).isoformat()}"
    race_events.delete(rt.engine, fourth, reason="end", author="t", scope="following")
    assert len(races.event_rows(rt.engine, *window, today=today)) == 3
    race_events.delete(
        rt.engine, f"{ident}@{tuesday.isoformat()}", reason="x", author="t", scope="one"
    )
    assert [d for d, _ in dates()] == [(tuesday + timedelta(weeks=n)).isoformat() for n in (1, 2)]


def test_the_kind_decides_the_effect() -> None:
    method = {"events": {"camp": {"train": True}, "tocht": {"train": False}}}
    kinds = {
        "kinds": {
            "tocht": {"load": "hard", "hard_day": True, "day_after": "easy"},
            "coaching_session": {"load": "easy", "hard_day": False, "day_after": "normal"},
            "other": {"hard_day": False, "day_after": "normal"},
        }
    }
    effect = race_events.effect
    assert effect({"kind": "unavailable"}, method, kinds)["blocks_day"] is True
    assert effect({"kind": "unavailable"}, method, kinds)["counts_as_load"] is False
    assert effect({"kind": "camp"}, method, kinds)["blocks_day"] is False
    assert effect({"kind": "camp"}, {"events": {"camp": {"train": False}}})["blocks_day"] is True
    giving = effect({"kind": "coaching_session", "duration_min": 75}, method, kinds)
    assert giving == {
        "blocks_day": False,
        "counts_as_load": True,
        "load": "easy",
        "hard_day": False,
        "day_after": "normal",
        "duration_min": 75,
    }
    walk = effect({"kind": "tocht"}, method, kinds)
    assert walk["blocks_day"] and walk["counts_as_load"] and walk["hard_day"]
    assert (walk["load"], walk["day_after"]) == ("hard", "easy")
    # Without the KB rule every value is unknown, and the rule is named.
    assert effect({"kind": "coaching_session"}, {})["rule_missing"] == "kinds.coaching_session"
    assert effect({"kind": "coaching_session"}, {})["counts_as_load"] is False
    other = effect(
        {"kind": "other", "session": {"sport": "run", "duration_min": 45}}, method, kinds
    )
    assert other["counts_as_load"] is True and other["duration_min"] == 45
    assert other["load"] is None and "rule_missing" not in other
    assert effect({"kind": "other"}, method, kinds)["counts_as_load"] is False


def test_the_kb_article_gives_every_event_kind_its_values() -> None:
    """The maintainer's model of 07-12-2026: what each kind does is coaching content, in the KB
    article ``event-kinds`` (with its seed), never in code."""
    from pathlib import Path

    from vibesynergy.query import event_kinds, kb_seeds, season_method

    docs = Path(__file__).parents[1] / "docs" / "kb"
    kinds = season_method.parse((docs / "event-kinds.md").read_text())
    for kind in race_events.EVENT_KINDS:
        assert event_kinds.missing(kinds, kind) is None, kind
    assert event_kinds.rule(kinds, "tocht") == {
        "load": "hard",
        "hard_day": True,
        "day_after": "easy",
    }
    assert event_kinds.rule(kinds, "coaching_session")["load"] == "moderate"
    assert event_kinds.rule(kinds, "coaching_session")["hard_day"] is False
    assert event_kinds.SLUG in {s.slug for s in kb_seeds.load()}
    # A tocht day holds no other training (the season method's [events]).
    method = season_method.parse((docs / "season-method.md").read_text())
    assert not season_method.trains_on(method, "tocht")
    assert season_method.trains_on(method, "coaching_session")


def test_the_workout_made_for_one_date_is_linked_to_that_date(rt) -> None:
    today = _today(rt)
    tuesday = _next(today + timedelta(days=1), 1)
    start = today - timedelta(days=today.weekday())
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=55),
        reason="new",
        author="athlete",
    )
    ident = _series(
        rt,
        start=tuesday,
        rule={"byday": TUESDAY},
        kind="group_training",  # a note has no workout (#424 sport addendum)
        session={"sport": "ride", "duration_min": 60},
    )
    (row,) = races.event_rows(rt.engine, tuesday, tuesday, today=today)
    assert row["session"] == {"sport": "ride", "duration_min": 60, "state": "empty"}
    with rt.engine.connect() as conn:
        assert conn.execute(select(plan_session)).first() is None  # nothing to send
    made = plan_model.set_session(
        rt.engine,
        session_id=None,
        day=tuesday,
        name="Ride with the group",
        sport="Ride",
        description=RIDE,
        reason="made for the event",
        author="athlete",
    )
    # A session on the same day is no longer guessed to be the item's (#424 phase d1).
    (row,) = races.event_rows(rt.engine, tuesday, tuesday, today=today)
    assert row["session"]["state"] == "empty"
    occurrence = race_series.occurrence_id(ident, tuesday)
    linked = race_events.make_workout(
        rt.engine, occurrence, name="Ride with the group", description=RIDE, author="athlete"
    )
    assert linked["session_id"] != made["session_id"]
    (row,) = races.event_rows(rt.engine, tuesday, tuesday, today=today)
    assert (
        row["session"]["state"] == "filled" and row["session"]["session_id"] == linked["session_id"]
    )
    # The date has no row of its own: the series keeps its link, and the date stays plain.
    with rt.engine.connect() as conn:
        links = conn.execute(
            select(calendar_item.c.links).where(calendar_item.c.id == ident)
        ).scalar()
        dated = conn.execute(
            select(calendar_item.c.id).where(calendar_item.c.series_id == ident)
        ).first()
    assert links["workouts"] == {tuesday.isoformat(): linked["session_id"]}
    assert dated is None
    nxt = tuesday + timedelta(weeks=1)
    (later,) = races.event_rows(rt.engine, nxt, nxt, today=today)
    assert later["session"]["state"] == "empty"
    assert ident in later["source_id"]


def test_the_portal_and_the_preview_take_a_scope(rt) -> None:
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    today = _today(rt)
    tuesday = _next(today + timedelta(days=1), 1)
    form = {
        "kind": "group_training",
        "name": "Run group training",
        "date": tuesday.isoformat(),
        "start_time": "18:30",
        "duration_min": "75",
        "repeat": {"byday": TUESDAY, "until": (tuesday + timedelta(weeks=3)).isoformat()},
    }
    added = client.post("/api/races", json=form, headers=HEADERS)
    assert added.status_code == 200, added.text
    ident = added.json()["data"]["race"]["id"]
    (item,) = client.get("/api/races").json()["data"]["items"]
    assert len(item["occurrences"]) == 4
    second = item["occurrences"][1]["id"]
    refused = client.post(f"/api/races/{second}/delete", headers=HEADERS)
    assert refused.status_code == 400 and refused.json()["code"] == "scope"
    done = client.post(f"/api/races/{second}/delete?scope=one", headers=HEADERS)
    assert done.status_code == 200, done.text
    (item,) = client.get("/api/races").json()["data"]["items"]
    assert len(item["occurrences"]) == 3
    # A change from the old form (no repeat field) keeps the repeat.
    kept = client.post(
        f"/api/races/{ident}",
        json={**form, "repeat": None, "notes": "Bring cones"},
        headers=HEADERS,
    )
    assert kept.status_code == 200, kept.text
    assert _rows(rt)[0]["repeat"]["byday"] == TUESDAY
    # The preview's check: a date of a series needs its scope; then it previews in memory.
    third = item["occurrences"][1]["id"]
    with pytest.raises(plan_changes.ChangeError, match="scope"):
        plan_changes.check(
            rt.engine,
            {"subject": "race", "action": "change", "id": third, "values": {"start_time": "19:00"}},
        )
    edit = plan_changes.check(
        rt.engine,
        {
            "subject": "race",
            "action": "change",
            "id": third,
            "values": {"start_time": "19:00"},
            "scope": "one",
        },
    )
    _, rows = plan_changes._pending(rt.engine, rt.settings.data_dir, [edit])  # pyright: ignore[reportPrivateUsage]
    assert {r["id"] for r in rows} >= {third}
    with races.pending(rows):
        shown = races.event_rows(rt.engine, tuesday, tuesday + timedelta(weeks=3), today=today)
    assert [r["extra"]["start_time"] for r in shown if r["source_id"] == third] == ["19:00"]
    assert len(_rows(rt)) == 1  # nothing written by the preview
