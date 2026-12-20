"""#285: long sessions grow to the distance.

The swims are sized from the week's swim minutes (the template's ``scale`` parameter in the
workout method), the long course has a long swim and a third swim in build and peak, the
long run and the long ride grow toward their KB maximum in build and peak (``grow`` in
``[limits]``), and the hours per sport come from the KB's ``[split]``. A plan with one sport
is as it was, and so is a season whose knowledge base does not have the new values yet.

The KB texts are the seed articles in ``docs/plan-methods``; the season method here is
synthetic (made-up limits, shares and settings, not coaching values of the code)."""

from __future__ import annotations

from datetime import date
from itertools import pairwise
from typing import Any

import pytest
from strength_kb import BLOCK as STRENGTH_BLOCK
from test_plan_methods import DOCS, METHODS, _method_kb, _workout_kb
from tests_helpers import as_seed, fixed_moments_as_events

from vibesynergy.portal import prefs
from vibesynergy.query import (
    knowledge,
    plan_builder,
    plan_methods,
    workout_library,
    workout_method,
    workout_model,
)

TODAY = date(2026, 11, 9)  # a Monday
RACE = date(2027, 5, 23)  # a Sunday

GROW = "grow = { weeks = 8, from = 0.8, to = 1.0 }"
SPLIT = """
[split.triathlon]
swim = 0.25
ride = 0.4
run = 0.35
by_distance.middle = { swim = 0.2, ride = 0.5, run = 0.3 }
by_distance.full = { swim = 0.2, ride = 0.5, run = 0.3 }
"""
# Session limits as before #285: no swim rules, nothing grows.
OLD_LIMITS = """
[limits.ride.long]
min = 60
max = { base = 180, build = 210, peak = 240, recovery = 120, taper = 150, race = 60 }
by_distance.middle = { max = { base = 210, build = 240, peak = 270, recovery = 120 } }
by_distance.full = { max = { base = 240, build = 300, peak = 330, recovery = 150 } }
[limits.ride.easy]
min = 45
max = 120
by_distance.full = { max = 150 }
[limits.run.long]
min = 45
max = { default = 120, recovery = 75, taper = 90, race = 45 }
by_distance.middle = { max = { default = 135, recovery = 75, taper = 90 } }
by_distance.full = { max = { default = 150, recovery = 90, taper = 90 } }
by_distance.marathon = { max = { default = 150, recovery = 90, taper = 105 } }
[limits.run.easy]
min = 30
max = 75
[limits.run.brick]
min = 15
max = 45
"""
SWIM_LIMITS = f"""
[limits.swim.easy]
min = 30
max = 50
by_distance.full = {{ max = 60 }}
by_distance."3800m" = {{ max = 60 }}
[limits.swim.key1]
min = 30
max = 60
by_distance.full = {{ max = 75 }}
by_distance."3800m" = {{ max = 75 }}
[limits.swim.long]
min = 40
grow = {{ step = 10 }}
reach = 0.9
max = {{ default = 45, race = 30 }}
by_distance.middle = {{ max = {{ default = 65, recovery = 45, taper = 45 }}, {GROW} }}
by_distance.full = {{ max = {{ default = 100, recovery = 60, taper = 60 }}, {GROW} }}
by_distance."3800m" = {{ max = {{ default = 100, recovery = 60, taper = 60 }}, {GROW} }}
"""
LIMITS = (
    OLD_LIMITS.replace(
        "by_distance.middle = { max = { default = 135, recovery = 75, taper = 90 } }",
        f"by_distance.middle = {{ max = {{ default = 135, recovery = 75, taper = 90 }}, {GROW} }}",
    )
    .replace(
        "by_distance.full = { max = { default = 150, recovery = 90, taper = 90 } }",
        f"by_distance.full = {{ max = {{ default = 150, recovery = 90, taper = 90 }}, {GROW} }}",
    )
    .replace(
        "by_distance.marathon = { max = { default = 150, recovery = 90, taper = 105 } }",
        "by_distance.marathon = { max = { default = 150, recovery = 90, taper = 105 }, "
        f"{GROW} }}",
    )
    .replace(
        "by_distance.full = { max = { base = 240, build = 300, peak = 330, recovery = 150 } }",
        "by_distance.full = { max = { base = 240, build = 300, peak = 330, recovery = 150 }, "
        f"{GROW} }}",
    )
    # The step a long session gains from one load week to the next at most (#290 F20).
    .replace("[limits.ride.long]\nmin = 60", "[limits.ride.long]\nmin = 60\ngrow = { step = 30 }")
    .replace("[limits.run.long]\nmin = 45", "[limits.run.long]\nmin = 45\ngrow = { step = 15 }")
    # The long session's share of the maximum it reaches before the taper (#732).
    .replace("grow = { step = 30 }", "grow = { step = 30 }\nreach = 0.9")
    .replace("grow = { step = 15 }", "grow = { step = 15 }\nreach = 0.9")
    # The brick run grows with the phase (#732).
    .replace(
        "[limits.run.brick]\nmin = 15\nmax = 45",
        "[limits.run.brick]\nmin = 15\nmax = 45\n"
        'grow = { phases = ["build", "peak"], from = 0.6, to = 1.0 }',
    )
    + SWIM_LIMITS
)
# The key sessions' own limits (#290 F4): key1, key2 and key3 without a table of their own.
KEY_LIMITS = """
[limits.run.key]
min = 30
max = 100
[limits.ride.key]
min = 45
max = 120
"""
RACE_KM = {"olympic": 1.5, "middle": 1.9, "full": 3.8}

