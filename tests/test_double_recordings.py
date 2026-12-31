"""A session that was recorded twice counts once in every total that a person or the AI coach
sees, by the one rule its load already used; its second record stays in the lists and says so.
Two sessions that are really two are never taken for one. Synthetic data only."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from vibesynergy.coach_runner import replan_triggers
from vibesynergy.core.timeutil import Window
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.query import (
    coach_brief,
    dashboard,
    plan,
    plan_model,
    planning,
    recent_start,
    schedule,
    season_chart,
    series,
    start_answers,
    training,
    training_plan,
    views,
    week_progress,
)

MONDAY = date(2026, 11, 2)
RIDE_DAY = MONDAY + timedelta(days=3)
TODAY = MONDAY + timedelta(days=5)
SUNDAY = MONDAY + timedelta(days=6)
WEEK = Window(MONDAY, SUNDAY)
ATHLETE = {"max_hr": 190, "resting_hr": 50}
GYM = '[garmin]\nDEAD_BUG sets=2 reps=10 rest=45s "Dead bug"\n'

# id, start, sport, seconds, metres, heart rate, kind
RUN = ("run", datetime(2026, 11, 3, 7), "running", 2400, 7000.0, 145, None)
RIDE = ("ride", datetime(2026, 11, 5, 9), "cycling", 3600, 30000.0, 140, None)
COPY = ("copy", datetime(2026, 11, 5, 9, 1), "indoor_cycling", 3500, 29000.0, 139, None)


def _record(runtime, *rows: tuple) -> None:
    raw = runtime.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="-".join(r[0] for r in rows),
        payload=repr(rows).encode(),
        content_type="text/plain",
    )
    records = [
        Activity(
            ident,
            start.replace(tzinfo=UTC),
            start.date(),
            sport,
            moving_s=seconds,
            distance_m=metres,
            avg_hr=hr,
            ascent_m=100.0,
            training_load=50.0,
            name=f"Synthetic {ident}",
        )
        for ident, start, sport, seconds, metres, hr, _kind in rows
    ]
    with runtime.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(runtime.engine)
    given = [r[0] for r in rows if r[6] == "coaching"]
    if given:
        with runtime.engine.begin() as conn:
            for ident in given:
                conn.exec_driver_sql(
                    "UPDATE activity_unified SET kind = 'coaching' WHERE name = ?",
                    (f"Synthetic {ident}",),
                )


def _with_plan(runtime) -> None:
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=MONDAY,
        end=MONDAY + timedelta(days=27),
        reason="new",
        author="athlete",
    )
    plan_model.set_week(
        runtime.engine,
        week=1,
        phase="base",
        kind="load",
        targets={"ride": {"time_s": 14400}},
        reason="test",
        author="athlete",
    )
    for day, name, sport, text in (
        (RIDE_DAY, "Easy ride", "Ride", "- 60m 60-70%\n"),
        (SUNDAY, "Strength", "WeightTraining", GYM),
    ):
        plan_model.set_session(
            runtime.engine,
            session_id=None,
            day=day,
            name=name,
            sport=sport,
            description=text,
            reason="test",
            author="athlete",
        )


def _bar(rt) -> Any:
    week = week_progress.week_progress(rt.engine, MONDAY, TODAY, raw=rt.raw)
    keys = ("family", "done_s", "done_distance_m", "done_load", "done_count")
    return [{k: s[k] for k in keys} for s in week["sports"]], week["counts"], week["totals"]


def _calendar(rt) -> Any:
    found = schedule.calendar(rt.engine, MONDAY, SUNDAY, TODAY)
    return found["week_done"], found["week_summary"], [w["targets"] for w in found["weeks"]]


def _chart(rt) -> Any:
    found = season_chart.season(
        rt.engine,
        TODAY,
        raw=rt.raw,
        parquet=rt.parquet,
        data_dir=rt.settings.data_dir,
        athlete=ATHLETE,
    )
    return [w["done"] for w in found["weeks"]]


def _against(rt) -> Any:
    options = {"last": MONDAY, "weeks": 1, "athlete": ATHLETE, "parquet": rt.parquet}
    return planning.plan_vs_done(rt.engine, rt.raw, TODAY, **options)["weeks"]


def _brief(rt) -> Any:
    found = coach_brief.week_brief(rt, MONDAY, SUNDAY, TODAY)
    return found["targets"], found["totals"]


def _tile(rt) -> Any:
    return dashboard._week(rt.engine, TODAY, None)  # pyright: ignore[reportPrivateUsage]


def _load_model(name: str) -> Callable[[Any], Any]:
    return lambda rt: training.training_load(rt.engine, WEEK, load=name, athlete=ATHLETE)["rows"]


TOTALS: dict[str, Callable[[Any], Any]] = {
    "week bar": _bar,
    "calendar": _calendar,
    "season chart": _chart,
    "plan against done": _against,
    "week brief": _brief,
    "today": _tile,
    "plan": lambda rt: [
        (w["targets"], i["status"])
        for w in plan.plan(rt.engine, WEEK, TODAY)["weeks"]
        for i in plan.plan(rt.engine, WEEK, TODAY)["items"]
    ],
    "season overview": lambda rt: training_plan._done(  # pyright: ignore[reportPrivateUsage]
        rt.engine, [MONDAY], TODAY
    ),
    "volume chart": lambda rt: training.volume(rt.engine, WEEK, by="all"),
    "activities": lambda rt: views.activities(rt.engine, WEEK)["totals"],
    "series": lambda rt: series.daily_values(
        rt.engine,
        ["activity.count", "activity.duration", "activity.distance", "activity.load"],
        WEEK,
    ),
    "trimp": _load_model("trimp"),
    "source load": _load_model("garmin"),
    "load per hour": lambda rt: planning.load_per_hour(rt.engine, [[str(RIDE_DAY), 100.0]], TODAY),
    "hours for a plan": lambda rt: recent_start._done(  # pyright: ignore[reportPrivateUsage]
        rt.engine, MONDAY, SUNDAY, {"ride", "run"}
    ),
    "start answers": lambda rt: start_answers._period(  # pyright: ignore[reportPrivateUsage]
        rt.engine, MONDAY, SUNDAY, "ride"
    ).facts(),
    "replan": lambda rt: len(
        replan_triggers._activities(  # pyright: ignore[reportPrivateUsage]
            rt.engine, MONDAY, SUNDAY
        )
    ),
}


@pytest.mark.parametrize("name", TOTALS)
def test_a_second_record_changes_no_total(runtime, name) -> None:
    _with_plan(runtime)
    _record(runtime, RUN, RIDE)
    before = TOTALS[name](runtime)
    _record(runtime, COPY)
    assert TOTALS[name](runtime) == before


def test_zones_count_a_session_once(runtime, monkeypatch) -> None:
    from vibesynergy.query import zone_times

    _record(runtime, RUN, RIDE, COPY)
    monkeypatch.setattr(
        zone_times,
        "for_window",
        lambda engine, *_a: {a["group_id"]: {2: 600.0} for a in _listed(runtime)},
    )
    found = views.intensity_distribution(runtime.engine, WEEK)
    assert found["activities_with_zones"] == 2 and found["total_seconds_by_zone"] == {2: 1200.0}


def _listed(runtime) -> list[dict[str, Any]]:
    return views.activities(runtime.engine, WEEK)["activities"]


def test_the_second_record_stays_in_the_lists_and_says_so(runtime) -> None:
    _with_plan(runtime)
    _record(runtime, RUN, RIDE, COPY)
    marked = {a["name"]: a.get("recorded_twice", False) for a in _listed(runtime)}
    assert marked == {"Synthetic run": False, "Synthetic ride": False, "Synthetic copy": True}
    # A page of two leaves one: the second record is a row like the others.
    assert views.activities(runtime.engine, WEEK, limit=2)["next_offset"] == 2
    days = schedule.calendar(runtime.engine, MONDAY, SUNDAY, TODAY)["days"]
    day = next(d for d in days if d["date"] == str(RIDE_DAY))
    assert [(d["name"], d["recorded_twice"]) for d in day["done"]] == [("Synthetic copy", True)]
    # The planned ride is done, by the record that counts: two records are no doubt.
    assert day["planned"][0]["status"] in ("done", "changed")
    assert "recorded_twice" not in day["planned"][0]["done"][0]
    week = week_progress.week_progress(runtime.engine, MONDAY, TODAY)
    twice = {
        s["actual"]["name"]: s["actual"]["recorded_twice"] for s in week["sessions"] if s["actual"]
    }
    assert twice == marked
    recent = coach_brief._recent(runtime.engine, RIDE_DAY)  # pyright: ignore[reportPrivateUsage]
    assert {r["name"]: r.get("recorded_twice", False) for r in recent} == marked


def _seconds(runtime) -> float:
    return training.volume(runtime.engine, WEEK, by="all")["totals"]["all"]["moving_s"]


def _at(ident: str, minute: int, seconds: int, sport: str = "cycling", kind=None) -> tuple:
    start = datetime(2026, 11, 5, 9) + timedelta(minutes=minute)
    return (ident, start, sport, seconds, 5000.0, 140, kind)


@pytest.mark.parametrize(
    "other",
    [
        pytest.param(_at("next", 60, 1800), id="right after it"),
        pytest.param(_at("warm-up", -20, 1200), id="a warm-up right before"),
        pytest.param(_at("overlap", 45, 1800), id="half of the shorter one overlaps"),
        pytest.param(_at("run", 5, 1800, "running"), id="another sport at the same time"),
        pytest.param(_at("later", 600, 3600), id="the same session later that day"),
        pytest.param(_at("tomorrow", 1440, 3600), id="the same time the next day"),
    ],
)
def test_two_real_sessions_are_two(runtime, other) -> None:
    _record(runtime, RIDE, other)
    assert _seconds(runtime) == 3600 + other[3]
    assert not training.second_records(runtime.engine, MONDAY, SUNDAY)


@pytest.mark.parametrize(
    "other",
    [
        pytest.param(_at("more", 44, 1800), id="more than half of the shorter one"),
        pytest.param(_at("part", 10, 600), id="a short record inside it"),
    ],
)
def test_more_than_half_is_one_session(runtime, other) -> None:
    _record(runtime, RIDE, other)
    assert len(training.second_records(runtime.engine, MONDAY, SUNDAY)) == 1


def test_a_record_gives_way_only_inside_its_total(runtime) -> None:
    """A total of one sport name holds the record it has, though the other one counts elsewhere."""
    _record(runtime, RIDE, COPY)
    only = views.activities(runtime.engine, WEEK, sport="indoor_cycling")
    assert only["totals"]["moving_s"] == 3500 and only["totals"]["count"] == 1
    assert "recorded_twice" not in only["activities"][0]
    days = series.daily_values(runtime.engine, ["activity.duration"], WEEK, sport="indoor")
    assert days["activity.duration"] == {RIDE_DAY: 3500.0}


def test_your_own_record_wins_from_one_you_gave(runtime) -> None:
    """One of two records is marked as a training you give: your own time is still there."""
    given = ("given", RIDE[1], "cycling", 3600, 30000.0, 140, "coaching")
    _record(runtime, COPY, given)
    week = week_progress.week_progress(runtime.engine, MONDAY, TODAY)
    assert week["totals"]["done_s"] == 3500
    totals = training.volume(runtime.engine, WEEK)["totals"]
    assert set(totals) == {"indoor_cycling"}


def test_two_records_on_either_side_of_midnight(runtime) -> None:
    """The one that counts is on Sunday; the week after it does not count the other again."""
    late = datetime(2026, 11, 8, 23, 59)
    _record(
        runtime,
        ("a", late, "cycling", 3600, 30000.0, 140, None),
        ("b", late + timedelta(minutes=2), "cycling", 3600, 30000.0, None, None),
    )
    after = Window(MONDAY + timedelta(days=7), MONDAY + timedelta(days=13))
    next_week = week_progress.week_progress(runtime.engine, after.start, after.end)
    assert next_week["totals"]["done_s"] == 0
    assert next_week["sessions"][0]["actual"]["recorded_twice"] is True
    found = schedule.calendar(runtime.engine, after.start, after.end, after.end)
    assert found["week_summary"][str(after.start)]["count"] == 0
    assert _seconds(runtime) == 3600
    assert training.volume(runtime.engine, after)["totals"] == {}


def test_a_workout_paired_with_the_second_record_has_the_one_that_counts(runtime) -> None:
    """intervals.icu paired the copy: the workout is done by the ride itself, which is then
    no extra session."""
    _record(runtime, RIDE, COPY)
    found = week_progress.activities_between(runtime.engine, MONDAY, SUNDAY)
    ids = {a["name"]: a["group_id"] for a in found}
    icu = {ids["Synthetic copy"]: {"paired_event_id": 77}}
    assert week_progress.paired_with(icu, found) == {"77": ids["Synthetic ride"]}


def test_the_chart_has_hours_and_load_of_the_same_record(runtime) -> None:
    _record(runtime, RIDE, COPY)
    ride = next(w for w in _chart(runtime) if w)["ride"]
    load = training.activity_loads(runtime.engine, WEEK, ATHLETE, parquet=runtime.parquet)
    assert ride["s"] == 3600 and ride["m"] == 30000 and ride["no_load"] == 0
    assert ride["load"] == pytest.approx(sum(i["load"] for i in load), abs=0.1) != 0


def test_the_dashboard_knows_the_planned_load_of_strength(runtime) -> None:
    _with_plan(runtime)
    _record(runtime, RUN, RIDE)
    found = dashboard.dashboard(
        runtime.engine, TODAY, timezone="UTC", athlete=ATHLETE, sources=["garmin"], rt=runtime
    )
    sports = {s["family"]: s for s in found["week_progress"]["sports"]}
    assert sports["strength"]["planned_load"] > 0
