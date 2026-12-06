"""#290 R1, R2, R7: what one day holds, hard sessions per day and week, and race-pace
blocks that fit the minutes asked.

Every athlete, race and moment here is made up. The seasons are built on the seed KB (the
method articles in ``docs/plan-methods``, the workout method's seed and the synthetic
season method of the plan audit)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from test_plan_audit import DEFS, articles

from vibesynergy.query import (
    plan_audit,
    plan_builder,
    plan_invariants,
    plan_methods,
    workout_library,
    workout_method,
)
from vibesynergy.query.plan_audit import Case

LIGHT = ("mobility", "core")


@pytest.fixture(scope="module")
def kb(tmp_path_factory):
    with plan_audit.scratch(articles(), where=tmp_path_factory.mktemp("day")) as rt:
        yield rt


def _season(rt: Any, case: Case) -> dict[str, Any]:
    season, refused, error = plan_audit.build(rt, case)
    assert season is not None, (refused, error)
    return season


def _days(w: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for s in w["sessions"]:
        if s["sport"] not in LIGHT:
            out.setdefault(s["date"], []).append(s)
    return out


def _hard(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        s
        for s in found
        if s.get("load") == "hard" and s["sport"] not in ("strength", *LIGHT) and not s.get("fixed")
    ]


def _rules(method: str) -> dict[str, Any]:
    defn = DEFS[method]
    return plan_methods.SeasonPlan(defn, defn.data, {}, None).day_load()[0]


# --- R1: few training days -------------------------------------------------------------------


def test_two_training_days_never_pile_a_week_onto_one_day(kb) -> None:
    """Friel full distance on Saturday and Sunday only: each day holds at most the method's
    sessions, one hard session, and its share of the week's hours; what did not fit is
    named in the notes."""
    case = Case("friel", "triathlon", "full", 20, (9.0, 13.0), rest_days=(0, 1, 2, 3, 4))
    season = _season(kb, case)
    rules = _rules("friel")
    assert (rules["sessions"], rules["hard"]) == (2, 1)
    for w in season["weeks"]:
        cap = rules["week_share"] * w["hours"] * 60 + plan_builder.ROUND_DAY
        for day, found in _days(w).items():
            assert date.fromisoformat(day).weekday() in (5, 6)
            assert len(found) <= rules["sessions"], (day, [s["name"] for s in found])
            assert len(_hard(found)) <= rules["hard"], day
            if len(found) > 1:
                assert sum(s["minutes"] for s in found) <= cap, day
    named = [
        n
        for n in season["notes"]
        if n.get("kind") == "incomplete" and "dag" in n["text"] and n.get("problem")
    ]
    assert named, "the sessions that did not fit are named"
    assert not [n for n in season["notes"] if n.get("rule") == "day_load"]


def test_a_marathon_on_two_days_has_no_third_session_on_a_day(kb) -> None:
    """Hansons on Tuesday and Friday: speed, the long run and strength never share a day."""
    case = Case("hansons", "run", "marathon", 20, (6.0, 9.0), rest_days=(0, 2, 3, 5, 6))
    season = _season(kb, case)
    for w in season["weeks"]:
        for day, found in _days(w).items():
            assert len(found) <= 2, (day, [(s["sport"], s.get("role")) for s in found])


def test_a_full_day_keeps_the_sessions_the_method_keeps_first() -> None:
    """The order a full day gives up its sessions is the method's ``keep``."""
    assert _rules("friel")["keep"][0] == "key1"
    assert _rules("friel")["keep"][-1] == "strength"


def test_a_method_without_day_load_uses_the_labelled_fallback_and_names_it(kb) -> None:
    defn = DEFS["polarised"]
    data = {k: v for k, v in defn.data.items() if k != "day_load"}
    plan = plan_methods.SeasonPlan(defn, data, {}, None)
    rules, missing = plan.day_load()
    assert rules == plan_methods.DAY_LOAD_FALLBACK
    assert missing == [f"day_load.{k}" for k in plan_methods.DAY_LOAD_FALLBACK]
    # A seed article has the whole table, so a season built on it names nothing.
    assert plan_methods.SeasonPlan(defn, defn.data, {}, None).day_load()[1] == []


def test_a_day_load_in_the_wrong_form_is_a_problem_of_the_article() -> None:
    defn = DEFS["polarised"]
    data = {**defn.data, "day_load": {"sessions": "two", "hard": 1, "keep": "key1"}}
    _, problems = plan_methods.check(data, "polarised")
    assert {"day_load.sessions", "day_load.keep"} <= set(problems)


# --- R2: hard sessions per day and per week --------------------------------------------------


