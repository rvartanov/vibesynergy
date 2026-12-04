"""#268: the season plan is complete at once.

Every week has the method's roles (key, long, brick, test, strength) within the KB's session
limits. A key session a fixed moment or the hard-day spacing keeps off its pattern day goes to
the best other free day; with two sessions a day allowed it stays at the other time of day. No
session is longer than the KB maximum, and a test day has no other session of its sport.
Mobility, core and strength take fixed weekdays and several placements combined.

The KB texts are the seed articles in ``docs/plan-methods`` with a synthetic ``[limits]``
table; the settings are made up."""

from __future__ import annotations

from datetime import date
from itertools import pairwise
from typing import Any

import pytest
from test_plan_methods import _method_kb, _workout_kb

from vibesynergy.portal import prefs
from vibesynergy.query import knowledge, plan_builder

TODAY = date(2026, 11, 9)  # a Monday
RACE = date(2027, 5, 23)  # a Sunday

# Synthetic limits for the test (minutes of one session), not coaching values of the code.
LIMITS = """
[limits.ride.long]
min = 60
max = { base = 240, build = 300, peak = 300, recovery = 150, taper = 180, race = 60 }
[limits.ride.easy]
min = 45
max = 120
[limits.run.long]
min = 45
max = { default = 150, recovery = 90 }
[limits.run.easy]
min = 30
max = 75
"""

COACHING = {
    "day": 1,
    "kind": "coaching",
    "name": "Run group",
    "minutes": 60,
    "time": "evening",
    "load": "easy",
    "frequency": "weekly",
}


def _season_kb(rt, body: str = LIMITS) -> None:
    knowledge.upsert_article(
        rt.engine,
        slug="season-method",
        title="Seizoensmethode",
        topic="workout-method",
        body_md=f"# Seizoensmethode\n\n```toml\n{body}\n```\n",
        author="athlete",
        status="active",
    )


def _settings(rt, **extra: Any) -> None:
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown race", "date": RACE.isoformat()}},
                "sport": "triathlon",
                "distance": "full",
                "type": "road",
                "method": "friel",
                "hours_min": 9,
                "hours_max": 20,
                "rhythm": "2:1",
                "taper_weeks": 2,
                "strength": True,
                "tests": True,
                "doubles": False,
                "recent": False,
                "fixed": [COACHING],
                **extra,
            }
        },
    )


@pytest.fixture
def friel(runtime):
    _workout_kb(runtime)
    _method_kb(runtime, "friel")
    _season_kb(runtime)
    return runtime


def _draft(rt) -> dict[str, Any]:
    return plan_builder.draft(rt.engine, rt.settings.data_dir, TODAY)


def _weekday(s: dict[str, Any]) -> int:
    return date.fromisoformat(s["date"]).weekday()


def _build_weeks(season: dict[str, Any]) -> list[dict[str, Any]]:
    return [w for w in season["weeks"] if w["phase"] == "build" and w["kind"] == "load"]


def _hard_days(week: dict[str, Any]) -> list[date]:
    return sorted(
        {
            date.fromisoformat(s["date"])
            for s in week["sessions"]
            if s.get("load") == "hard"
            and not s.get("fixed")
            and s["sport"] not in ("strength", "mobility", "core")
            and s.get("role") != "test"
        }
    )