GROUP = {
    "day": 1,
    "kind": "coaching",
    "name": "Run group",
    "minutes": 60,
    "time": "evening",
    "load": "easy",
    "frequency": "weekly",
    "counts_toward_hours": True,
}


def _season_kb(rt, body: str = SPLIT + LIMITS) -> None:
    knowledge.upsert_article(
        as_seed(rt.engine, "season-method"),
        slug="season-method",
        title="Seizoensmethode",
        topic="season-method",
        body_md=f"# Seizoensmethode\n\n```toml\n{STRENGTH_BLOCK}\n{body}\n```\n",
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
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": True,
                "tests": True,
                "doubles": True,
                "recent": False,
                **extra,
            }
        },
    )
    fixed_moments_as_events(rt, TODAY)


@pytest.fixture
def kb(runtime):
    _workout_kb(runtime)
    _method_kb(runtime)
    _season_kb(runtime)
    return runtime


def _draft(rt) -> dict[str, Any]:
    return plan_builder.draft(rt.engine, rt.settings.data_dir, TODAY)


def _load(season: dict[str, Any], *phases: str) -> list[dict[str, Any]]:
    return [w for w in season["weeks"] if w["phase"] in phases and w["kind"] == "load"]


def _role(week: dict[str, Any], sport: str, role: str) -> list[dict[str, Any]]:
    return [s for s in week["sessions"] if s["sport"] == sport and s.get("role") == role]


def _metres(session: dict[str, Any]) -> float:
    return workout_model.total_metres(workout_model.parse_intervals(session["description"]).steps)


def _shape(season: dict[str, Any]) -> list[Any]:
    return [
        (w["start"], w["hours"], [(s["date"], s["template"], s["minutes"]) for s in w["sessions"]])
        for w in season["weeks"]
    ]


# --- sized swims ------------------------------------------------------------------------------


