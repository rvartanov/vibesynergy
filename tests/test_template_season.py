"""A plan from a plan template, behind a switch that is off (``template_season``).

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
import json
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tests_helpers import add_race

from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal import prefs
from vibesynergy.query import (
    garmin_endurance,
    limits,
    plan_builder,
    plan_goal,
    plan_guard,
    plan_model,
    plan_revision,
    plan_templates,
    race_events,
    template_season,
    thresholds,
    workout_library,
    workout_method,
    workout_model,
    workout_rerender,
)
from vibesynergy.store.schema import activity_unified, daily_unified, plan_session
from vibesynergy.store.schema import plan_revision as revision_table

TODAY = date(2027, 1, 6)  # a Wednesday
MONDAY = date(2027, 1, 11)  # the first week that is built
RUN_10K: dict[str, Any] = {"weeks": 12}
HALF: dict[str, Any] = {"weeks": 20, "distance": "half", "hours_max": 8}
FULL: dict[str, Any] = {
    "weeks": 30,
    "sport": "triathlon",
    "distance": "full",
    "method": "friel",
    "hours_max": 16,
}
CASES = {"10k": RUN_10K, "half": HALF, "full": FULL}
BUILD = {"run": garmin_endurance.build_run, "ride": garmin_endurance.build_ride}
_IDS = itertools.count(1)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(template_season.ENV, "1")


@pytest.fixture
def off(monkeypatch):
    monkeypatch.delenv(template_season.ENV, raising=False)


def _settings(rt, weeks: int = 12, *, plan: bool = True, **chosen: Any) -> date:
    """A plan and builder settings for a race on the Sunday of week ``weeks``."""
    race = MONDAY + timedelta(weeks=weeks - 1, days=6)
    if plan:
        plan_model.create_plan(
            rt.engine, name="Season", start=TODAY, end=race, reason="new season", author="athlete"
        )
    found = {
        "goal": {"new": {"name": "Made-up Race", "date": race.isoformat()}},
        "sport": "run",
        "distance": "10k",
        "type": "road",
        "method": "pyramidal",
        "hours_min": 2,
        "hours_max": 6,
        "builder": "template",
        **chosen,
    }
    prefs.save(rt.settings.data_dir, {"plan_builder": {k: v for k, v in found.items() if v != ""}})
    return race


def _apply(rt, today: date = TODAY, **more: Any) -> dict[str, Any]:
    return plan_builder.apply(
        rt.engine, rt.settings.data_dir, today, reason="built", author="athlete", **more
    )


def _answer(rt, today: date = TODAY) -> template_season.Answer:
    return template_season.answer(rt.engine, rt.settings.data_dir, today)


def _rows(rt) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        found = conn.execute(
            select(plan_session)
            .where(plan_session.c.status == "planned")
            .order_by(plan_session.c.date, plan_session.c.id)
        ).mappings()
        return [dict(r) for r in found]


def _plan(rt) -> str:
    """The planned sessions as text, to compare two states of the plan."""
    keys = ("id", "date", "sport", "name", "description", "duration_s", "workout")
    return json.dumps([{k: r[k] for k in keys} for r in _rows(rt)], default=str, sort_keys=True)


def _stamp(row: dict[str, Any]) -> dict[str, Any]:
    return row["workout"]["template"]


def _activity(rt, day: date, sport: str, minutes: float) -> None:
    now, ident = utc_now(), f"act-{next(_IDS)}"
    with rt.engine.begin() as conn:
        conn.execute(
            activity_unified.insert(),
            {
                "group_id": ident,
                "subject_id": 1,
                "start_utc": now,
                "local_date": day,
                "sport": sport,
                "name": "Training",
                "elapsed_s": minutes * 60,
                "moving_s": minutes * 60,
                "primary_source": "garmin",
                "sources": [f"garmin:{ident}"],
                "updated_at": now,
            },
        )


def _thresholds(rt) -> None:
    for sport, metric, value in (
        ("run", "threshold_pace", 300),
        ("run", "lthr", 165),
        ("bike", "ftp", 240),
        ("swim", "css", 115),
    ):
        thresholds.set_value(rt.engine, sport=sport, metric=metric, value=value, today=TODAY)


# --- the switch -----------------------------------------------------------------------------


def test_switched_off_the_builder_does_what_it_did(runtime, off):
    _settings(runtime, distance="marathon", method="", weeks=16, hours_max=8)
    asked = (runtime.engine, runtime.settings.data_dir, TODAY)
    assert not template_season.enabled()
    assert template_season.answer(*asked).reasons == (template_season.NOT_CHOSEN,)
    found = plan_builder._season(*asked)
    assert json.dumps(found, default=str) == json.dumps(
        plan_builder._season_weeks(*asked), default=str
    )
    assert template_season.RECORD not in found
    # The setting does not exist: not read, not stored, and nothing is kept with the plan.
    assert "builder" not in plan_builder.chosen_settings(runtime.settings.data_dir)
    assert "builder" not in plan_builder.settings(*asked)["settings"]
    assert plan_builder.validate({"builder": "template", "tests": False}) == {"tests": False}
    out = _apply(runtime)
    assert template_season.stored(runtime.engine, "season") is None
    assert all(template_season.MEASURED not in _stamp(r) for r in _rows(runtime))
    assert out["revision"]


def test_the_setting_is_checked_when_switched_on(on):
    assert plan_builder.validate({"builder": "template"}) == {"builder": "template"}
    with pytest.raises(ValueError, match=r"plan_builder\.builder"):
        plan_builder.validate({"builder": "another"})


# --- a whole plan from a template -----------------------------------------------------------


@pytest.mark.parametrize("case", list(CASES))
def test_a_whole_plan_is_stored_and_built_again_the_same(runtime, on, case):
    _thresholds(runtime)
    _settings(runtime, **CASES[case])
    if case == "half":  # somebody who runs already
        for week in range(1, 5):
            for day, minutes in ((1, 40), (3, 45), (6, 75)):
                _activity(runtime, MONDAY - timedelta(weeks=week, days=-day), "running", minutes)
    answer = _answer(runtime)
    assert answer.season is not None, answer.reasons
    season = answer.season
    assert season["goal"]["gaps"] == []
    assert len(season["weeks"]) == CASES[case]["weeks"]
    tried = _apply(runtime, dry_run=True)
    assert tried["faults"] == [] and not _rows(runtime)
    out = _apply(runtime)  # the guard and the goal check: it raises when one is not green
    assert out["revision"] and out["counts"]["weeks"] == CASES[case]["weeks"]
    record = template_season.stored(runtime.engine, "season")
    assert record is not None and record["kind"] == "template"
    assert record["first"] == MONDAY.isoformat() and record["weeks"] == CASES[case]["weeks"]
    rows = _rows(runtime)
    measures = set()
    for row in rows:
        parsed = workout_model.parse_intervals(plan_model.session_text(row))
        assert not parsed.unparsed, (row["name"], parsed.unparsed)
        made = _stamp(row).get(template_season.MEASURED)
        if made is None:
            assert row["sport"] == "WeightTraining"
            continue
        measures.add((made["sport"], made["measure"]))
        if made["sport"] in BUILD:  # the watch reads it
            values = {"lthr": 165.0, "threshold_pace": 300.0, "ftp": 240.0}
            built = BUILD[made["sport"]](row["name"], parsed, values)
            assert built["workoutSegments"][0]["workoutSteps"]
    # The method's own measure per sport, of those the athlete has a threshold for.
    wanted = {("run", "heart_rate")}
    if case == "full":
        wanted = {("run", "heart_rate"), ("ride", "power"), ("swim", "pace")}
    assert measures == wanted
    # Built again right away, nothing changes.
    before = _plan(runtime)
    again = workout_rerender.changes(
        runtime.engine, TODAY, TODAY, data_dir=runtime.settings.data_dir
    )
    assert again["changes"] == [] and again["not_from_a_template"] == 0
    assert again["unchanged"] == len(rows)
    assert _apply(runtime)["revision"] is None
    # A new threshold: the same blocks in the same measure.
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=171, today=TODAY)
    thresholds.set_value(runtime.engine, sport="run", metric="threshold_power", value=280)
    again = workout_rerender.changes(
        runtime.engine, TODAY, TODAY, data_dir=runtime.settings.data_dir
    )
    assert again["changes"] == [] and again["unchanged"] == len(rows)
    assert _plan(runtime) == before


def test_a_workout_is_judged_by_the_method_that_made_it(runtime, on):
    _thresholds(runtime)
    _settings(runtime, **HALF, training_days=[1, 3, 5, 6])
    for week in range(1, 5):
        for day, minutes in ((1, 40), (3, 45), (6, 75)):
            _activity(runtime, MONDAY - timedelta(weeks=week, days=-day), "running", minutes)
    _apply(runtime)
    base = workout_method.load(runtime.engine)
    rows = [r for r in _rows(runtime) if _stamp(r)["id"] == "run_tempo_blocks"]
    assert rows, "the half marathon has tempo blocks"
    stamp = _stamp(rows[0])
    assert workout_library.template(stamp["id"], base) is None  # only the template has it
    method = template_season.method_for(stamp, base, runtime.engine)
    made = workout_library.render(stamp["id"], "nl", method, **stamp["params"])
    assert made["text"] == plan_model.session_text(rows[0]) and made["name"] == rows[0]["name"]
    assert "% LTHR" in made["text"]
    # A stamp of the week calculation keeps the method it is given, the very same one.
    assert template_season.method_for({"id": "run_easy", "params": {}}, base) is base
    assert template_season.method_for(None, base) is base
    # A session with its blocks cut out is refused, judged by its own workout.
    short = {
        **rows[0],
        "workout": {**rows[0]["workout"], "steps": rows[0]["workout"]["steps"][:1]},
    }
    assert plan_guard.lack(rows[0], lambda: base) is None
    assert plan_guard.lack(short, lambda: base) is not None
    # Only on training days, and never on the day of the race.
    assert {r["date"].weekday() for r in rows} <= {1, 3, 5, 6}


def test_undo_gives_the_old_plan_back(runtime, on):
    _settings(runtime, distance="marathon", method="", weeks=16, hours_max=8, builder="")
    first = _apply(runtime)
    old = _plan(runtime)
    assert first["revision"] and template_season.stored(runtime.engine, "season") is None
    _settings(runtime, plan=False, **RUN_10K)
    out = _apply(runtime, whole=True)
    assert template_season.stored(runtime.engine, "season")["kind"] == "template"
    assert _plan(runtime) != old
    plan_revision.revert(runtime.engine, out["revision"], author="athlete", today=TODAY)
    assert _plan(runtime) == old
    assert template_season.stored(runtime.engine, "season") is None


def test_the_settings_shape_the_weeks(runtime, on):
    chosen = {"strength": False, "tests": False, "preferences": {"long_run_days": [5]}}
    _settings(runtime, **RUN_10K, training_days=[1, 3, 5], **chosen)
    shown = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    assert len(shown["weeks"]) == 12 and "current" in shown["weeks"][0]
    _apply(runtime)
    rows = _rows(runtime)
    assert {r["sport"] for r in rows} == {"Run"}  # no strength
    assert {r["date"].weekday() for r in rows} <= {1, 3, 5}
    assert not [r for r in rows if "test" in _stamp(r)["id"]]
    longs = [r for r in rows if _stamp(r)[template_season.MEASURED]["role"] == "long"]
    assert longs and {r["date"].weekday() for r in longs} == {5}
    # With strength and tests, as the method has them.
    _settings(runtime, plan=False, **RUN_10K)
    _apply(runtime, whole=True)
    assert "WeightTraining" in {r["sport"] for r in _rows(runtime)}


# --- when no template fits ------------------------------------------------------------------

UNFIT: dict[str, dict[str, Any]] = {
    template_season.NOT_CHOSEN: {"builder": ""},
    template_season.NO_RACE: {"goal": {"none": True}},
    template_season.TOO_FAR: {"weeks": 120},
    template_season.GOAL: {"distance": "marathon"},
    template_season.METHOD: {"method": "friel"},
    template_season.SPORT_METHODS: {"sport_methods": {"run": "pyramidal"}},
    template_season.ROAD_TYPE: {"type": "trail"},
    template_season.RACE_BLOCKS: {"race_blocks": {"made-up-race": "finish"}},
    template_season.MOBILITY: {"mobility": {"on": True}},
    template_season.CORE: {"core": {"on": True}},
    template_season.EQUIPMENT: {"equipment": {"off": ["bands"]}},
    template_season.RHYTHM: {"rhythm": "2:1"},
    template_season.TAPER: {"taper_weeks": 3},
    template_season.RECENT: {"recent": False},
    template_season.CALM_START: {"calm_start": True},
    template_season.HOURS: {"hours_min": 1, "hours_max": 1.5},
    template_season.NOT_ENOUGH: {"distance": "half", "weeks": 8},
}


@pytest.mark.parametrize("code", list(UNFIT))
def test_no_template_and_why(runtime, on, code):
    _settings(runtime, **{**RUN_10K, **UNFIT[code]})
    found = _answer(runtime)
    assert found.season is None and code in found.reasons
    assert set(found.reasons) <= set(template_season.REASONS)


def test_an_own_agreement_about_exercises(runtime, on):
    from vibesynergy.query.workouts import _load_catalog

    first, second = ("/".join(code) for code in sorted(_load_catalog()[0])[:2])
    swap = {"id": "made-up", "replace": first, "with": second, "from": TODAY.isoformat()}
    _settings(runtime, **RUN_10K, agreements={"swaps": [swap]})
    assert _answer(runtime).reasons == (template_season.AGREEMENTS,)


def test_a_race_of_the_athlete_in_between_or_after(runtime, on):
    race = _settings(runtime, **RUN_10K)
    assert _answer(runtime).season is not None
    add_race(runtime.engine, "Made-up Trial", race - timedelta(weeks=4), "C")
    assert template_season.RACE_BETWEEN in _answer(runtime).reasons
    add_race(runtime.engine, "Made-up Later", race + timedelta(weeks=3), "B")
    assert template_season.RACE_AFTER in _answer(runtime).reasons


def test_a_fixed_moment_or_another_event(runtime, on, monkeypatch):
    _settings(runtime, **RUN_10K)
    moment = {"date": (MONDAY + timedelta(days=15)).isoformat(), "name": "Made-up group"}
    monkeypatch.setattr(plan_builder, "event_moments", lambda *a, **k: [moment])
    assert _answer(runtime).reasons == (template_season.FIXED_MOMENTS,)
    monkeypatch.setattr(plan_builder, "event_moments", lambda *a, **k: [])
    assert _answer(runtime).season is not None
    day = MONDAY + timedelta(days=20)
    race_events.add(
        runtime.engine,
        {"kind": "camp", "name": "Made-up camp", "date": day.isoformat()},
        reason="r",
        author="t",
    )
    assert template_season.EVENTS in _answer(runtime).reasons


def test_without_a_template_the_week_calculation_builds_it(runtime, on):
    _settings(runtime, distance="marathon", method="", weeks=16, hours_max=8)
    asked = (runtime.engine, runtime.settings.data_dir, TODAY)
    found = plan_builder._season(*asked)
    record = found.pop(template_season.RECORD)
    assert record["kind"] == template_season.WEEKS and record["reasons"] == ["goal"]
    assert json.dumps(found, default=str) == json.dumps(
        plan_builder._season_weeks(*asked), default=str
    )
    _apply(runtime)
    assert template_season.stored(runtime.engine, "season")["kind"] == template_season.WEEKS
    assert all(template_season.MEASURED not in _stamp(r) for r in _rows(runtime))


# --- limits ---------------------------------------------------------------------------------


def test_a_limit_that_pauses_a_sport(runtime, on):
    _settings(runtime, **FULL)
    limits.add(
        runtime.engine,
        "no swimming for 4 weeks",
        author="portal",
        today=TODAY,
        confirm_sports=True,
    )
    active = limits.active_rows(runtime.engine)
    assert "swim" in limits.paused_sports(active, MONDAY)
    out = _apply(runtime)
    assert out["revision"]
    swims = [r["date"] for r in _rows(runtime) if r["sport"] == "Swim"]
    assert swims and not [d for d in swims if "swim" in limits.paused_sports(active, d)]
    assert min(swims) > MONDAY + timedelta(weeks=2)
    rides = [r["date"] for r in _rows(runtime) if r["sport"] == "Ride"]
    assert min(rides) < MONDAY + timedelta(weeks=1)  # the other sports go on


# --- a plan that is under way ---------------------------------------------------------------

LATER = MONDAY + timedelta(days=9)  # the Wednesday of the plan's second week


def test_a_week_that_is_not_known_is_not_a_missed_week(runtime, on):
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    before = _plan(runtime)
    # Nothing came in at all: no activity, no daily value. The plan stays as it is.
    out = _apply(runtime, LATER, whole=True)
    assert out["revision"] is None and _plan(runtime) == before
    record = template_season.stored(runtime.engine, "season")
    assert record["first"] == MONDAY.isoformat()


def test_a_week_done_as_planned_changes_nothing(runtime, on):
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    before = _plan(runtime)
    for row in _rows(runtime):
        if row["date"] < MONDAY + timedelta(days=7) and row["sport"] == "Run":
            _activity(runtime, row["date"], "running", row["duration_s"] / 60)
    assert _apply(runtime, LATER, whole=True)["revision"] is None
    assert _plan(runtime) == before


def test_a_missed_week_is_followed_from_the_plans_own_start(runtime, on):
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    planned = {r["id"]: r for r in _rows(runtime)}
    # The watch was synchronised (a daily value), and there was no run.
    with runtime.engine.begin() as conn:
        conn.execute(
            daily_unified.insert(),
            {
                "subject_id": 1,
                "date": MONDAY + timedelta(days=2),
                "metric": "steps",
                "value": 4000.0,
                "unit": "count",
                "source": "garmin",
            },
        )
    out = _apply(runtime, LATER, whole=True)
    assert out["revision"]
    now = {r["id"]: r for r in _rows(runtime)}
    third = MONDAY + timedelta(weeks=2)
    assert all(now[i] == r for i, r in planned.items() if r["date"] < third)  # not rewritten
    until = third + timedelta(weeks=3)
    was = sum(r["duration_s"] for r in planned.values() if third <= r["date"] < until)
    new = sum(r["duration_s"] for r in now.values() if third <= r["date"] < until)
    assert new < was  # it goes on from what was done
    record = template_season.stored(runtime.engine, "season")
    assert record["first"] == MONDAY.isoformat() and record["weeks"] == 12
    made = [_stamp(r).get(template_season.MEASURED) for r in now.values()]
    assert {m["measure"] for m in made if m} == {"feel"}


def test_a_plan_under_way_keeps_its_builder(runtime, on):
    race = _settings(runtime, **RUN_10K)
    _apply(runtime)
    before = _plan(runtime)
    # What a template cannot hold: the plan stays, it is not made by the week calculation.
    add_race(runtime.engine, "Made-up Trial", race - timedelta(weeks=4), "C")
    with pytest.raises(plan_builder.InputError, match="plan template"):
        _apply(runtime, LATER, whole=True)
    assert _plan(runtime) == before


def test_a_plan_of_the_week_calculation_stays_with_it(runtime, on):
    _settings(runtime, distance="marathon", method="", weeks=16, hours_max=8)
    _apply(runtime)
    with runtime.engine.begin() as conn:
        cause = conn.execute(select(revision_table.c.cause)).scalar()
    assert cause[template_season.RECORD]["key"].startswith("run:marathon")
    assert _answer(runtime, LATER).reasons == (template_season.RUNNING_PLAN,)
    # The same holds when a template would fit by now: the plan was made by the other one.
    race = _settings(runtime, plan=False, **RUN_10K)
    key = f"run:10k:road:pyramidal:{race.isoformat()}"
    record = {"kind": "weeks", "key": key, "first": MONDAY.isoformat()}
    with runtime.engine.begin() as conn:
        conn.execute(
            revision_table.update().values(cause={**cause, template_season.RECORD: record})
        )
    assert _answer(runtime, LATER).reasons == (template_season.RUNNING_PLAN,)
    assert _answer(runtime).season is not None  # before it started the choice is free


def test_the_goal_check_counts_the_bricks_of_the_template(runtime, on):
    _settings(runtime, **FULL)
    season = _answer(runtime).season
    assert season is not None
    pair = season["goal"]["pair"]
    kb = plan_templates.load(runtime.engine)
    assert pair["count_min"] == kb["goals"]["full"]["enough"]["bricks"]
    assert pair["ride_min"] == kb["goals"]["full"]["brick"]["ride_minutes"]
    _apply(runtime)
    with runtime.engine.connect() as conn:
        weeks, sessions = plan_goal._rows(conn.engine, "season", None)
    found = plan_goal._reached(weeks, sessions, season["goal"]["asks"], pair, season["race_date"])
    assert found == []
