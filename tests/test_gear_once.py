"""A session that was recorded twice is on one bike or one pair of shoes, once (#1227), and the
distance kept from a last service is corrected with it. Synthetic data only."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import inspect, select, text
from test_evidence import put
from typer.testing import CliRunner

from vibesynergy.cli.main import app
from vibesynergy.core.config import load_settings
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.query import gear_map, gear_sessions, workout_gear, workouts
from vibesynergy.runtime import Runtime
from vibesynergy.store import db
from vibesynergy.store.schema import activity, activity_gear, gear_service

TODAY = date(2026, 11, 20)
RIDE = datetime(2026, 11, 3, 9, tzinfo=UTC)
ROAD, TRAINER = "strava:b1", "strava:b2"
SINCE = date(2026, 10, 1)


@pytest.fixture
def rt(runtime):
    gear = {
        "b1": {"name": "Road bike", "distance": 1_000_000},
        "b2": {"name": "Trainer bike", "distance": 500_000},
    }
    runtime.raw.put(
        source="strava",
        dataset="gear",
        item_key="current",
        payload=json.dumps(gear).encode(),
        content_type="application/json",
    )
    return runtime


def _ride(rt, n: int = 0, *, first=None, second=None, late: int = 12) -> tuple[str, str]:
    """One ride of 30 km and its second record of 29 km, ``late`` minutes later. ``first`` and
    ``second``: the bike Strava gave it. The ids of the two."""
    begun = RIDE + timedelta(days=n)
    ids = []
    for name, start, sport, seconds, metres, bike in (
        (f"a{n}", begun, "cycling", 3600, 30_000.0, first),
        (f"b{n}", begun + timedelta(minutes=late), "indoor_cycling", 3500, 29_000.0, second),
    ):
        source = "garmin" if name[0] == "a" and bike is None else "strava"
        record = Activity(
            name,
            start,
            start.date(),
            sport,
            moving_s=seconds,
            distance_m=metres,
            avg_hr=140 if name[0] == "a" else None,
            name=name,
            extra={"gear_id": bike} if bike else {},
        )
        put(rt, source, record)
        ids.append(f"{source}:{name}")
    return ids[0], ids[1]


def _km(rt) -> dict[str, float]:
    return {g["ref"]: g["total_km"] for g in workouts.gear(rt.engine, rt.raw, TODAY)["gear"]}


def _defaults(rt, first: str = ROAD, second: str = ROAD) -> None:
    workouts.set_gear_default(rt.engine, "cycling", first, SINCE)
    workouts.set_gear_default(rt.engine, "indoor_cycling", second, SINCE)


# --- one gear per session ------------------------------------------------------------------------


def test_the_default_counts_a_session_once(rt) -> None:
    _defaults(rt)
    _ride(rt)
    assert _km(rt) == {ROAD: 1030.0, TRAINER: 500.0}


def test_two_records_with_two_gears_are_on_one(rt) -> None:
    """The default of the record that counts."""
    _defaults(rt, ROAD, TRAINER)
    _ride(rt)
    assert _km(rt) == {ROAD: 1030.0, TRAINER: 500.0}


def test_gear_on_only_the_second_record_is_not_lost(rt) -> None:
    workouts.set_gear_default(rt.engine, "indoor_cycling", ROAD, SINCE)
    _ride(rt)
    assert _km(rt)[ROAD] == 1030.0  # the distance of the record that counts


def test_your_choice_on_the_second_record_goes_before_all(rt) -> None:
    _defaults(rt)
    _, second = _ride(rt)
    workouts.set_activity_gear(rt.engine, second, TRAINER)
    assert _km(rt) == {ROAD: 1000.0, TRAINER: 530.0}
    workouts.set_activity_gear(rt.engine, second, workouts.NO_GEAR)
    assert _km(rt) == {ROAD: 1000.0, TRAINER: 500.0}
    workouts.set_activity_gear(rt.engine, second, None)
    assert _km(rt) == {ROAD: 1030.0, TRAINER: 500.0}


def test_of_two_choices_the_latest_counts(rt) -> None:
    first, second = _ride(rt)
    workouts.set_activity_gear(rt.engine, second, TRAINER)
    workouts.set_activity_gear(rt.engine, first, ROAD)
    assert _km(rt) == {ROAD: 1030.0, TRAINER: 500.0}
    workouts.set_activity_gear(rt.engine, second, TRAINER)
    assert _km(rt) == {ROAD: 1000.0, TRAINER: 530.0}


def test_gear_a_service_gave_goes_before_the_default(rt) -> None:
    """Strava has the second record in its own total: nothing is added to any bike."""
    _defaults(rt, TRAINER, TRAINER)
    _ride(rt, second="b1")
    assert _km(rt) == {ROAD: 1000.0, TRAINER: 500.0}


def test_a_total_of_the_service_itself_stays(rt) -> None:
    _ride(rt, first="b1", second="b1")
    assert _km(rt) == {ROAD: 1000.0, TRAINER: 500.0}


def test_your_choice_moves_the_session_off_the_gear_of_the_service(rt) -> None:
    first, _ = _ride(rt, second="b1")
    workouts.set_activity_gear(rt.engine, first, TRAINER)
    assert _km(rt) == {ROAD: 971.0, TRAINER: 530.0}  # Strava counted the 29 km of its record
    workouts.set_activity_gear(rt.engine, first, ROAD)
    assert _km(rt) == {ROAD: 1000.0, TRAINER: 500.0}


def test_two_real_rides_count_twice(rt) -> None:
    _defaults(rt)
    _ride(rt, late=60)
    assert _km(rt)[ROAD] == 1059.0


def test_gear_without_a_distance_was_used_once(rt) -> None:
    ref = gear_map.add_own(rt.engine, "Front light", "other")["ref"]
    for record in _ride(rt):
        workout_gear.set_gear(rt.engine, rt.raw, record, main=None, extras=[ref], today=TODAY)
    found = {g["ref"]: g for g in workouts.gear(rt.engine, rt.raw, TODAY)["gear"]}
    assert found[ref]["activities_seen"] == 1


# --- records that come, go, join and part --------------------------------------------------------


def _delete(rt, record: str) -> None:
    source, ident = record.split(":")
    with rt.engine.begin() as conn:
        conn.execute(
            activity.delete().where(activity.c.source == source, activity.c.source_id == ident)
        )
    unify.rebuild(rt.engine)


@pytest.mark.parametrize("gone, left", [(1, 1030.0), (0, 1029.0)])
def test_a_deleted_record_leaves_the_session(rt, gone, left) -> None:
    _defaults(rt)
    records = _ride(rt)
    _delete(rt, records[gone])
    assert _km(rt)[ROAD] == left


@pytest.mark.parametrize("choice", [None, 0, 1])
def test_joined_or_apart_the_distance_is_the_same(rt, choice) -> None:
    """The two records become one activity, and two again."""
    _defaults(rt)
    records = _ride(rt)
    if choice is not None:
        workouts.set_activity_gear(rt.engine, records[choice], TRAINER)
    apart = _km(rt)
    start = activity.c.source_id == "b0"
    for minutes, groups in ((0, 1), (12, 2)):
        with rt.engine.begin() as conn:
            conn.execute(
                activity.update()
                .where(start)
                .values(
                    start_utc=RIDE + timedelta(minutes=minutes),
                    sport="cycling" if groups == 1 else "indoor_cycling",
                )
            )
        unify.rebuild(rt.engine)
        assert len(workouts._group_gear(rt.engine)) == groups  # pyright: ignore[reportPrivateUsage]
        assert _km(rt) == apart


# --- the distance at the last service -------------------------------------------------------------


def _service(rt, what: str, km: float | None, at: datetime, ref: str = ROAD) -> str:
    """A service done at ``at``, as the version before this one kept it."""
    ident = workouts.add_service(
        rt.engine, ref, what, every_km=600, every_days=None, km_now=km, today=at.date()
    )
    with rt.engine.begin() as conn:
        conn.execute(
            gear_service.update()
            .where(gear_service.c.id == ident)
            .values(updated_at=at, counted_once=None)
        )
    return ident


def _stored(rt) -> dict[str, tuple]:
    t = gear_service
    with rt.engine.connect() as conn:
        rows = conn.execute(select(t.c.what, t.c.last_km, t.c.last_km_before, t.c.counted_once))
        return {r[0]: tuple(r[1:]) for r in rows}


def _serviced(rt) -> None:
    """Ten rides; the chain before them, the tyres after four, the brakes after all."""
    _defaults(rt)
    for n in range(10):
        _ride(rt, n)
    _service(rt, "Chain", 1000.0, RIDE - timedelta(days=1))
    _service(rt, "Tyres", 1236.0, RIDE + timedelta(days=3, hours=6))
    _service(rt, "Brakes", 1590.0, RIDE + timedelta(days=12))
    _service(rt, "Bell", None, RIDE + timedelta(days=12))


def test_the_distance_since_a_service_stays_true(rt) -> None:
    _serviced(rt)
    said: list[str] = []
    seen = gear_sessions.correct(rt.engine, rt.raw, dry_run=True, say=said.append)
    assert seen == {"totals": 1, "services": 4, "changed": 2}
    assert said[0] == "Road bike (strava:b1): total 1590.0 -> 1300.0 km" and len(said) == 3
    assert "Road bike (strava:b1), Tyres: last service at 1236.0 -> 1120.0 km" in said
    assert "Road bike (strava:b1), Brakes: last service at 1590.0 -> 1300.0 km" in said
    assert _stored(rt)["Tyres"] == (1236.0, None, None)  # a dry run writes nothing

    told: list[str] = []
    assert gear_sessions.correct(rt.engine, rt.raw, say=told.append) == seen and told == said
    after = {
        "Chain": (1000.0, None, True),
        "Tyres": (1120.0, 1236.0, True),
        "Brakes": (1300.0, 1590.0, True),
        "Bell": (None, None, True),
    }
    assert _stored(rt) == after
    bike = next(g for g in workouts.gear(rt.engine, rt.raw, TODAY)["gear"] if g["ref"] == ROAD)
    # Ten, six and no rides of 30 km since, of every 600 km.
    shares = {s["what"]: s["share"] for s in bike["services"]}
    assert shares == {"Chain": 0.5, "Tyres": 0.3, "Brakes": 0.0, "Bell": None}

    again = gear_sessions.correct(rt.engine, rt.raw, say=told.append)
    assert (again["services"], again["changed"]) == (0, 0) and _stored(rt) == after


def test_a_correction_can_be_undone_and_done_again(rt) -> None:
    _serviced(rt)
    before = {what: km for what, (km, _, _) in _stored(rt).items()}
    gear_sessions.correct(rt.engine, rt.raw)
    once = _stored(rt)
    assert gear_sessions.undo(rt.engine) == 2
    assert {what: km for what, (km, _, _) in _stored(rt).items()} == before
    gear_sessions.correct(rt.engine, rt.raw)
    assert _stored(rt) == once


def test_a_service_from_now_on_is_right_already(rt) -> None:
    _serviced(rt)
    gear_sessions.correct(rt.engine, rt.raw)
    with rt.engine.connect() as conn:
        tyres = conn.scalar(select(gear_service.c.id).where(gear_service.c.what == "Tyres"))
    workouts.service_done(rt.engine, tyres, km_now=1300.0, today=TODAY)
    workouts.add_service(
        rt.engine, ROAD, "Cables", every_km=600, every_days=None, km_now=1300.0, today=TODAY
    )
    gear_sessions.correct(rt.engine, rt.raw)
    assert gear_sessions.undo(rt.engine) == 1  # the brakes only
    stored = _stored(rt)
    assert stored["Tyres"] == stored["Cables"] == (1300.0, None, True)


def test_a_choice_made_after_the_service_was_not_in_its_distance(rt) -> None:
    for record in _ride(rt):
        workouts.set_activity_gear(rt.engine, record, ROAD)
    done = RIDE + timedelta(days=2)
    _service(rt, "Early", 1000.0, done)
    _service(rt, "Late", 1059.0, RIDE + timedelta(days=9))
    with rt.engine.begin() as conn:
        conn.execute(activity_gear.update().values(updated_at=done + timedelta(days=1)))
    gear_sessions.correct(rt.engine, rt.raw)
    stored = _stored(rt)
    assert stored["Early"][0] == 1000.0 and stored["Late"][0] == 1030.0


def test_a_record_deleted_after_the_correction_changes_no_service(rt) -> None:
    _defaults(rt)
    _, second = _ride(rt)
    _service(rt, "Tyres", 1059.0, RIDE + timedelta(days=1))
    gear_sessions.correct(rt.engine, rt.raw)
    _delete(rt, second)
    gear_sessions.correct(rt.engine, rt.raw)
    assert _stored(rt)["Tyres"][0] == _km(rt)[ROAD] == 1030.0


# --- the upgrade and the command ------------------------------------------------------------------


def _downgrade(engine) -> None:
    cfg = db._alembic_config()  # pyright: ignore[reportPrivateUsage]
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0119")


def test_the_upgrade_corrects_and_the_downgrade_puts_back(env) -> None:
    runner = CliRunner()

    def run(*args: str) -> str:
        result = runner.invoke(app, list(args))
        assert result.exit_code == 0, result.output
        return result.output

    run("init")
    runtime = Runtime.open(load_settings())
    try:
        runtime.raw.put(
            source="strava",
            dataset="gear",
            item_key="current",
            payload=json.dumps({"b1": {"name": "Road bike", "distance": 1_000_000}}).encode(),
            content_type="application/json",
        )
        _serviced(runtime)
        _downgrade(runtime.engine)
        line = "Gear: Road bike (strava:b1), Tyres: last service at 1236.0 -> 1120.0 km"
        # A look before the upgrade.
        shown = run("gear", "correct", "--dry-run")
        assert line in shown and "nothing written" in shown
        assert line in run("db", "upgrade")
        assert _stored(runtime)["Tyres"] == (1120.0, 1236.0, True)
        assert "Gear:" not in run("db", "upgrade")
        assert run("gear", "correct").strip() == "Gear: nothing left to correct."
        assert "2 put back" in run("gear", "correct", "--undo")
        assert "2 with a new distance" in run("gear", "correct")
        _downgrade(runtime.engine)
        with runtime.engine.connect() as conn:
            kept = conn.execute(text("SELECT last_km FROM gear_service WHERE what = 'Tyres'"))
            assert kept.scalar() == 1236.0
        columns = {c["name"] for c in inspect(runtime.engine).get_columns("gear_service")}
        assert not columns & {"last_km_before", "counted_once"}
    finally:
        runtime.close()
