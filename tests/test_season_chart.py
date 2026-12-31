"""The season chart (#1191): the weeks behind it say the same as the projection, the week bar
and the fitness they come from; what is not known is counted, never a zero; a plan of one week,
one of two years, no plan and no race all give weeks to draw. Synthetic data only."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_plan_checks import CASES, applied, kb  # noqa: F401  (the fixture)
from test_replan_task import _season, _today
from tests_helpers import add_race

from vibesynergy.api.app import create_app
from vibesynergy.core.timeutil import Window
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import share
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    key_sessions,
    plan_builder,
    plan_changes,
    plan_model,
    planning,
    season_chart,
    training,
    week_progress,
)
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import activity_unified, plan_link

MONDAY = date(2026, 11, 2)
TODAY = MONDAY + timedelta(days=9)  # the Wednesday of week 2
GYM = '[garmin]\nDEAD_BUG sets=2 reps=10 rest=45s "Dead bug"\n'
RUN = "Main set\n- 40m 70-80% Pace\n"


def _plan(engine, weeks: int = 4, start: date = MONDAY) -> None:
    plan_model.create_plan(
        engine,
        name="Season",
        start=start,
        end=start + timedelta(days=7 * weeks - 1),
        reason="new",
        author="athlete",
    )


def _set(engine, day: date, name: str, sport: str = "Run", text: str = RUN) -> str:
    return plan_model.set_session(
        engine,
        session_id=None,
        day=day,
        name=name,
        sport=sport,
        description=text,
        reason="test",
        author="athlete",
    )["session_id"]


def _week(engine, n: int, **values) -> None:
    plan_model.set_week(engine, week=n, reason="test", author="athlete", **values)


def _done(runtime, *rows: tuple) -> None:
    """(day, sport, seconds, metres, heart rate[, start hour])"""
    raw = runtime.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key=f"season-{rows[0][0]}-{len(rows)}",
        payload=repr(rows).encode(),
        content_type="text/plain",
    )
    records = [
        Activity(
            f"{day}-{i}",
            datetime(day.year, day.month, day.day, more[0] if more else 6 + 3 * i, tzinfo=UTC),
            day,
            sport,
            moving_s=seconds,
            distance_m=metres,
            avg_hr=hr,
            name=f"Synthetic {sport}",
        )
        for i, (day, sport, seconds, metres, hr, *more) in enumerate(rows)
    ]
    with runtime.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(runtime.engine)


def _chart(runtime, today: date = TODAY, **options) -> dict[str, dict]:
    out = season_chart.season(
        runtime.engine,
        today,
        raw=runtime.raw,
        parquet=runtime.parquet,
        data_dir=runtime.settings.data_dir,
        **options,
    )
    return {w["start"]: w for w in out["weeks"]}


def _sum(side: dict, key: str) -> float:
    return sum(row[key] or 0 for fam, row in side.items() if fam != "coaching")


def _season_with_training(runtime) -> None:
    _plan(runtime.engine)
    _week(runtime.engine, 1, phase="base", kind="load", targets={"run": {"time_s": 9000}})
    _week(runtime.engine, 2, phase="base", kind="recovery")
    _week(runtime.engine, 4, phase="taper", kind="taper", targets={"ride": {"time_s": 7200}})
    for week in range(3):
        for day in (1, 3, 5):
            _set(runtime.engine, MONDAY + timedelta(weeks=week, days=day), "Easy run")
    _set(runtime.engine, MONDAY + timedelta(weeks=2, days=6), "Strength", "WeightTraining", GYM)
    _done(
        runtime,
        (MONDAY + timedelta(days=1), "running", 2400, 7000.0, 145),
        (MONDAY + timedelta(days=2), "cycling", 5400, 40000.0, 130),
        (MONDAY + timedelta(days=8), "running", 2500, 7200.0, 146),
    )


def _ahead(projection: dict) -> dict[str, float]:
    """The load per week that a projection counts."""
    out: dict[str, float] = defaultdict(float)
    for row in projection["rows"]:
        out[str(planning.monday_of(date.fromisoformat(row["date"])))] += row["load"]
    return out


def test_planned_load_is_what_the_projection_counts(runtime) -> None:
    _season_with_training(runtime)
    weeks = _chart(runtime)
    ahead = _ahead(planning.projection(runtime.engine, runtime.raw, TODAY, parquet=runtime.parquet))
    for n in (2, 3):  # a week with workouts, and one with only a target
        start = str(MONDAY + timedelta(weeks=n))
        assert ahead[start] > 0
        assert _sum(weeks[start]["planned"], "load") == pytest.approx(ahead[start], abs=1)


def test_time_and_distance_are_the_week_bars(runtime) -> None:
    _season_with_training(runtime)
    weeks = _chart(runtime)
    for start, week in weeks.items():
        bar = week_progress.week_progress(
            runtime.engine, date.fromisoformat(start), TODAY, raw=runtime.raw
        )
        assert _sum(week["planned"], "s") == bar["totals"]["goal_s"], start
        assert _sum(week["done"], "s") == bar["totals"]["done_s"], start
        done_m = sum(s["done_distance_m"] or 0 for s in bar["sports"])
        assert _sum(week["done"], "m") == pytest.approx(done_m)
    # The target of week 1 counts, not its three runs of 40 minutes.
    assert weeks[str(MONDAY)]["planned"]["run"]["s"] == 9000


def test_done_load_is_the_load_behind_fitness(runtime) -> None:
    _season_with_training(runtime)
    twin = MONDAY + timedelta(days=3)
    _done(
        runtime,
        (twin, "cycling", 3600, 30000.0, 140, 9),
        (twin, "indoor_cycling", 3500, 29000.0, 139, 9),
    )
    window = Window(MONDAY, TODAY)
    athlete = {"max_hr": 190, "resting_hr": 50}
    rows = training.training_load(runtime.engine, window, athlete=athlete, parquet=runtime.parquet)[
        "rows"
    ]
    weeks = _chart(runtime, athlete=athlete)
    done = sum(_sum(w["done"], "load") for w in weeks.values())
    assert done > 0
    assert done == pytest.approx(sum(r[1] for r in rows), abs=1)
    assert all(row["no_load"] == 0 for w in weeks.values() for row in w["done"].values())


def test_what_is_not_known_is_counted_and_never_zero(runtime) -> None:
    _plan(runtime.engine)
    _set(runtime.engine, MONDAY + timedelta(weeks=2, days=1), "Five km", "Run", "- 5km Z2 Pace\n")
    _done(runtime, (MONDAY + timedelta(days=2), "strength_training", 2400, None, None))
    weeks = _chart(runtime)
    done = weeks[str(MONDAY)]["done"]["strength"]
    assert done["load"] is None and done["no_load"] == 1 and done["no_distance"] == 0
    planned = weeks[str(MONDAY + timedelta(weeks=2))]["planned"]["run"]
    assert planned["load"] is None and planned["no_load"] == 1


def test_a_planned_run_without_distance_is_named(runtime) -> None:
    _season_with_training(runtime)
    run = _chart(runtime)[str(MONDAY + timedelta(weeks=2))]["planned"]["run"]
    assert run["m"] is None and run["no_distance"] == 3


def test_phase_kind_and_races_per_week(runtime) -> None:
    _season_with_training(runtime)
    add_race(runtime.engine, "Harbour 10K", MONDAY + timedelta(weeks=3, days=6), "A", kind="race")
    weeks = list(_chart(runtime).values())
    assert [w["kind"] for w in weeks] == ["load", "recovery", None, "taper"]
    assert [w["phase"] for w in weeks] == ["base", "base", None, "taper"]
    assert [[r["name"] for r in w["races"]] for w in weeks] == [[], [], [], ["Harbour 10K"]]


def test_sessions_carry_what_was_planned_and_done(runtime) -> None:
    _season_with_training(runtime)
    first = _chart(runtime)[str(MONDAY)]["sessions"]
    run = first[0]
    assert (run["status"], run["family"]) == ("done", "run")
    assert run["planned"]["s"] == 2400 and run["done"]["m"] == 7000
    assert [s["status"] for s in first] == ["done", "extra", "missed", "missed"]


def test_coaching_is_its_own_row(runtime) -> None:
    _season_with_training(runtime)
    with runtime.engine.begin() as conn:
        ride = activity_unified.c.sport == "cycling"
        conn.execute(activity_unified.update().where(ride).values(kind="coaching"))
    week = _chart(runtime)[str(MONDAY)]
    assert "ride" not in week["done"] and week["done"]["coaching"]["s"] == 5400


@pytest.mark.parametrize("weeks", [1, 104])
def test_a_plan_of_one_week_and_one_of_two_years(runtime, weeks) -> None:
    _plan(runtime.engine, weeks)
    for n in range(1, weeks + 1, 25):
        _week(runtime.engine, n, phase="base", kind="load", targets={"run": {"time_s": 3600}})
    _week(runtime.engine, weeks, phase="base", kind="load", targets={"run": {"time_s": 3600}})
    found = list(_chart(runtime, MONDAY))
    assert len(found) == weeks and found[0] == str(MONDAY)


def test_without_a_plan_the_last_weeks_and_the_way_to_the_race(runtime) -> None:
    _done(runtime, (MONDAY, "running", 1800, 5000.0, 140))
    weeks = list(_chart(runtime).values())
    assert len(weeks) == season_chart.PAST_WEEKS and weeks[-1]["start"] <= str(TODAY)
    assert not any(w["planned"] for w in weeks) and any(w["done"] for w in weeks)
    add_race(runtime.engine, "Harbour 10K", TODAY + timedelta(weeks=5), "A", kind="race")
    assert len(_chart(runtime)) == season_chart.PAST_WEEKS + 5


def test_around_gives_only_the_weeks_beside(runtime) -> None:
    _season_with_training(runtime)
    asked = MONDAY + timedelta(weeks=1, days=2)
    assert list(_chart(runtime, around=asked, before=1, after=1)) == [
        str(MONDAY + timedelta(weeks=n)) for n in range(3)
    ]


def test_fitness_is_the_forms(runtime) -> None:
    _season_with_training(runtime)
    line = season_chart.fitness_line(
        runtime.engine, TODAY, raw=runtime.raw, parquet=runtime.parquet
    )
    weeks = {w["start"]: w for w in line["weeks"]}
    assert list(weeks) == list(_chart(runtime))
    form = planning.form(runtime.engine, runtime.raw, TODAY, parquet=runtime.parquet)
    sunday = str(MONDAY + timedelta(days=6))
    past = next(r for r in form["fitness"]["rows"] if r[0] == sunday)
    assert weeks[str(MONDAY)]["fitness"] == {
        "value": pytest.approx(past[2], abs=0.06),
        "projected": False,
    }
    last = form["projection"]["rows"][-1]
    assert weeks[str(MONDAY + timedelta(weeks=3))]["fitness"] == {
        "value": pytest.approx(last["ctl"], abs=0.06),
        "projected": True,
    }


def test_a_season_longer_than_the_chart_keeps_the_weeks_around_today(runtime) -> None:
    _plan(runtime.engine, 200, MONDAY - timedelta(weeks=100))
    for n in (1, 200):
        _week(runtime.engine, n, phase="base", kind="load", targets={"run": {"time_s": 3600}})
    found = list(_chart(runtime))
    assert len(found) == season_chart.MAX_WEEKS
    assert found[0] > str(MONDAY - timedelta(weeks=100)) and str(MONDAY) in found


def test_a_plan_that_ended_long_ago_is_not_the_season(runtime) -> None:
    _plan(runtime.engine, 4)
    for n in (1, 4):
        _week(runtime.engine, n, phase="base", kind="load", targets={"run": {"time_s": 3600}})
    assert next(iter(_chart(runtime, MONDAY + timedelta(weeks=7)))) == str(MONDAY)
    later = MONDAY + timedelta(weeks=9)
    assert len(_chart(runtime, later)) == season_chart.PAST_WEEKS


def test_intervals_pairing_names_the_activity(runtime) -> None:
    """intervals.icu paired the ride with Thursday's session; it was done a day later."""
    _plan(runtime.engine)
    day = MONDAY + timedelta(days=3)
    ident = _set(runtime.engine, day, "Endurance ride", "Ride", "- 60m 65%\n")
    _done(runtime, (day + timedelta(days=1), "cycling", 3600, 30000.0, 140, 9))
    with runtime.engine.begin() as conn:
        conn.execute(
            plan_link.insert().values(session_id=ident, target="intervals", remote_id="77")
        )
    assert _chart(runtime)[str(MONDAY)]["sessions"][0]["status"] == "missed"
    runtime.raw.put(
        source="intervals_icu",
        dataset="activities",
        item_key="2026-11",
        payload=json.dumps(
            [
                {
                    "id": "i1",
                    "external_id": f"{day + timedelta(days=1)}-0",
                    "start_date": f"{day + timedelta(days=1)}T09:00:00Z",
                    "paired_event_id": 77,
                }
            ]
        ).encode(),
        content_type="application/json",
    )
    sessions = _chart(runtime)[str(MONDAY)]["sessions"]
    assert [(s["status"], s["done"]["s"]) for s in sessions] == [("done", 3600)]


