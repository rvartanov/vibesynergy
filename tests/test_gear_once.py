"""A session that was recorded twice is on one bike or one pair of shoes, once (#1227), and the
distance kept from a last service is corrected with it. Synthetic data only."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from typer.testing import CliRunner

from vibesynergy.cli import main as cli
from vibesynergy.cli.main import app
from vibesynergy.core.config import load_settings
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import gear_map, gear_sessions, training, workout_gear, workouts
from vibesynergy.runtime import Runtime
from vibesynergy.store import db
from vibesynergy.store.schema import (
    activity,
    activity_gear,
    activity_unified,
    gear_change,
    gear_default,
    gear_service,
)

TODAY = date(2026, 11, 20)
RIDE = datetime(2026, 11, 3, 9, tzinfo=UTC)
ROAD, TRAINER = "strava:b1", "strava:b2"
SINCE = date(2026, 10, 1)


def _list(rt, at: datetime, road: float = 1_000_000) -> None:
    """Strava's own gear list, read at ``at``."""
    gear = {
        "b1": {"name": "Road bike", "distance": road},
        "b2": {"name": "Trainer bike", "distance": 500_000},
    }
    rt.raw.put(
        source="strava",
        dataset="gear",
        item_key="current",
        payload=json.dumps(gear).encode(),
        content_type="application/json",
        fetched_at=at,
    )


@pytest.fixture
def rt(runtime):
    _list(runtime, RIDE - timedelta(days=30))
    return runtime


def _put(rt, source: str, record: Activity, at: datetime) -> None:
    """One activity as a source gives it, first read at ``at``."""
    raw = rt.raw.put(
        source=source,
        dataset="activities",
        item_key=record.source_id,
        payload=repr(record).encode(),
        content_type="text/plain",
        fetched_at=at,
    )
    with rt.engine.begin() as conn:
        write_records(conn, [record], source=source, raw_item_id=raw.id)
    unify.rebuild(rt.engine)


def _ride(
    rt, n: int = 0, *, first=None, second=None, late: int = 12, came: tuple = (None, None)
) -> tuple[str, str]:
    """One ride of 30 km and its second record of 29 km, ``late`` minutes later. ``first`` and
    ``second``: the bike Strava gave it. ``came``: when each was first read, else two hours
    after it began. The ids of the two."""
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
        _put(rt, source, record, came[name[0] == "b"] or begun + timedelta(hours=2))
        ids.append(f"{source}:{name}")
    return ids[0], ids[1]


def _km(rt) -> dict[str, float]:
    return {g["ref"]: g["total_km"] for g in workouts.gear(rt.engine, rt.raw, TODAY)["gear"]}


def _defaults(rt, first: str = ROAD, second: str = ROAD, since: date = SINCE) -> None:
    """Your default bikes, chosen on ``since``."""
    for sport, ref in (("cycling", first), ("indoor_cycling", second)):
        workouts.set_gear_default(rt.engine, sport, ref, since)
    with rt.engine.begin() as conn:
        at = datetime.combine(since, time(8), tzinfo=UTC)
        conn.execute(gear_default.update().values(updated_at=at))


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


def test_a_second_record_belongs_to_the_one_it_gave_way_to(rt) -> None:
    """B lies over two rides and gives way to the first, though it is longer beside the other."""
    for name, begun, minutes in (("A", 0, 60), ("B", 20, 120), ("C", 80, 60)):
        start = RIDE + timedelta(minutes=begun)
        record = Activity(
            name, start, start.date(), "cycling", moving_s=minutes * 60, distance_m=30_000.0,
            avg_hr=140, name=name,
        )  # fmt: skip
        _put(rt, "garmin", record, start)
    assert training.counting_records(rt.engine, TODAY - timedelta(days=60), TODAY) == {
        "garmin:B": "garmin:A"
    }
    _defaults(rt)
    workouts.set_activity_gear(rt.engine, "garmin:A", TRAINER)
    workouts.set_activity_gear(rt.engine, "garmin:B", workouts.NO_GEAR)
    assert _km(rt) == {ROAD: 1030.0, TRAINER: 500.0}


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
    with rt.engine.begin() as conn:
        conn.execute(
            gear_service.insert().values(
                id=f"svc_{what}", ref=ref, what=what, every_km=600, last_done=at.date(),
                last_km=km, updated_at=at,
            )
        )  # fmt: skip
    return f"svc_{what}"


