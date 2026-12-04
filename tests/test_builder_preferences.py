"""#270: day and time preferences in the plan builder.

Every preference is soft: the season follows it when the method's spacing and hard-day
rules, the rest days and the fixed moments allow; otherwise the nearest day that fits, named
in the notes (the preview and the revision entry). A fixed moment wins. Every day preference
is several weekdays or none ("Geen voorkeur"). The KB is the seed method articles with a
synthetic [limits] table (``test_plan_complete``); the settings are made up."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from test_coach_runner import KEY
from test_plan_complete import _draft, _season_kb, _settings
from test_plan_methods import _method_kb, _workout_kb
from test_plan_preview import _mcp, _season

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.query import plan_builder, plan_preferences
from vibesynergy.runtime import Runtime


@pytest.fixture
def friel(runtime):
    """The seed Friel method with synthetic session limits (as ``test_plan_complete``)."""
    _workout_kb(runtime)
    _method_kb(runtime, "friel")
    _season_kb(runtime)
    return runtime


@pytest.fixture
def rt(runtime):
    """The runner on, with the replan task (as ``test_plan_preview``)."""
    opened = Runtime.open(replace(runtime.settings, coach_runner={"replan": True}))
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def _weekday(s: dict[str, Any]) -> int:
    return date.fromisoformat(s["date"]).weekday()


def _role(week: dict[str, Any], sport: str, role: str) -> list[dict[str, Any]]:
    return [s for s in week["sessions"] if s["sport"] == sport and s.get("role") == role]


def _texts(season: dict[str, Any], kind: str) -> list[str]:
    return [n["text"] for n in season["notes"] if n.get("kind") == kind]


def _load(season: dict[str, Any], phase: str) -> list[dict[str, Any]]:
    return [w for w in season["weeks"] if w["phase"] == phase and w["kind"] == "load"]


def test_preferences_are_checked_and_no_preference_is_not_stored() -> None:
    out = plan_builder.validate(
        {
            "preferences": {
                "long_run_days": [6, 5, 5],
                "swim_days": [],
                "run_days": None,
                "key_time": "morning",
                "easy_time": ["evening", "afternoon", "evening"],
                "max_per_day": 2,
            }
        }
    )
    assert out["preferences"] == {
        "long_run_days": [5, 6],
        "key_time": ["morning"],
        "easy_time": ["evening", "afternoon"],
        "max_per_day": 2,
    }
    for bad in (
        {"long_run_days": [7]},
        {"long_run_days": "sat"},
        {"key_time": ["noon"]},
        {"max_per_day": 0},
        {"longest": "sunday"},
        {"favourite_day": [1]},
    ):
        with pytest.raises(ValueError, match="preferences"):
            plan_builder.validate({"preferences": bad})


def test_a_long_run_on_saturday_where_the_rules_allow_else_the_nearest_day(friel) -> None:
    """Base weeks: Saturday is free for running, so the long run goes there. Build weeks:
    the brick run is on Saturday and two runs a day are off, so the long run stays on the
    nearest day that fits (Sunday) and the notes say why."""
    _settings(friel, fixed=[], preferences={"long_run_days": [5]})
    season = _draft(friel)
    base, build = _load(season, "base"), _load(season, "build")
    assert base and build
    for w in base:
        (long,) = _role(w, "run", "long")
        assert _weekday(long) == 5, (w["start"], long["date"])
    for w in build:
        (long,) = _role(w, "run", "long")
        assert _weekday(long) == 6, (w["start"], long["date"])
        (brick,) = _role(w, "run", "brick")
        assert _weekday(brick) == 5
    (summary,) = _texts(season, "preferences")
    assert "lange duurloop op za" in summary
    missed = _texts(season, "preference")
    assert any(
        "Voorkeur niet gehaald: lange duurloop op za" in t
        and "een andere sessie van die sport op die dag" in t
        and "die weken op zo" in t
        for t in missed
    ), missed
    starts = next(n["weeks"] for n in season["notes"] if n.get("preference") == "long_run_days")
    assert {w["start"] for w in build} <= set(starts)
    assert not {w["start"] for w in base} & set(starts)


def test_a_key_run_wish_against_the_hard_day_spacing_is_named(friel) -> None:
    """The run key on Wednesday would be a day after the ride key (hard days 48 h apart):
    it stays where the spacing holds, and the notes name the hard-day rule (two sessions a
    day are fine, so the easy run on Wednesday is not in the way)."""
    _settings(friel, fixed=[], doubles=True, preferences={"key_run_days": [2]})
    season = _draft(friel)
    for w in _load(season, "build"):
        for key in _role(w, "run", "key1"):
            assert _weekday(key) != 2
    missed = _texts(season, "preference")
    assert any("sleutelsessie lopen op wo" in t and "harde dagen" in t for t in missed), missed


def test_swim_days_restrict_the_swims(friel) -> None:
    # The olympic distance: two swims a week (the long course has three since #285).
    _settings(friel, fixed=[], distance="olympic", preferences={"swim_days": [0, 4]})
    season = _draft(friel)
    swims = [s for w in season["weeks"] for s in w["sessions"] if s["sport"] == "swim"]
    assert swims
    assert {_weekday(s) for s in swims} <= {0, 4}, sorted({_weekday(s) for s in swims})
    (summary,) = _texts(season, "preferences")
    assert "zwemmen op ma of vr: alle" in summary, summary


def test_several_days_or_no_preference(friel) -> None:
    """Saturday or Sunday: every long run on one of them. No preference: the method's day."""
    _settings(friel, fixed=[], preferences={"long_run_days": [5, 6]})
    season = _draft(friel)
    longs = [s for w in season["weeks"] for s in _role(w, "run", "long")]
    assert longs and {_weekday(s) for s in longs} <= {5, 6}
    assert not _texts(season, "preference")
    _settings(friel, fixed=[], preferences={"long_run_days": []})
    plain = _draft(friel)
    assert not _texts(plain, "preferences")
    assert {_weekday(s) for w in plain["weeks"] for s in _role(w, "run", "long")} == {6}