def test_a_template_is_sized_by_its_scale_parameter(kb) -> None:
    """The workout method names the parameter that sets the length; the session is never
    longer than asked, and a template without minutes or a scale keeps its own length."""
    method = workout_method.load(kb.engine)
    assert workout_library.sizable("swim_long", method)
    assert workout_library.sizable("run_easy", method)
    assert not workout_library.sizable("swim_css_test", method)
    scale = method.values("swim_long")["scale"]
    seen = []
    for minutes in (30, 60, 90, 300):
        params = workout_library.sized("swim_long", minutes, method)
        done = workout_library.render("swim_long", "nl", method, **params)
        assert scale["min"] <= params["reps"] <= scale["max"]
        assert done["seconds"] <= minutes * 60 or params["reps"] == scale["min"]
        more = workout_library.sized("swim_long", minutes, method, over=30)
        assert more["reps"] >= params["reps"]
        seen.append(params["reps"])
    assert seen == sorted(seen) and seen[0] == scale["min"] and seen[-1] == scale["max"]
    assert workout_library.sized("run_easy", 45, method) == {"minutes": 45}
    assert workout_library.sized("swim_css_test", 45, method) == {}


def test_a_scale_that_names_no_parameter_is_left_out_and_named(kb) -> None:
    body = (workout_method.article(kb.engine) or {})["body_md"]
    broken = body.replace(
        'scale = { param = "reps", min = 3, max = 12 }',
        'scale = { param = "laps", min = 3, max = 12 }',
    )
    assert broken != body
    method = workout_method.from_body(broken, version=None)
    assert "scale" not in method.values("swim_long")
    assert "swim_long.scale" in workout_method.lint_body(broken)
    assert not workout_library.sizable("swim_long", method)
    assert not [name for name in workout_method.lint_body(body) if "scale" in name]


def test_grow_counts_the_last_load_weeks_or_the_named_phases() -> None:
    frame = [
        {"phase": phase, "kind": kind, "segment": 0}
        for phase, kind in [
            ("base", "load"),
            ("build", "load"),
            ("build", "recovery"),
            ("build", "load"),
            ("peak", "load"),
            ("taper", "taper"),
            ("race", "race"),
        ]
    ]

    def target(rule: str, index: int) -> float | None:
        table = {"run": {"long": {"max": {"default": 100, "taper": 60}, "grow": rule}}}
        week = frame[index]
        keys = [week["kind"]] if week["kind"] != "load" else [week["phase"]]
        return plan_builder.grow_target(table, "run", "long", keys, None, frame, index)

    weeks = {"weeks": 3, "from": 0.5, "to": 1.0}
    assert [target(weeks, i) for i in range(7)] == [None, 50, None, 75, 100, None, None]
    phases = {"phases": ["peak"], "from": 0.5, "to": 1.0}
    assert [target(phases, i) for i in range(7)] == [None, None, None, None, 100, None, None]
    both = {"phases": ["build", "peak"], "weeks": 2, "from": 0.5, "to": 1.0}
    assert [target(both, i) for i in range(7)] == [None, None, None, 50, 100, None, None]
    assert target({"from": 0.5, "to": 1.0}, 4) is None  # neither weeks nor phases
    assert target({"weeks": 3, "from": 2, "to": 1.0}, 4) is None  # not a share


def test_a_full_distance_triathlon_gets_a_long_swim_near_the_race_distance(kb) -> None:
    _settings(kb)
    season = _draft(kb)
    peak = _load(season, "peak")
    assert peak
    for w in peak:
        (long,) = _role(w, "swim", "long")
        # Before an open-water race the long swim is one continuous swim (#782).
        assert long["template"] == "swim_continuous"
        assert 0.85 * 3800 <= _metres(long) <= 1.15 * 3800, (w["start"], _metres(long))
        # The session says what to swim: every step is written out.
        assert f"{long['params']['hundreds'] / 10:g}km" in long["description"]
    assert _metres(_role(peak[-1], "swim", "long")[0]) >= 0.9 * 3800
    # Three swims a week in build and peak, two in the base.
    for w in _load(season, "build", "peak"):
        swims = [s for s in w["sessions"] if s["sport"] == "swim" and s.get("role") != "test"]
        assert sorted(s["role"] for s in swims) == ["easy", "key1", "long"], w["start"]
    for w in _load(season, "base"):
        swims = [s for s in w["sessions"] if s["sport"] == "swim"]
        assert sorted(s["role"] for s in swims) == ["easy", "long"], w["start"]
    # The swims follow the swim hours: more metres in the last peak week than in the first week.
    first = [s for s in season["weeks"][0]["sessions"] if s["sport"] == "swim"]
    last = [s for s in peak[-1]["sessions"] if s["sport"] == "swim"]
    assert sum(map(_metres, last)) > 1.5 * sum(map(_metres, first))