def test_block_counts_hard_sessions_and_reads_the_week_kind(kb) -> None:
    """Block periodisation for a triathlon: a HIT week has the method's 5 hard sessions
    (not 5 per sport), a load week of the blocks phase its own number, and no day holds
    more than one hard session."""
    case = Case("block", "triathlon", "olympic", 16, (8.0, 12.0), rhythm="block")
    season = _season(kb, case)
    defn = DEFS["block"]
    plan = plan_methods.SeasonPlan(defn, defn.data, {}, None)
    hit = [w for w in season["weeks"] if w.get("week_kind") == "hit_week"]
    assert hit
    for w in hit:
        assert len(_hard(w["sessions"])) <= 5
        assert w["intensity"]["split"] == defn.data["intensity"]["hit_week"]
    for w in season["weeks"]:
        for day, found in _days(w).items():
            assert len(_hard(found)) <= 1, (day, [s["name"] for s in found])
    # The table is read per week kind (it was never looked up before #290 R2).
    assert plan.per_week("blocks", "build", "load", "load") == 1
    assert plan.per_week("blocks", "build", "load", "hit_week") == 5
    load = plan.intensity("blocks", "build", "load", "load")
    assert load is not None and load["split"]["z3"] == 0.10


def test_the_norwegian_method_keeps_its_double_threshold_day(kb) -> None:
    """A method that says so holds two hard sessions on one day: Norwegian's double
    threshold day stays."""
    assert _rules("norwegian")["hard"] == 2
    case = Case("norwegian", "run", "10k", 16, (6.0, 9.0))
    season = _season(kb, case)
    doubles = [
        day for w in season["weeks"] for day, found in _days(w).items() if len(_hard(found)) == 2
    ]
    assert doubles
    for w in season["weeks"]:
        for day, found in _days(w).items():
            assert len(_hard(found)) <= 2, day


def test_the_invariants_catch_a_stacked_day() -> None:
    """``day.load`` and ``hard.per_day`` on a made-up week with one overfull day."""
    monday = "2026-11-16"

    def s(sport: str, role: str, minutes: int, load: str) -> dict[str, Any]:
        return {"date": "2026-11-21", "sport": sport, "role": role, "minutes": minutes,
                "load": load}  # fmt: skip

    week = {
        "start": monday,
        "hours": 10.0,
        "kind": "load",
        "races": [],
        "sessions": [
            s("ride", "key1", 75, "hard"),
            s("run", "key1", 50, "hard"),
            s("ride", "long", 270, "easy"),
            s("swim", "easy", 35, "easy"),
        ],
    }
    season = {"weeks": [week], "notes": []}
    case = Case("friel", "triathlon", "full", 20, (9.0, 13.0))
    found = plan_invariants._day_load(None, case, season, None, {})  # pyright: ignore[reportPrivateUsage]
    assert [f.invariant for f in found] == ["day.load"]
    defn = DEFS["friel"]
    plan = plan_methods.SeasonPlan(defn, defn.data, {}, None)
    found = plan_invariants._hard_per_day(None, case, season, plan, {})  # pyright: ignore[reportPrivateUsage]
    assert [f.invariant for f in found] == ["hard.per_day"]
    week["sessions"] = week["sessions"][2:3] + week["sessions"][3:]
    assert not plan_invariants._day_load(None, case, season, None, {})  # pyright: ignore[reportPrivateUsage]


# --- R7: race-pace blocks fit the minutes asked ----------------------------------------------


@pytest.fixture(scope="module")
def method(kb) -> Any:
    return workout_method.load(kb.engine)


@pytest.mark.parametrize("template", ["run_mp", "daniels_m"])
@pytest.mark.parametrize("minutes", [15, 25, 45, 60])
def test_a_race_pace_session_never_runs_over_the_minutes_asked(method, template, minutes):
    done = workout_library.render(template, "nl", method, minutes=minutes)
    assert done["seconds"] <= minutes * 60
    params = workout_library.defaults(template, method)
    share = params["block_minutes"] / params["minutes"]
    assert done["params"]["block_minutes"] <= max(1, round(minutes * share))
    if "block_minutes" in (method.values(template).get("name") or {}).get("nl", ""):
        assert f"{done['params']['block_minutes']}'" in done["name"]


@pytest.mark.parametrize("template", ["run_mp", "daniels_m"])
def test_a_race_pace_session_keeps_its_block_at_its_own_length_and_beyond(method, template):
    params = workout_library.defaults(template, method)
    done = workout_library.render(template, "nl", method, minutes=params["minutes"])
    assert done["params"]["block_minutes"] == params["block_minutes"]
    assert done["seconds"] == params["minutes"] * 60
    longer = workout_library.render(template, "nl", method, minutes=params["minutes"] + 30)
    assert longer["params"]["block_minutes"] == params["block_minutes"]


def test_a_block_the_caller_names_is_kept_within_the_session(method) -> None:
    done = workout_library.render("run_mp", "nl", method, minutes=60, block_minutes=30)
    assert done["params"]["block_minutes"] == 30 and done["seconds"] == 60 * 60
    short = workout_library.render("run_mp", "nl", method, minutes=20, block_minutes=30)
    assert short["params"]["block_minutes"] == 20 and short["seconds"] == 20 * 60


def test_the_matrix_has_the_new_invariants() -> None:
    found = plan_invariants.INVARIANTS
    assert {"day.load", "hard.per_day"} <= set(found)
    assert {found["day.load"].severity, found["hard.per_day"].severity} == {"error"}
