"""One model for calendar items, phase d1 (#424): the ``calendar_item`` table (migration
0104), the origin of every item and the explicit link between an item and its workout.
Synthetic data only."""

from __future__ import annotations

import json
from datetime import date, timedelta

from alembic import command
from sqlalchemy import create_engine, select, text

from vibesynergy.core.timeutil import today_in
from vibesynergy.query import plan_model, race_events, race_series, races, schedule
from vibesynergy.store import db
from vibesynergy.store.schema import calendar_item, plan_session

NOW = "2026-12-10T08:00:00.000000+00:00"
RUN = "Warmup\n- 10m 50-60%\n\nMain set\n- 15m 65-75%\n\nCooldown\n- 5m 50-60%"


def _item(conn, ident: str, day: str, **values) -> None:
    row = {
        "id": ident,
        "name": values.pop("name", ident),
        "date": day,
        "kind": values.pop("kind", "group_training"),
        "links": json.dumps(values.pop("links", {})),
        "origin": values.pop("origin", "vibesynergy"),
        "session": json.dumps(values["session"]) if values.get("session") else None,
        "repeat": json.dumps(values["repeat"]) if values.get("repeat") else None,
        "series_id": values.get("series_id"),
        "occurrence": values.get("occurrence"),
        "now": NOW,
    }
    conn.execute(
        text(
            "INSERT INTO race (id, subject_id, name, date, kind, links, origin, session, "
            "repeat, series_id, occurrence, created_at, updated_at) VALUES (:id, 1, :name, "
            ":date, :kind, :links, :origin, :session, :repeat, :series_id, :occurrence, "
            ":now, :now)"
        ),
        row,
    )


def _session(conn, ident: str, day: str, sport: str, name: str, workout=None) -> None:
    conn.execute(
        text(
            "INSERT INTO plan_session (id, plan_id, date, slot, sport, name, workout, status, "
            "version) VALUES (:id, 'season', :day, :id, :sport, :name, :workout, 'planned', 1)"
        ),
        {
            "id": ident,
            "day": day,
            "sport": sport,
            "name": name,
            "workout": json.dumps(workout or {"steps": []}),
        },
    )


def _before(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'm.sqlite'}")
    db.upgrade(engine, "0103")
    run = {"sport": "run", "duration_min": 60}
    ride = {"sport": "ride", "duration_min": 90}
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO plan (id, subject_id, name, status, current_version, updated_at) "
                "VALUES ('season', 1, 'Season', 'leading', 1, :now)"
            ),
            {"now": NOW},
        )
        # A race, and an event with its workout on its day (the name decides a tie).
        _item(conn, "race-1", "2027-03-07", kind="race", origin="migrated")
        _item(conn, "club", "2027-01-04", name="Club run", session=run)
        _session(conn, "s-other", "2027-01-04", "Run", "Other run")
        _session(conn, "s-club", "2027-01-04", "Run", "Club run")
        _session(conn, "s-tpl", "2027-01-04", "Run", "Club run", {"template": {"id": "x"}})
        # A weekly ride on Tuesdays, one date moved on its own, one date with a workout.
        rule = {"freq": "WEEKLY", "interval": 1, "byday": ["TU"]}
        _item(conn, "ride", "2027-01-05", name="Group ride", session=ride, repeat=rule)
        _item(
            conn,
            "ride@2027-01-12",
            "2027-01-13",
            name="Group ride",
            session=ride,
            series_id="ride",
            occurrence="2027-01-12",
        )
        _session(conn, "s-moved", "2027-01-13", "Ride", "Group ride")
        _session(conn, "s-date", "2027-01-19", "Ride", "Group ride")
        # From RunSynergy, a fixed moment, and one the AI coach added.
        _item(
            conn,
            "rs",
            "2027-01-06",
            kind="coaching_session",
            origin="runsynergy",
            links={"runsynergy": {"key": "k-1", "role": "coach", "dates": {}}},
        )
        _item(conn, "fixed", "2027-01-07", kind="coaching_session", origin="fixed_moment")
        _item(conn, "by-coach", "2027-01-08", kind="camp")
        _item(conn, "by-hand", "2027-01-09", kind="camp")
        for target, author in (("by-coach", "client:app-1"), ("by-hand", "user")):
            conn.execute(
                text(
                    "INSERT INTO audit_log (at, actor, action, detail, author, target) "
                    "VALUES (:now, 'race', 'race.add', '{}', :author, :target)"
                ),
                {"now": NOW, "author": author, "target": f"race:{target}"},
            )
    return engine