def test_the_long_run_and_ride_reach_the_kb_maximum_in_the_peak(kb) -> None:
    _settings(kb)
    season = _draft(kb)
    last = _load(season, "peak")[-1]
    (run,) = _role(last, "run", "long")
    (ride,) = _role(last, "ride", "long")
    assert 145 <= run["minutes"] <= 155  # [limits.run.long] full
    assert 325 <= ride["minutes"] <= 335  # [limits.ride.long] full, peak
    # Progressive: never shorter than the load week before, and inside the limits.
    for sport in ("run", "ride", "swim"):
        longs = [_role(w, sport, "long")[0]["minutes"] for w in _load(season, "build", "peak")]
        assert all(b >= a - 5 for a, b in pairwise(longs)), (sport, [*longs])
    # Recovery and taper weeks keep their own, lower maximum.
    for w in season["weeks"]:
        if w["kind"] in ("recovery", "taper"):
            assert all(s["minutes"] <= 95 for s in w["sessions"] if s["sport"] == "run"), w["start"]
    assert not [c for w in season["weeks"] for c in w["checks"]], [
        (w["start"], w["checks"]) for w in season["weeks"] if w["checks"]
    ]


def test_a_counted_fixed_moment_no_longer_shortens_the_growing_long_run(kb) -> None:
    """The reported case: a weekly easy group run that counts toward the hours took its
    minutes from every run alike, so the long run stayed far below its maximum. With
    ``grow`` the easy run gives them first; without the rule it is as before."""
    _settings(kb, rhythm="2:1", fixed=[GROUP])
    grown = _load(_draft(kb), "peak")[-1]
    _season_kb(kb, SPLIT + OLD_LIMITS + SWIM_LIMITS)
    before = _load(_draft(kb), "peak")[-1]
    # 140 since #737: peak weeks now hold a maintenance strength session (STR-1) that takes
    # its share of the hours; the growing long run still ends well above the old one.
    assert _role(grown, "run", "long")[0]["minutes"] >= 135
    assert _role(before, "run", "long")[0]["minutes"] <= 125
    for week in (grown, before):
        assert sum(s["minutes"] for s in week["sessions"]) <= week["hours"] * 60 + 15


@pytest.mark.parametrize("method", ["friel", "8020", "polarised"])
def test_shorter_distances_scale_down(kb, method) -> None:
    longest_swim: dict[str, float] = {}
    long_run: dict[str, int] = {}
    for distance in ("olympic", "middle", "full"):
        _settings(kb, method=method, distance=distance)
        season = _draft(kb)
        assert season["method"]["plan_method"]["id"] == method
        peak = _load(season, "peak") or _load(season, "build")
        swims = [s for w in peak for s in w["sessions"] if s["sport"] == "swim"]
        longest_swim[distance] = max(map(_metres, swims))
        long_run[distance] = max(s["minutes"] for w in peak for s in _role(w, "run", "long"))
        # Not a swim key session the method's hard days keep to one a day (#761).
        assert not [
            c
            for w in season["weeks"]
            for c in w["checks"]
            if c["sport"] == "swim" and c.get("why") != "hard_days"
        ]
    assert longest_swim["olympic"] <= longest_swim["middle"] < longest_swim["full"]
    assert longest_swim["full"] >= 0.9 * 3800
    assert longest_swim["middle"] <= 1.5 * 1900 and longest_swim["olympic"] <= 2500
    assert long_run["olympic"] <= 125 and long_run["middle"] <= 140 and long_run["full"] <= 155
    assert long_run["olympic"] < long_run["full"]


