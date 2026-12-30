"""The first four weeks of training (#1179): load has nothing to compare with yet, so no load
ratio, no "rising fast", no "high risk" and no form zone, in any place that shows them."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from test_runtime_repeats import DAY, _put, _ride

from vibesynergy.core.timeutil import Window
from vibesynergy.derive import unify
from vibesynergy.query import (
    daily_coach,
    dashboard,
    fitness_model,
    planning,
    safety_floor,
    thresholds,
    training,
)


def _train(runtime, days: int) -> None:
    rides = [_ride(f"w{n}", DAY - timedelta(days=n), 8, 150.0) for n in range(days)]
    _put(runtime, "garmin", rides, "first-weeks")
    unify.rebuild(runtime.engine)
    thresholds.set_value(
        runtime.engine, sport="bike", metric="ftp", value=200.0, date_set=DAY - timedelta(days=60)
    )


@pytest.mark.parametrize(("days", "enough"), [(7, False), (27, False), (28, True)])
def test_no_judgement_before_four_weeks(runtime, days, enough) -> None:
    _train(runtime, days)
    load = dashboard._load(runtime.engine, DAY, runtime)
    assert load["history"]["days"] == days and load["history"]["enough"] is enough
    assert load["ctl"] > 0  # the numbers stay
    for key in ("acwr", "form", "form_zone", "ctl_ramp_7d"):
        assert (load[key] is not None) is enough, key

    inputs = daily_coach.capture(runtime, DAY, "morning")["inputs"]
    if not enough:
        assert inputs["week"]["volume_ramp_pct"] is None and inputs["form"] is None
        assert not {"load_spike", "acwr_high", "tsb_deep"} & set(inputs["safety"]["rules"])

    fitness = training.training_load(runtime.engine, Window(DAY - timedelta(days=41), DAY))
    assert (fitness["row_zones"][-1] is not None) is enough
    assert ("note" in fitness["history"]) is not enough
    assert planning._fitness_part(fitness)["history"]["enough"] is enough


def test_the_safety_floor_does_not_judge_a_short_history() -> None:
    load = {"tsb": -60.0, "acwr": 4.0, "history": {"enough": False}}
    short = safety_floor.signals_from_dashboard({}, {**load, "ramp_pct": 300}, [], False)
    assert safety_floor.evaluate(short)["rules"] == []
    known = safety_floor.signals_from_dashboard(
        {}, {**load, "history": {"enough": True}}, [], False
    )
    assert {"acwr_high", "tsb_deep"} <= set(safety_floor.evaluate(known)["rules"])


def test_a_projection_names_a_zone_only_from_the_fourth_week() -> None:
    first = date(2026, 1, 1)
    history = fitness_model.LoadHistory(first, first)
    zones = fitness_model.parse_zones(
        "```toml\n[zones]\ntransition = 20\nfresh = 5\ngrey = -10\noptimal = -30\n```"
    )
    rows = fitness_model.project(50, 60, first, {}, first + timedelta(days=30), zones, history)
    assert next(r["date"] for r in rows if r["form_zone"]) == "2026-01-28"