def _rows(engine, table: str) -> dict:
    with engine.connect() as conn:
        return {r.id: r for r in conn.execute(text(f"SELECT * FROM {table}"))}


def test_the_migration_renames_maps_the_origin_and_links_the_workouts(tmp_path) -> None:
    engine = _before(tmp_path)
    db.upgrade(engine, "0104")
    with engine.connect() as conn:
        names = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master"))}
    assert "race" not in names and "calendar_item" in names
    assert {"ix_calendar_item_date", "ix_calendar_item_series_id"} <= names
    got = _rows(engine, "calendar_item")
    assert len(got) == 8  # the same rows, the same ids
    assert {k: r.origin for k, r in got.items()} == {
        "race-1": "own",
        "club": "own",
        "ride": "own",
        "ride@2027-01-12": "own",
        "rs": "runsynergy",
        "fixed": "plan",
        "by-coach": "coach",
        "by-hand": "own",
    }
    assert got["club"].workout_id == "s-club"  # its name first; never a template's
    assert got["ride@2027-01-12"].workout_id == "s-moved"
    assert got["ride"].workout_id is None
    assert json.loads(got["ride"].links)["workouts"] == {"2027-01-19": "s-date"}
    assert got["race-1"].workout_id is None and got["rs"].workout_id is None


def test_the_migration_goes_back(tmp_path) -> None:
    engine = _before(tmp_path)
    db.upgrade(engine, "0104")
    cfg = db._alembic_config()  # pyright: ignore[reportPrivateUsage]
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0103")
    with engine.connect() as conn:
        names = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master"))}
    assert "calendar_item" not in names and {"race", "ix_race_date", "ix_race_series_id"} <= names
    got = _rows(engine, "race")
    assert "workout_id" not in got["club"]._fields
    assert got["fixed"].origin == "fixed_moment" and got["rs"].origin == "runsynergy"
    assert got["by-coach"].origin == "vibesynergy" and got["race-1"].origin == "vibesynergy"
    assert "workouts" not in json.loads(got["ride"].links)
    db.upgrade(engine, "0104")  # and up again
    assert _rows(engine, "calendar_item")["club"].workout_id == "s-club"


def test_the_origin_of_a_new_item_follows_who_made_it(runtime) -> None:
    day = (today_in(runtime.settings.timezone) + timedelta(days=20)).isoformat()
    mine = race_events.add(
        runtime.engine, {"name": "Camp", "date": day, "kind": "camp"}, reason="r", author="user"
    )["race"]
    coach = race_events.add(
        runtime.engine,
        {"name": "Hills", "date": day, "kind": "tocht"},
        reason="r",
        author="client:app-1",
    )["race"]
    assert (mine["origin"], coach["origin"]) == ("own", "coach")
    assert race_events.origin_for("ai_coach") == "coach"
    # A linked RunSynergy training shows as RunSynergy's; a legacy value still reads.
    linked = {"origin": "own", "links": {"runsynergy": {"role": "coach"}}}
    assert race_events.shown_origin(linked) == "runsynergy"
    assert race_events.shown_origin({"origin": "fixed_moment"}) == "plan"
    assert schedule.item_origin("coach") == "coach"


def _plan(runtime) -> date:
    today = today_in(runtime.settings.timezone)
    start = today - timedelta(days=today.weekday())
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=55),
        reason="new",
        author="athlete",
    )
    return start + timedelta(days=14)