def test_an_optional_workout_is_in_no_total(runtime) -> None:
    """The week bar leaves its time out of the goal; so do the load and the projection."""
    _plan(runtime.engine)
    this = MONDAY + timedelta(weeks=1)
    after = this + timedelta(weeks=1)
    _set(runtime.engine, this, "Swim (optional)", "Swim", "- 30m Z2 HR\n")
    _set(runtime.engine, after, "Easy run")
    _set(runtime.engine, after + timedelta(days=1), "Ride (optional)", "Ride", "- 60m 65%\n")
    target = {"ride": {"time_s": 14400}}
    _week(runtime.engine, 4, phase="base", kind="load", targets=target)
    _set(runtime.engine, after + timedelta(days=8), "Ride (optional)", "Ride", "- 60m 65%\n")
    weeks = _chart(runtime)
    assert weeks[str(this)]["planned"] == {}
    assert weeks[str(this)]["sessions"][0]["status"] == "optional"  # no debt
    second, last = (weeks[str(after + timedelta(weeks=n))] for n in range(2))
    assert set(second["planned"]) == {"run"} and len(second["sessions"]) == 2
    # The target has the optional hour in it: three hours are left of four.
    assert last["planned"]["ride"]["s"] == 10800
    found = planning.projection(runtime.engine, runtime.raw, TODAY)
    per_hour = found["basis"]["load_per_hour"]
    assert last["planned"]["ride"]["load"] == pytest.approx(3 * per_hour, abs=0.1)
    ahead = _ahead(found)
    for week in (second, last):
        assert _sum(week["planned"], "load") == pytest.approx(ahead[week["start"]], abs=1)
        bar = week_progress.week_progress(
            runtime.engine, date.fromisoformat(week["start"]), TODAY, raw=runtime.raw
        )
        assert _sum(week["planned"], "s") == bar["totals"]["goal_s"]
        if week is second:
            loads = sum(s["planned_load"] or 0 for s in bar["sports"])
            assert loads == pytest.approx(_sum(week["planned"], "load"), abs=0.2)