def test_a_build_week_keeps_its_run_key_on_another_day_with_the_spacing(friel) -> None:
    """The live shape: a fixed easy group run on the key day (Tuesday), heavy strength the day
    before, no doubles: the run key goes to another free day, hard days 48 h apart."""
    _settings(friel)
    season = _draft(friel)
    weeks = _build_weeks(season)
    assert weeks
    for w in weeks:
        keys = [s for s in w["sessions"] if s["sport"] == "run" and s.get("role") == "key1"]
        assert len(keys) == 1, (w["start"], [(s["date"], s["template"]) for s in w["sessions"]])
        (key,) = keys
        assert key["template"] == "run_intervals" and not key.get("eased_for")
        assert _weekday(key) != 1 and key["moved_from"]
        assert not [s for s in w["sessions"] if _weekday(s) == 1 and s["sport"] == "run"]
        ride_keys = [s for s in w["sessions"] if s["sport"] == "ride" and s.get("role") == "key1"]
        assert [s["template"] for s in ride_keys] == ["ride_sweetspot"]
        assert any(s["template"] == "strength_ms" and _weekday(s) == 0 for s in w["sessions"])
        hard = _hard_days(w)
        assert len(hard) <= 2
        assert all((b - a).days >= 2 for a, b in pairwise(hard)), hard
        assert not [c for c in w["checks"] if c["kind"] in ("missing", "eased", "dropped")]
    relocated = [n for n in season["notes"] if n["kind"] == "relocated"]
    assert relocated and relocated[0]["count"] >= len(weeks)


def test_with_doubles_the_key_run_stays_in_the_morning_of_the_fixed_moments_day(friel) -> None:
    _settings(friel, doubles=True)
    for w in _build_weeks(_draft(friel)):
        tuesday = [s for s in w["sessions"] if _weekday(s) == 1 and s["sport"] in ("run", "Run")]
        key = [s for s in tuesday if s.get("role") == "key1"]
        fixed = [s for s in tuesday if s.get("fixed")]
        assert len(key) == 1 and key[0]["template"] == "run_intervals"
        assert key[0]["time"] == "morning"
        assert len(fixed) == 1 and fixed[0]["time"] == "evening"


def test_no_session_is_longer_than_the_kb_maximum_and_a_test_has_its_day(friel) -> None:
    _settings(friel)
    season = _draft(friel)
    longs = []
    for w in season["weeks"]:
        assert not [c for c in w["checks"] if c["kind"] in ("too_long", "test_day")], w["checks"]
        for s in w["sessions"]:
            if s["sport"] == "ride" and s.get("role") == "long":
                longs.append(s["minutes"])
                cap = 150 if w["kind"] == "recovery" else 300
                assert s["minutes"] <= cap + 5, (w["start"], w["kind"], s["minutes"])
        for test in (s for s in w["sessions"] if s.get("role") == "test"):
            same = [
                s
                for s in w["sessions"]
                if s is not test
                and s["date"] == test["date"]
                and s["sport"] == test["sport"]
                and not s.get("fixed")
            ]
            assert not same, (test["date"], test["template"], [s["template"] for s in same])
    assert max(longs) > 200  # the long ride still grows to its maximum
    # What the limits leave over is named: the week stays below its hours.
    # One calm line for every sport (#290 F34): nothing needs to be done.
    (below,) = [n for n in season["notes"] if n["kind"] == "limits"]
    assert "ride" in below["sports"] and below["weeks"]
    assert "Je hoeft niets te doen" in below["text"] and "fietsen tot" in below["text"]
    assert not [n for n in season["notes"] if n.get("rule") == "limits"]


def test_without_limits_in_the_kb_the_rule_is_named(runtime) -> None:
    _workout_kb(runtime)
    _method_kb(runtime, "friel")
    _settings(runtime)
    season = _draft(runtime)
    assert [n for n in season["notes"] if n.get("rule") == "limits"]


def test_a_missing_role_rule_is_named_and_takes_the_surplus(friel) -> None:
    _season_kb(friel, LIMITS.split("[limits.ride.easy]")[0])
    _settings(friel)
    rules = {n.get("rule") for n in _draft(friel)["notes"] if n["kind"] == "kb_rule_missing"}
    assert "limits.run.easy" in rules and "limits.run.long" in rules


KEY_LIMITS = """
[limits.run.key]
min = 30
max = 90
"""


def _run_settings(rt, low: float, high: float) -> None:
    _settings(
        rt,
        sport="run",
        distance="5k",
        method="polarised",
        hours_min=low,
        hours_max=high,
        rhythm="3:1",
        fixed=[],
    )


