"""#268: the season plan is complete at once.

Every week has the method's roles (key, long, brick, test, strength) within the KB's session
limits. A key session a fixed moment or the hard-day spacing keeps off its pattern day goes to
the best other free day; with two sessions a day allowed it stays at the other time of day. No
session is longer than the KB maximum, and a test day has no other session of its sport.
Mobility, core and strength take fixed weekdays and several placements combined.

The KB texts are the seed articles in ``docs/plan-methods`` with a synthetic ``[limits]``
table; the settings are made up."""

from __future__ import annotations

import json
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

import pytest
from test_plan_methods import _method_kb, _workout_kb
from tests_helpers import fixed_moments_as_events

from vibesynergy.portal import prefs
from vibesynergy.query import knowledge, plan_builder
from vibesynergy.query.plan_builder import _family  # pyright: ignore[reportPrivateUsage]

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
    fixed_moments_as_events(rt, TODAY)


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


MODERATE = {**COACHING, "load": "moderate"}


def test_a_build_week_keeps_its_run_key_on_another_day_with_the_spacing(friel) -> None:
    """A fixed moderate group run on the key day (Tuesday), heavy strength the day before:
    the run key goes to another free day (two runs on one day only when no other day has
    room, #339), hard days 48 h apart."""
    _settings(friel, fixed=[MODERATE])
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
        # Strength follows the key session's day (STR-2): one maintenance session in build.
        (strength,) = [s for s in w["sessions"] if s["sport"] == "strength"]
        assert strength["template"] == "strength_sm"
        assert strength["date"] in {s["date"] for s in w["sessions"] if s.get("role") == "key1"}
        hard = _hard_days(w)
        assert len(hard) <= 2
        assert all((b - a).days >= 2 for a, b in pairwise(hard)), hard
        assert not [c for c in w["checks"] if c["kind"] in ("missing", "eased", "dropped")]
    relocated = [n for n in season["notes"] if n["kind"] == "relocated"]
    assert relocated and relocated[0]["count"] >= len(weeks)


def test_the_stored_doubles_choice_is_no_longer_used(friel) -> None:
    """#339: two sessions on one day belong to the method; a stored "doubles" is ignored,
    so the key run still leaves a moderate moment's day while another day has room."""
    _settings(friel, doubles=True, fixed=[MODERATE])
    with_doubles = _draft(friel)
    _settings(friel, doubles=False, fixed=[MODERATE])
    without = _draft(friel)
    assert [w["sessions"] for w in with_doubles["weeks"]] == [
        w["sessions"] for w in without["weeks"]
    ]
    for w in _build_weeks(with_doubles):
        tuesday_keys = [
            s
            for s in w["sessions"]
            if _weekday(s) == 1 and s.get("role") == "key1" and s["sport"] == "run"
        ]
        assert not tuesday_keys
    assert "doubles" in plan_builder.unused(plan_builder.chosen_settings(friel.settings.data_dir))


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


def test_chosen_strength_days_are_honoured(friel) -> None:
    """#737: without a choice the method places strength after the key session; the
    athlete's strength_place (days, or a placement) wins over it."""
    _settings(friel)
    plain = [_weekday(s) for w in _build_weeks(_draft(friel)) for s in _of(w, "strength")]
    _settings(friel, strength_place={"days": [3]})
    chosen = [_weekday(s) for w in _build_weeks(_draft(friel)) for s in _of(w, "strength")]
    assert plain and plain != chosen and set(chosen) == {3}
    _settings(friel, strength_place={"placement": ["after_easy"]})
    for w in _build_weeks(_draft(friel)):
        (s,) = _of(w, "strength")
        here = [o for o in w["sessions"] if o["date"] == s["date"] and o["sport"] != "strength"]
        assert here and not [o for o in here if o.get("role") in ("key1", "key2")]


# --- a fixed moment and the plan's session of its sport (#339 §5) ----------------------------


def _tuesday_keys(week: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        s
        for s in week["sessions"]
        if _weekday(s) == 1 and s.get("role") == "key1" and s["sport"] == "run"
    ]


def test_an_easy_moment_counts_but_does_not_take_the_key_sessions_day(friel) -> None:
    """An easy group run on the key day: with a method that allows two a day (Friel) the
    run key stays on its day, unchanged, at the other time of day."""
    _settings(friel)  # COACHING: easy, Tuesday evening
    weeks = _build_weeks(_draft(friel))
    assert weeks
    for w in weeks:
        (key,) = _tuesday_keys(w)
        assert key["template"] == "run_intervals" and not key.get("eased_for")
        assert key["time"] == "morning" and not key.get("moved_from")