# --- the split --------------------------------------------------------------------------------


def test_the_split_comes_from_the_kb_and_the_method_may_override_it(kb) -> None:
    _settings(kb)
    week = _load(_draft(kb), "build")[0]
    total = sum(week["sports"].values())
    assert week["sports"]["swim"] / total == pytest.approx(0.2, abs=0.01)
    # Another split in the season method.
    _season_kb(kb, SPLIT.replace("swim = 0.2, ride = 0.5", "swim = 0.3, ride = 0.4") + LIMITS)
    week = _load(_draft(kb), "build")[0]
    assert week["sports"]["swim"] / sum(week["sports"].values()) == pytest.approx(0.3, abs=0.01)
    # The training method's own split wins (its long-course variant here).
    text = (DOCS / "method-friel.md").read_text(encoding="utf-8")
    text = text.replace(
        "[variants.long_course.intensity]",
        "[variants.long_course.split.triathlon]\nswim = 0.1\nride = 0.6\nrun = 0.3\n"
        "[variants.long_course.intensity]",
    )
    knowledge.upsert_article(
        as_seed(kb.engine, "method-friel"),
        slug="method-friel",
        body_md=text,
        author="athlete",
        status="active",
    )
    week = _load(_draft(kb), "build")[0]
    assert week["sports"]["swim"] / sum(week["sports"].values()) == pytest.approx(0.1, abs=0.01)


def test_without_a_split_in_the_kb_the_builder_keeps_its_own(kb) -> None:
    _settings(kb)
    with_rule = _draft(kb)
    _season_kb(kb, LIMITS)  # the same shares are the builder's own
    assert _shape(_draft(kb)) == _shape(with_rule)
    # A split that does not name the plan's sports is not used.
    _season_kb(kb, "[split.triathlon]\nswim = 0.5\nrun = 0.5\n" + LIMITS)
    assert _shape(_draft(kb)) == _shape(with_rule)


@pytest.mark.parametrize(
    ("sport", "distance", "method"),
    [("run", "marathon", "friel"), ("run", "10k", "daniels"), ("ride", "gran_fondo", "coggan")],
)
def test_a_plan_with_one_sport_is_unaffected(kb, sport, distance, method) -> None:
    """One sport has all the hours whatever ``[split]`` says, and the swim rules and the
    split change nothing in a run or ride plan."""
    _settings(
        kb,
        sport=sport,
        distance=distance,
        type="road",
        method=method,
        hours_min=4,
        hours_max=8,
    )
    _season_kb(kb, OLD_LIMITS)
    before = _draft(kb)
    _season_kb(kb, SPLIT + OLD_LIMITS + SWIM_LIMITS)
    after = _draft(kb)
    assert _shape(after) == _shape(before)
    assert {s for w in after["weeks"] for s in w["sports"]} == {sport}


def test_a_swim_plan_sizes_its_swims_to_the_distance(kb) -> None:
    _settings(
        kb, sport="swim", distance="3800m", type="pool", method="css", hours_min=3, hours_max=5
    )
    season = _draft(kb)
    assert season["method"]["plan_method"]["id"] == "css"
    peak = _load(season, "build", "peak")[-1]
    (long,) = _role(peak, "swim", "long")
    assert _metres(long) >= 0.9 * 3800
    assert {s["sport"] for w in season["weeks"] for s in w["sessions"]} <= {"swim", "strength"}


# --- every method, and the knowledge base of before -------------------------------------------