def test_a_workout_made_for_an_item_is_linked_and_read_from_the_link(runtime) -> None:
    day = _plan(runtime)
    ident = race_events.add(
        runtime.engine,
        {
            "name": "Group run",
            "date": day.isoformat(),
            "kind": "group_training",
            "session": {"sport": "run", "duration_min": 30},
        },
        reason="r",
        author="user",
    )["race"]["id"]
    # A session of the same sport on that day is not the item's: nothing is guessed.
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name="Group run",
        sport="Run",
        description=RUN,
        reason="by hand",
        author="athlete",
    )
    (row,) = races.event_rows(runtime.engine, day, day, today=day)
    assert row["session"]["state"] == "empty"
    made = race_events.make_workout(
        runtime.engine, ident, name="", description=RUN, author="portal"
    )
    with runtime.engine.connect() as conn:
        stored = conn.execute(
            select(calendar_item.c.workout_id).where(calendar_item.c.id == ident)
        ).scalar()
    assert stored == made["session_id"]
    (row,) = races.event_rows(runtime.engine, day, day, today=day)
    assert row["session"]["state"] == "filled"
    assert row["session"]["session_id"] == made["session_id"]
    assert (
        race_events.public(race_events.get(runtime.engine, ident) or {})["workout_id"]
        == (made["session_id"])
    )
    # Made again: the same session is rewritten, no second one.
    again = race_events.make_workout(
        runtime.engine, ident, name="Group run 2", description=RUN, author="portal"
    )
    assert again["session_id"] == made["session_id"]
    # Skipped in the plan: the item's workout is empty again.
    plan_model.skip_session(
        runtime.engine, session_id=made["session_id"], reason="not today", author="athlete"
    )
    (row,) = races.event_rows(runtime.engine, day, day, today=day)
    assert row["session"]["state"] == "empty"


def test_a_series_date_keeps_its_link_through_a_change_of_its_own(runtime) -> None:
    day = _plan(runtime)
    ident = race_events.add(
        runtime.engine,
        {
            "name": "Track night",
            "date": day.isoformat(),
            "kind": "group_training",
            "session": {"sport": "run", "duration_min": 30},
            "repeat": {"byday": [race_series.WEEKDAYS[day.weekday()]]},
        },
        reason="r",
        author="user",
    )["race"]["id"]
    nxt = day + timedelta(weeks=1)
    occurrence = race_series.occurrence_id(ident, nxt)
    made = race_events.make_workout(
        runtime.engine, occurrence, name="", description=RUN, author="portal"
    )
    (row,) = races.event_rows(runtime.engine, nxt, nxt, today=day)
    assert row["session"]["session_id"] == made["session_id"]
    # Only that date gets another start time: a row of its own, the link stays.
    race_events.change(
        runtime.engine,
        occurrence,
        {"start_time": "19:30"},
        reason="later",
        author="user",
        scope="one",
    )
    (row,) = races.event_rows(runtime.engine, nxt, nxt, today=day)
    assert row["session"]["session_id"] == made["session_id"]
    found = race_events.get(runtime.engine, occurrence) or {}
    assert found["workout_id"] == made["session_id"]
    with runtime.engine.connect() as conn:
        assert conn.execute(select(plan_session.c.id)).all() == [(made["session_id"],)]


def test_two_events_of_one_sport_on_one_day_each_get_their_own_workout(runtime) -> None:
    day = _plan(runtime)
    idents = [
        race_events.add(
            runtime.engine,
            {
                "name": name,
                "date": day.isoformat(),
                "kind": "group_training",
                "session": {"sport": "run", "duration_min": 30},
            },
            reason="r",
            author="user",
        )["race"]["id"]
        for name in ("Morning run", "Evening run")
    ]
    # One by steps, one the way "Make one" does it (a line and the minutes).
    first = race_events.make_workout(
        runtime.engine, idents[0], name="", description=RUN, author="portal"
    )
    second = race_events.make_workout(
        runtime.engine, idents[1], name="", description="Easy run", author="portal", minutes=30
    )
    assert first["session_id"] != second["session_id"]
    with runtime.engine.connect() as conn:
        slots = dict(conn.execute(select(plan_session.c.id, plan_session.c.slot)).all())
    assert set(slots) == {first["session_id"], second["session_id"]}
    assert len(set(slots.values())) == 2
    shown = {
        str(r["source_id"]): r["session"]
        for r in races.event_rows(runtime.engine, day, day, today=day)
    }
    assert shown[idents[0]]["session_id"] == first["session_id"]
    assert shown[idents[1]]["session_id"] == second["session_id"]
    # Each is rewritten in place: no third session appears.
    race_events.make_workout(
        runtime.engine, idents[1], name="Evening easy", description=RUN, author="portal"
    )
    with runtime.engine.connect() as conn:
        assert len(conn.execute(select(plan_session.c.id)).all()) == 2
