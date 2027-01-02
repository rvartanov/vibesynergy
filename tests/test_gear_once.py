"""A session that was recorded twice is on one bike or one pair of shoes, once (#1227). Synthetic
data only."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import gear_map, training, workout_gear, workouts
from vibesynergy.store.schema import (
    activity,
    activity_unified,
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
        _put(rt, source, record, begun + timedelta(hours=2))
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


def test_a_short_record_that_counts_loses_no_kilometres(rt) -> None:
    """80 km in 3 h without heart rate, and 30 km in 1 h with it: the short one counts."""
    athlete = {"max_hr": 185, "resting_hr": 45, "lthr": 165}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(training.ai_view, "load_from", lambda _source: (athlete, None))
        for name, hours, metres, hr in (("long", 3, 80_000.0, None), ("short", 1, 30_000.0, 140)):
            start = RIDE + timedelta(minutes=12 * (name == "short"))
            record = Activity(
                name, start, start.date(), "cycling", moving_s=hours * 3600, distance_m=metres,
                avg_hr=hr, name=name,
            )  # fmt: skip
            _put(rt, "garmin", record, start)
        _defaults(rt)
        day = RIDE.date()
        assert training.counting_records(rt.engine, day, day) == {"garmin:long": "garmin:short"}
        assert _km(rt) == {ROAD: 1080.0, TRAINER: 500.0}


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


# --- maintenance ----------------------------------------------------------------------------------


def _service(rt, what: str, km: float, ref: str = ROAD) -> None:
    """Every 600 km; done at ``km``."""
    with rt.engine.begin() as conn:
        conn.execute(
            gear_service.insert().values(
                id=f"svc_{what}", ref=ref, what=what, every_km=600, last_done=RIDE.date(),
                last_km=km, updated_at=RIDE,
            )
        )  # fmt: skip


def _stored(rt) -> dict[str, float | None]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(gear_service.c.what, gear_service.c.last_km))
        return {what: km for what, km in rows}


def _services(rt) -> dict[str, tuple]:
    bike = next(g for g in workouts.gear(rt.engine, rt.raw, TODAY)["gear"] if g["ref"] == ROAD)
    return {s["what"]: (s["share"], s["state"]) for s in bike["services"]}


def test_a_service_from_when_a_session_counted_twice_is_never_below_zero(rt) -> None:
    """Ten rides of 30 and 29 km: 1590 km when each record counted, 1300 km now."""
    _defaults(rt)
    for n in range(10):
        _ride(rt, n)
    kept = {"Brakes": 1590.0, "Tyres": 1236.0, "Chain": 750.0, "Cassette": 690.0}
    for what, km in kept.items():
        _service(rt, what, km)
    assert _services(rt) == {
        "Brakes": (0.0, "ok"),  # 290 km above the total of now: nothing since
        "Tyres": (0.11, "ok"),
        "Chain": (0.92, "soon"),
        "Cassette": (1.02, "due"),
    }
    _list(rt, RIDE + timedelta(days=20), road=1_350_000)
    assert _services(rt)["Brakes"] == (0.1, "ok")  # counts again from above the stored distance
    assert _stored(rt) == kept


def test_a_service_is_stored_at_the_total_of_now(rt) -> None:
    """Whatever distance an open page has."""
    _defaults(rt)
    for n in range(10):
        _ride(rt, n)
    _service(rt, "Tyres", 1236.0)
    _service(rt, "Brakes", 1590.0)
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
    assert {stored[k] for k in ("Cables", "Tyres", "Brakes")} == {1300.0}


def _choose(rt, record: str, main: str | None) -> None:
    """Your choice on the page of the activity."""
    workout_gear.set_gear(rt.engine, rt.raw, record, main=main, extras=[], today=TODAY)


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
    _choose(rt, records[1], TRAINER)
    assert named() == {(TRAINER, "own")}
    # The sync with Strava and Garmin goes by each record's own gear.
    assert workout_gear.current(rt.engine, records[0])["main"] == ROAD
    _choose(rt, records[0], None)  # automatic again, on the other page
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