def _keys_and_tops(season: dict[str, Any], top: dict[str, int]) -> list[tuple[int, int]]:
    """(minutes, the most any run may have that week) of every key run with a share."""
    out = []
    for w in season["weeks"]:
        for s in w["sessions"]:
            if s["sport"] == "run" and (s.get("role") or "").startswith("key"):
                out.append((s["minutes"], top.get(w["kind"], top["default"])))
    return out


def test_a_key_session_without_a_limit_rule_does_not_take_the_leftover_minutes(runtime) -> None:
    """#290 F4: at many hours the easy and long runs are at their maximum; the key run kept
    absorbing what was left (a key session of 1365 minutes). It keeps its own length, never
    longer than the longest session of the sport that week; what cannot be placed is named."""
    _workout_kb(runtime)
    _method_kb(runtime)
    _season_kb(runtime)
    _run_settings(runtime, 25, 30)
    season = _draft(runtime)
    found = _keys_and_tops(season, {"default": 150, "recovery": 90})
    assert found
    assert all(minutes <= top + 5 for minutes, top in found), max(found)
    rules = {n.get("rule"): n for n in season["notes"] if n["kind"] == "kb_rule_missing"}
    assert "limits.run.key1" in rules
    assert "eigen lengte" in rules["limits.run.key1"]["text"]
    # The hours that fit nowhere are named, per week.
    below = [n for n in season["notes"] if n["kind"] == "limits" and "run" in n["sports"]]
    assert below and below[0]["weeks"]


def test_the_key_rule_of_the_kb_limits_every_key_session(runtime) -> None:
    """``[limits.<sport>.key]`` is the rule of key1, key2 and key3 without their own."""
    _workout_kb(runtime)
    _method_kb(runtime)
    _season_kb(runtime, LIMITS + KEY_LIMITS)
    _run_settings(runtime, 25, 30)
    season = _draft(runtime)
    shared = [
        s["minutes"]
        for w in season["weeks"]
        for s in w["sessions"]
        if s["sport"] == "run"
        and (s.get("role") or "").startswith("key")
        and "minutes" in s["params"]
    ]
    assert shared and max(shared) <= 90
    rules = {n.get("rule") for n in season["notes"] if n["kind"] == "kb_rule_missing"}
    assert not {r for r in rules if r and r.startswith("limits.run.key")}
    table = plan_builder.limits_table({"limits": {"run": {"key": {"min": 30, "max": 90}}}}, None)
    for role in ("key1", "key2", "key3"):
        assert plan_builder.session_limit(table, "run", role, [], None) == (30.0, 90.0)
    assert plan_builder.session_limit(table, "run", "long", [], None) is None


def test_leftover_minutes_go_to_the_easy_sessions_never_to_a_key_session() -> None:
    specs = [
        (1, "run", "run_strides", 60.0, "key1"),
        (3, "run", "run_easy", 60.0, "easy"),
        (6, "run", "run_long", 200.0, "long"),
    ]
    bounds = [None, (30.0, 75.0), (45.0, 150.0)]
    out, below = plan_builder._capped(specs, [60.0, 60.0, 200.0], bounds, held={0})  # pyright: ignore[reportPrivateUsage]
    assert out == [60.0, 75.0, 150.0] and below == {"run": 35.0}
    # A key session with a rule is held at its maximum and gives what is above it.
    out, below = plan_builder._capped(  # pyright: ignore[reportPrivateUsage]
        specs, [120.0, 40.0, 100.0], [(30.0, 90.0), (30.0, 75.0), (45.0, 150.0)], held={0}
    )
    assert out[0] == 90.0 and sum(out) == 260.0 and not below


