"""A plan from a plan template, behind a switch that is off (``template_season``).

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
import json
import threading
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from tests_helpers import add_race, free_start

from vibesynergy.core import localisation
from vibesynergy.core.timeutil import utc_now
from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.model import Stream
from vibesynergy.portal import prefs
from vibesynergy.query import (
    garmin_endurance,
    kb_seeds,
    limits,
    plan_builder,
    plan_changes,
    plan_goal,
    plan_guard,
    plan_model,
    plan_proposals,
    plan_replan,
    plan_revision,
    plan_templates,
    plan_texts,
    race_events,
    standing_agreements,
    template_match,
    template_season,
    thresholds,
    triathlon_templates,
    workout_library,
    workout_method,
    workout_model,
    workout_rerender,
)
from vibesynergy.store.schema import (
    activity_unified,
    audit_log,
    calendar_item,
    daily_unified,
    dataset_state,
    plan_proposal,
    plan_session,
    plan_week,
)
from vibesynergy.store.schema import plan as plan_table
from vibesynergy.store.schema import plan_revision as revision_table

TODAY = date(2027, 1, 6)  # a Wednesday
MONDAY = date(2027, 1, 11)  # the first week that is built
RUN_10K: dict[str, Any] = {"weeks": 12}
HALF: dict[str, Any] = {"weeks": 20, "distance": "half", "hours_max": 8}
MARATHON: dict[str, Any] = {"weeks": 24, "distance": "marathon", "hours_max": 12}
FULL: dict[str, Any] = {
    "weeks": 30,
    "sport": "triathlon",
    "distance": "full",
    "method": "friel",
    "hours_max": 16,
}
THREE_DAYS: dict[str, Any] = {"training_days": [1, 3, 6]}
OLYMPIC: dict[str, Any] = {**FULL, "weeks": 16, "distance": "olympic", "hours_max": 9}
CASES = {"10k": RUN_10K, "half": HALF, "full": FULL}
# The other goals go through the app once; their seasons are swept in test_run_goals.
FIRST_PLANS = {**CASES, "5k": {"weeks": 12, "distance": "5k"}, "marathon": MARATHON}
BUILD = {"run": garmin_endurance.build_run, "ride": garmin_endurance.build_ride}
_IDS = itertools.count(1)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(template_season.ENV, "1")


@pytest.fixture
def seeded(runtime):
    """The knowledge base as shipped: the week calculation needs its methods."""
    kb_seeds.sync(runtime.engine, create_only=True)


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")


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


def _activity(
    rt,
    day: date,
    sport: str,
    minutes: float,
    at: datetime | None = None,
    metres: float | None = None,
    **recorded: Any,
) -> None:
    """``at``: when it began; ``recorded``: per column a value for every second."""
    now, ident = utc_now(), f"act-{next(_IDS)}"
    key = None
    if recorded:
        key, first = f"fit-{ident}", at or datetime.combine(day, time(8), UTC)
        seconds = len(next(iter(recorded.values())))
        times = [first + timedelta(seconds=n) for n in range(seconds)]
        rt.parquet.write_stream(Stream(key, {"t": times, **recorded}))
    with rt.engine.begin() as conn:
        conn.execute(
            activity_unified.insert(),
            {
                "group_id": ident,
                "subject_id": 1,
                "start_utc": at or free_start(rt.engine, day, sport),
                "stream_key": key,
                "local_date": day,
                "sport": sport,
                "name": "Training",
                "elapsed_s": minutes * 60,
                "moving_s": minutes * 60,
                "distance_m": metres,
                "primary_source": "garmin",
                "sources": [f"garmin:{ident}"],
                "updated_at": now,
            },
        )


def _trained(rt, *days: tuple[int, float]) -> None:
    """Four weeks of running before the plan: (weekday, minutes)."""
    for week in range(1, 5):
        for day, minutes in days or ((1, 40), (3, 45), (6, 75)):
            _activity(rt, MONDAY - timedelta(weeks=week, days=-day), "running", minutes)


def _swims_rides_and_runs(rt) -> None:
    """Four weeks of three sports before the plan."""
    for week in range(1, 5):
        for sport, day, minutes in (
            ("swimming", 0, 60),
            ("swimming", 3, 60),
            ("cycling", 1, 90),
            ("cycling", 5, 180),
            ("running", 2, 60),
            ("running", 6, 90),
        ):
            _activity(rt, MONDAY - timedelta(weeks=week, days=-day), sport, minutes)


def _run_as_planned(rt, until: date) -> None:
    for row in _rows(rt):
        if row["date"] < until and row["sport"] == "Run":
            _activity(rt, row["date"], "running", row["duration_s"] / 60)


def _synchronised(rt, first: date, until: date) -> None:
    """A daily value on every day: the watch was read, so a day without a run is known."""
    with rt.engine.begin() as conn:
        for n in range((until - first).days):
            values = {"metric": "steps", "value": 4000.0, "unit": "count", "source": "garmin"}
            conn.execute(
                daily_unified.insert(),
                {"subject_id": 1, "date": first + timedelta(days=n), **values},
            )


def _choose(rt, **chosen: Any) -> None:
    """Builder settings as they are stored, without a plan that follows; None takes one out."""
    now = {**prefs.load(rt.settings.data_dir)["plan_builder"], **chosen}
    kept = {k: v for k, v in now.items() if v is not None}
    prefs.save(rt.settings.data_dir, {"plan_builder": kept})


def _record(rt) -> dict[str, Any]:
    found = template_season.stored(rt.engine, "season")
    assert found is not None
    return found


def _notes(out: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [f for f in out["flags"] if f["kind"] == kind]


def _made_by_template(rt, since: date = MONDAY) -> set[bool]:
    rows = [r for r in _rows(rt) if r["date"] >= since and r["sport"] == "Run"]
    return {template_season.MEASURED in _stamp(r) for r in rows}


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
    with pytest.raises(ValueError) as refused:
        plan_builder.validate({"builder": "template", "tests": False})
    assert str(refused.value) == "plan_builder: unknown setting 'builder'"
    out = _apply(runtime)
    assert template_season.stored(runtime.engine, "season") is None
    assert all(template_season.MEASURED not in _stamp(r) for r in _rows(runtime))
    assert out["revision"]


def test_switched_off_lighter_weeks_mean_nothing(runtime, off, monkeypatch):
    """The yes to lighter weeks belongs to a plan from a template: any other plan is judged
    against its goal as before, and no proposal is made."""
    _settings(runtime, distance="marathon", method="", weeks=16, hours_max=8)
    judged, real = [], plan_goal.refuse

    def refuse(*args: Any, **more: Any) -> None:
        judged.append(more["whole"])
        real(*args, **more)

    monkeypatch.setattr(plan_goal, "refuse", refuse)
    plain = _apply(runtime, dry_run=True, whole=True)
    lighter = _apply(runtime, dry_run=True, whole=True, lighter=True)
    assert judged == [True, True]
    assert json.dumps(plain, default=str) == json.dumps(lighter, default=str)
    with runtime.engine.connect() as conn:
        assert not conn.execute(select(plan_proposal.c.id)).all()


@pytest.mark.parametrize("value", ["template", "weeks", "nonsense", None])
def test_switched_off_the_setting_is_unknown_as_it_was(off, value):
    """Exactly the error of before plan templates, for a change and for a removal."""
    for removals in (False, True):
        with pytest.raises(ValueError) as refused:
            plan_builder.validate({"builder": value}, removals=removals)
        assert type(refused.value) is ValueError
        assert str(refused.value) == "plan_builder: unknown setting 'builder'"


def test_switched_off_a_stored_choice_is_left_out_and_not_refused(runtime, on, monkeypatch):
    """What was stored while plan templates were on does not stand in the way of saving the
    settings once they are off: it is not read and not stored again."""
    _settings(runtime, **RUN_10K)
    data_dir = runtime.settings.data_dir
    assert prefs.load(data_dir)["plan_builder"]["builder"] == "template"
    monkeypatch.setenv(template_season.ENV, "0")
    assert "builder" not in plan_builder.chosen_settings(data_dir)
    prefs.save(data_dir, {"plan_builder": prefs.load(data_dir)["plan_builder"]})
    assert "builder" not in prefs.load(data_dir)["plan_builder"]


def test_power_on_a_run_is_only_for_a_workout_of_a_template(runtime, monkeypatch):
    """A run step in % of power got no target on the watch before plan templates; it still
    gets none, unless a plan template made the workout."""
    from types import SimpleNamespace

    from vibesynergy.query import garmin_endurance, plan_invariants, plan_model, workout_model

    thresholds.set_value(runtime.engine, sport="run", metric="threshold_power", value=280)
    text = "- 20m 80%"
    parsed = workout_model.parse_intervals(text)
    assert [st["target"]["type"] for st in parsed.steps] == ["pct_ftp"]

    def row(ident: str, of_template: bool) -> SimpleNamespace:
        return SimpleNamespace(
            id=ident,
            date=TODAY,
            name="Run",
            description=text,
            type="Run",
            external_id=ident,
            brick_part=None,
            icu_id=None,
            of_template=of_template,
        )

    rows = [row("1", False), row("2", True)]
    monkeypatch.setattr(plan_model, "delivery_rows", lambda *a, **k: rows)
    monkeypatch.setattr(garmin_endurance, "_linked_groups", lambda *a, **k: [])
    found = garmin_endurance.desired(runtime.engine, TODAY, ("run",), 7)

    def target(ident: str) -> str:
        (step,) = found[ident]["workout"]["workoutSegments"][0]["workoutSteps"]
        return step["targetType"]["workoutTargetTypeKey"]

    assert target("1") == "no.target" and target("2") == "power.zone"
    # The stamp says which it is.
    made = {"workout": {"template": {"id": "x", template_season.MEASURED: {"sport": "run"}}}}
    assert plan_model._of_template(made)
    assert not plan_model._of_template({"workout": {"template": {"id": "x"}}})
    assert not plan_model._of_template({"workout": None})
    # The plan check: such a target on a run is a fault, except in a template's workout.
    assert plan_invariants._targets(None, "run", parsed.steps, "x")
    assert not plan_invariants._targets(None, "run", parsed.steps, "x", True)


def test_the_setting_is_checked_when_switched_on(on):
    assert plan_builder.validate({"builder": "template"}) == {"builder": "template"}
    with pytest.raises(ValueError, match=r"plan_builder\.builder"):
        plan_builder.validate({"builder": "another"})


# --- where the athlete says they are ----------------------------------------------------------


def _start_of(rt, sport: str = "run") -> dict[str, Any]:
    made = _answer(rt)
    assert made.season is not None, made.reasons
    return made.season[template_season.RECORD]["sports"][sport]


def _longest_first(rt) -> int:
    """The longest session of the first week, in minutes."""
    made = _answer(rt)
    assert made.season is not None
    return round(max(s["minutes"] for s in made.season["weeks"][0]["sessions"]))


def test_an_answer_goes_before_what_was_recorded(runtime, on):
    _trained(runtime)
    _settings(runtime, **RUN_10K)
    recorded = _start_of(runtime)
    assert (recorded["longest"], recorded["week"]) == (75, 120) and "said" not in recorded
    said = {"day": TODAY.isoformat(), "run": {"longest": 50, "quality": 12}}
    _choose(runtime, starting_point=said)
    start = _start_of(runtime)
    assert (start["longest"], start["week"], start["quality"]) == (50, 120, 12)
    assert start["said"] == ["longest", "quality"]


def test_the_answers_of_somebody_without_any_data_shape_the_season(runtime, on):
    _settings(runtime, **HALF)
    careful = _longest_first(runtime)
    said = {"longest": 90, "week": 240, "quality": 20}
    _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": said})
    assert _longest_first(runtime) > careful


def test_not_known_starts_with_care_whatever_was_recorded(runtime, on):
    _settings(runtime, **HALF)
    careful = _longest_first(runtime)
    _trained(runtime)
    assert _longest_first(runtime) > careful
    unknown = {"longest": None, "week": None, "quality": None}
    _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": unknown})
    assert _longest_first(runtime) == careful


@pytest.mark.parametrize(("days", "counts"), [(0, True), (30, True), (31, False), (-1, False)])
def test_an_answer_is_about_the_last_month(runtime, on, days, counts):
    _trained(runtime)
    _settings(runtime, **RUN_10K)
    day = TODAY - timedelta(days=days)
    _choose(runtime, starting_point={"day": day.isoformat(), "run": {"longest": 50}})
    assert _start_of(runtime)["longest"] == (50 if counts else 75)


def test_each_sport_has_its_own_answers(runtime, on):
    _settings(runtime, **FULL)
    said = {"ride": {"longest": 150, "week": 240}, "swim": {"week": 90}}
    _choose(runtime, starting_point={"day": TODAY.isoformat(), **said})
    assert _start_of(runtime, "ride")["longest"] == 150
    assert _start_of(runtime, "swim")["said"] == ["week"]
    assert "said" not in _start_of(runtime, "run")


@pytest.mark.parametrize("done", [{"longest": 0, "week": 0}, {}, {"longest": None, "week": None}])
def test_hard_work_without_any_training_is_not_a_start(runtime, on, done):
    """Who does nothing in a sport starts it without hard work, whatever else was answered."""
    _settings(runtime, **FULL)
    said = {sport: {**done, "quality": 20} for sport in ("run", "ride", "swim")}
    _choose(runtime, starting_point={"day": TODAY.isoformat(), **said})
    assert not any(_start_of(runtime, sport)["quality"] for sport in said)


def test_hard_work_is_at_most_the_longest_session(runtime, on):
    _settings(runtime, **RUN_10K)
    said = {"longest": 30, "week": 90, "quality": 200}
    _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": said})
    assert _start_of(runtime)["quality"] == 30


def test_a_plan_under_way_keeps_the_start_it_had(runtime, on):
    _settings(runtime, **RUN_10K)
    _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": {"longest": 60, "week": 150}})
    _apply(runtime)
    later = MONDAY + timedelta(days=2)
    _choose(runtime, starting_point={"day": later.isoformat(), "run": {"longest": 20, "week": 40}})
    made = _answer(runtime, later)
    assert made.season is not None, made.reasons
    assert made.season[template_season.RECORD]["sports"]["run"]["longest"] == 60


@pytest.mark.parametrize(
    "value",
    [
        [],
        {"run": {"longest": 60}},
        {"day": "soon"},
        {"day": 20261001},
        {"day": "2026-10-01", "walk": {}},
        {"day": "2026-10-01", "run": 60},
        {"day": "2026-10-01", "run": {"far": 60}},
        {"day": "2026-10-01", "run": {"longest": -1}},
        {"day": "2026-10-01", "run": {"longest": True}},
        {"day": "2026-10-01", "run": {"longest": float("nan")}},
        {"day": "2026-10-01", "run": {"week": 2401}},
    ],
)
def test_the_answers_are_checked(on, value):
    with pytest.raises(ValueError) as refused:
        plan_builder.validate({"starting_point": value})
    assert "unknown setting" not in str(refused.value)


def test_the_answers_are_stored_in_minutes_and_can_be_taken_back(on):
    said = {"day": "2026-10-01", "run": {"longest": 60, "week": None}, "ride": {}}
    kept = {"day": "2026-10-01", "run": {"longest": 60.0, "week": None}}
    assert plan_builder.validate({"starting_point": said}) == {"starting_point": kept}
    assert plan_builder.validate({"starting_point": None}, removals=True) == {
        "starting_point": None
    }


def test_switched_off_the_answers_do_not_exist(runtime, on, monkeypatch):
    _settings(runtime, **RUN_10K)
    _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": {"longest": 60}})
    monkeypatch.setenv(template_season.ENV, "0")
    assert "starting_point" not in plan_builder.chosen_settings(runtime.settings.data_dir)
    with pytest.raises(ValueError, match="unknown setting 'starting_point'"):
        plan_builder.validate({"starting_point": {"day": "2026-10-01"}})


# --- a whole plan from a template -----------------------------------------------------------


@pytest.mark.parametrize("weeks", [12, 16, 20])
@pytest.mark.parametrize("distance", ["sprint", "olympic", "middle"])
def test_every_triathlon_has_a_template(runtime, on, distance, weeks):
    """The distance of the setting finds its goal, and the plan is stored whole."""
    _settings(runtime, **{**FULL, "distance": distance, "weeks": weeks, "hours_max": 14})
    _swims_rides_and_runs(runtime)
    assert _apply(runtime)["counts"]["weeks"] == weeks
    assert _made_by_template(runtime) == {True}
    made = [_stamp(r).get(template_season.MEASURED) for r in _rows(runtime)]
    assert {x["race"] for x in made if x} == {distance}
    _same_again(runtime)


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
    _settings(runtime, distance="ultra", method="", weeks=16, hours_max=8, builder="")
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
    template_season.GOAL: {"distance": "ultra"},
    template_season.METHOD: {"method": "friel"},
    template_season.SPORT_METHODS: {"sport_methods": {"run": "pyramidal"}},
    template_season.EQUIPMENT: {**FULL, "equipment": {"off": ["pool"]}},
    template_season.RECENT: {"recent": False},
    template_season.CALM_START: {"calm_start": True},
    template_season.HOURS: {"hours_min": 1, "hours_max": 1.5},
}


@pytest.mark.parametrize("code", list(UNFIT))
def test_no_template_and_why(runtime, on, code):
    _settings(runtime, **{**RUN_10K, **UNFIT[code]})
    found = _answer(runtime)
    assert found.season is None and code in found.reasons
    assert set(found.reasons) <= set(template_season.REASONS)


def _same_again(rt, today: date = TODAY) -> None:
    """A rebuild with nothing new changes nothing."""
    before = _plan(rt)
    assert _apply(rt, today, whole=True)["revision"] is None and _plan(rt) == before


def test_an_own_agreement_about_exercises_is_held(runtime, on):
    from vibesynergy.query.workouts import _load_catalog

    lines = workout_method.load(None).templates["strength_aa"]["exercises"]
    codes = {x["code"] for x in lines}
    known = sorted("/".join(code) for code in _load_catalog()[0])
    other = next(c for c in known if c.startswith("LUNGE/") and c not in codes)
    swap = {"id": "made-up", "replace": lines[0]["code"], "with": other, "from": TODAY.isoformat()}
    _settings(runtime, **RUN_10K, agreements={"swaps": [swap]})
    _apply(runtime)
    assert _made_by_template(runtime) == {True}
    held = [str(r["workout"]) for r in _rows(runtime) if _stamp(r)["id"] == "strength_aa"]
    assert held and all(other in x for x in held)
    _same_again(runtime)
    # The session says what gave way, so ending the agreement brings the old exercise back.
    stamps = [s for s in map(_stamp, _rows(runtime)) if s["id"] == "strength_aa"]
    assert all([x["by"] for x in s["agreed"]] == ["made-up"] for s in stamps)
    standing_agreements.save(runtime, {"stop": "made-up"}, TODAY)
    back = [str(r["workout"]) for r in _rows(runtime) if _stamp(r)["id"] == "strength_aa"]
    assert len(back) == len(held)
    assert all(other not in x and lines[0]["code"] in x for x in back)


def test_without_a_power_meter_the_ride_goes_by_heart_rate(runtime, on):
    _thresholds(runtime)
    thresholds.set_value(runtime.engine, sport="bike", metric="lthr", value=160, today=TODAY)
    _settings(runtime, **FULL, equipment={"off": ["power_meter", "fins"], "pool_m": 50})
    _swims_rides_and_runs(runtime)
    _apply(runtime)
    assert _record(runtime)["measures"]["ride"] == "heart_rate"
    rides = [r for r in _rows(runtime) if r["sport"] == "Ride"]
    assert rides and all(template_season.MEASURED in _stamp(r) for r in rides)
    assert not [r for r in rides if _stamp(r)["id"] == "ride_ftp_test"]
    steps = [
        step
        for r in rides
        for step, _, _ in plan_templates._pieces(
            workout_model.parse_intervals(plan_model.session_text(r)).steps
        )
    ]
    kinds = {(step.get("target") or {}).get("type") for step in steps}
    assert plan_templates.TARGET["heart_rate"] in kinds
    assert plan_templates.TARGET["power"] not in kinds
    assert [r for r in rides if (_stamp(r).get("instead_of") or {}).get("id") == "ride_ftp_test"]
    _same_again(runtime)


def test_a_period_without_a_pool_leaves_its_swims_out(runtime, on):
    first, last = MONDAY + timedelta(weeks=9), MONDAY + timedelta(weeks=9, days=6)
    away = [{"item": "pool", "from": first.isoformat(), "to": last.isoformat()}]
    _settings(runtime, **FULL, equipment={"away": away})
    _swims_rides_and_runs(runtime)
    week = _answer(runtime).season["weeks"][9]
    assert {s["sport"] for s in week["left_out"]} == {"swim"}
    assert "swim" not in {s["sport"] for s in week["sessions"]} and week["sports"]["swim"] == 0
    _apply(runtime)
    swims = {r["date"] for r in _rows(runtime) if r["sport"] == "Swim"}
    assert swims and not [d for d in swims if first <= d <= last]
    _same_again(runtime)


def test_a_triathlon_plan_keeps_its_pool(runtime, on):
    """Without any pool one of the three sports has no training: the choice is refused, and
    everything else about the equipment is saved."""
    _settings(runtime, **FULL)
    _swims_rides_and_runs(runtime)
    _apply(runtime)
    asked = (runtime.engine, runtime.settings.data_dir, LATER)
    gone = {"subject": "settings", "settings": {"equipment": {"off": ["pool"]}}}
    with pytest.raises(plan_changes.ChangeError, match="no pool to swim in"):
        plan_changes.refuse_half(*asked, [gone])
    fins = {"subject": "settings", "settings": {"equipment": {"off": ["fins", "power_meter"]}}}
    plan_changes.refuse_half(*asked, [fins])  # it does not raise


# --- the goal time --------------------------------------------------------------------------


def _goal_race(rt, goal: str | None, **settings: Any) -> None:
    """A 10 km of 50 minutes last week, and a race with a goal time."""
    race = _settings(rt, **{**RUN_10K, **settings})
    add_race(rt.engine, "Made-up Race", race, "A", distance_m=10000.0, goal_time=goal)
    _choose(rt, goal={"race": f"{race.isoformat()}-made-up-race"})


@pytest.fixture
def tenth(monkeypatch):
    from vibesynergy.query import race_predictions

    effort = {
        "kind": "race",
        "distance_m": 10000.0,
        "seconds": 3000.0,
        "date": (TODAY - timedelta(days=7)).isoformat(),
    }
    monkeypatch.setattr(race_predictions, "evidence", lambda *a, **k: [effort])


@pytest.mark.parametrize(
    ("goal", "said", "words"),
    [
        ("0:58:00", "easy", "easy for you"),
        ("0:49:00", None, ""),
        ("0:46:30", "ambitious", "ambitious"),
        ("0:38:00", "too_far", "not realistic"),
        (None, None, ""),
    ],
)
def test_the_goal_time_is_judged_and_never_sets_a_pace_out_of_reach(
    runtime, on, tenth, goal, said, words
):
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_pace", value=300, today=TODAY
    )
    _goal_race(runtime, goal)
    out = _apply(runtime)
    notes = [f for f in _notes(out, "template_outlook") if f["state"] == "goal_time"]
    assert [f["said"] for f in notes] == ([said] if said else [])
    assert all(words in str(plan_texts.text(f, "en")) for f in notes)
    record = _record(runtime)
    if said in ("ambitious", "too_far"):  # the note and the workouts have one pace
        pace = localisation.pace(1000 / record["pace"]["pace"])
        assert f"lies around {pace}." in str(plan_texts.text(notes[0], "en"))
    assert record.get("goal_time") == (None if goal is None else _seconds(goal))
    # 10 km in 50 minutes, and 3% more after twelve weeks: about 48:30, or 291 s/km.
    found = plan_templates.targets(plan_templates.load(), "run", "pace", "10k", record["shift"])
    target = found["race"]["target"]
    assert goal is None or 300 * 200 / (target["low"] + target["high"]) >= 290
    if goal is not None:  # the workouts with race pace say which pace it is, and stay so
        rows = [r for r in _rows(runtime) if "Wedstrijdtempo" in r["name"]]
        line = dict.fromkeys((None, "easy"), "gekozen bij je doeltijd")
        assert rows
        for row in rows:
            stamp = row["workout"]["template"]
            assert line.get(said, "gekozen bij wat haalbaar is") in row["description"]
            method = template_season.method_for(stamp, workout_method.load(None), runtime.engine)
            again = workout_library.render(stamp["id"], "nl", method, **stamp["params"])
            assert line.get(said, "gekozen bij wat haalbaar is") in again["text"]
    _same_again(runtime)


def _first_line(rt, language: str = "en") -> str | None:
    """What a preview says first about the goal."""
    season = _answer(rt).season
    assert season is not None
    found = template_season.shown(season, language)
    assert found is not None
    return found["outlook"]["text"]


@pytest.mark.parametrize(
    ("goal", "words"),
    [
        ("0:38:00", ("on course to finish", "0:38:00 is not realistic", "about 0:48:00 is")),
        ("0:46:30", ("on course to finish", "ambitious", "about 0:48:00")),
        ("0:58:00", ("on course to finish", "easy for you", "0:49:00 to 0:51:00")),
    ],
)
def test_the_first_line_says_what_is_realistic_and_what_can_be_done(
    runtime, on, tenth, goal, words
):
    """A goal time out of reach never hides behind "on course for your goal"."""
    _trained(runtime)
    _goal_race(runtime, goal)
    text = _first_line(runtime) or ""
    assert all(w in text for w in words), text
    assert text.endswith("change the goal time of your race, or go on with this plan as it is.")
    assert "Je doeltijd van" in (_first_line(runtime, "nl") or "")


@pytest.mark.parametrize("goal", ["0:49:00", None])
def test_a_goal_within_reach_is_on_course(runtime, on, tenth, goal):
    _trained(runtime)
    _goal_race(runtime, goal)
    assert _first_line(runtime) is None


@pytest.mark.parametrize(
    ("chosen", "why"),
    [
        (OLYMPIC, "cannot estimate a time for this kind of race"),
        ({"type": "trail"}, "cannot estimate a time for this kind of race"),
        ({}, "too little is known about what you can do now"),
        (
            {"sport": "swim", "type": "pool", "distance": "1500m", "method": "css"},
            "(CSS) is not known",
        ),
    ],
)
def test_a_goal_time_that_is_not_judged_says_so(runtime, on, chosen, why):
    _swims_rides_and_runs(runtime)
    _goal_race(runtime, "2:30:00", **chosen)
    text = _first_line(runtime) or ""
    assert "2:30:00 was not judged" in text and why in text, text
    assert "for your goal." not in text


def test_a_swim_time_is_not_judged_by_an_old_css(runtime, on):
    """As an old run is left out of a prediction."""
    _swims_rides_and_runs(runtime)
    swim = {"sport": "swim", "type": "pool", "distance": "1500m", "method": "css"}
    _goal_race(runtime, "0:18:00", **swim)
    for age, words in ((84, "is not realistic"), (85, "too old to go by")):
        day = TODAY - timedelta(days=age)
        thresholds.set_value(
            runtime.engine, sport="swim", metric="css", value=125 + age / 10, today=day
        )
        assert words in (_first_line(runtime) or "")


@pytest.mark.parametrize(
    ("said", "goal", "likely", "now", "words"),
    [
        ("ambitious", 2890, 2906, (2800, 3000), "about 0:49:00 is likely"),
        ("too_far", 1202, 1204, (1100, 1300), "about 0:20:10 is"),
        ("easy", 2990, 2800, (2700, 2980), "about 0:45:00 to 0:49:00 now"),
        ("ambitious", 2700, 2906, (2800, 3000), "about 0:48:00 is likely"),
    ],
)
def test_a_rounded_time_stays_on_its_side_of_the_goal(said, goal, likely, now, words):
    flag = {"said": said, "goal_s": goal, "likely_s": likely, "now_s": list(now)}
    assert words in plan_texts.goal_time_first(flag, "en", None)


def test_a_swim_time_out_of_reach_is_said(runtime, on):
    _swims_rides_and_runs(runtime)
    thresholds.set_value(runtime.engine, sport="swim", metric="css", value=125, today=TODAY)
    _goal_race(runtime, "0:18:00", sport="swim", type="pool", distance="1500m", method="css")
    assert "0:18:00 is not realistic" in (_first_line(runtime) or "")
    notes = [f for f in _notes(_apply(runtime), "template_outlook") if f["state"] == "goal_time"]
    assert [f["said"] for f in notes] == ["too_far"]


def _seconds(clock: str) -> float:
    hours, minutes, seconds = (int(x) for x in clock.split(":"))
    return 3600.0 * hours + 60 * minutes + seconds


def test_race_pace_follows_a_goal_time_the_athlete_changes(runtime, on, tenth):
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_pace", value=300, today=TODAY
    )
    _goal_race(runtime, "0:52:00")
    _apply(runtime)
    slow = _record(runtime)
    with runtime.engine.begin() as conn:
        conn.execute(update(calendar_item).values(goal_time="0:49:30"))
    _apply(runtime, LATER, whole=True)
    fast = _record(runtime)
    assert slow["shift"] < fast["shift"] and fast["first"] == slow["first"]


def test_race_pace_by_pace_stays_that_of_the_goal_with_a_new_threshold(runtime, on, tenth):
    """The blocks are a share of the threshold: looked at again with another one, they still
    come out at the pace of the goal time. And no workout names a pace beside them, which would
    be wrong from the new threshold until then."""
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_pace", value=300, today=TODAY
    )
    _goal_race(runtime, "0:52:00")
    _apply(runtime)
    first = _record(runtime)
    assert first["measures"] == {"run": "pace"}
    texts = [plan_model.session_text(r) for r in _rows(runtime)]
    said = [x for x in texts if "doeltijd" in x]
    assert said and not [x for x in said if "/km" in x]
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_pace", value=290, today=TODAY
    )
    _apply(runtime, LATER, whole=True)
    again = _record(runtime)
    own = sum(plan_templates.load()["measures"]["run"]["race"]["10k"]["pace"]) / 2
    for record, threshold in ((first, 300), (again, 290)):
        assert threshold / ((own + record["shift"]) / 100) == pytest.approx(312, abs=1)
    before = _plan(runtime)
    assert _apply(runtime, LATER, whole=True)["revision"] is None and _plan(runtime) == before


@pytest.mark.parametrize("goal", ["0:52:00", "0:46:30", None])
def test_a_plan_of_before_the_goal_time_keeps_its_pace(runtime, on, tenth, goal):
    """A record that holds no goal time is of a plan whose race pace followed none: looking
    again changes nothing. When the athlete then changes the goal time, race pace follows."""
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_pace", value=300, today=TODAY
    )
    _goal_race(runtime, None)
    _apply(runtime)
    with runtime.engine.begin() as conn:  # as the version before stored it
        race = conn.execute(select(calendar_item.c.id)).scalar_one()
        conn.execute(update(calendar_item).values(goal_time=goal))
        for ident, cause in conn.execute(select(revision_table.c.id, revision_table.c.cause)):
            made = {k: v for k, v in cause["builder"].items() if k != "goal_time"}
            conn.execute(
                update(revision_table)
                .where(revision_table.c.id == ident)
                .values(cause={**cause, "builder": made})
            )
    assert "goal_time" not in _record(runtime) and _record(runtime)["shift"] == 0
    before = _plan(runtime)
    assert _apply(runtime, LATER, whole=True)["revision"] is None and _plan(runtime) == before
    other = "0:58:00" if goal == "0:52:00" else "0:52:00"
    race_events.change(
        runtime.engine, race, {"goal_time": other}, reason="made up", author="portal"
    )
    _apply(runtime, LATER, whole=True)
    record = _record(runtime)
    assert record["shift"] != 0 and record["goal_time"] == _seconds(other)


def test_another_main_race_before_the_goal(runtime, on):
    race = _settings(runtime, **RUN_10K)
    assert _answer(runtime).season is not None
    add_race(runtime.engine, "Made-up Trial", race - timedelta(weeks=4), "A")
    assert template_season.RACE_BETWEEN in _answer(runtime).reasons


def test_without_a_template_the_week_calculation_builds_it(runtime, on):
    _settings(runtime, distance="ultra", method="", weeks=16, hours_max=8)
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


@pytest.mark.parametrize("pace", [80, 100, 170])
@pytest.mark.parametrize("distance", ["1500m", "3800m"])
def test_who_swims_every_metre_keeps_the_plan_at_any_pace(runtime, on, distance, pace):
    """A swim is asked in metres. Without a threshold the plan counts on 2:00 per 100 m: who is
    faster is done sooner, and did all of it all the same."""
    said = {"day": TODAY.isoformat(), "swim": {"longest": 50, "week": 150, "quality": 10}}
    swim = {"sport": "swim", "distance": distance, "method": "css", "starting_point": said}
    _settings(runtime, **swim, type="pool", weeks=20)
    _apply(runtime)
    before = _plan(runtime)
    today = MONDAY + timedelta(weeks=9)
    for row in _rows(runtime):
        if row["date"] < today and row["sport"] == "Swim":
            metres = workout_model.total_metres(row["workout"]["steps"])
            assert metres
            _activity(runtime, row["date"], "swimming", metres * pace / 6000, metres=metres)
    verdict, season = _now(runtime, today)
    assert verdict == 2, season
    assert _apply(runtime, today, whole=True)["revision"] is None
    assert _plan(runtime) == before


@pytest.mark.parametrize("training_days", [None, [0, 1, 3, 4, 6]])
def test_a_swim_plan_keeps_to_the_pool_days(runtime, on, training_days):
    """Also when the athlete can train on more days, or on all of them."""
    said = {"day": TODAY.isoformat(), "swim": {"longest": 50, "week": 150, "quality": 10}}
    more = {"training_days": training_days} if training_days else {}
    swim = {"sport": "swim", "distance": "1500m", "method": "css", "starting_point": said}
    _settings(runtime, **swim, **more, type="pool", preferences={"swim_days": [1, 3, 6]})
    found = _answer(runtime).season
    assert found is not None
    swims = [s for w in found["weeks"] for s in w["sessions"] if s["sport"] == "swim"]
    assert {date.fromisoformat(s["date"]).weekday() for s in swims} == {1, 3, 6}


@pytest.mark.parametrize(
    ("sport", "distance", "method"), [("run", "10k", "pyramidal"), ("ride", "time_trial", "coggan")]
)
def test_a_plan_of_one_sport_keeps_to_the_day_of_the_long_session(
    runtime, on, sport, distance, method
):
    """Friday: none of the days the smallest plan of a runner comes with."""
    wished = {f"long_{sport}_days": [4]}
    _settings(runtime, sport=sport, distance=distance, method=method, preferences=wished)
    _choose(runtime, hours_max=9)
    found = _answer(runtime).season
    assert found is not None
    longs = [s for w in found["weeks"] for s in w["sessions"] if s["role"] == "long"]
    assert longs and {date.fromisoformat(s["date"]).weekday() for s in longs} == {4}


@pytest.mark.parametrize("distance", ["1500m", "3800m"])
@pytest.mark.parametrize("which", ["every swim", "the long swims"])
def test_half_the_metres_of_a_swim_is_half_of_it_in_any_time(runtime, on, which, distance):
    """In the time of the whole session, or more: what was not swum is seen."""
    said = {"day": TODAY.isoformat(), "swim": {"longest": 60, "week": 180, "quality": 15}}
    swim = {"sport": "swim", "distance": distance, "method": "css", "starting_point": said}
    _settings(runtime, **swim, type="pool", weeks=18)
    _apply(runtime)
    before = _plan(runtime)
    today = MONDAY + timedelta(weeks=14)
    for row in _rows(runtime):
        if row["date"] < today and row["sport"] == "Swim":
            ident = row["workout"]["template"]["id"]
            half = which == "every swim" or ident in ("swim_long", "swim_continuous")
            metres = workout_model.total_metres(row["workout"]["steps"]) * (0.5 if half else 1)
            _activity(runtime, row["date"], "swimming", row["duration_s"] / 60, metres=metres)
    try:
        _apply(runtime, today, whole=True)
    except plan_builder.Stays as stays:  # the goal is out of reach, and that is said
        assert stays.flag["kind"] == "template_stays"
    else:
        assert _plan(runtime) != before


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
    assert all(now[i] == r for i, r in planned.items() if r["date"] <= LATER)  # not rewritten
    running = [
        sum(r["duration_s"] for r in rows.values() if LATER < r["date"] < third)
        for rows in (planned, now)
    ]
    assert 0 < running[1] < running[0]  # the days still to come of this week are lighter too
    until = third + timedelta(weeks=1)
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
    add_race(runtime.engine, "Made-up Trial", race - timedelta(weeks=4), "A")
    with pytest.raises(plan_builder.Stays, match="another race before your main race") as said:
        _apply(runtime, LATER, whole=True)
    assert "een andere wedstrijd vóór je hoofdwedstrijd" in said.value.said("nl")
    assert _plan(runtime) == before


def test_a_plan_of_the_week_calculation_stays_with_it(runtime, on):
    _settings(runtime, distance="ultra", method="", weeks=16, hours_max=8)
    _apply(runtime)
    with runtime.engine.begin() as conn:
        cause = conn.execute(select(revision_table.c.cause)).scalar()
    assert cause[template_season.RECORD]["key"].startswith("run:ultra")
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
    # Before it started too: a replan changes no builder by itself. The athlete can.
    assert _answer(runtime).reasons == (template_season.RUNNING_PLAN,)
    asked = (runtime.engine, runtime.settings.data_dir, TODAY)
    assert template_season.answer(*asked, own=True, picked=True).season is not None


def test_a_plan_that_has_not_begun_moves_to_a_template_only_by_choice(runtime, on, seeded):
    """What stood in the way is gone: the plan of the week calculation stays what it is at a
    replan and after another setting, and moves when the template is chosen again."""
    _settings(runtime, calm_start=True, **RUN_10K)
    _apply(runtime)
    assert _record(runtime)["reasons"] == [template_season.CALM_START]
    _choose(runtime, calm_start=None)
    own = {"cause": {"kind": "settings"}}
    for more in ({}, own):
        _apply(runtime, **more)
        assert _made_by_template(runtime) == {False}
    _choose(runtime, builder=None)
    _apply(runtime, **own)
    assert _made_by_template(runtime) == {False}
    _choose(runtime, builder="template")
    _apply(runtime)
    assert _made_by_template(runtime) == {False}
    _apply(runtime, **own)  # another setting is no choice for a template
    assert _made_by_template(runtime) == {False}
    _apply(runtime, cause={**own["cause"], "items": [{"settings": ["builder"]}]})
    assert _made_by_template(runtime) == {True}


def test_a_plan_from_before_the_templates_stays_before_it_begins(runtime, on, seeded, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    monkeypatch.setenv(template_season.ENV, "1")
    _choose(runtime, builder="template", hours_max=5)
    assert template_season.stored(runtime.engine, "season") is None
    _apply(runtime)
    assert _made_by_template(runtime) == {False}
    # That is known now, and another setting later is no choice for a template.
    assert _record(runtime)["reasons"] == [template_season.RUNNING_PLAN]
    _apply(runtime, cause={"kind": "settings"})
    assert _made_by_template(runtime) == {False}


NO_TIME: dict[str, tuple[dict[str, Any], dict[str, float]]] = {
    "a marathon from nothing": (
        {"weeks": 20, "distance": "marathon", "hours_max": 12},
        {"longest": 0, "week": 0, "quality": 0},
    ),
    "a marathon in ten weeks": (
        {"weeks": 10, "distance": "marathon", "hours_max": 12},
        {"longest": 100, "week": 350, "quality": 25},
    ),
    "five kilometres in six weeks": (
        {"weeks": 6, "distance": "5k"},
        {"longest": 0, "week": 0, "quality": 0},
    ),
}


@pytest.mark.parametrize("case", list(NO_TIME))
def test_too_little_time_gives_no_plan_but_what_does_work(runtime, on, seeded, case):
    """There is a template for this goal and method: then the week calculation does not fill
    the same weeks with harder work. What is said to work, works."""
    settings, run = NO_TIME[case]
    said = {"day": TODAY.isoformat(), "run": run}
    race = _settings(runtime, plan=False, starting_point=said, **settings)
    with pytest.raises(plan_builder.Stays, match="not enough time for this goal") as refused:
        _apply(runtime, create=True)
    assert plan_model.current_plan_id(runtime.engine) is None and not _rows(runtime)
    with pytest.raises(plan_builder.Stays):
        plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    flag = refused.value.flag
    dutch = refused.value.said("nl")
    assert "Er is te weinig tijd voor dit doel" in dutch and "Wat wel kan" in dutch
    assert ("wandelen en lopen" in dutch) is (run["longest"] == 0)
    later = date.fromisoformat(flag["helps"]["from"])
    assert later > race and format_user_date(later) in dutch
    if "goal" in flag["helps"]:
        _choose(runtime, distance=flag["helps"]["goal"])
        assert _answer(runtime).season is not None
        _choose(runtime, distance=settings["distance"])
    goal = {"new": {"name": "Made-up Race", "date": later.isoformat()}}
    _choose(runtime, goal=goal)
    assert _answer(runtime).season is not None
    earlier = later - timedelta(weeks=1)
    _choose(runtime, goal={"new": {**goal["new"], "date": earlier.isoformat()}})
    with pytest.raises(plan_builder.Stays):
        _answer(runtime)


def test_the_athlete_can_choose_a_plan_that_stays_short_of_the_goal(runtime, on, seeded):
    settings, run = NO_TIME["five kilometres in six weeks"]
    said = {"day": TODAY.isoformat(), "run": run}
    race = _settings(runtime, plan=False, starting_point=said, **settings)
    asked = (runtime.engine, runtime.settings.data_dir, TODAY)
    edits = [{"subject": "settings", "settings": {"tests": False}}]
    stays = plan_changes.preview(*asked, edits)["stays"]
    key = stays["short_of_goal"]
    chosen = plan_builder.validate({"short_of_goal": key})
    _choose(runtime, **chosen)
    out = _apply(runtime, create=True)
    assert out["revision"] and _made_by_template(runtime) == {True}
    made = template_season.stored(runtime.engine, plan_model.current_plan_id(runtime.engine))
    assert made is not None and made[template_season.SHORT]
    notes = _notes(out, "template_outlook")
    assert [f["state"] for f in notes] == ["not_enough"] and "weken tot de wedstrijd" in notes[0][
        "text"
    ]
    # The choice is for this goal on this day.
    goal = {"new": {"name": "Made-up Race", "date": (race - timedelta(weeks=1)).isoformat()}}
    _choose(runtime, goal=goal, distance="10k")
    with pytest.raises(plan_builder.Stays):
        _apply(runtime)
    for wrong in ("", 5, "run:5k", "a:b:c:d:yesterday", "x" * 300):
        with pytest.raises(ValueError):
            plan_builder.validate({"short_of_goal": wrong})
    assert plan_builder.validate({"short_of_goal": None}, removals=True) == {"short_of_goal": None}


@pytest.mark.parametrize(("pace", "words"), [(480, "ongeveer 15 km"), (240, None), (None, "21 km")])
def test_a_slow_runner_hears_how_far_the_longest_run_is(runtime, on, pace, words):
    """The longest run of a marathon has a limit in time: on course, and for a slow runner much
    of the race is new. A fast one hears nothing."""
    if pace:
        thresholds.set_value(
            runtime.engine, sport="run", metric="threshold_pace", value=pace, today=TODAY
        )
    said = {"day": TODAY.isoformat(), "run": {"longest": 75, "week": 240, "quality": 20}}
    _settings(runtime, starting_point=said, **MARATHON)
    season = _answer(runtime).season
    assert season is not None and season["outlook"]["state"] == "on_course"
    texts = [n["text"] for n in season["notes"] if n.get("state") == "distance"]
    assert len(texts) == bool(words) and all(words in t for t in texts)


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


def test_a_season_with_one_long_brick_less_is_stored_and_says_so(runtime, on):
    """The judgement of the template and the check of the goal are one: what reads tight is
    stored with its note, and not refused for the brick that fell out."""
    names = {"Swim": "swimming", "Ride": "cycling", "VirtualRide": "cycling", "Run": "running"}
    _thresholds(runtime)
    _swims_rides_and_runs(runtime)
    race = _settings(runtime, **{**FULL, "weeks": 26})
    _apply(runtime)
    rows = [r for r in _rows(runtime) if r["sport"] in names]
    bricks = sorted({r["date"] for r in rows if _stamp(r)["id"] == "run_brick_race"})
    today = race - timedelta(days=13)
    assert len(bricks) >= 2 and bricks[-1] < today
    for row in rows:
        left_out = row["sport"] == "Run" and row["date"] in bricks[1:]  # the ride was done
        if row["date"] < today and not left_out:
            _activity(runtime, row["date"], names[row["sport"]], row["duration_s"] / 60)
    with runtime.engine.begin() as conn:  # as the night marks a session that was not done
        runs = plan_session.c.date.in_(bricks[1:]) & (plan_session.c.sport == "Run")
        conn.execute(plan_session.update().where(runs).values(status=plan_model.SKIPPED))
    _synchronised(runtime, MONDAY, today)
    _apply(runtime, today, whole=True)  # not refused: it is stored, or it is there already
    season = _answer(runtime, today).season
    assert season is not None
    (note,) = [n for n in season["notes"] if n.get("state") == "tight"]
    (short,) = [r for r in note["reasons"] if r["code"] == "bricks"]
    assert (short["reached"], short["wanted"]) == (1, 2)


def test_too_little_time_left_is_not_stored_in_silence(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    ill = MONDAY + timedelta(weeks=9)
    _run_as_planned(runtime, ill)
    before = _plan(runtime)
    # One week missed with ten to go: it is made again, and at worst it is tight.
    today = ill + timedelta(weeks=1)
    _synchronised(runtime, ill, today)
    one = _notes(_apply(runtime, today, dry_run=True, whole=True), "template_outlook")
    assert [f["state"] for f in one] in ([], ["tight"])
    # Two weeks missed: made again too, and the athlete reads that it is tight and why.
    later = ill + timedelta(weeks=2)
    _synchronised(runtime, today, later)
    tight = _notes(_apply(runtime, later, dry_run=True, whole=True), "template_outlook")
    assert [f["state"] for f in tight] == ["tight"]
    assert "krap" in tight[0]["text"] and "langste loop" in tight[0]["text"]
    assert [w["kind"] for w in plan_changes._warnings(tight, "en")] == ["template_outlook"]
    # Three weeks missed is too much this late: what follows grows from what was done since.
    today, later = later, ill + timedelta(weeks=3)
    _synchronised(runtime, today, later)
    with pytest.raises(plan_builder.Stays, match=r"longest run .* a later race or"):
        _apply(runtime, later, dry_run=True, whole=True)
    # Six weeks missed: nothing is stored by itself, and the athlete reads why and what waits.
    today, later = later, ill + timedelta(weeks=6)
    _synchronised(runtime, today, later)
    with pytest.raises(
        plan_builder.Stays, match=r"out of reach: longest run .* later race"
    ) as said:
        _apply(runtime, later, whole=True)
    assert "Je doel is niet meer haalbaar" in said.value.said("nl")
    assert "weken gemist" in said.value.said("nl")
    assert _plan(runtime) == before
    # A limit holds at once: then it is stored, and said.
    out = _apply(runtime, later, cause={"kind": "limit"})
    assert out["revision"]
    assert [f["state"] for f in _notes(out, "template_outlook")] == ["not_enough"]


def test_a_part_of_a_plan_keeps_the_builder_that_made_the_plan(runtime, on, seeded, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    monkeypatch.setenv(template_season.ENV, "1")
    assert template_season.stored(runtime.engine, "season") is None
    asked = (runtime.engine, runtime.settings.data_dir, LATER)
    more = {"reason": "busy", "author": "athlete"}
    _choose(runtime, builder="template", hours_max=3)
    until = LATER + timedelta(days=18)
    assert plan_replan.apply(*asked, to_day=until, **more)["revision"]
    assert _made_by_template(runtime) == {False}
    assert template_season.stored(runtime.engine, "season") is None  # it was only a part
    # As a whole it goes on with the week calculation too, and that is now known.
    _choose(runtime, hours_max=6)
    assert plan_replan.apply(*asked, **more)["revision"]
    assert _made_by_template(runtime) == {False}
    assert _record(runtime)["kind"] == "weeks"
    assert _record(runtime)["first"] == MONDAY.isoformat()


def test_a_part_of_a_template_plan_stays_with_the_template(runtime, on):
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    record = _record(runtime)
    _choose(runtime, builder=None, strength=False)
    out = _apply(runtime, LATER, until=LATER + timedelta(days=18))
    assert out["revision"] and _made_by_template(runtime) == {True}
    assert _record(runtime) == record


def test_a_template_plan_the_week_calculation_takes_over(runtime, on, seeded):
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    _choose(runtime, builder=None)
    assert _apply(runtime, LATER)["revision"]
    record = _record(runtime)
    assert record["kind"] == "weeks" and record["first"] == MONDAY.isoformat()
    # Chosen again counts when the athlete does so, not for a build that asks for nothing.
    _choose(runtime, builder="template")
    assert _answer(runtime, LATER).reasons == (template_season.RUNNING_PLAN,)
    assert _answer(runtime, LATER + timedelta(weeks=1)).reasons == (template_season.RUNNING_PLAN,)


def test_the_switch_itself_turned_off_leaves_no_stale_record(runtime, on, seeded, monkeypatch):
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    monkeypatch.setenv(template_season.ENV, "0")
    assert _apply(runtime, LATER)["revision"]
    assert _record(runtime)["kind"] == "weeks"


def test_a_limit_builds_up_calmly_whatever_else_there_is(runtime, on):
    _trained(runtime)
    race = _settings(runtime, **HALF)
    _apply(runtime)
    today = MONDAY + timedelta(weeks=12, days=2)
    _run_as_planned(runtime, today)
    add_race(runtime.engine, "Made-up Trial", race - timedelta(weeks=1), "A")
    words = "no running for 3 weeks"
    limits.add(runtime.engine, words, author="portal", today=today, confirm_sports=True)
    ident = limits.active_rows(runtime.engine)[0]["id"]

    def minutes(week: int) -> float:
        first = MONDAY + timedelta(weeks=week)
        days = [first + timedelta(days=n) for n in range(7)]
        rows = [r for r in _rows(runtime) if r["sport"] == "Run" and r["date"] in days]
        return sum(r["duration_s"] for r in rows) / 60

    full = minutes(16)
    done = plan_changes.follow(
        runtime,
        author="athlete",
        today=today,
        limits={"added": [ident], "sports": ["run"]},
        queue=False,
    )
    assert done["error"] is None and done["revision"]
    assert minutes(13) == 0 and 0 < minutes(16) < 0.7 * full
    note = _notes(done, "template_unfit")
    assert note and "een andere wedstrijd vóór je hoofdwedstrijd" in note[0]["text"]
    assert _record(runtime)["kind"] == "template"


def test_a_limit_a_template_cannot_follow_at_all(runtime, on, seeded, monkeypatch):
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    monkeypatch.setattr(plan_templates, "faults", lambda *a, **k: ["made up"])
    with pytest.raises(plan_builder.Stays, match="limits and calendar together"):
        _apply(runtime, LATER)
    out = _apply(runtime, LATER, cause={"kind": "limit"})
    assert out["revision"] and _record(runtime)["kind"] == "weeks"
    assert "without a template" in str(
        [w.get("text") for w in plan_changes._warnings(out["flags"], "en")]
    )


SETTINGS_REFUSED: dict[str, tuple[dict[str, Any], str]] = {
    "recent": ({"recent": False}, "a plan that does not build on your recent training"),
    "calm_start": ({"calm_start": True}, "a calm start"),
}


@pytest.mark.parametrize("name", list(SETTINGS_REFUSED))
def test_a_setting_the_template_cannot_hold_is_refused_before_it_is_saved(runtime, on, name):
    values, words = SETTINGS_REFUSED[name]
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    before = (_plan(runtime), plan_builder.chosen_settings(runtime.settings.data_dir))
    edits = [{"subject": "settings", "settings": values}]
    asked = (runtime.engine, runtime.settings.data_dir, LATER)
    assert words in plan_changes.preview(*asked, edits)["error"]
    with pytest.raises(plan_changes.ChangeError, match=words) as refused:
        plan_changes.commit(
            runtime,
            edits,
            author="portal",
            builder_author="athlete",
            today=LATER,
            reason="own change",
        )
    assert refused.value.code == "template_stays"
    assert "Je schema blijft zoals het is" in refused.value.values["text"]
    after = (_plan(runtime), plan_builder.chosen_settings(runtime.settings.data_dir))
    assert after == before


def test_equipment_is_saved_when_only_something_else_stands_in_the_way(runtime, on):
    race = _settings(runtime, **RUN_10K)
    _apply(runtime)
    add_race(runtime.engine, "Made-up Trial", race - timedelta(weeks=4), "A")
    edits = [{"subject": "settings", "settings": {"equipment": {"off": []}}}]
    asked = (runtime.engine, runtime.settings.data_dir, LATER)
    plan_changes.refuse_half(*asked, edits)  # it does not raise


@pytest.mark.parametrize("days", [-7, -1, 1, 7])
def test_another_date_for_the_race_keeps_the_season(runtime, on, days):
    _trained(runtime)
    race = _settings(runtime, **HALF, **THREE_DAYS)
    _apply(runtime)
    today = MONDAY + timedelta(weeks=9, days=2)
    _run_as_planned(runtime, today)
    moved = race + timedelta(days=days)
    _choose(runtime, goal={"new": {"name": "Made-up Race", "date": moved.isoformat()}})
    old, before = _record(runtime), _plan(runtime)
    out = _apply(runtime, today, whole=True)
    if days == -1:  # the same week: every session stays as it was
        assert out["revision"] is None and _plan(runtime) == before
        return
    new = _record(runtime)
    assert new["first"] == old["first"] and new["sports"] == old["sports"]
    assert new["key"].endswith(moved.isoformat())
    assert new["weeks"] == (moved - MONDAY).days // 7 + 1
    # It goes on with key sessions; a season from scratch would start with weeks of strides.
    third = MONDAY + timedelta(weeks=13)
    roles = {
        _stamp(r)[template_season.MEASURED]["role"]
        for r in _rows(runtime)
        if today < r["date"] < third and r["sport"] == "Run"
    }
    assert "key" in roles


def test_the_same_goal_after_the_race_is_a_new_season(runtime, on):
    race = _settings(runtime, **RUN_10K)
    _apply(runtime)
    today = race + timedelta(days=10)
    again = race + timedelta(weeks=16)
    _choose(runtime, goal={"new": {"name": "Made-up Again", "date": again.isoformat()}})
    found = _answer(runtime, today).season
    assert found is not None
    assert found["builder"]["first"] == found["weeks"][0]["start"]


def test_a_lower_maximum_under_way(runtime, on):
    _trained(runtime, (1, 75), (3, 75), (5, 70), (6, 100))
    _settings(runtime, **HALF)
    _apply(runtime)
    old = _record(runtime)
    assert old["size"] != "small"
    today = MONDAY + timedelta(weeks=2, days=2)
    _run_as_planned(runtime, today)
    found = _answer(runtime, today).season
    assert found is not None and found["builder"]["size"] == old["size"]
    # A smaller size fits: that is what the plan goes on with.
    _choose(runtime, hours_min=2, hours_max=6)
    out = _apply(runtime, today)
    assert out["revision"] and _notes(out, "template_hours") == []
    assert _record(runtime) == {**old, "size": "small"}
    found = _answer(runtime, today).season
    assert found is not None and max(w["hours"] for w in found["weeks"]) <= 6.25
    # No size fits: the weeks above the maximum are named, also when nothing changes.
    _choose(runtime, hours_min=1, hours_max=2)
    note = _notes(_apply(runtime, today, dry_run=True), "template_hours")
    assert note and note[0]["weeks"] and "Je maximum van 2 uur per week" in note[0]["text"]
    assert _record(runtime)["size"] == "small"


def test_in_the_race_week_the_reason_is_the_race(runtime, on):
    race = _settings(runtime, **RUN_10K)
    _apply(runtime)
    with pytest.raises(plan_builder.InputError, match="too close to build a plan"):
        _apply(runtime, race - timedelta(days=5))


def test_the_record_goes_in_with_the_revision_it_is_added_to(runtime, on, seeded, monkeypatch):
    _settings(runtime, **RUN_10K, builder="")
    into = _apply(runtime)["revision"]
    _choose(runtime, builder="template")
    hold = plan_model.hold

    def another_first(conn, plan_id, read_at=None):
        """Somebody else changes the cause just before this writer has the database."""
        monkeypatch.setattr(plan_model, "hold", hold)
        plan_revision.note_agreements(runtime.engine, into, {"after": "made up"})
        hold(conn, plan_id, read_at)

    monkeypatch.setattr(plan_model, "hold", another_first)
    _apply(runtime, into_revision=into, cause={"kind": "settings"})
    with runtime.engine.connect() as conn:
        cause = conn.execute(
            select(revision_table.c.cause).where(revision_table.c.id == into)
        ).scalar_one()
    assert cause["agreements"] == {"after": "made up"}
    assert cause[template_season.RECORD]["kind"] == "template"
    # A write that fails half-way leaves neither the sessions nor the record.
    before = _plan(runtime)
    _choose(runtime, strength=False)

    def broken(*args, **kwargs):
        raise RuntimeError("made up")

    monkeypatch.setattr(plan_revision, "_update_feed", broken)
    _choose(runtime, builder=None)
    with pytest.raises(RuntimeError, match="made up"):
        _apply(runtime, into_revision=into)
    assert _plan(runtime) == before and _record(runtime)["kind"] == "template"


def test_with_the_shipped_knowledge_base_a_goal_without_a_template_gets_a_whole_plan(
    runtime, on, seeded
):
    _thresholds(runtime)
    _trained(runtime, (1, 50), (3, 60), (5, 45), (6, 100))
    _settings(runtime, distance="ultra", weeks=18, hours_min=4, hours_max=8)
    out = _apply(runtime)  # the guard and the goal check of the week calculation
    assert out["revision"] and out["counts"]["weeks"] == 18
    record = _record(runtime)
    assert record["kind"] == "weeks" and record["reasons"] == [template_season.GOAL]
    assert _made_by_template(runtime) == {False}


@pytest.mark.parametrize(("strength", "times"), [(None, 1), (True, 2), (False, 0)])
def test_strength_without_an_answer_stays_beside_little_running(
    runtime, on, seeded, strength, times
):
    _trained(runtime, (1, 20), (3, 20), (6, 30))
    _settings(runtime, distance="5k")
    _choose(runtime, strength=strength)
    season = _answer(runtime).season
    assert season is not None
    first = season["weeks"][0]
    assert sum(s["sport"] == "strength" for s in first["sessions"]) == times


# --- a first plan ---------------------------------------------------------------------------


def test_a_season_holds_all_that_the_week_calculation_gives(runtime, on, seeded):
    _settings(runtime, **RUN_10K)
    asked = (runtime.engine, runtime.settings.data_dir, TODAY)
    made, weeks = template_season.answer(*asked).season, plan_builder._season_weeks(*asked)
    assert made is not None and set(weeks) <= set(made)
    assert made["race_name"] == weeks["race_name"] == "Made-up Race"
    assert set(weeks["goal"]) <= set(made["goal"]) and set(weeks["method"]) <= set(made["method"])

    def always(found: list[dict[str, Any]]) -> set[str]:
        return set.intersection(*(set(x) for x in found))

    # The method's own phase and split of a week belong to the week calculation alone.
    missing = always(weeks["weeks"]) - always(made["weeks"])
    assert missing <= {"method_phase", "intensity"}
    ours, theirs = ([s for w in x["weeks"] for s in w["sessions"]] for x in (made, weeks))
    assert always(theirs) <= always(ours)


@pytest.mark.parametrize("case", list(FIRST_PLANS))
def test_a_first_plan_from_a_template(runtime, on, case):
    """Shown, carried out and undone, without a plan to begin with."""
    if case in ("half", "marathon"):
        _trained(runtime)
    _settings(runtime, plan=False, **FIRST_PLANS[case])
    edits = [{"subject": "settings", "settings": {"tests": False}}]
    shown = plan_changes.preview(runtime.engine, runtime.settings.data_dir, TODAY, edits)
    assert shown["error"] is None and shown["new_plan"]
    assert shown["glance"]["weeks"] == FIRST_PLANS[case]["weeks"] and shown["glance"]["peak_hours"]
    assert plan_model.current_plan_id(runtime.engine) is None
    more = {"author": "portal", "builder_author": "athlete", "reason": "own change"}
    done = plan_changes.commit(runtime, edits, today=TODAY, **more)
    assert done["error"] is None and done["revision"]
    ident = plan_model.current_plan_id(runtime.engine)
    record = template_season.stored(runtime.engine, ident)
    assert record is not None and record["kind"] == "template"
    with runtime.engine.connect() as conn:
        assert conn.execute(select(plan_table.c.name)).scalar_one() == "Made-up Race"
    assert _rows(runtime)
    plan_revision.revert(runtime.engine, done["revision"], author="athlete", today=TODAY)
    assert _rows(runtime) == []
    assert template_season.stored(runtime.engine, ident) is None


# --- weeks that were missed -----------------------------------------------------------------


def _verdict(rt, today: date) -> int:
    """0: the plan stays as it is; 1: tight; 2: on course."""
    try:
        out = _apply(rt, today, dry_run=True, whole=True)
    except plan_builder.Stays:
        return 0
    return 1 if _notes(out, "template_outlook") else 2


@pytest.mark.parametrize("weeks", [5, 7, 9, 11])
def test_missing_more_weeks_never_gives_a_better_verdict(runtime, on, weeks):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    ill = MONDAY + timedelta(weeks=weeks)
    _run_as_planned(runtime, ill)
    found = []
    for missed in range(4):
        found.append(_verdict(runtime, ill + timedelta(weeks=missed)))
        _synchronised(runtime, ill + timedelta(weeks=missed), ill + timedelta(weeks=missed + 1))
    assert found[0] == 2 and found == sorted(found, reverse=True), found


def test_two_missed_weeks_with_twelve_to_go_are_held(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    ill = MONDAY + timedelta(weeks=6)
    _run_as_planned(runtime, ill)
    _synchronised(runtime, ill, ill + timedelta(weeks=2))
    assert _verdict(runtime, ill + timedelta(weeks=2))


def test_a_missed_first_week_is_held(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    _synchronised(runtime, MONDAY, MONDAY + timedelta(weeks=1))
    assert _verdict(runtime, MONDAY + timedelta(weeks=1))


# --- what is known of a week, and a goal that is out of reach ---------------------------------


def _gap(rt, weeks: int = 9, missed: int = 3) -> tuple[date, date]:
    """A half marathon plan done as planned for ``weeks`` weeks, and then nothing: the first
    day of that, and the Monday ``missed`` weeks later."""
    _trained(rt)
    _settings(rt, **HALF)
    _apply(rt)
    ill = MONDAY + timedelta(weeks=weeks)
    _run_as_planned(rt, ill)
    return ill, ill + timedelta(weeks=missed)


def _read_at(rt, at: date) -> None:
    """The source of activities was read with success on the morning of ``at``."""
    stamp = datetime.combine(at, time(6), UTC)
    values = {"source": "garmin", "dataset": "activities"}
    with rt.engine.begin() as conn:
        conn.execute(
            dataset_state.insert(), {**values, "last_attempt_at": stamp, "last_success_at": stamp}
        )


def _minutes_done(rt, today: date) -> list[int]:
    return [round(sum(s["did"]["minutes"] for s in week)) for week in _held(rt, today)[1]]


def _waiting(rt) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(plan_proposal).where(plan_proposal.c.status == "open"))
        return [dict(r) for r in rows.mappings()]


def test_empty_weeks_with_nothing_known_after_them_are_not_known(runtime, on):
    _ill, back = _gap(runtime)
    done = _minutes_done(runtime, back)
    assert all(done[9:12]), done  # as planned: nothing says they were missed
    assert _verdict(runtime, back) == 2


def test_a_reading_of_the_source_after_empty_weeks_says_they_were_missed(runtime, on):
    """Without daily values too: who only has a source of activities."""
    _ill, back = _gap(runtime)
    _read_at(runtime, back + timedelta(days=1))
    assert _minutes_done(runtime, back)[9:12] == [0, 0, 0]
    assert _verdict(runtime, back) < 2


def test_a_reading_says_nothing_of_the_days_after_it(runtime, on):
    ill, back = _gap(runtime)
    _read_at(runtime, ill + timedelta(days=9))  # the days of the first week were over then
    done = _minutes_done(runtime, back)
    assert done[9] == 0 and all(done[10:12]), done


def test_training_after_empty_weeks_says_they_were_missed(runtime, on):
    _ill, back = _gap(runtime)
    _activity(runtime, back + timedelta(days=1), "running", 30)
    assert _minutes_done(runtime, back + timedelta(days=2))[9:12] == [0, 0, 0]


def test_a_goal_out_of_reach_offers_the_lighter_weeks(runtime, on, monkeypatch):
    """What follows safely on what was done, and whether the goal is still within reach, are
    two questions: the athlete decides about the plan, and is not left with the old load."""
    ill, back = _gap(runtime, weeks=12, missed=6)
    _synchronised(runtime, ill, back)
    before = _plan(runtime)
    asked = [r for r in _rows(runtime) if r["sport"] == "Run" and r["date"] >= back]
    assert _apply(runtime, back, dry_run=True, cause={"kind": "limit"})["revision"] is None
    with pytest.raises(plan_builder.Stays):
        _apply(runtime, back, dry_run=True, whole=True)
    assert not _waiting(runtime)  # looking at it proposes nothing
    with pytest.raises(plan_builder.Stays, match=r"out of reach: longest run") as said:
        _apply(runtime, back, whole=True)
    assert "voorstel met lichtere weken" in said.value.said("nl")
    assert _plan(runtime) == before
    waiting = _waiting(runtime)
    assert [(p["author"], p["tool"]) for p in waiting] == [("builder", plan_proposals.REPLAN_TOOL)]
    assert waiting[0]["arguments"]["lighter"] is True
    assert "niet meer haalbaar" in waiting[0]["reason"] and "langste loop" in waiting[0]["reason"]
    assert waiting[0]["summary"]["lighter"] is True
    # Asked again, it is the same one: at most one waits.
    with pytest.raises(plan_builder.Stays):
        _apply(runtime, back, whole=True)
    assert [p["id"] for p in _waiting(runtime)] == [waiting[0]["id"]]
    # The athlete's yes stores the weeks that follow on what was done, and says what lacks.
    monkeypatch.setattr("vibesynergy.core.timeutil.today_in", lambda zone: back)
    monkeypatch.setattr(plan_proposals, "utc_now", lambda: datetime.combine(back, time(9), UTC))
    done = plan_proposals.approve(runtime, waiting[0]["id"])
    assert done["status"] == "approved" and not _waiting(runtime)
    now = [r for r in _rows(runtime) if r["sport"] == "Run" and r["date"] >= back]
    first = back + timedelta(weeks=1)

    def week(rows: list[dict[str, Any]], n: int) -> float:
        monday = first + timedelta(weeks=n)
        return sum(r["duration_s"] for r in rows if 0 <= (r["date"] - monday).days < 7) / 60

    assert week(now, 0) < 0.7 * week(asked, 0)
    assert all(week(now, n + 1) <= 1.35 * week(now, n) + 15 for n in range(3))
    with runtime.engine.connect() as conn:
        last = (
            conn.execute(select(revision_table).order_by(revision_table.c.id.desc()).limit(1))
            .mappings()
            .one()
        )
    said_now = [f for f in last["flags"] if f["kind"] == "template_outlook"]
    assert [f["state"] for f in said_now] == ["not_enough"]


def test_a_no_to_lighter_weeks_is_not_asked_again(runtime, on):
    ill, back = _gap(runtime, weeks=10, missed=6)
    _synchronised(runtime, ill, back)
    with pytest.raises(plan_builder.Stays):
        _apply(runtime, back, whole=True)
    plan_proposals.reject(runtime.engine, _waiting(runtime)[0]["id"])
    with pytest.raises(plan_builder.Stays) as said:
        _apply(runtime, back, whole=True)
    assert "Je schema blijft zoals het is" in said.value.said("nl")
    assert not _waiting(runtime)
    # Another week missed is a new cause.
    later = back + timedelta(weeks=1)
    _synchronised(runtime, back, later)
    with pytest.raises(plan_builder.Stays):
        _apply(runtime, later, whole=True)
    assert len(_waiting(runtime)) == 1


def test_an_open_replan_makes_way_for_the_lighter_weeks(runtime, on):
    ill, back = _gap(runtime, weeks=12, missed=6)
    _synchronised(runtime, ill, back)
    asked = {"tool": plan_proposals.REPLAN_TOOL, "arguments": {}, "reason": "after your illness"}
    who = {"author": "client:agent-a", "author_name": "agent-a", "role": "primary"}
    other = plan_proposals.propose(runtime.engine, **asked, **who)
    with pytest.raises(plan_builder.Stays):
        _apply(runtime, back, whole=True)
    assert [p["author"] for p in _waiting(runtime)] == ["builder"]
    assert plan_proposals.get(runtime.engine, other["id"])["status"] == "rejected"


def _decisions(rt) -> list[tuple[str, str, str, str | None]]:
    """The log of decisions about proposals: who, what, about which, and why."""
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(audit_log)
            .where(audit_log.c.action.like("plan.proposal.%"))
            .order_by(audit_log.c.id)
        ).mappings()
        return [(r["actor"], r["action"], r["target"], r["detail"].get("why")) for r in rows]


def _clock(monkeypatch, day: date) -> None:
    monkeypatch.setattr("vibesynergy.core.timeutil.today_in", lambda zone: day)
    monkeypatch.setattr(plan_proposals, "utc_now", lambda: datetime.combine(day, time(9), UTC))


def _out_of_reach(rt, weeks: int = 12, missed: int = 6) -> tuple[date, dict[str, Any]]:
    """A goal out of reach after a gap, and the proposal of lighter weeks that waits."""
    ill, back = _gap(rt, weeks=weeks, missed=missed)
    _synchronised(rt, ill, back)
    with pytest.raises(plan_builder.Stays):
        _apply(rt, back, whole=True)
    (waiting,) = _waiting(rt)
    return back, waiting


def test_a_replan_that_makes_way_is_closed_as_a_decision_and_says_why(runtime, on, monkeypatch):
    ill, back = _gap(runtime, weeks=12, missed=6)
    _synchronised(runtime, ill, back)
    who = {"author": "client:agent-a", "author_name": "agent-a", "role": "primary"}
    tool = plan_proposals.REPLAN_TOOL
    whole = plan_proposals.propose(
        runtime.engine, tool=tool, arguments={}, reason="after your illness", **who
    )
    until = (back + timedelta(days=13)).isoformat()
    part = plan_proposals.propose(
        runtime.engine, tool=tool, arguments={"to_date": until}, reason="two calm weeks", **who
    )
    # The athlete approves the replan of the whole season: it can not be carried out, and
    # what the athlete reads says that it is closed and what waits in its place.
    _clock(monkeypatch, back)
    with pytest.raises(plan_builder.Stays) as said:
        plan_proposals.approve(runtime, whole["id"])
    assert said.value.flag["closed"] == [whole["id"]]
    assert "voorstel met lichtere weken" in said.value.said("nl")
    assert "kon niet worden uitgevoerd en is gesloten" in said.value.said("nl")
    closed = plan_proposals.get(runtime.engine, whole["id"])
    (mine,) = [p for p in _waiting(runtime) if p["author"] == "builder"]
    assert closed["status"] == "rejected" and closed["result"]["replaced_by"] == mine["id"]
    assert "niet haalbaar" in closed["result"]["text"]
    target = f"plan_proposal:{whole['id']}"
    assert _decisions(runtime) == [
        ("builder", "plan.proposal.rejected", target, closed["result"]["text"])
    ]
    # A replan of a part of the season is another question: it still waits.
    assert plan_proposals.get(runtime.engine, part["id"])["status"] == "open"


def test_lighter_weeks_that_no_longer_fit_are_taken_back(runtime, on):
    back, waiting = _out_of_reach(runtime, missed=4)
    # A later race: the season can be stored again, so the proposal is of no use.
    moved = MONDAY + timedelta(weeks=29, days=6)
    _choose(runtime, goal={"new": {"name": "Made-up Race", "date": moved.isoformat()}})
    assert _apply(runtime, back, whole=True)["revision"]
    assert not _waiting(runtime)
    gone = plan_proposals.get(runtime.engine, waiting["id"])
    assert gone["status"] == "rejected" and gone["result"]["withdrawn"] is True
    assert "Ingetrokken" in gone["result"]["text"]
    assert [d[:3] for d in _decisions(runtime)] == [
        ("builder", "plan.proposal.rejected", f"plan_proposal:{waiting['id']}")
    ]
    # Taken back by the app is no answer of the athlete: when it is needed again, it is made.
    assert template_season._said_no(runtime.engine, waiting["arguments"]["for"]) is None


def test_lighter_weeks_wait_on_when_the_plan_stays_for_another_reason(runtime, on, monkeypatch):
    back, waiting = _out_of_reach(runtime, missed=4)
    add_race(runtime.engine, "Made-up B race", back + timedelta(days=20), "A")
    with pytest.raises(plan_builder.Stays) as stays:
        _apply(runtime, back, whole=True)
    assert template_season.NOT_ENOUGH not in stays.value.flag["reasons"]
    assert not stays.value.flag.get("offered")
    # Nothing changed in the plan, so the question stays: open, as it was, and no decision.
    assert _waiting(runtime) == [waiting]
    assert _decisions(runtime) == []
    # A yes to it can not be carried out now: it stays open and the error says why.
    _clock(monkeypatch, back)
    with pytest.raises(plan_builder.Stays):
        plan_proposals.approve(runtime, waiting["id"])
    assert [p["id"] for p in _waiting(runtime)] == [waiting["id"]]


def test_a_limit_takes_the_lighter_weeks_back_and_says_why(runtime, on):
    from vibesynergy.query import limits

    back, waiting = _out_of_reach(runtime, missed=4)
    limits.add(
        runtime.engine, "no running for 1 week", author="portal", today=back, confirm_sports=True
    )
    (active,) = limits.active_rows(runtime.engine)
    out = plan_changes.follow(
        runtime,
        author="athlete",
        today=back,
        limits={"added": [active["id"]], "sports": ["run"]},
        queue=False,
    )
    assert out["revision"]
    gone = plan_proposals.get(runtime.engine, waiting["id"])
    assert gone["status"] == "rejected" and gone["result"]["withdrawn"] is True
    assert gone["result"]["text"] == (
        "Ingetrokken: door een beperking is je schema opnieuw gemaakt vanuit wat je deed, "
        "dus deze lichtere weken staan er al in."
    )
    # And that is so: the plan is stored short of its goal, from what was done.
    assert _record(runtime).get(template_season.SHORT)
    assert template_season._said_no(runtime.engine, waiting["arguments"]["for"]) is None


@pytest.mark.parametrize("lapsed", [True, False])
def test_a_claim_that_lapsed_counts_as_none(runtime, on, lapsed):
    """A proposal that is being decided is left to that decision; a claim that a stopped
    process left behind is none, as for approving and rejecting."""
    back, waiting = _out_of_reach(runtime, missed=4)
    margin = timedelta(minutes=1) * (1 if lapsed else -1)
    with runtime.engine.begin() as conn:
        conn.execute(
            update(plan_proposal)
            .where(plan_proposal.c.id == waiting["id"])
            .values(decided_at=utc_now() - plan_proposals.CLAIM_LAPSES - margin)
        )
    moved = MONDAY + timedelta(weeks=29, days=6)
    _choose(runtime, goal={"new": {"name": "Made-up Race", "date": moved.isoformat()}})
    assert _apply(runtime, back, whole=True)["revision"]
    found = plan_proposals.get(runtime.engine, waiting["id"])
    assert found["status"] == ("rejected" if lapsed else "open")
    assert bool((found["result"] or {}).get("withdrawn")) is lapsed


def test_nobody_else_proposes_the_lighter_weeks(runtime, on, monkeypatch):
    """The weeks that give the goal up are the app's own offer: an agent's replan proposal
    with them is refused, and one that is there all the same is carried out without them."""
    back, waiting = _out_of_reach(runtime, missed=4)
    who = {"author": "client:agent-a", "author_name": "agent-a", "role": "primary"}
    tool = plan_proposals.REPLAN_TOOL
    with pytest.raises(ValueError, match="lighter"):
        plan_proposals.propose(
            runtime.engine, tool=tool, arguments={"lighter": True}, reason="lighter", **who
        )
    with runtime.engine.begin() as conn:
        own = conn.execute(
            plan_proposal.insert()
            .values(
                created_at=utc_now(),
                tool=tool,
                arguments={"lighter": True},
                reason="lighter",
                summary={},
                status="open",
                **who,
            )
            .returning(plan_proposal.c.id)
        ).scalar_one()
    before = _plan(runtime)
    _clock(monkeypatch, back)
    with pytest.raises(plan_builder.Stays):
        plan_proposals.approve(runtime, own)
    assert _plan(runtime) == before and not _record(runtime).get(template_season.SHORT)
    # The app's own offer is still the athlete's to take.
    assert plan_proposals.approve(runtime, waiting["id"])["status"] == "approved"
    assert _record(runtime).get(template_season.SHORT)


@pytest.mark.parametrize("case", ["another goal", "not from a template"])
def test_lighter_weeks_of_another_plan_are_refused_in_the_readers_language(
    runtime, on, monkeypatch, case
):
    from vibesynergy.i18n import Refusal, translator

    back, waiting = _out_of_reach(runtime, missed=4)
    if case == "another goal":
        other = {**waiting["arguments"], "for": "run:10k:road:pyramidal:2027-06-06"}
        with runtime.engine.begin() as conn:
            conn.execute(
                update(plan_proposal)
                .where(plan_proposal.c.id == waiting["id"])
                .values(arguments=other)
            )
    else:
        monkeypatch.setenv(template_season.ENV, "0")
    before = _plan(runtime)
    _clock(monkeypatch, back)
    with pytest.raises(Refusal) as refused:
        plan_proposals.approve(runtime, waiting["id"])
    assert "another plan" in str(refused.value)
    assert "een ander schema" in refused.value.say(translator("nl"))
    assert _plan(runtime) == before
    assert plan_proposals.get(runtime.engine, waiting["id"])["status"] == "open"


def test_lighter_weeks_that_wait_follow_what_is_done_since(runtime, on):
    back, waiting = _out_of_reach(runtime, missed=4)
    later = back + timedelta(weeks=2)
    for row in _rows(runtime):
        if back <= row["date"] < later and row["sport"] == "Run":
            _activity(runtime, row["date"], "running", 0.6 * row["duration_s"] / 60)
    _synchronised(runtime, back, later)
    with pytest.raises(plan_builder.Stays):
        _apply(runtime, later, whole=True)
    (now,) = _waiting(runtime)
    assert now["id"] == waiting["id"]  # the same one, brought up to date
    assert now["arguments"]["outlook"] != waiting["arguments"]["outlook"]
    assert not _decisions(runtime)
    # A replan of the whole season that somebody proposes meanwhile makes way at the next build.
    who = {"author": "client:agent-a", "author_name": "agent-a", "role": "primary"}
    tool = plan_proposals.REPLAN_TOOL
    other = plan_proposals.propose(runtime.engine, tool=tool, arguments={}, reason="again", **who)
    with pytest.raises(plan_builder.Stays) as said:
        _apply(runtime, later, whole=True)
    assert said.value.flag["closed"] == [other["id"]]
    assert [p["id"] for p in _waiting(runtime)] == [waiting["id"]]


def test_a_yes_makes_the_weeks_of_that_moment(runtime, on, monkeypatch):
    back, waiting = _out_of_reach(runtime, missed=4)
    # The race moved since and nothing was built: the yes gives the season as it is now.
    moved = MONDAY + timedelta(weeks=29, days=6)
    _choose(runtime, goal={"new": {"name": "Made-up Race", "date": moved.isoformat()}})
    _clock(monkeypatch, back)
    done = plan_proposals.approve(runtime, waiting["id"])
    assert done["status"] == "approved" and not _waiting(runtime)
    record = _record(runtime)
    assert record["key"].endswith(moved.isoformat()) and template_season.SHORT not in record
    assert [d[1] for d in _decisions(runtime)] == ["plan.proposal.approved"]


def test_after_a_yes_the_plan_goes_on_from_what_is_done(runtime, on, monkeypatch):
    back, waiting = _out_of_reach(runtime, weeks=9, missed=4)
    _clock(monkeypatch, back)
    plan_proposals.approve(runtime, waiting["id"])
    assert _record(runtime)[template_season.SHORT] == waiting["arguments"]["outlook"]
    # The next build needs no new yes: the goal lacks no more than the athlete knows.
    later = back + timedelta(weeks=1)
    _run_as_planned(runtime, later)
    _synchronised(runtime, back, later)
    _apply(runtime, later, whole=True)
    assert not _waiting(runtime)


def test_builds_at_the_same_moment_make_one_proposal(runtime, on):
    ill, back = _gap(runtime, weeks=12, missed=6)
    _synchronised(runtime, ill, back)
    said: list[bool] = []

    def build() -> None:
        try:
            _apply(runtime, back, whole=True)
        except plan_builder.Stays as exc:
            said.append(bool(exc.flag.get("offered")))

    threads = [threading.Thread(target=build) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert said == [True] * 4
    with runtime.engine.connect() as conn:
        assert len(conn.execute(select(plan_proposal.c.id)).all()) == 1


def test_a_shortfall_is_worse_when_it_clearly_is():
    rules = {"done_share": 0.9}
    then = [{"code": "long", "reached": 60, "wanted": 100}, {"code": "missed", "weeks": 2}]

    def now(reached: int, weeks: int = 2) -> list[dict[str, Any]]:
        return [
            {"code": "long", "reached": reached, "wanted": 100},
            {"code": "missed", "weeks": weeks},
        ]

    worse = template_season._worse
    assert not worse(rules, now(60), then) and not worse(rules, now(55), then)
    assert not worse(rules, now(70), then)
    assert worse(rules, now(53), then) and worse(rules, now(60, 3), then)
    assert not worse(rules, then, [*then, {"code": "no_key"}])


def test_a_no_does_not_lock_the_settings(runtime, on):
    back, waiting = _out_of_reach(runtime)
    asked = (runtime.engine, runtime.settings.data_dir, back)
    edits = [{"subject": "settings", "settings": {"hours_max": 9}}]
    plan_proposals.reject(runtime.engine, waiting["id"])
    before = _plan(runtime)
    # By itself the app stores nothing, and it does not ask again.
    with pytest.raises(plan_builder.Stays):
        _apply(runtime, back, whole=True)
    assert not _waiting(runtime) and _plan(runtime) == before
    # A setting the athlete changes is the athlete asking: the weeks that follow on what was
    # done, with what the goal lacks in the preview and in the notes.
    plan_changes.refuse_half(*asked, edits)
    cause = {"kind": "settings", "items": [{"kind": "settings", "settings": ["hours_max"]}]}
    seen = _apply(runtime, back, dry_run=True, cause=cause)
    assert [f["state"] for f in _notes(seen, "template_outlook")] == ["not_enough"]
    _choose(runtime, hours_max=9)
    out = _apply(runtime, back, cause=cause)
    assert out["revision"] and _plan(runtime) != before
    assert [f["state"] for f in _notes(out, "template_outlook")] == ["not_enough"]
    assert _record(runtime)[template_season.SHORT]
    assert not _waiting(runtime)


def test_a_setting_of_the_athlete_decides_while_the_proposal_waits(runtime, on):
    back, waiting = _out_of_reach(runtime)
    before = _plan(runtime)
    asked = (runtime.engine, runtime.settings.data_dir, back)
    plan_changes.refuse_half(*asked, [{"subject": "settings", "settings": {"hours_max": 9}}])
    cause = {"kind": "settings", "items": [{"kind": "settings", "settings": ["hours_max"]}]}
    seen = _apply(runtime, back, dry_run=True, cause=cause)
    assert [f["state"] for f in _notes(seen, "template_outlook")] == ["not_enough"]
    # The preview says in one sentence what saving this will store.
    (says,) = _notes(seen, "template_lighter_own")
    assert says["text"].startswith("Met deze wijziging krijgt je schema de lichtere weken")
    assert plan_texts.build({"kind": "template_lighter_own"}, "en") == (
        "With this change your plan gets the lighter weeks that follow on what you did; "
        "your goal stays out of reach."
    )
    assert [p["id"] for p in _waiting(runtime)] == [waiting["id"]]  # a look closes nothing
    _choose(runtime, hours_max=9)
    out = _apply(runtime, back, cause=cause)
    assert out["revision"] and _plan(runtime) != before
    assert [f["state"] for f in _notes(out, "template_outlook")] == ["not_enough"]
    # The proposal is closed as overtaken by that choice, with its log; it was no "no".
    closed = plan_proposals.get(runtime.engine, waiting["id"])
    assert closed["status"] == "rejected" and "zelf een instelling" in closed["result"]["text"]
    target = f"plan_proposal:{waiting['id']}"
    assert _decisions(runtime) == [
        ("builder", "plan.proposal.rejected", target, closed["result"]["text"])
    ]
    assert template_season._said_no(runtime.engine, waiting["arguments"]["for"]) is None
    # By itself the app goes on from there without asking again.
    _apply(runtime, back, whole=True)
    assert not _waiting(runtime)


def test_without_the_question_a_setting_stores_nothing_short_of_the_goal(runtime, on):
    """The first time the goal turns out to be out of reach, the athlete is asked."""
    ill, back = _gap(runtime, weeks=12, missed=6)
    _synchronised(runtime, ill, back)
    cause = {"kind": "settings", "items": [{"kind": "settings", "settings": ["hours_max"]}]}
    with pytest.raises(plan_builder.Stays):
        _apply(runtime, back, cause=cause)
    assert len(_waiting(runtime)) == 1


def test_a_recording_that_goes_on_over_midnight_is_one_training(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    today = MONDAY + timedelta(weeks=5)
    rows = [r for r in _rows(runtime) if r["sport"] == "Run" and r["date"] < today]
    # The long run on the Sunday of the week before last: it ends on the Monday of the last.
    long = max((r for r in rows if r["date"] < today - timedelta(days=7)), key=lambda r: r["date"])
    assert long["date"].weekday() == 6
    for r in rows:
        minutes = r["duration_s"] / 60
        if r is not long:
            _activity(
                runtime, r["date"], "running", minutes, datetime.combine(r["date"], time(8), UTC)
            )
            continue
        # Stopped a quarter of an hour before midnight, and on in a new recording after it.
        began = datetime.combine(r["date"], time(23, 45), UTC) - timedelta(minutes=minutes / 2)
        _activity(runtime, r["date"], "running", minutes / 2, began)
        after = datetime.combine(r["date"] + timedelta(days=1), time(0, 5), UTC)
        _activity(runtime, r["date"] + timedelta(days=1), "running", minutes / 2, after)
    week = (long["date"] - MONDAY).days // 7
    held = [s for s in _held(runtime, today)[1][week] if s["did"]["minutes"]]
    longest = max(held, key=lambda s: s["planned"]["minutes"])
    assert longest["did"]["minutes"] == pytest.approx(long["duration_s"] / 60)
    for done in _held(runtime, today)[1][week : week + 2]:
        assert all(s["planned"]["minutes"] for s in done)  # nothing was done besides the plan


def test_hard_work_in_an_easy_run_makes_its_day_hard_and_counts_for_nothing(runtime, on):
    key, runs = _week_of_key(runtime)
    easy = next(r for d, r in runs.items() if d > key["date"])
    for r in runs.values():
        minutes = r["duration_s"] / 60
        rates = [EASY] * int(r["duration_s"])
        if r["date"] == key["date"]:
            rates = _hard_run(minutes)
        elif r is easy:  # the day after the key session, and nearly all of it hard
            rates = _hard_run(minutes, before=3, after=2)
        _activity(runtime, r["date"], "running", minutes, hr=rates)
    monday = key["date"] - timedelta(days=key["date"].weekday())
    maker, was, _ = _held(runtime, monday + timedelta(days=8))
    held = {s["day"]: s for s in was[(monday - MONDAY).days // 7]}
    did = held[plan_templates.DAYS[easy["date"].weekday()]]["did"]
    rules = maker.kb["rules"]
    assert did["work"] == 0 and did[plan_templates.SHOWN] >= rules["hard_threshold_minutes"]
    assert plan_templates._demanding(rules, did)
    assert not plan_templates._hard(rules, did)  # by what the recording showed alone


def test_many_sessions_of_one_sport_are_matched_in_time(monkeypatch):
    """Every session more doubles what there is to weigh: above a number it is the most
    promising matches that go on, so a week of fourteen takes a moment and not minutes."""
    planned, day = template_match.Planned, [MONDAY + timedelta(days=n) for n in range(7)]
    plans = [planned(day[n // 2], 30 + 5 * n, 0, n % 2 == 0) for n in range(14)]
    done = [(p.day, p.minutes) for p in plans]
    weighed, real = [], template_match._promising

    def counted(sets, sessions, parts):
        weighed.append((len(sets), len(found := real(sets, sessions, parts))))
        return found

    monkeypatch.setattr(template_match, "_promising", counted)
    found = list(template_match.match(plans, done, lambda n, i: template_match.Hard()))
    assert [(n, list(parts)) for n, parts in found] == [(n, [n]) for n in range(14)]
    assert max(n for n, _ in weighed) > template_match.SETS  # there was more than is weighed
    assert max(n for _, n in weighed) == template_match.SETS


def _held(rt, today: date) -> tuple[Any, list[list[dict[str, Any]]], list[list[dict[str, Any]]]]:
    """The builder of the plan under way, the weeks behind, and those as they count."""
    kept: dict[str, Any] = {}
    mine = template_season._Maker._to_come

    def spy(self, size, athlete, done):
        kept.setdefault("maker", self)
        kept.setdefault("was", done)
        return kept.setdefault("counts", mine(self, size, athlete, done))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(template_season._Maker, "_to_come", spy)
        # As a limit asks it: there is a season then, also when it falls short of the goal.
        asked = (rt.engine, rt.settings.data_dir, today)
        assert template_season.answer(*asked, limit=True).season is not None
    return kept["maker"], kept["was"], kept["counts"]


@pytest.mark.parametrize("case", list(CASES))
@pytest.mark.parametrize("days", [0, 2, 6])
def test_the_running_week_counts_as_planned_for_who_did_all(runtime, on, case, days):
    _trained(runtime)
    _settings(runtime, **CASES[case])
    _apply(runtime)
    today = MONDAY + timedelta(weeks=6, days=days)
    sports = {"Run": "running", "Ride": "cycling", "Swim": "swimming"}
    for row in _rows(runtime):
        if row["date"] < today and row["sport"] in sports:
            _activity(runtime, row["date"], sports[row["sport"]], row["duration_s"] / 60)
    _, was, counts = _held(runtime, today)
    assert counts == was
    before = _plan(runtime)
    assert _apply(runtime, today, whole=True)["revision"] is None and _plan(runtime) == before


@pytest.mark.parametrize("case", ["half", "full"])
def test_the_running_week_counts_for_what_follows_on_the_weeks_before(runtime, on, case):
    """After three weeks with nothing the stored week is not what the athlete can do now."""
    _trained(runtime)
    _settings(runtime, **CASES[case])
    _apply(runtime)
    ill = MONDAY + timedelta(weeks=7)
    sports = {"Run": "running", "Ride": "cycling", "Swim": "swimming"}
    for row in _rows(runtime):
        if row["date"] < ill and row["sport"] in sports:
            _activity(runtime, row["date"], sports[row["sport"]], row["duration_s"] / 60)
    today = ill + timedelta(weeks=3)
    _synchronised(runtime, ill, today)
    _, was, counts = _held(runtime, today)
    gone = [s for week in was[7:10] for s in week]
    assert gone and all(s[plan_templates.MISSED] and not s["did"]["minutes"] for s in gone)
    for key in ("minutes", "work"):
        whole, held = (sum(s["did"][key] for s in w[10]) for w in (was, counts))
        assert held < 0.8 * whole


@pytest.mark.parametrize("case", ["half", "full"])
@pytest.mark.parametrize("day", [0, 3])
def test_the_running_week_of_a_return_is_stored_lighter(runtime, on, case, day):
    """The days still to come follow on what was done, as the weeks after them do; what is
    behind, today and an own edit stay, and building again changes nothing."""
    _trained(runtime)
    days = {"training_days": [1, 2, 5, 6]}  # with a run left after Thursday
    _settings(runtime, **{**(days if case == "half" else {}), **CASES[case]})
    _apply(runtime)
    ill, monday = MONDAY + timedelta(weeks=7), MONDAY + timedelta(weeks=10)
    _do(runtime, MONDAY, ill)
    _synchronised(runtime, ill, monday + timedelta(days=day))
    today, sunday = monday + timedelta(days=day), monday + timedelta(days=6)
    before = {r["id"]: r for r in _rows(runtime)}
    _apply(runtime, today, cause={"kind": "limit"})
    now = {r["id"]: r for r in _rows(runtime)}
    assert all(now[i] == r for i, r in before.items() if r["date"] <= today)

    def to_come(rows: dict[str, Any], sport: str) -> list[float]:
        found = [r for r in rows.values() if today < r["date"] <= sunday and r["sport"] == sport]
        return sorted((r["duration_s"] / 60 for r in found), reverse=True)

    totals = [sum(sum(to_come(rows, sport)) for sport in SPORTS) for rows in (before, now)]
    assert 0 < totals[1] < 0.8 * totals[0]
    for sport in SPORTS:
        was, new = to_come(before, sport), to_come(now, sport)
        assert len(new) <= len(was)
        assert all(b <= a + 1e-6 for a, b in zip(was, new, strict=False)), (sport, was, new)
    strength = [
        [r for r in rows.values() if today < r["date"] <= sunday and r["sport"] not in SPORTS]
        for rows in (before, now)
    ]
    assert strength[0] == strength[1]
    # The hours of the week are those of its sessions.
    with runtime.engine.connect() as conn:
        hours = conn.execute(select(plan_week.c.hours).where(plan_week.c.monday == monday)).scalar()
    runs = [r for r in now.values() if monday <= r["date"] <= sunday and r["sport"] == "Run"]
    assert hours["run"] == pytest.approx(sum(r["duration_s"] for r in runs) / 3600, abs=0.05)
    after = _plan(runtime)
    assert _apply(runtime, today, cause={"kind": "limit"})["revision"] is None
    assert _plan(runtime) == after


@pytest.mark.parametrize("days", [[1, 3, 6], [1, 3, 5, 6]], ids=["three", "four"])
def test_after_a_gap_the_run_of_today_leaves_one_for_the_weekend(runtime, on, days):
    """The first week back has fewer runs than the stored one. The run of today does not take
    the last place in it, not before it is done and not after."""
    _trained(runtime)
    _settings(runtime, **HALF, training_days=days)
    _apply(runtime)
    ill, monday = MONDAY + timedelta(weeks=7), MONDAY + timedelta(weeks=10)
    thursday, friday = monday + timedelta(days=3), monday + timedelta(days=4)
    _do(runtime, MONDAY, ill)
    _synchronised(runtime, ill, thursday)

    def weekend() -> list[float]:
        rows = [r for r in _rows(runtime) if friday <= r["date"] < monday + timedelta(days=7)]
        return [r["duration_s"] / 60 for r in rows if r["sport"] == "Run"]

    stored = weekend()
    _apply(runtime, thursday, cause={"kind": "limit"})
    left = weekend()
    assert left and len(left) <= len(stored) and sum(left) < 0.8 * sum(stored)
    _do(runtime, thursday, friday)
    _synchronised(runtime, thursday, friday)
    _apply(runtime, friday, cause={"kind": "limit"})
    assert weekend() == left


def test_the_running_week_stays_when_only_later_weeks_are_made_again(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    ill, monday = MONDAY + timedelta(weeks=7), MONDAY + timedelta(weeks=10)
    _do(runtime, MONDAY, ill)
    _synchronised(runtime, ill, monday)
    before, later = {r["id"]: r for r in _rows(runtime)}, monday + timedelta(weeks=2)
    _apply(runtime, monday, cause={"kind": "limit"}, from_day=later)
    now = {r["id"]: r for r in _rows(runtime)}
    assert now != before and all(now[i] == r for i, r in before.items() if r["date"] < later)


def test_an_irregular_athlete_gets_no_jump(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    today = MONDAY + timedelta(weeks=10)
    did = {}
    for row in _rows(runtime):
        week = (row["date"] - MONDAY).days // 7
        if row["date"] < today and row["sport"] == "Run" and week not in (5, 6, 7):
            share = 0.4 if week > 7 else 1.0
            _activity(runtime, row["date"], "running", share * row["duration_s"] / 60)
            did[week] = did.get(week, 0) + share * row["duration_s"] / 60
    _synchronised(runtime, MONDAY, today)
    _apply(runtime, today, cause={"kind": "limit"})
    first = today + timedelta(weeks=1)
    rows = [r for r in _rows(runtime) if r["sport"] == "Run"]
    now = sum(r["duration_s"] / 60 for r in rows if 0 <= (r["date"] - first).days < 7)
    assert 0 < now <= 1.2 * 1.2 * max(did[8], did[9]) + 45


# --- a limit in a lighter week --------------------------------------------------------------


@pytest.mark.parametrize("week", [7, 15])
def test_a_limit_in_a_lighter_week_takes_only_its_own_days(runtime, on, week):
    """A recovery week, and the last weeks before the race."""
    _trained(runtime, (1, 40), (3, 45), (5, 30), (6, 60))
    _settings(runtime, **{**HALF, "weeks": 16}, training_days=[1, 3, 5, 6])
    _apply(runtime)
    monday = MONDAY + timedelta(weeks=week)
    today = monday - timedelta(days=5)
    _run_as_planned(runtime, today)

    def runs() -> dict[date, float]:
        rows = [r for r in _rows(runtime) if r["sport"] == "Run"]
        return {r["date"]: r["duration_s"] for r in rows if 0 <= (r["date"] - monday).days < 7}

    was = runs()
    words = "no running for 1 week"
    limits.add(runtime.engine, words, author="portal", today=today, confirm_sports=True)
    active = limits.active_rows(runtime.engine)
    limit = {"added": [active[0]["id"]], "sports": ["run"]}
    done = plan_changes.follow(runtime, author="athlete", today=today, limits=limit, queue=False)
    assert done["error"] is None
    free = [d for d in was if "run" not in limits.paused_sports(active, d)]
    assert free and set(runs()) == set(free)


# --- what a key session held ----------------------------------------------------------------

HARD, EASY = 160.0, 125.0  # heart rates, with a threshold of 165


def _keys(rt) -> list[dict[str, Any]]:
    rows = [r for r in _rows(rt) if r["sport"] == "Run"]
    return [r for r in rows if _stamp(r)[template_season.MEASURED]["role"] == "key"]


def _key_done(rt, **recorded: Any) -> tuple[bool, dict[str, float]]:
    """Whether the first key session counts, run for its full time with this recording."""
    _trained(rt, (1, 50), (3, 50), (5, 40), (6, 80))
    _settings(rt, **HALF)
    _apply(rt)
    key = _keys(rt)[0]
    minutes = key["duration_s"] / 60
    values = {k: make(int(key["duration_s"])) for k, make in recorded.items()}
    _activity(rt, key["date"], "running", minutes, **values)
    week = (key["date"] - MONDAY).days // 7
    maker, was, _ = _held(rt, MONDAY + timedelta(weeks=week + 1, days=1))
    held = next(s for s in was[week] if s["role"] == "key")
    assert held["did"]["minutes"] == pytest.approx(minutes)
    rules = maker.kb["rules"]
    return plan_templates.achieved(maker.plain["run"], held, "work", rules), held["did"]


def _steady(value: float):
    return lambda seconds: [value] * seconds


def _blocks(high: float, low: float):
    """The second half hard: more than the work of any of these sessions."""
    return lambda seconds: [low] * (seconds // 2) + [high] * (seconds - seconds // 2)


RECORDINGS: dict[str, tuple[dict[str, Any], bool]] = {
    "easy": ({"hr": _steady(EASY)}, False),
    "easy with speed": ({"hr": _steady(EASY), "speed": _steady(2.5)}, False),
    "hard": ({"hr": _blocks(HARD, EASY)}, True),
    "heart rate lags or fails, the speed was there": (
        {"hr": _steady(EASY), "speed": _blocks(3.4, 2.5)},
        True,
    ),
    "speed alone says nothing": ({"speed": _steady(2.5)}, True),
    "no recording": ({}, True),
    "hardly recorded": ({"hr": lambda n: [EASY] * (n // 5)}, True),
}


@pytest.mark.parametrize("name", list(RECORDINGS))
def test_a_key_session_counts_unless_the_recording_says_it_was_easy(runtime, on, name):
    _thresholds(runtime)
    recorded, counts = RECORDINGS[name]
    found, did = _key_done(runtime, **recorded)
    assert found is counts
    assert (did["work"] > 1) is counts


def test_without_a_threshold_an_easy_key_session_is_not_judged(runtime, on):
    assert _key_done(runtime, hr=_steady(EASY))[0]


def test_easy_key_sessions_lead_to_no_harder_ones(runtime, on):
    _thresholds(runtime)
    _trained(runtime, (1, 50), (3, 50), (5, 40), (6, 80))
    _settings(runtime, **HALF)
    _apply(runtime)
    keys = _keys(runtime)
    done = {k["date"] for k in keys[:3]}
    today = keys[2]["date"] + timedelta(days=7 - keys[2]["date"].weekday())
    for row in _rows(runtime):
        if row["date"] < today and row["sport"] == "Run":
            easy = {"hr": [EASY] * int(row["duration_s"])} if row["date"] in done else {}
            _activity(runtime, row["date"], "running", row["duration_s"] / 60, **easy)
    _apply(runtime, today, whole=True)

    def work(row: dict[str, Any]) -> float:
        return _stamp(row)["params"]["reps"] * _stamp(row)["params"]["work_min"]

    monday = today + timedelta(weeks=1)
    after = next(k for k in _keys(runtime) if k["date"] >= monday)
    planned = next(k for k in keys if k["date"] >= monday)
    assert work(after) <= work(keys[0]) < work(planned)


def _warned(rt, value: float) -> list[dict[str, Any]]:
    """The threshold note of the preview after three key sessions at this heart rate."""
    keys = _keys(rt)
    done = {k["date"] for k in keys[:3]}
    today = keys[2]["date"] + timedelta(days=7 - keys[2]["date"].weekday())
    for row in _rows(rt):
        if row["date"] < today and row["sport"] == "Run":
            hr = {"hr": [value] * int(row["duration_s"])} if row["date"] in done else {}
            _activity(rt, row["date"], "running", row["duration_s"] / 60, **hr)
    return _notes(_apply(rt, today, dry_run=True, whole=True), "template_threshold")


@pytest.mark.parametrize(
    ("known", "value", "warns"), [(True, EASY, True), (True, HARD, False), (False, EASY, False)]
)
def test_a_threshold_that_looks_too_high_is_said_and_blocks_nothing(
    runtime, on, known, value, warns
):
    """Key sessions done in full that count as easy: the preview says to check the threshold."""
    if known:
        _thresholds(runtime)
    _trained(runtime, (1, 50), (3, 50), (5, 40), (6, 80))
    _settings(runtime, **HALF)
    assert _notes(_apply(runtime), "template_threshold") == []
    found = _warned(runtime, value)
    assert bool(found) is warns
    if warns:
        (note,) = found
        assert note["sports"] == ["run"]
        assert "Check your threshold (running)" in str(plan_texts.text(note, "en"))
        (shown,) = plan_changes._warnings([note], "nl")
        assert "Controleer je drempel (hardlopen)" in shown["text"]


def _week_of_key(rt) -> tuple[dict[str, Any], dict[date, dict[str, Any]]]:
    """The first key session of a plan, and the runs of its week by day."""
    _thresholds(rt)
    _trained(rt, (1, 50), (3, 50), (5, 40), (6, 80))
    _settings(rt, **HALF)
    _apply(rt)
    key = _keys(rt)[0]
    monday = key["date"] - timedelta(days=key["date"].weekday())
    runs = [r for r in _rows(rt) if r["sport"] == "Run"]
    return key, {r["date"]: r for r in runs if 0 <= (r["date"] - monday).days < 7}


def _hard_run(minutes: float, before: float = 15, after: float = 10) -> list[float]:
    """The heart rate of a warm-up, a hard part and a cool-down."""
    middle = minutes - before - after
    parts = ((EASY, before), (HARD, middle), (EASY, after))
    return [rate for rate, long in parts for _ in range(int(long * 60))]


DONE_AS = ["as planned", "changed places", "in three parts", "after an easy run", "another day"]


@pytest.mark.parametrize("how", DONE_AS)
def test_a_key_session_is_found_however_it_was_recorded(runtime, on, how):
    key, runs = _week_of_key(runtime)
    day, minutes = key["date"], key["duration_s"] / 60
    other = next(d for d in runs if d > day)  # the easy run after it
    on_day = {
        "changed places": other,
        "another day": next(
            d for d in (day + timedelta(days=n) for n in range(1, 6)) if d not in runs
        ),
    }.get(how, day)

    def run(on: date, hour: int, rates: list[float], minute: int = 0) -> None:
        at = datetime.combine(on, time(hour, minute), UTC)
        _activity(runtime, on, "running", len(rates) / 60, at, hr=rates)

    for d, row in runs.items():
        if d != day:
            to = day if how == "changed places" and d == other else d
            run(to, 8, [EASY] * int(row["duration_s"]))
    rates = _hard_run(minutes)
    if how == "in three parts":
        cool = len(rates) - 600
        run(day, 8, rates[:900])
        run(day, 8, rates[900:cool], 16)
        run(day, 9, rates[cool:])
    else:
        run(on_day, 18, rates)
    if how == "after an easy run":
        run(day, 7, [EASY] * 1200)
    week = (day - MONDAY).days // 7
    maker, was, _ = _held(runtime, MONDAY + timedelta(weeks=week + 1, days=1))
    held = next(s for s in was[week] if s["role"] == "key")
    rules, asked = maker.kb["rules"], held["planned"]["work"]
    assert held["day"] == plan_templates.DAYS[on_day.weekday()]
    assert held["did"]["minutes"] == pytest.approx(minutes)
    assert held["did"]["work"] == pytest.approx(asked, rel=0.05)
    assert plan_templates.achieved(maker.plain["run"], held, "work", rules)
    # Every easy session is done too, and nothing else is hard: the 48 hours count from here.
    easy = [s for s in was[week] if s["role"] != "key"]
    assert not any(s["did"]["work"] for s in easy)
    assert len(easy) == len(runs) - 1 + (how == "after an easy run")


@pytest.mark.parametrize("how", ["as planned", "changed places", "in parts"])
def test_the_same_training_leaves_the_plan_as_it_was(runtime, on, how):
    """Every week the key session and the easy run after it change places, or every key
    session is recorded in parts."""
    _week_of_key(runtime)
    rows = [r for r in _rows(runtime) if r["sport"] == "Run"]
    today = MONDAY + timedelta(weeks=9)
    behind = {r["date"]: r for r in rows if r["date"] < today}
    keys = {r["date"] for r in _keys(runtime)}
    next_day = timedelta(days=1)
    for day, row in behind.items():
        to = day
        if how == "changed places" and day in keys and day + next_day in behind:
            to = day + next_day
        elif how == "changed places" and day - next_day in keys:
            to = day - next_day
        minutes = row["duration_s"] / 60
        rates = _hard_run(minutes) if day in keys else [EASY] * int(row["duration_s"])
        parts = [rates[:900], rates[900:]] if how == "in parts" and day in keys else [rates]
        for n, part in enumerate(parts):
            # The watch was stopped and started again ten minutes later.
            at = datetime.combine(to, time(8), UTC) + timedelta(minutes=25 * n)
            _activity(runtime, to, "running", len(part) / 60, at, hr=part)

    def to_come() -> list[tuple[Any, ...]]:
        found = [r for r in _rows(runtime) if r["date"] >= today]
        return [(r["date"], _stamp(r)["id"], _stamp(r)["params"]) for r in found]

    before = to_come()
    _apply(runtime, today - timedelta(days=1), whole=True)
    assert to_come() == before


def test_what_was_done_goes_with_the_session_it_fits():
    monday = MONDAY
    day = [monday + timedelta(days=n) for n in range(7)]
    planned = template_match.Planned
    plans = [planned(day[1], 60, 24, True), planned(day[2], 45, 0, False)]

    def matched(done, hard=None):
        def seen(_, part):
            if hard is None:
                return template_match.Hard(unknown=done[part][1])
            return template_match.Hard(hard[part], hard[part])

        found = template_match.match(plans, done, seen, template_season.FOLLOWS_S)
        return [(n, list(parts)) for n, parts in found]

    # Without a recording the day and the length say it.
    assert matched([(day[1], 58), (day[2], 45)]) == [(0, [0]), (1, [1])]
    assert matched([(day[2], 45)]) == [(1, [0])]
    assert matched([(day[1], 50), (day[2], 55)]) == [(0, [0]), (1, [1])]
    # With one the hard work does.
    assert matched([(day[1], 45), (day[2], 45)], [0, 24]) == [(1, [0]), (0, [1])]
    assert matched([(day[1], 60), (day[2], 45)], [0, 0]) == [(0, [0]), (1, [1])]
    # Parts of one training, each begun soon after the one before, count together.
    spans, at = [], 0
    for on, minutes in ((1, 20), (1, 15), (1, 35), (1, 10), (2, 45)):
        spans.append((day[on], minutes, at, at + 60 * minutes))
        at += 60 * minutes + 300
    assert matched(spans, [0, 0, 24, 0, 0]) == [(None, [0]), (0, [1, 2, 3]), (1, [4])]


def test_two_trainings_hours_apart_are_no_long_one():
    """Two runs on one day are one session only when the second began soon after the first
    ended, a watch that was stopped and started again. Hours apart they are two, and without
    times nobody can say they were one."""
    day, hour = MONDAY + timedelta(days=6), 3600
    plans = [template_match.Planned(day, 90, 0, True)]

    def matched(done, follows=template_season.FOLLOWS_S):
        seen = lambda _, part: template_match.Hard(unknown=done[part][1])  # noqa: E731
        found = template_match.match(plans, done, seen, follows)
        return sorted((n is not None, list(parts)) for n, parts in found)

    morning = (day, 45, 8 * hour, 8 * hour + 45 * 60)
    apart = [morning, (day, 45, 17 * hour, 17 * hour + 45 * 60)]
    assert matched(apart) == [(False, [1]), (True, [0])] or matched(apart) == [
        (False, [0]),
        (True, [1]),
    ]
    again = [morning, (day, 45, morning[3] + 600, morning[3] + 600 + 45 * 60)]
    assert matched(again) == [(True, [0, 1])]
    assert len(matched([(day, 45), (day, 45)])) == 2  # no times: not joined
    assert len(matched([(day, 45, None, None), (day, 45, None, None)])) == 2


def _made(rt, case: dict[str, Any], sport: str, template: str):
    """The builder of a plan under way, and one of its sessions with what it holds."""
    _thresholds(rt)
    _trained(rt, (1, 50), (3, 50), (5, 40), (6, 80))
    _settings(rt, **case)
    _apply(rt)
    maker, _, _ = _held(rt, MONDAY + timedelta(weeks=3, days=1))
    params = {"reps": 3, "work_min": 10}
    session = {"sport": sport, "role": "key", "template": template, "params": params}
    return maker, session, plan_templates._session(maker.plain[sport], session, maker.css)


def _work_done(rt, maker, session, planned, **recorded: list[Any]) -> float:
    """The part of the hard work of ``session`` that this recording shows."""
    seconds, key = len(next(iter(recorded.values()))), f"fit-ride-{next(_IDS)}"
    first = datetime.combine(MONDAY + timedelta(weeks=1), time(8), UTC)
    times = [first + timedelta(seconds=n) for n in range(seconds)]
    rt.parquet.write_stream(Stream(key, {"t": times, **recorded}))
    act = template_season._Act(first.date(), seconds / 60, session["sport"], first.timestamp(), key)
    did = template_season._share(planned, act.minutes)
    return maker._really(did, planned["work"], maker._hard(session, act))["work"] / planned["work"]


def test_coasting_is_recorded_and_not_hard(runtime, on):
    thresholds.set_value(runtime.engine, sport="bike", metric="lthr", value=158, today=TODAY)
    maker, session, planned = _made(runtime, FULL, "ride", "ride_sweetspot")
    n = int(planned["minutes"] * 60)
    held = maker.kb["rules"]["stimulus_share"]

    def share(**recorded: list[Any]) -> float:
        return _work_done(runtime, maker, session, planned, **recorded)

    for coasting in (10, 30, 50):
        power = [0.0 if i % 100 < coasting else 150.0 for i in range(n)]
        assert share(power=power) < 0.01
        assert share(power=power, hr=[115.0] * n) < 0.01
    # Easy, and now and then a second above it: a rise, a gust, a corner.
    assert share(power=[90.0 if i % 2 else 210.0 for i in range(n)]) < 0.01
    hard = [150.0] * (n - 1800) + [0.0 if i % 20 == 0 else 225.0 for i in range(1800)]
    assert share(power=hard) >= held
    # What the power did not record counts as hard only when nothing else recorded it.
    lost = [150.0] * (n // 2) + [None] * (n - n // 2)
    assert share(power=lost) >= held
    assert share(power=lost, hr=[115.0] * n) < 0.01


def test_hard_minutes_count_as_they_were_recorded(runtime, on):
    maker, session, planned = _made(runtime, HALF, "run", "run_threshold")

    def share(rates: list[float], **more: list[Any]) -> float:
        return _work_done(runtime, maker, session, planned, hr=rates, **more)

    hard = [HARD] * int(planned["work"] * 60)
    for around in (600, 120, 0):  # a warm-up that is shorter takes nothing off the blocks
        assert share([EASY] * around + hard) == pytest.approx(1, abs=0.02)
    n = int(planned["minutes"] * 60)
    assert share([0.89 * 165] * n) < 0.01  # at the top of easy
    assert share([0.96 * 165] * n) >= 1
    # A treadmill, or a watch that lost the speed: the heart rate was there.
    assert share([EASY] * n, speed=[None] * n) < 0.01
    assert share([EASY] * n, speed=[0.0] * n) < 0.01


@pytest.mark.parametrize(("ride", "run", "brick"), [(8, 14, True), (14, 6, False)])
def test_a_brick_is_first_the_ride(runtime, on, ride, run, brick):
    _thresholds(runtime)
    _settings(runtime, **FULL)
    _apply(runtime)
    rows = _rows(runtime)
    race_runs = [r for r in rows if r["sport"] == "Run" and _stamp(r)["id"] == "run_brick_race"]
    day = race_runs[-1]["date"]
    today = day + timedelta(days=8 - day.weekday())
    sports = {"Run": ("running", run), "Ride": ("cycling", ride), "Swim": ("swimming", 5)}
    for row in rows:
        if row["date"] < today and row["sport"] in sports:
            sport, hour = sports[row["sport"]]
            at = datetime.combine(row["date"], time(hour if row["date"] == day else 8), UTC)
            _activity(runtime, row["date"], sport, row["duration_s"] / 60, at)
    maker, was, _ = _held(runtime, today)
    season = maker._template(maker.origin["size"], maker._athlete(), was)
    week = (day - MONDAY).days // 7
    assert triathlon_templates.card(maker.kb, maker.base, season)[week]["brick"] is brick


# --- hours that would do, and the choice taken back -----------------------------------------


def test_the_hours_named_are_those_a_template_needs(runtime, on, seeded):
    """What is named can be carried out, and an hour less can not."""
    _settings(runtime, plan=False, **{**FULL, "hours_min": 4, "hours_max": 9})
    asked = (runtime.engine, runtime.settings.data_dir, TODAY)

    def shown(high: float) -> dict[str, Any]:
        settings = {"tests": False, "hours_min": 4, "hours_max": high}
        return plan_changes.preview(*asked, [{"subject": "settings", "settings": settings}])

    found = shown(9)
    assert found["blocked"], found["error"]
    enough = found["blocked"]["hours"]["high"]
    assert shown(enough)["glance"] and not shown(enough - 1)["glance"]


def test_the_choice_for_a_template_can_be_taken_back(runtime, on, seeded, monkeypatch):
    assert plan_builder.validate({"builder": None}, removals=True) == {"builder": None}
    assert plan_builder.validate({"builder": None}) == {}
    _settings(runtime, **RUN_10K)
    _apply(runtime)
    data_dir = runtime.settings.data_dir
    edits = [{"subject": "settings", "settings": {"builder": None}}]
    more = {"author": "portal", "builder_author": "athlete", "reason": "own change"}
    done = plan_changes.commit(runtime, edits, today=LATER, **more)
    assert done["error"] is None and done["revision"]
    assert "builder" not in plan_builder.chosen_settings(data_dir)
    # The rest of the season is the week calculation's; what was behind stays.
    third = MONDAY + timedelta(weeks=2)
    assert _made_by_template(runtime, third) == {False}
    assert {template_season.MEASURED in _stamp(r) for r in _rows(runtime) if r["date"] < third} == {
        True,
        False,
    }
    record = _record(runtime)
    assert record["kind"] == "weeks" and record["reasons"] == [template_season.NOT_CHOSEN]
    # The undo gives both back: the plan, and the choice that made it.
    plan_revision.revert(runtime.engine, done["revision"], author="athlete", today=LATER)
    assert template_season.restore(runtime.engine, data_dir, done["revision"])
    assert plan_builder.chosen_settings(data_dir)["builder"] == "template"
    assert not template_season.restore(runtime.engine, data_dir, done["revision"])
    assert _record(runtime)["kind"] == "template"
    edits = [{"subject": "settings", "settings": {"builder": None}}]
    assert plan_changes.commit(runtime, edits, today=LATER, **more)["error"] is None
    # Chosen again: the template makes the rest of the season, from the start it had.
    edits = [{"subject": "settings", "settings": {"builder": "template"}}]
    done = plan_changes.commit(runtime, edits, today=LATER, **more)
    assert done["error"] is None and done["revision"]
    again = _record(runtime)
    assert again["kind"] == "template" and again["first"] == MONDAY.isoformat()
    assert again["weeks"] == RUN_10K["weeks"]
    assert _made_by_template(runtime, third) == {True}
    assert _answer(runtime, LATER).season is not None  # and it goes on like that
    # The undo of that gives the plan of the week calculation back, without the choice.
    plan_revision.revert(runtime.engine, done["revision"], author="athlete", today=LATER)
    assert template_season.restore(runtime.engine, data_dir, done["revision"])
    assert "builder" not in plan_builder.chosen_settings(data_dir)
    assert _made_by_template(runtime, third) == {False}
    # Switched off there is no such setting to take back.
    monkeypatch.setenv(template_season.ENV, "0")
    with pytest.raises(ValueError, match="unknown setting 'builder'"):
        plan_builder.validate({"builder": None, "tests": False}, removals=True)


def test_a_template_that_cannot_make_the_rest_is_not_chosen_again(runtime, on, seeded):
    """The choice is refused with the reason, not saved without a word."""
    race = _settings(runtime, **RUN_10K)
    _apply(runtime)
    more = {"author": "portal", "builder_author": "athlete", "reason": "own change"}
    edits = [{"subject": "settings", "settings": {"builder": None}}]
    assert plan_changes.commit(runtime, edits, today=LATER, **more)["error"] is None
    add_race(runtime.engine, "Made-up Trial", race - timedelta(weeks=4), "A")
    before = _plan(runtime)
    edits = [{"subject": "settings", "settings": {"builder": "template"}}]
    with pytest.raises(plan_changes.ChangeError, match="cannot make the rest of this") as said:
        plan_changes.commit(runtime, edits, today=LATER, **more)
    assert "een andere wedstrijd vóór je hoofdwedstrijd" in said.value.values["text"]
    assert "builder" not in plan_builder.chosen_settings(runtime.settings.data_dir)
    assert _plan(runtime) == before


# --- a season under way stays within the season from the start --------------------------------

SPORTS = {"Run": "running", "Ride": "cycling", "Swim": "swimming"}


def _do(rt, first: date, until: date, share: float = 1.0) -> None:
    """Every stored session from ``first`` to ``until`` done, for ``share`` of its length."""
    for row in _rows(rt):
        if first <= row["date"] < until and row["sport"] in SPORTS:
            _activity(rt, row["date"], SPORTS[row["sport"]], share * row["duration_s"] / 60)


def _sizes(season: dict[str, Any]) -> dict[str, tuple[str, float, dict[str, float]]]:
    """Per week: its kind, its minutes and the longest session of every sport."""
    found = {}
    for week in season["weeks"]:
        longest: dict[str, float] = {}
        for s in week["sessions"]:
            longest[s["sport"]] = max(longest.get(s["sport"], 0), s["minutes"])
        found[week["start"]] = (week["kind"], sum(s["minutes"] for s in week["sessions"]), longest)
    return found


def _within(season: dict[str, Any], whole: dict[str, Any]) -> None:
    for start, (kind, minutes, longest) in _sizes(season).items():
        was_kind, was_minutes, was_longest = whole[start]
        assert kind == was_kind, start
        assert minutes <= was_minutes, (start, minutes, was_minutes)
        for sport, most in longest.items():
            assert most <= was_longest.get(sport, 0), (start, sport, most)


def _now(rt, today: date, **more: Any) -> tuple[int, dict[str, Any] | None]:
    """The verdict (0: out of reach, 1: tight, 2: on course) and the season, if there is one."""
    try:
        season = template_season.answer(rt.engine, rt.settings.data_dir, today, **more).season
    except plan_builder.Stays:
        return 0, None
    assert season is not None
    state = season["outlook"]["state"]
    return {"on_course": 2, "tight": 1, "not_enough": 0}[state], season


@pytest.mark.parametrize("case", ["10k", "half"])
def test_a_missed_week_or_two_at_every_moment(runtime, on, case):
    """Whenever the weeks are missed: no week to come is above the same week of the season
    from the start, and a week more missed gives no better verdict."""
    _trained(runtime)
    race = _settings(runtime, **CASES[case])
    _apply(runtime)
    start = _answer(runtime).season
    assert start is not None
    whole = _sizes(start)
    _synchronised(runtime, MONDAY, race)  # every day is known: without a run it was missed
    for week in range(len(whole) - 1):
        ill = MONDAY + timedelta(weeks=week)
        found = []
        for missed in range(3):
            today = ill + timedelta(weeks=missed)
            if today >= race - timedelta(days=6):
                break
            verdict, season = _now(runtime, today)
            found.append(verdict)
            if season is not None:
                _within(season, whole)
        assert found[0] == 2 and found == sorted(found, reverse=True), (week, found)
        _do(runtime, ill, ill + timedelta(weeks=1))


@pytest.mark.parametrize("case", list(CASES))
@pytest.mark.parametrize("share", [0.9, 0.95, 0.97, 0.98])
def test_who_does_nearly_all_of_it_keeps_the_plan(runtime, on, case, share):
    _trained(runtime)
    _settings(runtime, **CASES[case])
    _apply(runtime)
    today = MONDAY + timedelta(weeks=8)
    _do(runtime, MONDAY, today, share)
    _synchronised(runtime, MONDAY, today)
    before = _plan(runtime)
    assert _apply(runtime, today, whole=True)["revision"] is None and _plan(runtime) == before


@pytest.mark.parametrize("longer", [1.0, 1.6])
def test_a_brick_run_done_for_longer_was_a_brick(runtime, on, longer):
    """Past its long bricks: a run after the ride that took longer than one is laid out for
    was a brick all the same, so the season stays on course."""
    _trained(runtime)
    _settings(runtime, **FULL)
    _apply(runtime)
    today = MONDAY + timedelta(weeks=FULL["weeks"] - 3)
    most = plan_templates.load(runtime.engine)["goals"]["full"]["brick"]["run_minutes"][1]
    runs = []
    for row in _rows(runtime):
        if MONDAY <= row["date"] < today and row["sport"] in SPORTS:
            brick = (_stamp(row).get(template_season.MEASURED) or {}).get("role") == "brick"
            minutes = (longer if brick else 1.0) * row["duration_s"] / 60
            runs += [minutes] if brick else []
            _activity(runtime, row["date"], SPORTS[row["sport"]], minutes)
    assert (max(runs) > most) is (longer > 1)
    _synchronised(runtime, MONDAY, today)
    verdict, season = _now(runtime, today)
    assert season is not None and season["outlook"]["reasons"] == []
    assert verdict == 2


@pytest.mark.parametrize("day", [0, 3])
def test_a_recovery_week_after_a_gap_stays_one_and_counts(runtime, on, day):
    """The recovery week that follows on two missed weeks, behind the athlete or running:
    it is the recovery week it was, and who did it has done a week."""
    _trained(runtime)
    race = _settings(runtime, **HALF)
    _apply(runtime)
    start = _answer(runtime).season
    assert start is not None
    whole = _sizes(start)
    kinds = [kind for kind, _, _ in whole.values()]
    rest = next(n for n, kind in enumerate(kinds) if n >= 5 and kind == "recovery")
    ill, back = MONDAY + timedelta(weeks=rest - 2), MONDAY + timedelta(weeks=rest)
    _do(runtime, MONDAY, ill)
    _synchronised(runtime, MONDAY, race)
    today = back + timedelta(weeks=1) if day == 0 else back + timedelta(days=day)
    missed, without = _now(runtime, today, limit=True)
    _do(runtime, back, today)
    done, season = _now(runtime, today, limit=True)
    assert without is not None and season is not None
    for found in (without, season):
        _within(found, whole)
    assert done >= missed
    if day == 0:  # behind the athlete: the weeks to come are no smaller for having done it
        mine, other = _sizes(season), _sizes(without)
        assert all(mine[k][1] >= other[k][1] for k in mine)
        _, was, counts = _held(runtime, today)
        assert counts[rest] == was[rest] and all(s["did"]["minutes"] for s in was[rest])


def test_every_note_of_a_template_is_shown_with_its_sentence():
    """The notes a plan from a template carries are one list: the server shows them
    (``plan_texts.shown``, so ``plan_changes._warnings``) and the page does (plan_flags.js).
    A kind that is made as a note and missing from a list would be saved and never said."""
    import re
    from pathlib import Path

    src = Path(plan_texts.__file__).parent
    made = set(re.findall(r'"kind": "(template_\w+)"', (src / "template_season.py").read_text()))
    # Three errors and the text of a proposal.
    no_notes = {"template_stays", "template_no_time", "template_blocked", "template_lighter"}
    assert made - no_notes == set(plan_texts.TEMPLATE_NOTES)
    page = (src.parent / "portal/static/js/plan_flags.js").read_text()
    said = set(re.findall(r'"(\w+)"', page[page.index("const SAID") : page.index("]);")]))
    assert {*plan_texts.TEMPLATE_NOTES, *plan_texts.EARLIER_NOTES} <= said
    for kind in (*plan_texts.TEMPLATE_NOTES, *plan_texts.EARLIER_NOTES):
        assert kind in plan_texts._BUILD, kind


def test_the_preview_says_that_saving_takes_the_lighter_weeks():
    """A settings change on a plan with lighter weeks on offer: the preview's warnings hold
    the sentence that saving also accepts them."""
    flag = plan_texts.with_text({"kind": "template_lighter_own"})
    for language in ("nl", "en"):
        found = plan_changes._warnings([flag], language)
        assert [w["kind"] for w in found] == ["template_lighter_own"]
        assert found[0]["text"] == plan_texts.text(flag, language)
        assert found[0]["text"]


def test_a_start_from_nothing_is_said_in_words():
    from vibesynergy import i18n

    tr = i18n.translator("nl")
    lacks = [{"code": "from_nothing"}, {"code": "from_nothing", "sport": "swim"}]
    said = plan_texts._template_lacks(lacks, tr)
    assert "vanaf nul" in said and said.count(";") == 1
    tight = {"kind": "template_outlook", "state": "tight"}
    for reasons, named in (
        ([{"code": "from_nothing", "minutes": 20}], True),
        ([{"code": "from_nothing", "sport": "swim"}], False),
    ):
        text = plan_texts.with_text({**tight, "reasons": reasons})["text"]
        assert ("20 minuten achter elkaar" in text) is named
        assert ("Beginnen met wandelen en lopen" in text) is named


@pytest.mark.parametrize("longest, week, quality", [(60, 120, 0), (90, 240, 20), (120, 300, 25)])
def test_six_hours_hold_the_smallest_time_trial_plan(runtime, on, seeded, longest, week, quality):
    """With both strength sessions of the base, and for who rides more as well."""
    _settings(
        runtime,
        16,
        sport="ride",
        distance="time_trial",
        method="coggan",
        hours_min=2,
        hours_max=6,
        training_days=[1, 3, 5, 6],
        starting_point={
            "day": TODAY.isoformat(),
            "ride": {"longest": longest, "week": week, "quality": quality},
        },
    )
    found = _answer(runtime).season
    assert found is not None and max(w["hours"] for w in found["weeks"]) <= 6.25
    strength = [sum(s["sport"] == "strength" for s in w["sessions"]) for w in found["weeks"]]
    assert max(strength) == 2


def test_too_few_hours_for_a_ride_plan_leaves_no_other_plan_in_its_place(runtime, on, seeded):
    _settings(
        runtime,
        20,
        sport="ride",
        distance="time_trial",
        method="coggan",
        hours_min=1,
        hours_max=5,
        training_days=[1, 3, 5, 6],
        starting_point={
            "day": TODAY.isoformat(),
            "ride": {"longest": 90, "week": 240, "quality": 20},
        },
    )
    with pytest.raises(plan_builder.Stays) as refused:
        _answer(runtime)
    assert refused.value.flag["kind"] == "template_blocked"
    assert refused.value.flag["reasons"] == ["hours"]
    assert not _rows(runtime)


def test_a_triathlon_without_tests_in_a_method_without_a_template(runtime, on):
    """Such a method has no tests per sport: the week calculation makes the plan."""
    _trained(runtime)
    _settings(runtime, **{**OLYMPIC, "method": "pyramidal"}, tests=False)
    answer = _answer(runtime)
    assert answer.season is None and template_season.METHOD in answer.reasons