def _four_days(rt, method: str, fixed: list[dict[str, Any]]) -> None:
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown marathon", "date": RACE.isoformat()}},
                "sport": "run",
                "distance": "marathon",
                "type": "road",
                "method": method,
                "hours_min": 4,
                "hours_max": 6,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": False,
                "tests": False,
                "recent": False,
                "training_days": [1, 3, 5, 6],
                "fixed": fixed,
            }
        },
    )
    fixed_moments_as_events(rt, TODAY)


def _key_runs(season: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        s
        for w in season["weeks"]
        if w["kind"] == "load"
        for s in w["sessions"]
        if s["sport"] == "run" and s.get("role") in ("key1", "key2")
    ]


def test_a_moderate_moment_keeps_the_key_as_a_double_when_no_day_has_room(runtime) -> None:
    """Four training days and a moderate group run on the key day: the key goes to another
    day where one has room, else it stays on its day, unchanged, as a second session; it is
    never eased for the moment while the method allows two a day (Friel)."""
    _workout_kb(runtime)
    _method_kb(runtime, "friel")
    _season_kb(runtime)
    _four_days(runtime, "friel", [{**MODERATE, "kind": "run"}])
    season = _draft(runtime)
    keys = _key_runs(season)
    assert keys
    assert not [k for k in keys if k.get("eased_for")], [
        (k["date"], k["template"]) for k in keys if k.get("eased_for")
    ]
    eased = [
        c
        for w in season["weeks"]
        for c in w["checks"]
        if c["kind"] in ("eased", "dropped") and c.get("role") in ("key1", "key2")
    ]
    assert not eased, eased


def test_without_two_a_day_the_key_is_eased_and_the_note_says_why(runtime) -> None:
    """The same week with a method that plans one session a day (Hansons): a key the moment
    keeps off its day goes elsewhere or is eased, and the note names the method's rule."""
    _workout_kb(runtime)
    _method_kb(runtime, "hansons")
    _season_kb(runtime)
    _four_days(runtime, "hansons", [{**MODERATE, "kind": "run"}])
    season = _draft(runtime)
    for w in season["weeks"]:
        if w["kind"] != "load":
            continue
        tuesday = [
            s
            for s in w["sessions"]
            if _weekday(s) == 1
            and _family(s) == "run"
            and not s.get("fixed")
            and not s.get("moved")  # off a rest day: placed after the moments
        ]
        # Only the easier version stays next to the moment, marked with the method's rule.
        assert all(s.get("eased_for") == "fixed_single" for s in tuesday), (
            w["start"],
            [{k: v for k, v in s.items() if k not in ("description", "steps")} for s in tuesday],
        )
    eased = [
        s for w in season["weeks"] for s in w["sessions"] if s.get("eased_for") == "fixed_single"
    ]
    dropped = [c for w in season["weeks"] for c in w["checks"] if c["kind"] in ("eased", "dropped")]
    if eased or dropped:
        assert "geen twee trainingen op één dag" in json.dumps(season, ensure_ascii=False)


def _week_of_runs() -> tuple[date, list[dict[str, Any]]]:
    """A made-up week of runs on Tuesday (the key), Thursday, Saturday and Sunday (long)."""
    from vibesynergy.query import workout_method

    method = workout_method.from_body(workout_method.seed_body(), version=1)
    monday = date(2026, 11, 16)

    def run(day: int, role: str, load: str, name: str) -> dict[str, Any]:
        return {
            "date": (monday + timedelta(days=day)).isoformat(),
            "sport": "run",
            "role": role,
            "load": load,
            "template": f"t_{role}",
            "name": name,
            "minutes": 60,
            "time": "evening",
        }

    return (
        monday,
        [
            run(1, "key1", "hard", "Intervals"),
            run(3, "key2", "hard", "Tempo"),
            run(5, "easy", "easy", "Easy run"),
            run(6, "long", "easy", "Long run"),
        ],
        method,
    )