def _done_by_the_old_version(rt, ident: str, km: float, at: datetime) -> None:
    """It knows nothing of the newer columns."""
    with rt.engine.begin() as conn:
        conn.execute(
            gear_service.update()
            .where(gear_service.c.id == ident)
            .values(last_km=km, last_done=at.date(), updated_at=at)
        )


def _choose(rt, record: str, main: str | None, at: datetime) -> None:
    """Your choice on the page of the activity, made at ``at``."""
    done = workout_gear.set_gear(rt.engine, rt.raw, record, main=main, extras=[], today=TODAY)
    last = select(gear_change.c.id).order_by(gear_change.c.id.desc()).limit(1).scalar_subquery()
    with rt.engine.begin() as conn:
        conn.execute(
            activity_gear.update().where(activity_gear.c.source_ref == record).values(updated_at=at)
        )
        if done["changed"]:
            conn.execute(gear_change.update().where(gear_change.c.id == last).values(at=at))


def _correct(rt) -> tuple[dict[str, float | None], list[str]]:
    """The distance at each last service after the correction, and the lines on services. The
    dry run says the same."""
    dry: list[str] = []
    gear_sessions.correct(rt.engine, rt.raw, dry_run=True, say=dry.append)
    said: list[str] = []
    gear_sessions.correct(rt.engine, rt.raw, say=said.append)
    assert dry == said
    return {k: v[0] for k, v in _stored(rt).items()}, [s for s in said if "last service" in s]


def _stored(rt) -> dict[str, tuple]:
    t = gear_service
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(t.c.what, t.c.last_km, t.c.last_km_before, t.c.counted_at == t.c.updated_at)
        )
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
    assert seen == {"totals": 1, "services": 4, "changed": 2, "left": {}}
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
    assert gear_sessions.undo(rt.engine) == 0
    gear_sessions.correct(rt.engine, rt.raw, by_hand=True)
    assert _stored(rt) == once


def test_a_service_from_now_on_is_right_already(rt) -> None:
    _serviced(rt)
    gear_sessions.correct(rt.engine, rt.raw)
    with rt.engine.connect() as conn:
        tyres = conn.scalar(select(gear_service.c.id).where(gear_service.c.what == "Tyres"))
    workouts.service_done(rt.engine, tyres, raw=rt.raw, today=TODAY)
    workouts.add_service(
        rt.engine, ROAD, "Cables", every_km=600, every_days=None, raw=rt.raw, today=TODAY
    )
    gear_sessions.correct(rt.engine, rt.raw)
    assert gear_sessions.undo(rt.engine) == 1  # the brakes only
    stored = _stored(rt)
    assert stored["Tyres"] == stored["Cables"] == (1300.0, None, True)


def test_a_choice_made_after_the_service_was_not_in_its_distance(rt) -> None:
    done = RIDE + timedelta(days=2)
    for record in _ride(rt):
        _choose(rt, record, ROAD, done + timedelta(days=1))
    _service(rt, "Early", 1000.0, done)
    _service(rt, "Late", 1059.0, RIDE + timedelta(days=9))
    stored, said = _correct(rt)
    assert stored == {"Early": 1000.0, "Late": 1030.0} and len(said) == 1


def test_a_record_deleted_after_the_correction_changes_no_service(rt) -> None:
    _defaults(rt)
    _, second = _ride(rt)
    _service(rt, "Tyres", 1059.0, RIDE + timedelta(days=1))
    gear_sessions.correct(rt.engine, rt.raw)
    _delete(rt, second)
    gear_sessions.correct(rt.engine, rt.raw)
    assert _stored(rt)["Tyres"][0] == _km(rt)[ROAD] == 1030.0


def test_a_second_record_that_came_after_the_service_was_not_in_its_distance(rt) -> None:
    """Only Strava at the service; Garmin was connected later, with its history."""
    _defaults(rt)
    later = RIDE + timedelta(days=40)
    for n in range(10):
        _ride(rt, n, first="b1", came=(None, later))
    _service(rt, "Chain", 1000.0, RIDE + timedelta(days=20))
    _service(rt, "Cassette", 100.0, RIDE + timedelta(days=20))
    stored, said = _correct(rt)
    assert stored == {"Chain": 1000.0, "Cassette": 100.0}
    assert said == [
        "Road bike (strava:b1), Cassette: last service at 100.0 km left alone: "
        "it was not the gear's total of that moment "
        "(1000.0 km, or 1000.0 km with each session once)"
    ]