def test_a_multisport_counts_its_parts(runtime) -> None:
    day = MONDAY + timedelta(days=5)
    _done(
        runtime,
        (day, "multi_sport", 7200, 40000.0, 140, 9),
        (day, "cycling", 4200, 32000.0, 140, 9),
        (day, "running", 3000, 8000.0, 150, 10),
    )
    week = _chart(runtime)[str(MONDAY)]
    assert set(week["done"]) == {"ride", "run"} and _sum(week["done"], "s") == 7200
    assert len(week["sessions"]) == 2


def test_the_coachs_weeks_say_the_same_load(runtime) -> None:
    """Plan against done: a session recorded twice counts once, as in the fitness, and a
    workout without steps has the load the projection gives it."""
    _plan(runtime.engine)
    _set(runtime.engine, MONDAY, "Easy run")
    _set(runtime.engine, MONDAY + timedelta(days=1), "Strength", "WeightTraining", GYM)
    twin = MONDAY + timedelta(days=3)
    _done(
        runtime,
        (MONDAY, "running", 2400, 7000.0, 145),
        (twin, "cycling", 3600, 30000.0, 140, 9),
        (twin, "indoor_cycling", 3500, 29000.0, 139, 9),
    )
    athlete = {"max_hr": 190, "resting_hr": 50}
    week = _chart(runtime, athlete=athlete)[str(MONDAY)]
    row = planning.plan_vs_done(
        runtime.engine,
        runtime.raw,
        TODAY,
        last=MONDAY,
        weeks=1,
        athlete=athlete,
        parquet=runtime.parquet,
    )["weeks"][0]
    assert week["planned"]["strength"]["load"] > 0
    assert row["planned_load"] == pytest.approx(_sum(week["planned"], "load"), abs=0.2)
    assert row["done_load"] == pytest.approx(_sum(week["done"], "load"), abs=0.2) != 0
    rides = [s for s in week["sessions"] if s["family"] == "ride"]
    assert sorted(s["done"]["twin"] for s in rides) == [False, True]