@pytest.mark.parametrize(
    ("load", "doubles", "outcome"),
    [
        ("easy", True, "double"),  # an easy moment counts, it does not take the day
        ("moderate", True, "double"),  # no other day has room: kept as the second session
        ("moderate", False, "gone"),  # one a day: eased or dropped, with the method's rule
    ],
)
def test_a_moment_on_the_key_day_with_no_other_day_free(load, doubles, outcome) -> None:
    """Four training days, each with a run; a weekly run moment on the key day (Tuesday)."""
    monday, sessions, method = _week_of_runs()
    moment = {**COACHING, "kind": "run", "load": load, "time": "evening"}
    current = {"training_days": [1, 3, 5, 6], "fixed": [moment]}
    placed, _ = plan_builder._place(  # pyright: ignore[reportPrivateUsage]
        monday, "load", sessions, current, method, doubles
    )
    out, problems = plan_builder._relocate(  # pyright: ignore[reportPrivateUsage]
        monday,
        placed,
        {"method_phase": "base", "phase": "base", "kind": "load"},
        None,
        current,
        set(),
        doubles,
        set(),
    )
    tuesday = [s for s in out if _weekday(s) == 1 and not s.get("fixed")]
    if outcome == "double":
        assert [(s["name"], s["template"], s["time"]) for s in tuesday] == [
            ("Intervals", "t_key1", "morning")
        ]
        assert not problems
    else:
        assert not [s for s in out if s["name"] == "Intervals" and _weekday(s) == 1]
        assert [p["why"] for p in problems] == ["fixed_single"], problems
        text = plan_builder.WHY_TEXT[problems[0]["why"]]
        assert "geen twee trainingen op één dag" in text


@pytest.mark.parametrize("why", ["recovery", "race", "off"])
def test_a_key_kept_beside_a_moment_still_follows_the_race_rules(why) -> None:
    """The same moderate moment on the key day, in a week where that Tuesday is in the
    recovery after a B race (or a race's easy day, or a day you cannot): the key is not
    kept there as a second session; the race rules decide, as on main."""
    monday, sessions, method = _week_of_runs()
    moment = {**COACHING, "kind": "run", "load": "moderate", "time": "evening"}
    current = {"training_days": [1, 3, 5, 6], "fixed": [moment]}
    tuesday = monday + timedelta(days=1)
    placed, _ = plan_builder._place(  # pyright: ignore[reportPrivateUsage]
        monday, "load", sessions, current, method, True
    )
    roles = (*plan_builder.KEY_ROLES, "test") if why == "recovery" else None
    windowed = plan_builder._race_window(  # pyright: ignore[reportPrivateUsage]
        placed, {tuesday}, method, why, **({"roles": roles} if roles else {})
    )
    out, problems = plan_builder._relocate(  # pyright: ignore[reportPrivateUsage]
        monday,
        windowed,
        {"method_phase": "base", "phase": "base", "kind": "load"},
        None,
        current,
        {tuesday} if why != "recovery" else set(),
        True,
        set(),
        calm={tuesday} if why == "recovery" else frozenset(),
    )
    assert not [s for s in out if s["name"] == "Intervals" and _weekday(s) == 1], out
    moved = [s for s in out if s["name"] == "Intervals" and s.get("moved_for") == why]
    named = [p for p in problems if p.get("role") == "key1" and p["why"] == why]
    assert len(moved) + len(named) == 1, (out, problems)


def test_a_key_kept_beside_a_moment_respects_the_day_before_a_test() -> None:
    """A test on Wednesday: the Tuesday key is hard, so it does not stay beside the moment
    the day before the test."""
    monday, sessions, method = _week_of_runs()
    test = {
        **sessions[2],
        "date": (monday + timedelta(days=2)).isoformat(),
        "role": "test",
        "load": "hard",
        "template": "t_test",
        "name": "Test",
    }
    moment = {**COACHING, "kind": "run", "load": "moderate", "time": "evening"}
    current = {"training_days": [1, 2, 3, 5, 6], "fixed": [moment]}
    placed, _ = plan_builder._place(  # pyright: ignore[reportPrivateUsage]
        monday, "load", [*sessions, test], current, method, True
    )
    out, _ = plan_builder._relocate(  # pyright: ignore[reportPrivateUsage]
        monday,
        placed,
        {"method_phase": "base", "phase": "base", "kind": "load"},
        None,
        current,
        set(),
        True,
        {"t_test"},
    )
    assert not [s for s in out if s["name"] == "Intervals" and _weekday(s) == 1], out
