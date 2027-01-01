"""What real life adds to a plan from a template: mobility and core next to the training.

All names, dates and data are synthetic."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any

import pytest
from test_template_season import (
    FULL,
    HALF,
    MONDAY,
    OLYMPIC,
    RUN_10K,
    THREE_DAYS,
    TODAY,
    _apply,
    _choose,
    _plan,
    _rows,
    _settings,
    _swims_rides_and_runs,
    _trained,
)

from vibesynergy.query import (
    kb_seeds,
    plan_changes,
    plan_week_hours,
    strength_load,
    template_life,
    template_season,
    workout_method,
)

LIGHT: dict[str, Any] = {"mobility": {"on": True}, "core": {"on": True}}
CASES = {
    "10k": RUN_10K,
    "10k on three days": {**RUN_10K, **THREE_DAYS},
    "half": HALF,
    "olympic": OLYMPIC,
    "full": FULL,
}
NOW = MONDAY + timedelta(days=9)  # the Wednesday of the plan's second week


def switch_on(monkeypatch, runtime) -> None:
    """The templates on, with the knowledge base. Every strength session that is stored reads
    the whole method for its weights, most of the time of a test: here it is read once."""
    monkeypatch.setenv(template_season.ENV, "1")
    kb_seeds.sync(runtime.engine, create_only=True)
    checker = strength_load.Checker(runtime.engine)
    monkeypatch.setattr(strength_load, "Checker", lambda engine: checker)


@pytest.fixture(autouse=True)
def on(monkeypatch, runtime):
    switch_on(monkeypatch, runtime)


def _made(rt, today: date = TODAY) -> dict[str, Any]:
    found = template_season.answer(rt.engine, rt.settings.data_dir, today)
    assert found.season is not None, found.reasons
    return found.season


def _weeks(season: dict[str, Any]) -> list[list[dict[str, Any]]]:
    return [w["sessions"] for w in season["weeks"]]


def _light(sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [s for s in sessions if s["sport"] in plan_week_hours.NON_COUNTING_SPORTS]


# --- mobility and core ------------------------------------------------------------------------


@pytest.mark.parametrize("case", list(CASES))
def test_mobility_and_core_come_next_to_the_training(runtime, case):
    """Every other session, the hours and the outlook are those of the plan without them, and
    they are on days with an easy session and without a hard one."""
    if case == "half":
        _trained(runtime)
    if case in ("olympic", "full"):
        _swims_rides_and_runs(runtime)
    _settings(runtime, **CASES[case])
    plain = _made(runtime)
    _choose(runtime, **LIGHT)
    season = _made(runtime)
    assert season["outlook"] == plain["outlook"]
    for week, was in zip(season["weeks"], plain["weeks"], strict=True):
        light = _light(week["sessions"])
        assert [s for s in week["sessions"] if s not in light] == was["sessions"]
        assert week["hours"] == was["hours"]
        for s in light:
            loads = {x["load"] for x in was["sessions"] if x["date"] == s["date"]}
            assert "easy" in loads and "hard" not in loads
        assert max(Counter((s["date"], s["sport"]) for s in light).values(), default=1) == 1
        assert max(Counter(s["sport"] for s in light).values(), default=0) <= 2
    kinds = Counter(s["sport"] for w in _weeks(season) for s in _light(w))
    assert kinds["mobility"] and kinds["core"]
    # They take turns: more than one form of each.
    assert len({s["template"] for w in _weeks(season) for s in _light(w)}) >= 5
    said = [n for n in season["notes"] if n.get("setting") == "mobility.per_week"]
    few = [w for w in _weeks(season) if sum(s["sport"] == "mobility" for s in w) < 2]
    assert [n["weeks"] for n in said] == ([len(few)] if few else [])


@pytest.mark.parametrize("case", ["10k", "olympic"])
def test_a_plan_with_mobility_and_core_is_stored_and_stays(runtime, case):
    if case == "olympic":
        _swims_rides_and_runs(runtime)
    _settings(runtime, **CASES[case], **LIGHT)
    _apply(runtime)
    slots = Counter(r["slot"].split("-")[0] for r in _rows(runtime))
    assert slots["mobility"] and slots["core"]
    before = _plan(runtime)
    assert _apply(runtime, whole=True)["revision"] is None and _plan(runtime) == before


def test_switched_on_under_way_only_they_are_added(runtime):
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    before = {r["id"]: r for r in _rows(runtime)}
    more = {"author": "portal", "builder_author": "athlete", "reason": "own change"}
    edits = [{"subject": "settings", "settings": LIGHT}]
    done = plan_changes.commit(runtime, edits, today=NOW, **more)
    assert done["error"] is None and done["revision"]
    after = {r["id"]: r for r in _rows(runtime)}
    assert before.items() <= after.items()
    added = [r for k, r in after.items() if k not in before]
    assert {r["slot"].split("-")[0] for r in added} == {"mobility", "core"}
    assert min(r["date"] for r in added) > NOW


def test_the_agreements_about_variation_hold_for_core(runtime):
    """The exercises follow the standing agreement, as in a plan of the week calculation."""
    _settings(runtime, **RUN_10K, **LIGHT)
    plain = [s["description"] for w in _weeks(_made(runtime)) for s in _light(w)]
    _choose(runtime, agreements={"vary": {"core": MONDAY.isoformat()}})
    varied = [s for w in _weeks(_made(runtime)) for s in _light(w)]
    assert [s["description"] for s in varied] != plain
    assert any(s.get("agreed") for s in varied if s["sport"] == "core")


def test_without_the_rule_in_the_knowledge_base_it_is_said(runtime):
    """As in the week calculation: no mobility, and the reason."""
    method = workout_method.load(None)
    settings = {k: v for k, v in method.settings.items() if k != workout_method.MOBILITY}
    from dataclasses import replace

    light = template_life.Light({"sport": "run", **LIGHT}, replace(method, settings=settings))
    assert light.mobility is None and light.core is not None
    assert [n["rule"] for n in light.notes() if n["kind"] == "kb_rule_missing"] == ["mobility"]