# --- the projection it shares its counting with --------------------------------------------------


def test_a_week_that_is_done_gets_no_second_load_from_its_target(runtime) -> None:
    """Everything of this week is done: its target is not planned again over the days left."""
    _plan(runtime.engine)
    _week(runtime.engine, 2, phase="base", kind="load", targets={"run": {"time_s": 7200}})
    _week(runtime.engine, 3, phase="base", kind="load", targets={"run": {"time_s": 7200}})
    monday = MONDAY + timedelta(weeks=1)
    _set(runtime.engine, monday, "Easy run")
    _done(runtime, (monday, "running", 2400, 7000.0, 145))
    rows = planning.projection(runtime.engine, runtime.raw, TODAY)["rows"]
    left = [r["load"] for r in rows if str(TODAY) < r["date"] <= str(monday + timedelta(days=6))]
    assert left and not any(left)
    assert any(r["load"] for r in rows if r["date"] > str(monday + timedelta(days=6)))


FIVE_KM = "- 5km Z2 Pace\n"  # no threshold pace: no time, so no load


def test_a_workout_nobody_can_count_leaves_the_target(runtime) -> None:
    """The week's target gives the load, in the projection and as an estimate in the chart."""
    _plan(runtime.engine)
    for n in (2, 3):
        _week(runtime.engine, n, phase="base", kind="load", targets={"run": {"time_s": 14400}})
        friday = MONDAY + timedelta(weeks=n - 1, days=4)
        _set(runtime.engine, friday, "Five km", "Run", FIVE_KM)
    found = planning.projection(runtime.engine, runtime.raw, TODAY)
    full = 4 * found["basis"]["load_per_hour"]
    weeks = _chart(runtime)
    for n in (1, 2):
        start = str(MONDAY + timedelta(weeks=n))
        assert _ahead(found)[start] == pytest.approx(full, abs=1)
        run = weeks[start]["planned"]["run"]
        assert run["estimate"] and run["no_load"] == 0
        assert run["load"] == pytest.approx(full, abs=0.1)
    # Done, it leaves nothing to plan again, though it still cannot be counted.
    _done(runtime, (MONDAY + timedelta(weeks=1, days=4), "running", 1800, 5000.0, 145))
    friday = MONDAY + timedelta(weeks=1, days=4)
    rows = planning.projection(runtime.engine, runtime.raw, friday)["rows"]
    assert not any(r["load"] for r in rows if str(friday) < r["date"] <= str(friday)[:8] + "15")