def test_morning_and_evening_place_doubles(friel) -> None:
    """Two sessions on a day: the key session in the morning, the easy one in the evening."""
    _settings(
        friel,
        fixed=[],
        doubles=True,
        preferences={"key_time": ["morning"], "easy_time": ["evening"]},
    )
    season = _draft(friel)
    days = 0
    for w in _load(season, "base"):
        by_day: dict[str, list[dict[str, Any]]] = {}
        for s in w["sessions"]:
            by_day.setdefault(s["date"], []).append(s)
        for group in by_day.values():
            keys = [s for s in group if str(s.get("role")).startswith("key")]
            easy = [s for s in group if s.get("role") == "easy"]
            if len(keys) == 1 and easy:
                days += 1
                assert keys[0]["time"] == "morning", group
                assert all(s["time"] == "evening" for s in easy), group
    assert days


def test_a_fixed_moment_wins_over_a_preference(friel) -> None:
    group_run = {
        "day": 5,
        "kind": "run",
        "name": "Run group",
        "minutes": 60,
        "time": "morning",
        "load": "easy",
        "frequency": "weekly",
    }
    _settings(friel, fixed=[group_run], preferences={"long_run_days": [5]})
    season = _draft(friel)
    for w in _load(season, "base"):
        assert [s for s in w["sessions"] if s.get("fixed") and _weekday(s) == 5]
        for long in _role(w, "run", "long"):
            assert _weekday(long) != 5
    assert any("een vast moment" in t for t in _texts(season, "preference"))


def test_the_ai_coach_sets_preferences_through_the_settings_tool(rt) -> None:
    from vibesynergy.mcp import roles
    from vibesynergy.query import plan_proposals

    _season(rt)
    roles.set_role(rt.engine, "oa-advisor", roles.ADVISORY)
    out = _mcp(
        rt,
        "oa-advisor",
        "vibesynergy_plan_settings_set",
        reason="Lange duurloop op zaterdag",
        preferences={"long_run_days": [5], "swim_days": []},
        requested_by_athlete=True,
        request_ref="Liever de lange duurloop op zaterdag",
    )
    assert out["data"]["written"] is False
    found = plan_proposals.pending(rt.engine)
    plan_proposals.approve(rt, found[-1]["id"])
    stored = prefs.load(rt.settings.data_dir)["plan_builder"]["preferences"]
    assert stored == {"long_run_days": [5]}


def test_wanted_days_take_the_role_first_then_the_sport() -> None:
    p = {"run_days": [1, 3, 5], "long_run_days": [6], "key_run_days": [1], "easy_days": [3]}
    long = {"sport": "run", "role": "long", "load": "moderate"}
    easy = {"sport": "run", "role": "easy", "load": "easy"}
    key = {"sport": "run", "role": "key1", "load": "hard"}
    assert plan_preferences.wanted(long, p) == ([6], "long_run_days")
    assert plan_preferences.wanted(easy, p) == ([1, 3, 5], "run_days")
    assert plan_preferences.wanted(key, p) == ([1], "key_run_days")
    # A hard session of the sport without key days of its own: the sport's days, easy ones out.
    assert plan_preferences.wanted({**key, "role": "steady"}, p) == ([1, 5], "run_days")
    assert plan_preferences.wanted({**key, "role": "key2"}, {"easy_days": [3]}) == (
        [0, 1, 2, 4, 5, 6],
        "easy_days",
    )
    assert plan_preferences.wanted({"sport": "strength", "role": "strength"}, p) is None