def test_the_completeness_check_fails_a_week_without_its_key_sessions() -> None:
    specs = [
        (1, "run", "run_intervals", None, "key1"),
        (2, "run", "run_easy", 0.3, "easy"),
        (6, "run", "run_long", 0.45, "long"),
    ]
    week = [
        {
            "date": "2027-03-23",
            "sport": "run",
            "template": "run_easy",
            "role": "easy",
            "minutes": 50,
            "load": "easy",
        },
        {
            "date": "2027-03-28",
            "sport": "run",
            "template": "run_long",
            "role": "long",
            "minutes": 95,
            "load": "moderate",
        },
    ]
    found = plan_builder._check_week(week, specs, None)
    assert found == [{"kind": "missing", "sport": "run", "role": "key1", "count": 1}]
    week.append(
        {
            "date": "2027-03-25",
            "sport": "run",
            "template": "run_intervals",
            "role": "key1",
            "minutes": 49,
            "load": "hard",
        }
    )
    assert plan_builder._check_week(week, specs, None) == []


# --- placement of mobility, core and strength ------------------------------------------------


def test_placements_validate_fixed_days_and_combinations() -> None:
    out = plan_builder.validate(
        {
            "mobility": {"on": True, "days": [6, 2, 2], "placement": ["after_easy", "rest_day"]},
            "core": {"on": True, "placement": ["with_strength"]},
            "strength_place": {"days": [3], "placement": ["hard_day", "after_easy"]},
        }
    )
    assert out["mobility"] == {"on": True, "days": [2, 6], "placement": ["after_easy", "rest_day"]}
    assert out["core"]["placement"] == "with_strength"
    assert out["strength_place"] == {"days": [3], "placement": ["hard_day", "after_easy"]}
    for bad in (
        {"mobility": {"placement": ["after_easy", "after_easy"]}},
        {"mobility": {"placement": []}},
        {"core": {"days": [7]}},
        {"strength_place": {"placement": ["with_strength"]}},
    ):
        with pytest.raises(ValueError):
            plan_builder.validate(bad)


def _of(week: dict[str, Any], sport: str) -> list[dict[str, Any]]:
    return [s for s in week["sessions"] if s["sport"] == sport]


def test_mobility_on_fixed_weekdays(friel) -> None:
    _settings(friel, mobility={"on": True, "days": [2, 6]})
    season = _draft(friel)
    for w in season["weeks"]:
        if w["kind"] == "race":
            continue
        days = sorted(_weekday(s) for s in _of(w, "mobility"))
        assert days == [2, 6], (w["start"], days)
        assert all(s["fixed_day"] for s in _of(w, "mobility"))
    text = next(n["text"] for n in season["notes"] if n["kind"] == "mobility")
    assert "woensdag, zondag" in text


def test_combined_placements_take_the_best_of_the_allowed_set(friel) -> None:
    _settings(
        friel,
        rest_days=[4],
        core={"on": True, "per_week": 3, "placement": ["rest_day", "after_easy"]},
    )
    for w in _build_weeks(_draft(friel)):
        cores = _of(w, "core")
        assert len(cores) == 3
        for s in cores:
            todays = [o for o in w["sessions"] if o["date"] == s["date"] and o is not s]
            assert s["placement"] == ["rest_day", "after_easy"]
            # On the rest day, or after an easy session; never on a hard day.
            assert _weekday(s) == 4 or any(o.get("load") == "easy" for o in todays)
            assert not any(o.get("load") == "hard" for o in todays)
        assert 4 in {_weekday(s) for s in cores}


def test_strength_goes_on_the_chosen_days(friel) -> None:
    _settings(friel, strength_place={"days": [3]})
    for w in _build_weeks(_draft(friel)):
        assert [_weekday(s) for s in _of(w, "strength")] == [3]
    _settings(friel, strength_place={"placement": ["hard_day"]})
    for w in _build_weeks(_draft(friel)):
        (strength,) = _of(w, "strength")
        same_day = [o for o in w["sessions"] if o["date"] == strength["date"] and o is not strength]
        assert any(o.get("load") == "hard" for o in same_day), (w["start"], strength["date"])