@pytest.mark.parametrize("target", [{"time_s": 14400}, {"load": 200}])
def test_only_what_is_left_of_a_target_counts(runtime, target) -> None:
    _plan(runtime.engine)
    _week(runtime.engine, 2, phase="base", kind="load", targets={"run": target})
    this = MONDAY + timedelta(weeks=1)

    def left() -> float:
        rows = planning.projection(runtime.engine, runtime.raw, TODAY)["rows"]
        sunday = str(this + timedelta(days=6))
        return sum(r["load"] for r in rows if str(TODAY) < r["date"] <= sunday)

    whole = left()
    # Another sport, and a training you gave, take nothing off it.
    _done(runtime, (this, "cycling", 3600, 30000.0, 140))
    _done(runtime, (this, "running", 3500, 9000.0, 140), (this, "running", 60, 100.0, 140))
    with runtime.engine.begin() as conn:
        runs = activity_unified.c.sport == "running"
        conn.execute(activity_unified.update().where(runs).values(kind="coaching"))
    rate = planning.session_loads(runtime.engine, TODAY).per_hour
    asked = 4 * rate if "time_s" in target else target["load"]
    assert whole > 0 and left() == pytest.approx(asked, abs=1)
    _done(runtime, *((this + timedelta(days=d), "running", 5400, 15000.0, 145) for d in (0, 1)))
    with runtime.engine.begin() as conn:
        given = activity_unified.c.moving_s < 5400
        conn.execute(activity_unified.update().where(given).values(kind="coaching"))
    counts = planning.session_loads(runtime.engine, TODAY)
    loads = training.activity_loads(runtime.engine, Window(this, TODAY), include_coaching=False)
    done = sum(i["load"] or 1.5 * counts.per_hour for i in loads if i["family"] == "run")
    rest = 1 * counts.per_hour if "time_s" in target else max(0, 200 - done)
    assert left() == pytest.approx(rest, abs=1)


