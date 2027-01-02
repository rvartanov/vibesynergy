"""Another rhythm, another taper and a trail race in a season from a plan template.

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
from datetime import timedelta
from typing import Any

import pytest
from test_template_life import NOW, switch_on
from test_template_races import DAYS, PAIRS, RUNNERS, _left_out, _tools, _who
from test_template_season import (
    HALF,
    OLYMPIC,
    RUN_10K,
    TODAY,
    _answer,
    _apply,
    _goal_race,
    _plan,
    _record,
    _run_as_planned,
    _settings,
    _trained,
    tenth,  # noqa: F401 - a fixture
)

from vibesynergy.query import (
    plan_builder,
    plan_methods,
    plan_templates,
    template_season,
    thresholds,
    triathlon_templates,
)

SHARES = (0.7, 0.5, 0.5)  # of a full week in a taper, as in the season methods


def _laid(method: str, goal: str, who: Any, weeks: int, **chosen: Any) -> tuple[Any, Any, Any]:
    """(the module, the knowledge base as chosen, the season)."""
    kb, base = _tools()
    kb = plan_templates.adapted(kb, method, goal, shares=SHARES, **chosen)
    three = kb["goals"][goal]["sport"] == "triathlon"
    module: Any = triathlon_templates if three else plan_templates
    size = module.size_for(kb, goal, who)
    more = {"athlete" if three else "start": who}
    return module, kb, module.season(kb, base, method, goal, size, weeks=weeks, **more)


def _lefts(season: dict[str, Any], kind: str) -> list[int]:
    return [w["to_race"] for w in season["weeks"] if w["kind"] == kind]


@pytest.mark.parametrize(("method", "goal"), PAIRS, ids=["-".join(p) for p in PAIRS])
def test_every_rhythm_and_taper_gives_a_season_without_a_fault(method, goal):
    own = _tools()[0]["goals"][goal]["taper_weeks"]
    turn = itertools.cycle((8, 12, 16, 24, 30))
    choices = itertools.cycle([(3, None), *((e, t) for t in (1, 2, 3) for e in (None, 3))])
    for runner, days in itertools.product(RUNNERS, DAYS):
        weeks, (every, taper) = next(turn), next(choices)
        who = _who(goal, runner, days)
        module, kb, season = _laid(method, goal, who, weeks, every=every, taper=taper)
        said = (runner, days, weeks, every, taper)
        assert module.faults(kb, _tools()[1], season) == [], said
        assert _lefts(season, "taper") == list(range((taper or own) - 1, 0, -1)), said
        rest = _lefts(season, "recovery")
        assert all(left % (every or 4) == 0 for left in rest), said


def test_two_weeks_to_one_has_more_recovery_weeks():
    who = _who("half", "trains", 5)
    _, _, usual = _laid("pyramidal", "half", who, 20)
    _, _, often = _laid("pyramidal", "half", who, 20, every=3)
    assert _lefts(usual, "recovery") == [16, 12, 8, 4]
    assert _lefts(often, "recovery") == [18, 15, 12, 9, 6, 3]


def test_a_longer_taper_comes_before_the_template_s_own():
    kb, base = _tools()
    who = _who("half", "trains", 5)
    module, _, own = _laid("pyramidal", "half", who, 20)
    _, longer_kb, longer = _laid("pyramidal", "half", who, 20, taper=3)
    first, last = (
        [r["minutes"] for r in module.card(k, base, x)[-3:]]
        for k, x in ((longer_kb, longer), (kb, own))
    )
    assert first[1:] == pytest.approx(last[1:], abs=15)  # the last two stay as they were
    assert first[1] < first[0] < last[0]
    for week in longer["weeks"][-3:]:  # and each holds race pace
        assert [s["template"] for s in week["sessions"] if s["role"] == "key"] == [
            "run_race_blocks"
        ]


def test_the_weeks_behind_keep_the_rhythm_they_had():
    who = _who("half", "trains", 5)
    behind = {left: left == 16 for left in range(19, 12, -1)}
    _, _, season = _laid("pyramidal", "half", who, 20, every=3, rested=behind)
    assert _lefts(season, "recovery") == [16, 12, 9, 6, 3]
    # No two in a row where the old rhythm meets the new one.
    behind = {left: left in (18, 15, 13) for left in range(19, 12, -1)}
    _, _, season = _laid("pyramidal", "half", who, 20, rested=behind)
    assert _lefts(season, "recovery") == [18, 15, 13, 8, 4]


# --- a plan of the athlete -----------------------------------------------------------------------


@pytest.fixture
def on(monkeypatch, runtime):
    switch_on(monkeypatch, runtime)


def _kinds(season: dict[str, Any]) -> list[str]:
    return [w["kind"] for w in season["weeks"]]


@pytest.mark.parametrize("chosen", [HALF, OLYMPIC], ids=["half", "olympic"])
def test_the_athlete_s_rhythm_and_taper_are_in_the_plan(runtime, on, chosen):
    if chosen is HALF:
        _settings(runtime, **chosen, rhythm="2:1", taper_weeks=3)
        # From nothing they take the weeks the goal needs, and that is said.
        assert _answer(runtime).reasons == (template_season.RHYTHM,)
        _trained(runtime)
    _settings(runtime, plan=chosen is not HALF, **chosen, rhythm="2:1", taper_weeks=3)
    kinds = _kinds(_answer(runtime).season)
    assert kinds[-3:] == ["taper", "taper", "race"]
    rest = [n for n, kind in enumerate(kinds) if kind == "recovery"]
    assert len(rest) >= 3 and {b - a for a, b in itertools.pairwise(rest)} == {3}


def test_a_rhythm_or_taper_in_the_way_is_left_out(runtime, on):
    plain = _settings(runtime, **HALF) and _kinds(_answer(runtime).season)
    _settings(runtime, plan=False, **HALF, rhythm="2:1")
    season = _left_out(runtime, template_season.RHYTHM, longest=0, week=0)
    assert _kinds(season) == plain
    _settings(runtime, plan=False, **{**HALF, "weeks": 19}, taper_weeks=3)
    season = _left_out(runtime, template_season.TAPER, longest=0, week=0)
    assert _kinds(season)[-3:] == ["load", "taper", "race"]


def test_a_taper_stays_within_what_the_method_has(runtime, on):
    _settings(runtime, **HALF, taper_weeks=4)
    assert _kinds(_answer(runtime).season)[-4:] == ["load", "taper", "taper", "race"]


def test_another_rhythm_under_way_changes_only_what_is_to_come(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    before = _plan(runtime)
    later = NOW + timedelta(weeks=5)
    _run_as_planned(runtime, later)
    _settings(runtime, plan=False, **HALF, rhythm="2:1")
    assert _plan(runtime) == before  # not by itself
    _apply(runtime, later, whole=True)
    record = template_season.stored(runtime.engine, "season")
    assert record["kind"] == "template" and record["rhythm"]["every"] == 3
    behind = list(record["rhythm"]["behind"].values())
    assert len(behind) == 7 and behind.count(True) == 1  # they had three to one
    changed = _plan(runtime)
    assert changed != before
    # The next rebuild knows how the weeks behind went, and changes nothing.
    assert _apply(runtime, later, whole=True)["revision"] is None
    assert _plan(runtime) == changed


def test_a_rhythm_without_recovery_weeks_has_no_template(runtime, on, monkeypatch):
    monkeypatch.setattr(plan_methods.SeasonPlan, "rhythm_for", lambda self, chosen: chosen)
    _settings(runtime, **RUN_10K, rhythm="none")
    assert _answer(runtime).reasons == (template_season.RHYTHM,)


def test_a_trail_race_has_the_season_of_its_distance(runtime, on):
    _settings(runtime, **HALF)
    road = _answer(runtime).season
    _settings(runtime, plan=False, **HALF, type="trail")
    trail = _answer(runtime).season
    assert trail["weeks"] == road["weeks"]


@pytest.mark.parametrize("surface", ["road", "trail"])
def test_a_goal_time_moves_race_pace_on_the_road_only(runtime, on, tenth, surface):  # noqa: F811
    """What the athlete can run is not known for a trail race."""
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_pace", value=300, today=TODAY
    )
    _goal_race(runtime, "0:49:00", type=surface)
    _apply(runtime)
    assert (_record(runtime)["shift"] == 0) == (surface == "trail")


def test_the_taper_setting_says_that_the_race_week_counts(runtime, on, monkeypatch):
    _settings(runtime, **HALF)

    def said() -> str:
        found = plan_builder.method_choices(runtime.engine, dict(HALF), None, "en")
        return found["help"]["options"]["taper_weeks"]

    with_templates = said()
    monkeypatch.setenv(template_season.ENV, "0")
    assert (
        with_templates == f"{said()} When a plan template builds the plan, the race week is "
        "one of these weeks."
    )
