"""The hours of a week from a template, as the calendar checks them (#679 P04): a plan that was
just made raises none of the app's own warnings, and a week the athlete makes too full does.
All names and dates are synthetic."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from test_template_events import _club, _event
from test_template_season import (  # noqa: F401 - fixtures
    FULL,
    MONDAY,
    _apply,
    _rows,
    _settings,
    _swims_rides_and_runs,
    _thresholds,
    _trained,
    on,
    seeded,
)
from tests_helpers import add_race

from vibesynergy.query import (
    plan_checks,
    plan_model,
    plan_templates,
    plan_week_choice,
    plan_week_hours,
    template_season,
)
from vibesynergy.store.schema import plan_week

RUN: dict[str, Any] = {"sport": "run", "hours_max": 10}
RIDE: dict[str, Any] = {"sport": "ride", "method": "coggan", "hours_max": 12}
SWIM: dict[str, Any] = {
    "sport": "swim",
    "type": "open_water",
    "method": "css",
    "hours_max": 6,
}
GOALS: dict[str, dict[str, Any]] = {
    "5k": {**RUN, "weeks": 12, "distance": "5k"},
    "10k": {**RUN, "weeks": 12, "distance": "10k"},
    "15k": {**RUN, "weeks": 15, "distance": "custom", "custom": {"run_km": 15.0}},
    "10mi": {**RUN, "weeks": 16, "distance": "custom", "custom": {"run_km": 16.1}},
    "half": {**RUN, "weeks": 18, "distance": "half"},
    "marathon": {**RUN, "weeks": 24, "distance": "marathon"},
    "sprint_tri": {**FULL, "weeks": 14, "distance": "sprint"},
    "olympic_tri": {**FULL, "weeks": 16, "distance": "olympic"},
    "half_tri": {**FULL, "weeks": 22, "distance": "middle"},
    "full": FULL,
    "time_trial": {**RIDE, "weeks": 12, "distance": "time_trial"},
    "road_race": {**RIDE, "weeks": 14, "distance": "road_race"},
    "gran_fondo": {**RIDE, "weeks": 22, "distance": "gran_fondo"},
    "750m": {**SWIM, "weeks": 12, "distance": "750m"},
    "1500m": {**SWIM, "weeks": 12, "distance": "1500m"},
    "3800m": {**SWIM, "weeks": 18, "distance": "3800m"},
    "5k_swim": {**SWIM, "weeks": 20, "distance": "5k"},
}


def _full_life(rt: Any, goal: str, **more: Any) -> None:
    """A plan with all that is beside its template: strength, a club, a holiday and a race."""
    chosen = {**GOALS[goal], "strength": True, **more}
    sport = str(chosen["sport"])
    if sport == "run":
        _trained(rt)
    else:
        _swims_rides_and_runs(rt)
    _thresholds(rt)
    race = _settings(rt, **chosen)
    long = goal in ("marathon", "full", "gran_fondo")  # these fit less beside the template
    club = ("swim", 45) if sport == "triathlon" else (sport, 90 if goal == "gran_fondo" else 60)
    _club(rt, MONDAY + timedelta(days=3), *club)
    away = race - timedelta(weeks=10 if long else 5, days=6)
    end = away + timedelta(days=4 if long else 6)
    _event(rt, "unavailable", away, end_date=end.isoformat())
    between = race - timedelta(weeks=3)
    metres = {"run": 5000.0, "triathlon": 5000.0, "ride": 40000.0, "swim": 750.0}[sport]
    add_race(
        rt.engine,
        "Made-up Trial",
        between,
        "B",
        sport="run" if sport == "triathlon" else sport,
        distance_m=metres,
    )
    _apply(rt)
    found = template_season.stored(rt.engine, "season")
    assert found is not None and found["kind"] == "template" and found["goal"] == goal


def _warned(rt: Any) -> dict[str, tuple[Any, ...]]:
    details = plan_model.hours_details(rt.engine, rt.settings.data_dir, "season")
    assert details
    return {
        start: (d["reason"], d["target_min"], d["counted_min"], d["feasible_min"])
        for start, d in details.items()
        # A week before the plan's first has no target.
        if d["reason"] or abs((d["target_min"] or d["counted_min"]) - d["counted_min"]) >= 5
    }


def _targets(rt: Any) -> dict[str, dict[str, float]]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(plan_week.c.monday, plan_week.c.hours)).all()
    return {monday.isoformat(): hours for monday, hours in rows}


def test_every_goal_with_a_template_is_here():
    assert set(GOALS) == set(plan_templates.load()["goals"])


@pytest.mark.parametrize("covers", ["all", "endurance"])
@pytest.mark.parametrize("goal", GOALS)
def test_a_plan_just_made_raises_no_warning_of_its_own(runtime, on, seeded, goal, covers):  # noqa: F811
    _full_life(runtime, goal, hours_covers=covers)
    assert _warned(runtime) == {}
    asks = {sport for hours in _targets(runtime).values() for sport in hours or ()}
    assert ("strength" in asks) == (covers == "all")


def test_strength_is_an_hour_of_its_own_and_never_one_of_running(runtime, on, seeded):  # noqa: F811
    _full_life(runtime, "10k")
    rows = [r for r in _rows(runtime) if r["date"] < MONDAY + timedelta(days=7)]
    minutes = {
        sport: sum(r["duration_s"] for r in rows if r["sport"] == sport) / 60
        for sport in ("Run", "WeightTraining")
    }
    hours = _targets(runtime)[MONDAY.isoformat()]
    assert minutes["WeightTraining"]
    assert hours["run"] * 60 == pytest.approx(minutes["Run"], abs=1)
    assert hours["strength"] * 60 == pytest.approx(minutes["WeightTraining"], abs=1)


@pytest.mark.parametrize("covers", ["all", "endurance"])
def test_a_club_run_that_counts_is_running_in_the_target_and_the_check(
    runtime,
    on,  # noqa: F811
    seeded,  # noqa: F811
    covers,
):
    _full_life(runtime, "10k", hours_covers=covers)
    first = [r for r in _rows(runtime) if r["date"] < MONDAY + timedelta(days=7)]
    runs = sum(r["duration_s"] for r in first if r["sport"] == "Run") / 60
    lifts = sum(r["duration_s"] for r in first if r["sport"] == "WeightTraining") / 60
    week = MONDAY.isoformat()
    assert _targets(runtime)[week]["run"] * 60 == pytest.approx(runs, abs=1)
    found = plan_model.hours_details(runtime.engine, runtime.settings.data_dir, "season")
    assert found is not None
    counted = runs + (lifts if covers == "all" else 0)
    assert found[week]["counted_min"] == pytest.approx(counted, abs=1)


def test_a_week_of_the_week_calculation_counts_a_club_run_as_it_did():
    """Its hours are shared out without a club run when they cover the endurance sports only."""
    club = {"sport": "Run", "minutes": 60, "fixed": True, "counts": True}
    assert plan_week_hours.counts(club, (), "endurance") is False
    assert plan_week_hours.counts(club, (), "endurance", True) is True


def test_only_the_weeks_of_the_template_have_their_own_lengths(runtime, on, seeded):  # noqa: F811
    """The weeks after the goal, on the way to a later race, are the week calculation's."""
    race = _settings(runtime, **{**GOALS["10k"], "strength": True})
    add_race(runtime.engine, "Made-up Later", race + timedelta(weeks=8), "B", distance_m=10000.0)
    _apply(runtime)
    record = template_season.stored(runtime.engine, "season")
    assert record is not None and record["kind"] == "template"
    found = plan_checks.stored(runtime.engine, runtime.settings.data_dir, plan_id="season")
    own = {w["start"]: bool(w.get("own_lengths")) for w in found.season["weeks"]}
    after = {start: mine for start, mine in own.items() if start > race.isoformat()}
    assert after and not any(after.values())
    assert all(mine for start, mine in own.items() if MONDAY.isoformat() <= start <= str(race))


def test_a_week_the_athlete_makes_too_full_is_still_said(runtime, on, seeded):  # noqa: F811
    _full_life(runtime, "10k")
    engine, data_dir = runtime.engine, runtime.settings.data_dir
    week = (MONDAY + timedelta(weeks=2)).isoformat()
    row = next(r for r in _rows(runtime) if r["date"].isoformat() >= week and r["sport"] == "Run")
    plan_model.set_session(
        engine,
        session_id=row["id"],
        day=row["date"],
        name="Long run",
        sport="Run",
        description="- 240m 65%",
        reason="I want more",
        author="athlete",
    )
    weeks = [{"start": week, "when": "future", "kind": "load"}]
    plan_week_choice.annotate(engine, data_dir, weeks)
    assert weeks[0]["hours_detail"]["reason"] == "minima_above_target"
