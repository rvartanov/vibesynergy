"""#804: the builder's default options are decided in one place. A request that leaves the six
options out (chat, MCP), the method's own defaults as the portal form fills them in, and a
partial change over stored choices give the plans they should. Synthetic data only."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa

from vibesynergy.query import (
    kb_seeds,
    plan_audit,
    plan_builder,
    plan_methods,
    workout_method,
)
from vibesynergy.store import schema as sc

OPTIONS = ("rhythm", "taper_weeks", "strength", "tests", "mobility", "core")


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
    cases = plan_audit.base_cases(defs)
    with tempfile.TemporaryDirectory() as tmp:
        yield engine, Path(tmp), cases


def _bare(case: Any) -> dict[str, Any]:
    return {k: v for k, v in case.settings().items() if k not in OPTIONS}


def _info(world: Any, bare: dict[str, Any]) -> dict[str, Any]:
    engine = world[0]
    choices = plan_builder.method_choices(engine, bare, workout_method.load(engine))
    return choices["method_info"][bare["method"]]


def _draft(world: Any, settings: dict[str, Any]) -> dict[str, Any]:
    engine, tmp, _ = world
    with plan_builder.pending(plan_builder.validate(settings)):
        return plan_builder.draft(engine, tmp, plan_audit.TODAY)


def _rows(season: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [(s["date"], s["name"], s["minutes"]) for w in season["weeks"] for s in w["sessions"]]


def _form_values(info: dict[str, Any]) -> dict[str, Any]:
    """What the portal form saves after the method was picked: the server's ``completed``."""
    return dict(info["completed"])


def test_every_method_gives_one_plan_whether_options_are_left_out_or_filled_in(world) -> None:
    seen = set()
    for case in world[2]:
        if case.method in seen:
            continue
        seen.add(case.method)
        bare = _bare(case)
        left_out = _rows(_draft(world, bare))
        filled = _rows(_draft(world, {**bare, **_form_values(_info(world, bare))}))
        assert left_out == filled, case.method
    assert len(seen) == 15


def test_the_form_values_are_the_methods_own_defaults(world) -> None:
    case = next(c for c in world[2] if c.method == "lydiard")
    info = _info(world, _bare(case))
    assert set(info["completed"]) <= set(OPTIONS)
    assert info["completed"] == plan_methods.option_defaults(info)
    assert info["completed"]["strength"] is False  # the method leaves strength out
    assert info["defaults"]["strength"] is False


def test_an_excluded_add_on_is_off_and_a_recommended_one_starts_on() -> None:
    got = plan_methods.option_defaults(
        {"addons": {"strength": {"mode": "excludes"}, "core": {"mode": "recommends"}}}
    )
    assert got == {"strength": False, "core": {"on": True}}
    got = plan_methods.option_defaults(
        {
            "defaults": {"core": False, "taper_weeks": 3, "rhythm": "2:1"},
            "rhythms": ["3:1", "2:1"],
            "addons": {"core": {"mode": "includes"}},
        }
    )
    assert got == {"rhythm": "2:1", "taper_weeks": 3, "core": {"on": False}}
    assert plan_methods.option_defaults({"defaults": {"rhythm": "x"}, "rhythms": ["3:1"]}) == {
        "rhythm": "3:1"
    }
    assert plan_methods.option_defaults({}) == {}


def test_a_partial_change_keeps_the_stored_choice(world) -> None:
    case = next(c for c in world[2] if c.method == "lydiard")
    bare = _bare(case)
    info = _info(world, bare)
    current = {**bare, "strength": True, "tests": True}
    plan_builder.complete_options(current, {"strength": True}, info)
    assert current["strength"] is True  # the athlete's explicit choice stays
    assert current["tests"] is True  # it was not chosen: the method's value comes only if set
    fresh: dict[str, Any] = {}
    plan_builder.complete_options(fresh, {}, info)
    assert fresh["strength"] is False


def test_an_explicit_choice_beats_the_method_default_in_a_plan(world) -> None:
    case = next(c for c in world[2] if c.method == "lydiard")
    bare = _bare(case)
    kept = _rows(_draft(world, {**bare, "strength": True}))
    default = _rows(_draft(world, bare))
    assert kept != default  # strength on is a different plan than the method's default off


def test_same_count_is_not_enough_the_whole_plan_is_equal(world) -> None:
    """Block and Coggan gave the same session count but other content (rhythm, taper): the
    whole weeks, with their sessions' text, are equal now."""
    for method in ("block", "coggan"):
        case = next(c for c in world[2] if c.method == method)
        bare = _bare(case)
        left_out = _draft(world, bare)["weeks"]
        filled = _draft(world, {**bare, **_form_values(_info(world, bare))})["weeks"]
        assert json.dumps(left_out, default=str) == json.dumps(filled, default=str), method


def test_settings_complete_a_request_from_the_method(world) -> None:
    case = next(c for c in world[2] if c.method == "hansons")
    bare = _bare(case)
    engine, tmp, _ = world
    with plan_builder.pending(plan_builder.validate(bare)):
        got = plan_builder.settings(engine, tmp, plan_audit.TODAY)["settings"]
    expected = _info(world, bare)["completed"]
    assert {k: got[k] for k in expected} == expected