def test_planned_load_does_not_follow_the_pages_period(runtime) -> None:
    _plan(runtime.engine)
    _week(runtime.engine, 3, phase="base", kind="load", targets={"run": {"time_s": 7200}})
    _done(
        runtime,
        *((TODAY - timedelta(days=4 * n), "running", 3600, 10000.0, 150, 8) for n in range(9)),
    )
    short = Window(TODAY - timedelta(days=5), TODAY)
    both = [
        planning.form(
            runtime.engine,
            runtime.raw,
            TODAY,
            window=window,
            athlete={"max_hr": 190, "resting_hr": 50},
        )["projection"]["basis"]
        for window in (None, short)
    ]
    assert both[0]["load_per_hour"] == both[1]["load_per_hour"] != planning.DEFAULT_LOAD_PER_HOUR


# --- the plan before and after a change -----------------------------------------------------------


EDIT = [{"subject": "settings", "settings": {"hours_min": 6, "hours_max": 10}}]


def _compare(runtime, today: date, edits: list | None = None) -> tuple[dict, dict]:
    drawn: dict = {}
    found = plan_changes.preview_with_token(
        runtime.engine, runtime.settings.data_dir, today, edits or EDIT, drawn
    )
    return found, season_chart.of_preview(runtime, today, drawn) or {}


def test_a_preview_puts_the_plan_as_it_is_beside_the_new_one(runtime) -> None:
    _season(runtime)
    today = _today(runtime)
    found, chart = _compare(runtime, today)
    assert chart["has_plan"] and any("was" in w for w in chart["weeks"])
    listed = {w["monday"]: w for w in found["weeks"]}
    stored = _chart(runtime, today)
    for week in chart["weeks"]:
        was = week.get("was") or week
        # The plan as it is: the same numbers as everywhere else.
        assert _sum(was["planned"], "load") == pytest.approx(
            _sum(stored[week["start"]]["planned"], "load")
        )
        row = listed.get(week["start"])
        if row and row["after"]:
            # The hours in the preview's own table.
            assert _sum(week["planned"], "s") / 3600 == pytest.approx(
                row["after"]["hours"], abs=0.02
            )
    # Nothing was written.
    assert _chart(runtime, today) == stored


