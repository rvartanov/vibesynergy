"""#803: the plan builder refuses input that cannot be meant, with a sentence that names the
field, the same in the portal, chat and MCP (they share ``plan_builder.validate`` and
``draft``). Synthetic data only."""

from __future__ import annotations

import math
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa

from vibesynergy.i18n import translator
from vibesynergy.query import kb_seeds, plan_audit, plan_builder, plan_methods
from vibesynergy.store import schema as sc


@pytest.fixture(scope="module")
def world():
    engine = sa.create_engine("sqlite://")
    sc.metadata.create_all(engine)
    kb_seeds.sync(engine, create_only=True)
    defs = {
        d.id: d
        for d in (
            plan_methods.definition(a)
            for a in plan_audit.current_articles(engine)
            if a["slug"].startswith("method-")
        )
    }
    base = next(
        c for c in plan_audit.base_cases(defs) if c.method == "friel" and c.distance == "full"
    ).settings()
    with tempfile.TemporaryDirectory() as tmp:
        yield engine, Path(tmp), base


def _draft(world: Any, settings: dict[str, Any]) -> dict[str, Any]:
    engine, tmp, _ = world
    with plan_builder.pending(plan_builder.validate(settings)):
        return plan_builder.draft(engine, tmp, plan_audit.TODAY)