def test_a_record_that_was_read_again_since_was_there_at_the_service(rt) -> None:
    """Renamed after the service: read again, but it came in before it."""
    _defaults(rt)
    first, _ = _ride(rt)
    _service(rt, "Tyres", 1059.0, RIDE + timedelta(days=1))
    again = Activity(
        "a0", RIDE, RIDE.date(), "cycling", moving_s=3600, distance_m=30_000.0, avg_hr=140, name="x"
    )
    _put(rt, first.split(":")[0], again, RIDE + timedelta(days=5))
    assert _correct(rt)[0] == {"Tyres": 1030.0}


def test_the_total_follows_the_gear_list_of_that_moment(rt) -> None:
    _defaults(rt)
    _ride(rt)
    _service(rt, "Tyres", 1059.0, RIDE + timedelta(days=1))
    _list(rt, RIDE + timedelta(days=3), road=1_400_000)
    assert _correct(rt)[0] == {"Tyres": 1030.0}


def test_without_the_gear_list_of_that_moment_a_distance_is_left_alone(runtime) -> None:
    _defaults(runtime)
    _ride(runtime)
    _service(runtime, "Tyres", 1059.0, RIDE + timedelta(days=1))
    _list(runtime, RIDE + timedelta(days=3))
    stored, said = _correct(runtime)
    assert stored == {"Tyres": 1059.0}
    assert said[0].endswith("left alone: the gear list of that moment is not kept")


def test_a_choice_saved_again_after_the_service_was_in_its_distance(rt) -> None:
    records = _ride(rt)
    for record in records:
        _choose(rt, record, ROAD, RIDE + timedelta(hours=3))
    _service(rt, "Tyres", 1059.0, RIDE + timedelta(days=1))
    _choose(rt, records[0], ROAD, RIDE + timedelta(days=2))
    assert _correct(rt)[0] == {"Tyres": 1030.0}


@pytest.mark.parametrize("since", [TRAINER, None, workouts.NO_GEAR])
def test_a_choice_changed_after_the_service_is_taken_from_the_history(rt, since) -> None:
    records = _ride(rt)
    for record in records:
        _choose(rt, record, ROAD, RIDE + timedelta(hours=3))
    _service(rt, "Tyres", 1059.0, RIDE + timedelta(days=1))
    for record in records:
        _choose(rt, record, since, RIDE + timedelta(days=2))
    assert _correct(rt)[0] == {"Tyres": 1030.0}


def test_two_choices_of_which_the_first_is_not_known_are_left_alone(rt) -> None:
    """One on each bike; both saved again since, so the history no longer says which is later."""
    first, second = _ride(rt)
    _choose(rt, first, ROAD, RIDE + timedelta(hours=3))
    _choose(rt, second, TRAINER, RIDE + timedelta(hours=4))
    _service(rt, "Tyres", 1030.0, RIDE + timedelta(days=1))
    for record, main in ((second, TRAINER), (first, ROAD)):
        _choose(rt, record, main, RIDE + timedelta(days=2))
    stored, said = _correct(rt)
    assert stored == {"Tyres": 1030.0}
    assert said[0].endswith("left alone: it is not certain which gear a session was on then")


def test_a_distance_that_was_not_the_total_is_left_alone(rt) -> None:
    """From a page that was open since before the ride, for example."""
    _defaults(rt)
    _ride(rt)
    _service(rt, "Tyres", 20.0, RIDE + timedelta(days=1))
    _service(rt, "Chain", 1030.0, RIDE + timedelta(days=1))  # right already
    stored, said = _correct(rt)
    assert stored == {"Tyres": 20.0, "Chain": 1030.0} and len(said) == 1
    assert "1059.0 km, or 1030.0 km with each session once" in said[0]


def test_records_joined_since_the_service_are_named(rt) -> None:
    """One activity now: whether it was two at the service is not kept."""
    _defaults(rt)
    _ride(rt, late=0)
    _service(rt, "Tyres", 1059.0, RIDE + timedelta(days=1))
    with rt.engine.begin() as conn:
        conn.execute(activity.update().values(sport="cycling"))
    unify.rebuild(rt.engine)
    assert len(workouts._group_gear(rt.engine)) == 1  # pyright: ignore[reportPrivateUsage]
    stored, said = _correct(rt)
    assert stored == {"Tyres": 1059.0} and "left alone" in said[0]