def test_the_new_plan_is_what_carrying_it_out_gives(runtime) -> None:
    _season(runtime)
    today = _today(runtime)
    _found, chart = _compare(runtime, today)
    plan_changes.commit(
        runtime, EDIT, author="portal", builder_author="athlete", today=today, reason="test"
    )
    stored = _chart(runtime, today)
    keys = ("n", "phase", "kind", "planned")
    for week in chart["weeks"]:
        after = stored[week["start"]]
        assert {k: week[k] for k in keys} == {k: after[k] for k in keys}
        assert [s["id"] for s in week["sessions"]] == [s["id"] for s in after["sessions"]]
        assert [s["key"] for s in week["sessions"]] == [s["key"] for s in after["sessions"]]


def _goal(race: date) -> list[dict]:
    return [
        {
            "subject": "settings",
            "settings": {
                "goal": {"new": {"name": "Hometown Marathon", "date": race.isoformat()}},
                "sport": "run",
                "distance": "marathon",
                "type": "road",
                "hours_min": 5,
                "hours_max": 8,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": False,
                "tests": False,
            },
        }
    ]


def _sunday(today: date, weeks: int) -> date:
    return today + timedelta(days=6 - today.weekday(), weeks=weeks)


def test_after_a_plan_that_ended_there_is_nothing_to_compare_with(runtime) -> None:
    today = _today(runtime)
    _plan(runtime.engine, 8, planning.monday_of(today) - timedelta(weeks=11))
    for n in range(1, 9):
        _week(runtime.engine, n, phase="base", kind="load", targets={"run": {"time_s": 9000}})
    _found, chart = _compare(runtime, today, _goal(_sunday(today, 15)))
    assert not chart["has_plan"] and not any("was" in w for w in chart["weeks"])
    assert chart["weeks"][0]["planned"]


def test_a_first_plan_starts_at_its_own_first_week(runtime) -> None:
    today = _today(runtime)
    _found, chart = _compare(runtime, today, _goal(_sunday(today, 45)))
    first = chart["weeks"][0]
    assert not chart["has_plan"] and first["start"] > str(today) and first["planned"]


def test_a_change_brings_its_race(runtime) -> None:
    _season(runtime)
    today = _today(runtime)
    day = _sunday(today, 5)
    values = {
        "kind": "race",
        "name": "Harbour 10K",
        "date": day.isoformat(),
        "sport": "run",
        "distance_m": 10000,
        "priority": "B",
    }
    edit = {"subject": "race", "action": "add", "values": values}
    _found, chart = _compare(runtime, today, [*EDIT, edit])
    week = next(w for w in chart["weeks"] if w["start"] == str(planning.monday_of(day)))
    assert [r["name"] for r in week["races"]] == ["Harbour 10K"]
    assert week["was"]["races"] == []


def test_a_target_that_goes_and_a_training_you_give(runtime) -> None:
    _plan(runtime.engine)
    _week(runtime.engine, 3, phase="base", kind="load", targets={"run": {"time_s": 7200}})
    monday = MONDAY + timedelta(weeks=2)
    _set(runtime.engine, monday + timedelta(days=8), "Coaching: intervals 5x3 min")
    target = {"monday": monday.isoformat(), "sport": "run", "after": None}
    drawn = {
        "changes": {"targets": [target]},
        "settings": {},
        "plan_id": plan_model.current_plan_id(runtime.engine),
        "new_plan": None,
        "races_before": [],
        "races_after": [],
    }
    folder = runtime.settings.data_dir
    chart = season_chart.compare(runtime.engine, folder, TODAY, drawn) or {}
    weeks = {w["start"]: w for w in chart["weeks"]}
    week = weeks[str(monday)]
    assert week["planned"] == {} and week["was"]["planned"]["run"]["s"] == 7200
    # One you give is no hard day of your own, here as in the season.
    given = weeks[str(monday + timedelta(weeks=1))]["sessions"]
    assert given == _chart(runtime)[str(monday + timedelta(weeks=1))]["sessions"]
    assert [s["hard"] for s in given] == [False]