def _cases(defn: plan_methods.Definition) -> list[tuple[str, str]]:
    """The (sport, distance) to build a method for: its first sport and distance, and the
    full-distance triathlon when it names that one."""
    named = defn.method.get("distances") or {}
    sport = next(s for s in defn.method["sports"] if s in named or s != "triathlon")
    distances = named.get(sport) or plan_builder.SPORTS[sport]["distances"]
    out = [(sport, distances[0])]
    # A method without a ride pattern of its own fills one sport of a triathlon, not its season.
    if "full" in (named.get("triathlon") or []) and "ride" in (defn.data.get("pattern") or {}):
        out.append(("triathlon", "full"))
    return out


@pytest.mark.parametrize("ident", METHODS)
def test_every_method_builds_complete_weeks_with_whole_workouts(kb, ident) -> None:
    """Every method, for its own first sport and distance and for the full-distance
    triathlon when it names it: no session outside its limits, the week within its hours,
    every workout written out in full, and a long swim near the race distance."""
    defn = plan_methods.get(kb.engine, ident)
    assert defn is not None
    if "season" not in defn.kinds:
        pytest.skip("a sport method drives no season of its own")
    for sport, distance in _cases(defn):
        data = plan_methods.resolved(defn, sport, distance)
        _settings(
            kb,
            sport=sport,
            distance=distance,
            type=plan_builder.SPORTS[sport]["types"][0],
            method=ident,
            rhythm=data["season"]["rhythm"]["default"],
        )
        season = _draft(kb)
        assert season["method"]["plan_method"]["id"] == ident
        lacking = [n for n in season["notes"] if n.get("rule") == "method"]
        assert not lacking, (ident, sport, distance, lacking)
        for w in season["weeks"]:
            assert not [c for c in w["checks"] if c["kind"] in ("too_long", "too_short")], (
                w["start"],
                w["checks"],
            )
            for s in w["sessions"]:
                text = s["description"].lower()
                assert s["description"].strip() and s["minutes"] > 0, s
                assert "vorige week" not in text and "zelfde als" not in text, s
        swims = [s for w in season["weeks"] for s in w["sessions"] if s["sport"] == "swim"]
        if (sport, distance) == ("triathlon", "full"):
            assert max(map(_metres, swims)) >= 0.9 * 3800, (ident, max(map(_metres, swims)))
            for w in _load(season, "peak"):
                assert len([s for s in w["sessions"] if s["sport"] == "swim"]) >= 2, w["start"]


def test_a_season_without_the_new_kb_values_is_as_before(runtime) -> None:
    """The knowledge base of before #285 (the builder's own pattern, limits without swim
    rules or ``grow``, no ``[split]``): every swim keeps its template's own length and the
    builder's own shares hold."""
    _workout_kb(runtime)
    _season_kb(runtime, OLD_LIMITS)
    _settings(runtime)
    season = _draft(runtime)
    assert season["method"]["plan_method"] is None
    method = workout_method.load(runtime.engine)
    # The builder's own swim pattern gives the swims their share of the hours since #738; only
    # the test keeps its own length.
    own = {
        t: round(
            workout_library.render(t, "nl", method, **({"week": 1} if "tech" in t else {}))[
                "seconds"
            ]
            / 60
        )
        for t in ("swim_css_test",)
    }
    for w in season["weeks"]:
        for s in w["sessions"]:
            if s["sport"] == "swim" and s["template"] in own:
                assert s["minutes"] == own[s["template"]], (w["start"], s["template"])
        if w["kind"] == "load" and w["phase"] != "race":
            total = sum(w["sports"].values())
            assert w["sports"]["swim"] / total == pytest.approx(0.2, abs=0.01)
    # Swims with a role of their own (#738) name a limit the old article lacks, as run and ride do.
    named = {n.get("rule") for n in season["notes"] if "swim" in str(n.get("rule"))}
    assert named <= {"limits.swim.easy", "limits.swim.key1", "limits.swim.long"}