def _sessions(season: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [(s["date"], s["name"], s["minutes"]) for w in season["weeks"] for s in w["sessions"]]


def test_inverted_hours_are_refused(world) -> None:
    base = world[2]
    with pytest.raises(plan_builder.InputError, match="minimum cannot be above the maximum"):
        plan_builder.validate({**base, "hours_min": 16, "hours_max": 9})


def test_inverted_hours_are_refused_after_a_partial_change_is_merged(world) -> None:
    stored = {"hours_min": 9.0, "hours_max": 16.0}
    with pytest.raises(plan_builder.InputError, match="Weekly hours"):
        plan_builder.merge_settings(stored, plan_builder.validate({"hours_max": 6}))
    assert plan_builder.merge_settings(stored, {"hours_max": 20.0})["hours_max"] == 20.0


@pytest.mark.parametrize("bad", [None, [], {}, "x", float("nan"), True])
def test_hours_that_are_no_number_are_refused_not_crashed(bad) -> None:
    with pytest.raises(ValueError):
        plan_builder.validate({"hours_min": bad})


def test_text_booleans_are_parsed_strictly(world) -> None:
    base = world[2]
    texts = {**base, "strength": "false", "tests": "false", "recent": "false"}
    real = {**base, "strength": False, "tests": False, "recent": False}
    assert plan_builder.validate(texts) == plan_builder.validate(real)
    assert _sessions(_draft(world, texts)) == _sessions(_draft(world, real))
    assert plan_builder.validate({"strength": "Ja", "tests": 1}) == {
        "strength": True,
        "tests": True,
    }


@pytest.mark.parametrize("bad", ["maybe", "", 2, None, [], {}, 0.5])
def test_a_boolean_that_is_none_is_refused_with_its_field(bad) -> None:
    with pytest.raises(plan_builder.InputError, match="strength must be yes or no"):
        plan_builder.validate({"strength": bad})


def test_mobility_switch_is_parsed_strictly() -> None:
    assert plan_builder.validate({"mobility": {"on": "false"}}) == {"mobility": {"on": False}}
    with pytest.raises(plan_builder.InputError, match=r"mobility\.on must be yes or no"):
        plan_builder.validate({"mobility": {"on": "x"}})


@pytest.mark.parametrize("bad", [-55, math.nan, math.inf, "abc", "-3", True, [], {}])
def test_custom_distances_must_be_positive_and_finite(bad) -> None:
    with pytest.raises(plan_builder.InputError, match=r"custom\.run_km must be a positive number"):
        plan_builder.validate({"distance": "custom", "custom": {"run_km": bad}})


def test_a_custom_distance_of_only_zero_is_refused_but_a_zero_leg_is_dropped() -> None:
    with pytest.raises(plan_builder.InputError, match=r"custom\.run_km must be"):
        plan_builder.validate({"custom": {"run_km": 0}})
    assert plan_builder.validate({"custom": {"run_km": 10, "bike_km": 0}}) == {
        "custom": {"run_km": 10.0}
    }


def test_a_good_custom_distance_passes() -> None:
    out = plan_builder.validate({"custom": {"run_km": "12.5", "bike_km": 80, "swim_km": None}})
    assert out == {"custom": {"run_km": 12.5, "bike_km": 80.0}}


def test_taper_weeks_must_be_a_whole_number() -> None:
    assert plan_builder.validate({"taper_weeks": "3"}) == {"taper_weeks": 3}
    for bad in ("x", 2.5, None, [], math.nan):
        with pytest.raises(ValueError):
            plan_builder.validate({"taper_weeks": bad})


def test_two_goals_are_refused(world) -> None:
    goal = world[2]["goal"]["new"]
    with pytest.raises(plan_builder.InputError, match="one goal"):
        plan_builder.validate({"goal": {"new": goal, "race": "strava:1234567"}})
    assert plan_builder.validate({"goal": {"new": goal}})["goal"]["new"]["name"]


def test_a_race_tomorrow_is_answered_explicitly(world) -> None:
    base = world[2]
    day = (plan_audit.TODAY + timedelta(days=1)).isoformat()
    with pytest.raises(plan_builder.InputError, match="too close to build a plan"):
        _draft(world, {**base, "goal": {"new": {**base["goal"]["new"], "date": day}}})


def test_a_race_beyond_two_years_names_the_limit(world) -> None:
    base = world[2]
    day = (plan_audit.TODAY + timedelta(days=3 * 365)).isoformat()
    with pytest.raises(plan_builder.InputError, match="more than two years away") as caught:
        _draft(world, {**base, "goal": {"new": {**base["goal"]["new"], "date": day}}})
    assert str(plan_builder.MAX_PLAN_WEEKS) in str(caught.value)


def test_a_plan_inside_two_years_keeps_its_race_week(world) -> None:
    base = world[2]
    day = (plan_audit.TODAY + timedelta(days=700)).isoformat()
    season = _draft(world, {**base, "goal": {"new": {**base["goal"]["new"], "date": day}}})
    assert len(season["weeks"]) <= plan_builder.MAX_PLAN_WEEKS
    assert season["weeks"][-1]["start"] == day or season["weeks"][-1]["races"]


def test_no_race_gives_one_answer(world) -> None:
    base = world[2]
    with pytest.raises(plan_builder.InputError, match="ask the AI coach"):
        _draft(world, {**base, "goal": {"none": True}})


def test_every_refusal_is_in_dutch_too() -> None:
    nl = translator("nl")
    cases = [
        lambda: plan_builder.validate({"hours_min": 16, "hours_max": 9}),
        lambda: plan_builder.validate({"strength": "maybe"}),
        lambda: plan_builder.validate({"custom": {"run_km": -1}}),
        lambda: plan_builder.validate({"hours_max": "x"}),
        lambda: plan_builder.validate({"taper_weeks": "x"}),
        lambda: plan_builder.validate(
            {"goal": {"new": {"name": "x", "date": "2030-01-01"}, "race": "r"}}
        ),
    ]
    for case in cases:
        with pytest.raises(plan_builder.InputError) as caught:
            case()
        shown = str(nl(caught.value.text, **caught.value.values))
        assert shown != str(caught.value), caught.value.text


def test_another_main_race_does_not_take_the_old_kilometres() -> None:
    stored = {"goal": {"race": "race-a"}, "distance": "custom", "custom": {"run_km": 15.0}}
    merge = plan_builder.merge_settings
    assert "custom" not in merge(stored, {"goal": {"race": "race-b"}})
    assert "custom" not in merge(stored, {"goal": {"new": {"name": "Made-up run"}}})
    assert merge(stored, {"goal": {"race": "race-a"}, "hours_max": 8.0})["custom"]["run_km"] == 15
    own = merge(stored, {"goal": {"race": "race-b"}, "custom": {"run_km": 17.0}})
    assert own["custom"] == {"run_km": 17.0}


def test_the_form_gives_another_race_its_own_kilometres() -> None:
    from vibesynergy.query import chat_results

    stored = {
        "goal": {"race": "race-a"}, "sport": "run", "distance": "custom",
        "custom": {"run_km": 15.0},
    }  # fmt: skip
    for km in (15.0, 17.0):
        race = {"id": "race-b", "sport": "run", "title": "Made-up run", "distance_km": km}
        change = chat_results.settings_change({"goal": "race-b"}, stored, {"race-b": race})
        assert plan_builder.merge_settings(stored, change)["custom"] == {"run_km": km}