def test_a_default_that_was_replaced_after_the_service_leaves_it_alone(rt) -> None:
    """Which default there was before is not kept."""
    _defaults(rt)
    _ride(rt)
    _service(rt, "Tyres", 1059.0, RIDE + timedelta(days=1))
    _choose(rt, "garmin:a0", ROAD, RIDE + timedelta(days=2))
    _defaults(rt, TRAINER, TRAINER, since=(RIDE + timedelta(days=3)).date())
    stored, said = _correct(rt)
    assert stored == {"Tyres": 1059.0} and "it was not the gear's total" in said[0]


def test_a_service_the_old_version_stores_during_the_upgrade(rt) -> None:
    _serviced(rt)
    gear_sessions.correct(rt.engine, rt.raw)
    _done_by_the_old_version(rt, "svc_Tyres", 1590.0, RIDE + timedelta(days=13))
    assert gear_sessions.undo(rt.engine) == 1  # the brakes; the tyres have another service now
    assert _stored(rt)["Tyres"][0] == 1590.0
    gear_sessions.correct(rt.engine, rt.raw)
    assert _stored(rt)["Tyres"] == (1300.0, 1590.0, True)
    assert _stored(rt)["Brakes"][0] == 1590.0  # put back, and left so
    assert gear_sessions.undo(rt.engine) == 1 and _stored(rt)["Tyres"][0] == 1590.0


def test_a_service_is_stored_at_the_total_of_now(rt) -> None:
    """Whatever distance an open page has."""
    _serviced(rt)
    gear_sessions.correct(rt.engine, rt.raw)
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal"}
    item = {"what": "Cables", "every_km": 600, "km_now": 1590.0}
    for path, body in (
        ("strava%3Ab1/service", item),
        ("service/svc_Tyres/done", {"km_now": 1590.0}),
        ("service/svc_Brakes/done", {}),
    ):
        assert client.post(f"/api/gear/{path}", json=body, headers=headers).status_code == 200
    stored = _stored(rt)
    assert {stored[k] for k in ("Cables", "Tyres", "Brakes")} == {(1300.0, None, True)}


# --- what the activity page names -----------------------------------------------------------------


def test_the_page_of_either_record_names_the_gear_that_counts(rt) -> None:
    _defaults(rt, ROAD, TRAINER)
    records = _ride(rt)

    def named() -> set[tuple]:
        pages = [workout_gear.page(rt, r, TODAY) for r in records]
        details = [workouts.activity_gear_of(rt.engine, rt.raw, r, TODAY) for r in records]
        return {(p["main"] and p["main"]["ref"], p["how"]) for p in pages} | {
            (d["ref"], d["how"]) for d in details
        }

    assert named() == {(ROAD, "default")}
    _choose(rt, records[1], TRAINER, RIDE + timedelta(hours=3))
    assert named() == {(TRAINER, "own")}
    # The sync with Strava and Garmin goes by each record's own gear.
    assert workout_gear.current(rt.engine, records[0])["main"] == ROAD
    _choose(rt, records[0], None, RIDE + timedelta(hours=4))  # automatic again, on the other page
    assert named() == {(ROAD, "default")}


def test_gear_strava_gave_both_records_stays_on_each_page(rt) -> None:
    records = _ride(rt, first="b1", second="b2")
    found = [workouts.activity_gear_of(rt.engine, rt.raw, r, TODAY)["ref"] for r in records]
    assert found == [ROAD, TRAINER]


# --- speed ----------------------------------------------------------------------------------------


def test_which_record_counts_is_kept_and_opens_no_stream(rt, monkeypatch) -> None:
    for n in range(3):
        _ride(rt, n)
    _defaults(rt)
    asked: list[int] = []
    found = training.counting_records
    monkeypatch.setattr(
        training, "counting_records", lambda *a, **k: asked.append(1) or found(*a, **k)
    )
    monkeypatch.setattr(training, "activity_loads", lambda *a, **k: pytest.fail("loads worked out"))
    assert _km(rt)[ROAD] == 1090.0
    _defaults(rt, TRAINER, TRAINER)  # a gear choice changes no session
    assert _km(rt)[TRAINER] == 590.0 and len(asked) == 1
    _delete(rt, "strava:b0")
    assert _km(rt)[TRAINER] == 590.0 and len(asked) == 2


