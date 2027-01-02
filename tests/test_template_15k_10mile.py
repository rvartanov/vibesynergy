"""Plan templates for 15 km and 10 miles (#1238): on the half marathon's base, with values of
their own between those of 10 km and the half. The running rules that hold for every goal are in
``test_run_goals``. All names, dates and data are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from test_template_season import (
    MONDAY,
    TODAY,
    _apply,
    _choose,
    _made_by_template,
    _plan,
    _record,
    _rows,
    _settings,
    _stamp,
    _thresholds,
    _trained,
)
from tests_helpers import add_race

from vibesynergy.query import (
    goal_time,
    kb_seeds,
    plan_audit,
    plan_builder,
    plan_checks,
    plan_custom_distance,
    plan_start,
    plan_templates,
    plan_texts,
    race_formats,
    race_predictions,
    template_season,
    workout_method,
)
from vibesynergy.query.plan_templates import Start
from vibesynergy.store.schema import plan_revision as revision

NEW = ("15k", "10mi")
ORDER = ("10k", "15k", "10mi", "half")
METHODS = ("pyramidal", "polarised", "8020")
SIZES = ("small", "middle", "large")
KM = {"15k": 15.0, "10mi": 16.1}


@pytest.fixture(scope="module")
def kb():
    return plan_templates.load()


@pytest.fixture(scope="module")
def base():
    return workout_method.load(None)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(template_season.ENV, "1")


@pytest.fixture
def seeded(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)


def _custom(km: float, **more: Any) -> dict[str, Any]:
    return {"distance": "custom", "custom": {"run_km": km}, "hours_max": 8, **more}


# --- the values ------------------------------------------------------------------------------


def test_every_method_with_a_half_marathon_has_both(kb):
    with_half = [m for m in kb["methods"] if template_season.has_template(kb, "half", m)]
    assert sorted(with_half) == sorted(METHODS)
    for method in with_half:
        assert all(template_season.has_template(kb, goal, method) for goal in NEW), method


def test_what_is_asked_lies_between_ten_kilometres_and_the_half(kb):
    def rising(*values: float) -> None:
        assert list(values) == sorted(values), values
        assert values[0] < values[-1], values

    goals = [kb["goals"][g] for g in ORDER]
    rising(*(g["enough"]["long"] for g in goals))
    rising(*(g["enough"]["minutes"] for g in goals))
    for size in SIZES:
        sizes = [g["sizes"][size] for g in goals]
        rising(*(z["long_to"] for z in sizes))
        rising(*(z["week_minutes"][1] for z in sizes))
        work = [
            max((n * m for n, m in z.get("long_race", g["long_race"])), default=0)
            for g, z in zip(goals, sizes, strict=True)
        ]
        rising(*work)
    assert [g["taper_weeks"] for g in goals] == sorted(g["taper_weeks"] for g in goals)
    usual = [g.get("weeks", kb["methods"]["pyramidal"]["weeks"]) for g in goals]
    assert usual == sorted(usual)


@pytest.mark.parametrize("measure", ["pace", "heart_rate", "power"])
def test_race_pace_lies_between_ten_kilometres_and_the_half(kb, measure):
    bounds = [kb["measures"]["run"]["race"][g][measure] for g in reversed(ORDER)]
    for end in (0, 1):
        edge = [b[end] for b in bounds]
        assert edge == sorted(edge) and edge[0] < edge[-1]
    middles = [sum(b) for b in bounds]
    assert len(set(middles)) == len(middles)
    loads = [plan_templates.effort(kb, "race", g)["load"] for g in reversed(ORDER)]
    assert loads == sorted(set(loads))


def _least_weeks(kb, base, method: str, goal: str, start: Start) -> int:
    """The fewest weeks with a plan for the goal."""
    for weeks in range(4, 45):
        size = plan_templates.size_for(kb, goal, start)
        found = plan_templates.season(kb, base, method, goal, size, weeks=weeks, start=start)
        if plan_templates.outlook(kb, base, found)["state"] != "not_enough":
            return weeks
    raise AssertionError("never enough")


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("runs", [(0, 0, 0), (30, 80, 0), (45, 130, 10)])
def test_the_least_number_of_weeks_lies_between_too(kb, base, method, runs):
    longest, week, quality = runs
    days = ("tue", "thu", "sat", "sun")
    start = Start(longest=longest, week=week, quality=quality, days=days)
    weeks = [_least_weeks(kb, base, method, goal, start) for goal in ORDER]
    assert weeks == sorted(weeks) and weeks[0] < weeks[-1], weeks


# --- which race is which ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("km", "goal"),
    [
        (10.9, "10k"),
        (12, None),
        (14.4, None),
        (14.5, "15k"),
        (15, "15k"),
        (15.5, "15k"),
        (16, "10mi"),
        (16.09344, "10mi"),
        (16.1, "10mi"),
        (17, "10mi"),
        (17.1, None),
        (19, "half"),
        (21.1, "half"),
    ],
)
def test_a_race_gets_the_goal_its_kilometres_say(kb, km, goal):
    follows = plan_builder.race_settings({"sport": "run", "distance_km": km})
    assert template_season._goal(kb, follows) == goal


def test_another_sport_with_those_kilometres_is_no_run(kb):
    for sport, field in (("ride", "bike_km"), ("swim", "swim_km")):
        asked = {"sport": sport, "distance": "custom", "custom": {field: 15.0}}
        assert template_season._goal(kb, asked) is None


def test_the_week_calculation_reads_these_kilometres_as_it_did():
    formats = race_formats.load(None)
    for km, band, scale in ((15, "10k", 1.5), (16.1, "half", 16.1 / 21.1)):
        settings = {"sport": "run", **_custom(km)}
        read, found = plan_custom_distance.read(formats, settings)
        assert found is not None
        assert read["distance"] == band and found.scale["run"] == pytest.approx(scale)


def test_the_race_sheet_offers_both():
    assert {15000, 16093.44} <= set(race_formats.load(None)["sports"]["run"]["presets_m"])
    for goal, metres in (("15k", 15000), ("10mi", 16093.44)):
        assert template_season._race_as(None, goal, False) == {"distance_m": metres}  # pyright: ignore[reportArgumentType]


# --- through the app --------------------------------------------------------------------------


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("goal", NEW)
def test_a_plan_is_made_and_sound(runtime, on, seeded, goal, method):
    _trained(runtime)
    _thresholds(runtime)
    _settings(runtime, 18, **_custom(KM[goal], method=method))
    done = _apply(runtime)
    assert _record(runtime)["kind"] == template_season.TEMPLATE
    assert f":{goal}:" in _record(runtime)["key"]
    assert _made_by_template(runtime) == {True}
    assert [f["state"] for f in done["flags"] if f["kind"] == "template_outlook"] == []
    found = plan_checks.check(runtime.engine, runtime.settings.data_dir)
    assert found["counts"].get("error", 0) == 0, found["findings"]
    before = _plan(runtime)
    _apply(runtime)
    assert _plan(runtime) == before


def test_the_form_offers_both_by_their_race(runtime, on, seeded):
    day = MONDAY + timedelta(weeks=17, days=6)
    for n, metres in enumerate((15000, 16093.44)):
        add_race(
            runtime.engine, f"Made-up {n}", day + timedelta(weeks=n), sport="run", distance_m=metres
        )
    goals = plan_start.races_of(runtime.engine, runtime.settings.data_dir, TODAY)
    assert len(goals) == 2
    for goal in goals:
        assert goal["reason"] is None and goal["method"] == "pyramidal"
        fits = {m["id"] for m in goal["methods"] if m["reason"] is None}
        assert fits == set(METHODS)


@pytest.mark.parametrize("asked", [True, False])  # whether the form asked a template then
@pytest.mark.parametrize("weeks", [0, 3])
@pytest.mark.parametrize("km", [15, 16.1])
def test_a_plan_of_the_week_calculation_stays(runtime, on, seeded, monkeypatch, km, weeks, asked):
    """Made before this update, when these kilometres had no template: whether it has begun or
    not, a replan after the update gives the plan the week calculation would have given."""
    _trained(runtime)
    _settings(runtime, 16, **_custom(km, builder="template" if asked else ""))
    with monkeypatch.context() as before:
        before.setattr(plan_builder, "NAMED_KM", {})
        _apply(runtime)
        if asked:
            assert _record(runtime)["kind"] == "weeks" and ":custom:" in _record(runtime)["key"]
    assert _made_by_template(runtime) == {False}
    made = _plan(runtime)
    if not weeks:
        _apply(runtime)
        assert _plan(runtime) == made
    _apply(runtime, TODAY + timedelta(weeks=weeks))
    assert _made_by_template(runtime) == {False}


@pytest.mark.parametrize("weeks", [0, 3])
@pytest.mark.parametrize(("was", "now"), [(12, 15), (18, 16.1), (15, 16.1)])
def test_a_race_that_becomes_another_distance_is_another_goal(
    runtime, on, seeded, monkeypatch, was, now, weeks
):
    """As from 10 km to 15 km: the template makes the plan, begun or not."""
    _trained(runtime)
    _thresholds(runtime)
    _settings(runtime, 18, **_custom(was, builder="template"))
    with monkeypatch.context() as before:
        before.setattr(plan_builder, "NAMED_KM", {})
        _apply(runtime)
    assert _record(runtime)["kind"] == "weeks" and _made_by_template(runtime) == {False}
    _choose(runtime, custom={"run_km": now})
    _apply(runtime, TODAY + timedelta(weeks=weeks))
    assert _record(runtime)["kind"] == template_season.TEMPLATE


def test_a_plan_of_the_ai_coach_for_a_custom_distance_stays():
    """Its record does not say how many kilometres: it can be this race."""
    made = {"kind": "weeks", "by": "coach", "key": "run:custom:road:pyramidal:2027-05-02"}
    assert template_season._same_goal(made, "run:15k:road:pyramidal:2027-05-02")
    assert not template_season._same_goal(made, "run:half:road:pyramidal:2027-05-02")


@pytest.mark.parametrize(
    ("km", "en", "nl"), [(15, "15 km", "15 km"), (16.1, "10 miles", "10 Engelse mijl")]
)
def test_the_goal_note_names_the_distance(runtime, on, seeded, km, en, nl):
    _trained(runtime)
    _settings(runtime, 18, **_custom(km))
    (note,) = [f for f in _apply(runtime)["flags"] if f["kind"] == "goal_build"]
    assert f"running, {en}, road" in str(plan_texts.build(note, "en"))
    assert f"hardlopen, {nl}, weg" in str(plan_texts.build(note, "nl"))


def test_a_result_over_these_distances_gives_a_threshold():
    for metres, seconds in ((15000, 4500), (16093.44, 4860)):
        hour = race_predictions.hour_metres(seconds, metres)
        assert hour is not None and 3600 / hour * 1000 == pytest.approx(297, abs=3)


def test_the_audit_has_both(monkeypatch):
    from test_plan_audit import DEFS as defs

    monkeypatch.delenv(plan_audit.TEMPLATES, raising=False)
    before = [c.id for c in plan_audit.fast(defs)]
    monkeypatch.setenv(plan_audit.TEMPLATES, "1")
    added = [c for c in plan_audit.fast(defs) if c.id not in before]
    assert {c.method for c in added} == set(METHODS)
    assert {c.settings()["custom"]["run_km"] for c in added} == {16.1}


def test_a_template_plan_for_one_distance_is_not_one_for_the_other():
    race = date(2027, 5, 2)
    asked = {"sport": "run", "type": "road", "method": "pyramidal"}
    keys = [template_season._key({**asked, **_custom(km)}, race) for km in (12, 15, 16.1)]
    assert len(set(keys)) == 3
    for key in keys:
        made = {"kind": template_season.TEMPLATE, "key": key}
        assert [template_season._same_goal(made, k) for k in keys] == [k == key for k in keys]


# --- the goal time ----------------------------------------------------------------------------

RACE = date(2027, 5, 2)
TENTH = {"distance_m": 10000.0, "seconds": 2700, "date": "2026-12-27", "kind": "race"}


@pytest.mark.parametrize("goal", NEW)
def test_a_goal_time_is_judged(kb, goal):
    metres = next(m for key, m, _ in race_predictions.TARGETS if key == goal)
    likely = race_predictions.riegel_split(2700, 10000, metres)

    def said(share: float) -> dict[str, Any]:
        return goal_time.assess(kb, [TENTH], goal, TODAY, RACE, likely * share, 271.0)

    assert [said(x)["state"] for x in (1.2, 0.985, 0.95, 0.8)] == [
        "within_reach",
        "realistic",
        "ambitious",
        "too_far",
    ]
    assert said(0.985)["pace_from"] == "goal"
    assert said(0.8)["pace_from"] != "goal"
    assert said(0.8)["shift"] <= kb["goal_time"]["shift_max"]
    # Race pace follows the athlete: it is between that of the two distances beside it.
    paces = [
        goal_time.assess(kb, [TENTH], g, TODAY, RACE, None, 271.0)["now"]["likely"] / m
        for g, m, _ in race_predictions.TARGETS
        if g in ORDER
    ]
    assert paces == sorted(paces) and len(set(paces)) == 4


def test_the_time_of_a_race_of_nearly_that_length_is_judged_by_its_own_kilometres(kb):
    """An hour and twenty over 17 km is faster than over ten miles."""
    asks = [
        goal_time.assess(kb, [TENTH], "10mi", TODAY, RACE, 4800, 271.0, own_metres=m)
        for m in (None, 16093.44, 17000)
    ]
    assert asks[0] == asks[1]
    assert asks[2]["now"]["likely"] > asks[0]["now"]["likely"]
    assert asks[2]["shift"] > asks[0]["shift"]
    found = goal_time.paced(asks[2], 4800, "10mi", 17000)
    assert found is not None and found["asked"] == pytest.approx(4800 / 17, abs=0.1)


def test_the_goal_time_of_the_race_sets_race_pace(runtime, on, seeded, monkeypatch):
    monkeypatch.setattr(race_predictions, "evidence", lambda *a: [TENTH])
    _trained(runtime)
    _thresholds(runtime)
    day = _settings(runtime, 18, **_custom(15))
    about = {"sport": "run", "distance_m": 15000, "goal_time": "1:16:00"}
    ident = add_race(runtime.engine, "Made-up Race", day, "A", **about)
    _choose(runtime, goal={"race": ident})
    _apply(runtime)
    texts = [str(r) for r in _plan(runtime).split("}, {") if "1:16:00" in r]
    assert texts and any("5:0" in t or "5:1" in t for t in texts)


def _timed(rt, monkeypatch, goal: str | None, **settings: Any) -> None:
    monkeypatch.setattr(race_predictions, "evidence", lambda *a, **k: [TENTH])
    _trained(rt)
    _thresholds(rt)
    day = _settings(rt, 22, **settings)
    add_race(rt.engine, "Made-up Race", day, "A", sport="run", goal_time=goal)
    _choose(rt, goal={"race": f"{day.isoformat()}-made-up-race"})


def _race_paces(rt, since: date) -> set[float]:
    """What the stored workouts from a day say the goal time asks, in seconds per km."""
    stamps = [_stamp(r) for r in _rows(rt) if r["date"] >= since and "template" in r["workout"]]
    made = [s.get(template_season.MEASURED) or {} for s in stamps]
    return {m["pace"]["asked"] for m in made if m.get("pace")}


@pytest.mark.parametrize("weeks", [0, 4])
def test_other_kilometres_of_the_same_distance_give_another_race_pace(
    runtime, on, seeded, monkeypatch, weeks
):
    """16 and 17 km are both ten miles, begun or not: the same goal time is another pace."""
    _timed(runtime, monkeypatch, "1:24:00", **_custom(16))
    _apply(runtime)
    was, later = _record(runtime), MONDAY + timedelta(weeks=weeks, days=-1)
    assert was["run_km"] == 16 and was["pace"]["asked"] == pytest.approx(5040 / 16, abs=0.1)
    _choose(runtime, custom={"run_km": 17})
    _apply(runtime, later, whole=True)
    now = _record(runtime)
    assert (now["key"], now["first"], now["run_km"]) == (was["key"], was["first"], 17)
    assert now["pace"]["asked"] == pytest.approx(5040 / 17, abs=0.1)
    assert now["shift"] > was["shift"]
    assert _race_paces(runtime, later + timedelta(days=7)) == {now["pace"]["asked"]}
    for key in ("measures", "size", "sports"):  # these do not follow the kilometres
        assert now[key] == was[key]
    before = _plan(runtime)
    assert _apply(runtime, later, whole=True)["revision"] is None and _plan(runtime) == before


def test_a_record_without_kilometres_is_unchanged(runtime, on, seeded, monkeypatch):
    _timed(runtime, monkeypatch, "1:24:00", **_custom(16))
    _apply(runtime)
    with runtime.engine.begin() as conn:
        for ident, cause in conn.execute(select(revision.c.id, revision.c.cause)).all():
            made = {k: v for k, v in cause["builder"].items() if k != "run_km"}
            cause = {**cause, "builder": made}
            conn.execute(update(revision).where(revision.c.id == ident).values(cause=cause))
    was, before = _record(runtime), _plan(runtime)
    assert "run_km" not in was
    _apply(runtime, MONDAY + timedelta(weeks=4, days=-1), whole=True)
    assert _plan(runtime) == before and _record(runtime) == was


GOALS = {"5k": "0:21:30", "10k": "0:44:30", "half": "1:39:00", "marathon": "3:30:00"}


@pytest.mark.parametrize("distance", GOALS)
def test_the_record_of_another_distance_has_no_kilometres(
    runtime, on, seeded, monkeypatch, distance
):
    """And it stays as it is when the plan is looked at again."""
    _timed(runtime, monkeypatch, GOALS[distance], distance=distance, hours_max=8)
    _apply(runtime)
    was, before = _record(runtime), _plan(runtime)
    assert was["kind"] == template_season.TEMPLATE and "run_km" not in was
    _apply(runtime, MONDAY + timedelta(weeks=4, days=-1), whole=True)
    assert _record(runtime) == was and _plan(runtime) == before


# --- too little time --------------------------------------------------------------------------


@pytest.mark.parametrize("goal", NEW)
def test_too_little_time_says_what_works(runtime, on, seeded, goal):
    _settings(runtime, 7, **_custom(KM[goal]))
    _choose(runtime, starting_point={"day": str(TODAY), "run": {"longest": 20, "week": 60}})
    with pytest.raises(plan_builder.Stays) as refused:
        _apply(runtime)
    flag = refused.value.flag
    assert flag["kind"] == "template_no_time" and flag["helps"]["from"]
    said = template_season.no_time(runtime.engine, flag, "nl")
    assert said is not None and said["lacks"]


def test_who_lacks_time_for_the_half_hears_of_ten_miles(runtime, on, seeded):
    """The longest shorter distance that does work on that day."""
    _settings(runtime, 9, distance="half", hours_max=8)
    _choose(
        runtime,
        starting_point={"day": str(TODAY), "run": {"longest": 50, "week": 120, "quality": 0}},
    )
    with pytest.raises(plan_builder.Stays) as refused:
        _apply(runtime)
    helps = refused.value.flag["helps"]
    assert helps["goal"] in NEW
    shorter = (template_season.no_time(runtime.engine, refused.value.flag, "nl") or {})["shorter"]
    assert shorter["name"] in ("15 km", "10 Engelse mijl") and shorter["race"]["distance_m"] in (
        15000,
        16093.44,
    )