def test_a_chart_that_fails_leaves_the_preview(runtime, monkeypatch, caplog) -> None:
    _season(runtime)

    def broken(*_args, **_options):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(season_chart, "compare", broken)
    client = TestClient(create_portal_app(runtime), base_url="http://127.0.0.1:8447")
    own = {"x-vibesynergy": "portal"}
    reply = client.post("/api/plan/preview", json={"edits": EDIT}, headers=own)
    assert reply.status_code == 200
    found = reply.json()["data"]
    assert found["token"] and found["weeks"] and found["chart"] is None
    assert "season chart of a preview failed" in caplog.text
    again = client.post("/api/plan/changes", json={"edits": EDIT, "token": "0" * 32}, headers=own)
    assert again.status_code == 200
    assert again.json()["data"]["changed"] and again.json()["data"]["preview"]["chart"] is None


def test_key_workouts_of_a_changed_plan(kb) -> None:  # noqa: F811
    case = CASES["polarised"]
    with applied(kb, case) as (rt, _built), plan_builder.pending(case.settings()):
        edit = [{"subject": "settings", "settings": {"taper_weeks": 1}}]
        _found, chart = _compare(rt, case.start, edit)
        assert any(s["key"] for w in chart["weeks"] for s in w["sessions"])


def test_key_workouts_are_the_plans(kb) -> None:  # noqa: F811
    case = CASES["polarised"]
    with applied(kb, case) as (rt, _built), plan_builder.pending(case.settings()):
        wanted = key_sessions.ids(rt.engine, rt.settings.data_dir)
        shown = [s for w in _chart(rt, case.start).values() for s in w["sessions"]]
        assert {str(s["id"]) for s in shown if s["key"]} == wanted != set()


def test_the_chart_is_beside_the_token(runtime) -> None:
    _season(runtime)
    today = _today(runtime)
    engine, folder = runtime.engine, runtime.settings.data_dir
    assert (
        plan_changes.preview_with_token(engine, folder, today, EDIT)["token"]
        == _compare(runtime, today)[0]["token"]
    )


# --- the portal -----------------------------------------------------------------------------------


def test_the_routes(runtime) -> None:
    _season(runtime)
    client = TestClient(create_portal_app(runtime), base_url="http://127.0.0.1:8447")
    data = client.get("/api/season-chart").json()["data"]
    assert len(data["weeks"]) >= 12 and "fitness" not in data["weeks"][0]
    near = client.get(f"/api/season-chart?around={data['today']}&before=1&after=3").json()["data"]
    assert len(near["weeks"]) == 5
    line = client.get("/api/season-chart?fitness=true").json()["data"]["weeks"]
    assert [w["start"] for w in line] == [w["start"] for w in data["weeks"]]
    assert set(line[0]) == {"start", "fitness"}  # the line alone, not the season again
    assert client.get("/api/season-chart?before=99").status_code == 400
    own = {"x-vibesynergy": "portal"}
    reply = client.post("/api/plan/preview", json={"edits": EDIT}, headers=own).json()["data"]
    assert reply["chart"]["weeks"]
    stale = client.post(
        "/api/plan/changes", json={"edits": EDIT, "token": "0" * 32}, headers=own
    ).json()["data"]
    assert stale["changed"] and stale["preview"]["chart"]["weeks"]


def test_no_share_link_reaches_it(runtime) -> None:
    """A link shows what it showed before: not the season, whatever pages it has."""
    host = "server.example.ts.net"
    settings = replace(runtime.settings, server={"public_url": f"https://{host}"})
    rt = Runtime.open(settings)
    code, _row = share.create(rt.engine, "person-a", ["*"])
    client = TestClient(create_app(rt, with_mcp=False), base_url=f"https://{host}")
    base = f"/vibesynergy/share/{code}/api"
    assert client.get(f"{base}/schedule?start={TODAY}&end={TODAY}").status_code == 200
    assert client.get(f"{base}/season-chart").status_code in (403, 404)
    rt.close()
