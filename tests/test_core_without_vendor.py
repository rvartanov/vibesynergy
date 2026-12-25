"""The main figures need no watch brand's own scores: load, fitness, the calendar, records and
the activity list work from plain workouts (time, distance, heart rate). All data is made up."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from vibesynergy.core.timeutil import Window
from vibesynergy.query import bests, request_memo, schedule, series, thresholds, training, views
from vibesynergy.store.schema import activity_unified

TODAY = date.today()
WEEKS = Window(TODAY - timedelta(days=41), TODAY)


def _add(engine, n: int, sport: str = "running", **values) -> None:
    day = TODAY - timedelta(days=n)
    start = datetime(day.year, day.month, day.day, 8, tzinfo=UTC)
    row = {
        "group_id": f"{sport}-{n}",
        "subject_id": 1,
        "local_date": day,
        "start_utc": start,
        "sport": sport,
        "name": "Made up",
        "moving_s": 3600.0,
        "elapsed_s": 3600.0,
        "distance_m": 10000.0,
        "avg_hr": 140.0,
        "max_hr": 182.0,
        "primary_source": "files",
        "sources": [f"files:{n}"],
        "updated_at": start,
    }
    with engine.begin() as conn:
        conn.execute(activity_unified.insert().values(**{**row, **values}))


@pytest.fixture
def engine(runtime):
    for n in range(0, 42, 2):
        _add(runtime.engine, n)
    return runtime.engine


def test_load_and_fitness_come_from_heart_rate_alone(engine) -> None:
    profile = training.hr_profile(engine)
    assert (profile["max_hr"], profile["max_from"]) == (182.0, "workouts")
    now = training.training_load(engine, WEEKS)["current"]
    assert now["ctl"] > 0 and now["atl"] > 0


def test_another_source_names_its_sports_differently(runtime) -> None:
    for n in range(0, 42, 2):
        _add(runtime.engine, n, "Run")
    assert training.hr_profile(runtime.engine)["max_hr"] == 182.0
    assert training.training_load(runtime.engine, WEEKS)["current"]["ctl"] > 0


def test_a_max_heart_rate_you_gave_goes_before_what_the_workouts_show(engine) -> None:
    thresholds.set_value(engine, sport="run", metric="max_hr", value=190)
    profile = training.hr_profile(engine)
    assert (profile["max_hr"], profile["max_from"]) == (190.0, "zones & thresholds")
    assert training.hr_profile(engine, {"max_hr": 188})["max_hr"] == 188


def test_one_page_reads_the_highest_heart_rate_once(engine, monkeypatch) -> None:
    asked: list[object] = []
    real = thresholds.highest_seen_hr
    monkeypatch.setattr(thresholds, "highest_seen_hr", lambda *a: asked.append(1) or real(*a))
    with request_memo.scope():
        assert training.hr_profile(engine)["max_hr"] == training.hr_profile(engine)["max_hr"]
    assert len(asked) == 1


def test_too_few_workouts_give_no_max_heart_rate_and_no_made_up_load(runtime) -> None:
    for n in (1, 2):
        _add(runtime.engine, n)
    assert training.hr_profile(runtime.engine)["max_hr"] is None
    listed = views.activities(runtime.engine, WEEKS)
    assert listed["totals"]["load"] is None
    assert [a["load"] for a in listed["activities"]] == [None, None]
    assert "biggest_day_load" not in bests._together(bests._rows(runtime.engine, WEEKS), {})


def test_calendar_records_list_and_series_use_the_same_own_load(engine) -> None:
    # A watch brand's figure is there for one workout and must not be mixed in.
    _add(engine, 1, moving_s=7200.0, elapsed_s=7200.0, training_load=5.0)
    own = {item["id"]: item["load"] for item in training.activity_loads(engine, WEEKS)}
    assert own["running-1"] == pytest.approx(2 * own["running-0"])

    listed = views.activities(engine, WEEKS, sort="load", limit=3)
    assert listed["activities"][0]["group_id"] == "running-1"
    assert listed["activities"][0]["load"] == pytest.approx(own["running-1"])
    assert listed["activities"][0]["training_load"] == 5.0  # the brand's own stays readable
    assert listed["totals"]["load"] == pytest.approx(sum(own.values()))
    later = views.activities(engine, WEEKS, sort="load", limit=3, offset=3)["activities"]
    assert len(later) == 3 and "running-1" not in [a["group_id"] for a in later]

    yesterday = TODAY - timedelta(days=1)
    day = series.daily_values(engine, ["activity.load"], WEEKS)["activity.load"]
    assert day[yesterday] == pytest.approx(own["running-1"])
    assert series.daily_values(engine, ["activity.load"], WEEKS, sport="cycling") == {
        "activity.load": {}
    }

    shown = schedule.calendar(engine, yesterday, yesterday, TODAY)
    assert shown["days"][0]["done"][0]["load"] == pytest.approx(own["running-1"])

    record = bests._together(
        bests._rows(engine, WEEKS), training.own_loads(engine, WEEKS, list(own))
    )["biggest_day_load"]
    assert record == {"date": str(yesterday), "load": round(own["running-1"], 1)}


def test_a_multisport_shows_the_load_of_its_parts() -> None:
    assert schedule._sum_of({"a": 10.0, "b": 5.0}, ["a", "b", "c"]) == 15.0
    assert schedule._sum_of({}, ["a"]) is None