def test_for_an_ai_the_streams_are_not_read_for_it(rt, monkeypatch) -> None:
    """An AI's view has no stored load for these, so it looks whether there is a stream."""
    _defaults(rt)
    _ride(rt)
    with rt.engine.begin() as conn:
        conn.execute(activity_unified.update().values(stream_key="s1", avg_hr=140))
    stream = rt.parquet.stream_path("s1")
    stream.parent.mkdir(parents=True, exist_ok=True)
    stream.write_bytes(b"not opened")
    athlete = {"max_hr": 185, "resting_hr": 45, "lthr": 165}
    monkeypatch.setattr(training.ai_view, "load_from", lambda _source: (athlete, rt.parquet))
    assert _km(rt)[ROAD] == 1030.0
    with pytest.raises(Exception, match="Parquet"):  # the totals of training do read it
        training.second_records(rt.engine, RIDE.date(), RIDE.date())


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
        _list(runtime, RIDE - timedelta(days=30))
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
        undone = run("gear", "correct", "--undo")
        assert "2 put back" in undone and "too low or negative" in undone
        # It holds: no upgrade and no start of the service corrects again, only you do.
        for _ in range(2):
            assert "Gear:" not in run("db", "upgrade")
            cli._count_gear_once(runtime, upgraded=False)  # pyright: ignore[reportPrivateUsage]
            assert _stored(runtime)["Tyres"][0] == 1236.0
        assert "2 with a new distance" in run("gear", "correct", "--dry-run")
        assert "2 with a new distance" in run("gear", "correct")
        assert _stored(runtime)["Tyres"] == (1120.0, 1236.0, True)
        _downgrade(runtime.engine)
        with runtime.engine.connect() as conn:
            kept = conn.execute(text("SELECT last_km FROM gear_service WHERE what = 'Tyres'"))
            assert kept.scalar() == 1236.0
        columns = {c["name"] for c in inspect(runtime.engine).get_columns("gear_service")}
        assert not columns & {"last_km_before", "counted_at"}
    finally:
        runtime.close()


def test_the_end_says_how_many_are_left_alone_and_why(env) -> None:
    CliRunner().invoke(app, ["init"])
    runtime = Runtime.open(load_settings())
    try:
        _list(runtime, RIDE - timedelta(days=30))
        _serviced(runtime)
        _service(runtime, "Cables", 1500.0, RIDE + timedelta(days=12))
        _service(runtime, "Pedals", 1400.0, RIDE + timedelta(days=12))
        _service(runtime, "Headset", 1059.0, RIDE + timedelta(days=12), "strava:gone")
        _choose(runtime, "strava:b0", ROAD, RIDE + timedelta(days=20))
        with runtime.engine.begin() as conn:
            conn.execute(activity_gear.update().values(ref="strava:gone"))
        _downgrade(runtime.engine)
        for command_line in (["gear", "correct", "--dry-run"], ["db", "upgrade"]):
            lines = CliRunner().invoke(app, command_line).output.splitlines()
            end = [line.removeprefix("Gear: ") for line in lines if line.startswith("Gear: ")][-3:]
            assert end[0].startswith("7 maintenance item(s) checked, ")
            assert ", 3 left alone" in end[0]
            assert end[1:] == [
                "left alone, 2: it was not the gear's total of that moment",
                "left alone, 1: the gear list of that moment is not kept",
            ]
    finally:
        runtime.close()


def test_down_and_up_again_keeps_a_service_that_was_right(rt) -> None:
    _serviced(rt)
    gear_sessions.correct(rt.engine, rt.raw)
    at = RIDE + timedelta(days=13)
    with rt.engine.begin() as conn:  # done with this version: each session once already
        conn.execute(
            gear_service.update()
            .where(gear_service.c.what == "Chain")
            .values(last_km=1300.0, updated_at=at, counted_at=at)
        )
    _done_by_the_old_version(rt, "svc_Brakes", 1590.0, at)
    _downgrade(rt.engine)
    with rt.engine.connect() as conn:
        rows = {r.what: r.last_km for r in conn.execute(text("SELECT * FROM gear_service"))}
    assert rows == {"Chain": 1300.0, "Tyres": 1236.0, "Brakes": 1590.0, "Bell": None}
    rt.migrate()
    stored, said = _correct(rt)
    assert stored == {"Chain": 1300.0, "Tyres": 1120.0, "Brakes": 1300.0, "Bell": None}
    assert len(said) == 2
