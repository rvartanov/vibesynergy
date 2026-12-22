"""Fixed moments in the plan builder (#249): every kind, load, time of day, frequency, hours,
race week; each replaces only what it replaces and gets a complete workout."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, select
from strength_kb import seed_strength

from vibesynergy.portal import prefs
from vibesynergy.query import (
    fixed_events,
    garmin_strength,
    group_training,
    knowledge,
    plan_builder,
    plan_changes,
    plan_model,
    workout_method,
    workout_model,
    workout_rerender,
)
from vibesynergy.store.schema import calendar_item, plan_session

TODAY = date(2026, 11, 9)  # a Monday; the season starts 16-11
RACE = date(2027, 3, 7)


def _settings(rt, fixed: list[dict[str, Any]], **extra: Any) -> None:
    seed_strength(rt)
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Test 70.3", "date": RACE.isoformat()}},
                "sport": "triathlon",
                "distance": "middle",
                "type": "road",
                "hours_min": 6,
                "hours_max": 10,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": True,
                "tests": True,
                "fixed": fixed,
                **extra,
            }
        },
    )
    # Since #424 the builder reads events: the stored moments become events, as the first
    # read of the plan builder or the events page does (again for each test's moments).
    with rt.engine.begin() as conn:
        conn.execute(delete(calendar_item).where(calendar_item.c.origin == fixed_events.ORIGIN))
    prefs.save(rt.settings.data_dir, {fixed_events.PREF: None})
    fixed_events.convert(rt.engine, rt.settings.data_dir, TODAY)


def _weeks(rt) -> list[dict[str, Any]]:
    return plan_builder.draft(rt.engine, rt.settings.data_dir, TODAY)["weeks"]


def _on(week: dict[str, Any], weekday: int) -> list[dict[str, Any]]:
    return [s for s in week["sessions"] if date.fromisoformat(s["date"]).weekday() == weekday]


def _set_method(rt, body: str) -> None:
    knowledge.upsert_article(
        rt.engine,
        slug=workout_method.SLUG,
        title=workout_method.TITLE,
        topic=workout_method.TOPIC,
        body_md=body,
        author="athlete",
        status="active",
    )


def _article(rt) -> str:
    return knowledge.get_article(rt.engine, workout_method.SLUG)["body_md"]


def _without(body: str, table: str) -> str:
    head, sep, block = body.partition("```toml\n")
    toml, end, tail = block.rpartition("```")
    kept = re.split(r"(?m)^(?=\[)", toml)
    toml = "".join(t for t in kept if not t.startswith(f"[{table}]"))
    return head + sep + toml.rstrip("\n") + "\n" + end + tail


def _with(body: str, text: str) -> str:
    head, sep, block = body.partition("```toml\n")
    return head + sep + text.strip() + "\n\n" + block


# --- the settings -------------------------------------------------------------------------


def test_every_kind_is_accepted_with_its_defaults() -> None:
    for kind, spec in plan_builder.FIXED_KINDS.items():
        (row,) = plan_builder.validate(
            {"fixed": [{"day": 2, "kind": kind, "name": "Moment", "minutes": 45}]}
        )["fixed"]
        assert row == {
            "day": 2,
            "kind": kind,
            "name": "Moment",
            "minutes": 45,
            "time": "evening",
            "load": spec["load"],
            "frequency": "weekly",
            "counts_toward_hours": spec["counts"],
            "in_race_week": False,
        }
    for kind in ("core", "pilates", "yoga", "mobility", "group_class", "coaching"):
        assert kind in plan_builder.FIXED_KINDS


def test_a_full_moment_and_one_every_other_week() -> None:
    (row,) = plan_builder.validate(
        {
            "fixed": [
                {
                    "day": 3,
                    "kind": "ride",
                    "name": " Club  ride ",
                    "minutes": 120,
                    "time": "morning",
                    "load": "hard",
                    "frequency": "biweekly",
                    "start": "2026-11-19",
                    "counts_toward_hours": False,
                    "in_race_week": True,
                }
            ]
        }
    )["fixed"]
    assert row["name"] == "Club ride" and row["start"] == "2026-11-19"
    assert row["load"] == "hard" and row["in_race_week"] and not row["counts_toward_hours"]


def test_moments_from_before_249_keep_working() -> None:
    old = [
        {"day": 1, "sport": "run", "name": "Run group", "minutes": 90},
        {"day": 3, "sport": "run", "name": "Training geven Run group", "minutes": 75},
        {"day": 0, "sport": "strength", "name": "Gym", "minutes": 60},
    ]
    rows = plan_builder.validate({"fixed": old})["fixed"]
    assert [r["kind"] for r in rows] == ["run", "coaching", "strength"]
    assert all(r["frequency"] == "weekly" and r["time"] == "evening" for r in rows)
    assert plan_builder.fixed_moments({"fixed": old}) == rows


@pytest.mark.parametrize(
    "row",
    [
        {"day": 1, "kind": "tennis", "name": "x", "minutes": 60},
        {"day": 1, "sport": "yoga", "name": "x", "minutes": 60},
        {"day": 1, "kind": "run", "name": "x", "minutes": 60, "time": "night"},
        {"day": 1, "kind": "run", "name": "x", "minutes": 60, "load": "max"},
        {"day": 1, "kind": "run", "name": "x", "minutes": 60, "frequency": "monthly"},
        {"day": 1, "kind": "run", "name": "x", "minutes": 60, "frequency": "biweekly"},
        {"day": 1, "kind": "run", "name": "x", "minutes": 60, "colour": "red"},
    ],
)
def test_a_wrong_moment_is_refused(row) -> None:
    with pytest.raises(ValueError):
        plan_builder.validate({"fixed": [row]})


# --- replacing only what it replaces -----------------------------------------------------


def test_thursday_training_geven_keeps_strength_and_gets_the_trainer_workout(runtime) -> None:
    moment = {"day": 3, "kind": "coaching", "name": "Run group", "minutes": 75}
    _settings(runtime, [moment])
    week = _weeks(runtime)[0]
    thursday = _on(week, 3)
    # Strength stays in the week (its day follows the key sessions, STR-2, #737).
    assert any(s["sport"] == "strength" for s in week["sessions"])
    (given,) = [s for s in thursday if s.get("fixed")]
    assert given["name"] == "Training geven Run group" and given["sport"] == "Run"
    parsed = workout_model.parse_intervals(given["description"])
    assert not parsed.unparsed
    steps = parsed.steps
    assert steps[0]["kind"] == "warmup" and steps[0].get("until_lap")
    assert steps[-1]["kind"] == "cooldown" and steps[-1].get("until_lap")
    assert all(s.get("target", {}).get("type") in (None, "none") for s in steps)
    assert round(workout_model.total_seconds(steps) / 60) == 75
    # The RunSynergy adoption (#235) recognises it as a training you give.
    assert group_training.is_coached({"sport": "Run", "name": given["name"]})


def test_a_monday_pilates_class_keeps_strength_and_mobility(runtime) -> None:
    """Pilates is core and stability, not mobility (02-12): the count stays."""
    _settings(runtime, [], mobility={"on": True, "per_week": 2})
    before = [sum(s["sport"] == "mobility" for s in w["sessions"]) for w in _weeks(runtime)]
    pilates = {"day": 0, "kind": "pilates", "name": "Pilates", "minutes": 60}
    _settings(runtime, [pilates], mobility={"on": True, "per_week": 2})
    weeks = _weeks(runtime)
    week = weeks[0]
    monday = _on(week, 0)
    assert any(s["sport"] == "strength" for s in week["sessions"])
    (lesson,) = [s for s in monday if s.get("fixed")]
    assert lesson["sport"] == "Yoga"
    assert 'pilates "Pilates"' in lesson["description"]
    after = [sum(s["sport"] == "mobility" for s in w["sessions"]) for w in weeks]
    assert after == before


def test_a_yoga_class_stands_for_one_mobility_session(runtime) -> None:
    yoga = {"day": 0, "kind": "yoga", "name": "Yoga", "minutes": 60}
    _settings(runtime, [], mobility={"on": True, "per_week": 2})
    before = [sum(s["sport"] == "mobility" for s in w["sessions"]) for w in _weeks(runtime)]
    _settings(runtime, [yoga], mobility={"on": True, "per_week": 2})
    weeks = _weeks(runtime)
    after = [sum(s["sport"] == "mobility" for s in w["sessions"]) for w in weeks]
    load = [i for i, w in enumerate(weeks) if w["kind"] != "race"]
    assert all(after[i] == max(before[i] - 1, 0) for i in load)
    # No mobility session lands on the class's day.
    assert not [s for i in load for s in _on(weeks[i], 0) if s["sport"] == "mobility"]


def test_without_the_kb_table_no_moment_lowers_anything(runtime) -> None:
    _set_method(runtime, _without(_article(runtime), "fixed_kinds"))
    assert "fixed_kinds" not in workout_method.load(runtime.engine).settings
    _settings(runtime, [], mobility={"on": True, "per_week": 2})
    before = [sum(s["sport"] == "mobility" for s in w["sessions"]) for w in _weeks(runtime)]
    yoga = {"day": 0, "kind": "yoga", "name": "Yoga", "minutes": 60}
    gym = {"day": 0, "kind": "strength", "name": "Gym", "minutes": 60}
    _settings(runtime, [yoga, gym], mobility={"on": True, "per_week": 2})
    weeks = _weeks(runtime)
    assert [sum(s["sport"] == "mobility" for s in w["sessions"]) for w in weeks] == before
    assert any(s["sport"] == "strength" for s in _on(weeks[0], 0))


def test_a_strength_moment_takes_the_place_of_that_days_strength(runtime) -> None:
    gym = {"day": 0, "kind": "strength", "name": "Gym", "minutes": 60}
    _settings(runtime, [gym])
    monday = _on(_weeks(runtime)[0], 0)
    assert not [s for s in monday if s["sport"] == "strength"]
    assert [s["name"] for s in monday if s.get("fixed")] == ["Gym"]


def test_a_group_run_replaces_an_easy_run_never_strength(runtime) -> None:
    _settings(runtime, [])
    plain = _weeks(runtime)[0]
    easy = [s for s in _on(plain, 2) if s["sport"] == "run"]
    assert easy and easy[0]["load"] == "easy"
    group = {"day": 2, "kind": "run", "name": "Run group", "minutes": 60, "load": "easy"}
    _settings(runtime, [group])
    week = _weeks(runtime)[0]
    wednesday = _on(week, 2)
    assert not [s for s in wednesday if s["sport"] == "run"]
    assert [s["name"] for s in wednesday if s.get("fixed")] == ["Run group"]
    assert sum(s["sport"] == "strength" for s in week["sessions"]) == sum(
        s["sport"] == "strength" for s in plain["sessions"]
    )


def test_strength_moves_off_the_days_around_a_hard_moment(runtime) -> None:
    hard = {"day": 4, "kind": "ride", "name": "Club ride", "minutes": 90, "load": "hard"}
    _settings(runtime, [hard])
    for week in _weeks(runtime):
        if not any(s.get("fixed") for s in week["sessions"]):
            continue
        days = {
            date.fromisoformat(s["date"]).weekday()
            for s in week["sessions"]
            if s["sport"] == "strength"
        }
        assert not days & {3, 4, 5}
        assert not [s for s in _on(week, 4) if not s.get("fixed") and s.get("load") == "hard"]


def test_every_other_week_appears_in_alternate_weeks(runtime) -> None:
    moment = {
        "day": 5,
        "kind": "hike",
        "name": "Hike",
        "minutes": 120,
        "frequency": "biweekly",
        "start": "2026-11-23",
    }
    _settings(runtime, [moment])
    weeks = [w for w in _weeks(runtime) if w["kind"] != "race"]
    has = [any(s.get("fixed") for s in w["sessions"]) for w in weeks]
    assert has[:5] == [False, True, False, True, False]


def test_an_optional_moment_holds_nothing(runtime) -> None:
    """#275: an optional ("soms") Tuesday moment is not planned and holds nothing: the
    Tuesday key stays where it is, nothing is eased or relocated, strength stays put. The
    week is the same as without the moment."""
    _settings(runtime, [])
    plain = _weeks(runtime)
    hard_tuesdays = [
        i for i, w in enumerate(plain) if any(s.get("load") == "hard" for s in _on(w, 1))
    ]
    assert hard_tuesdays
    maybe = {"day": 1, "kind": "run", "name": "Stand-in", "minutes": 60, "frequency": "optional"}
    _settings(runtime, [maybe])
    weeks = _weeks(runtime)
    assert not any(s.get("fixed") for w in weeks for s in w["sessions"])
    for i in hard_tuesdays:
        assert [s for s in _on(weeks[i], 1) if s.get("load") == "hard"]
    for before, after in zip(plain, weeks, strict=True):
        assert before["sessions"] == after["sessions"]
    flat = [s for w in weeks for s in w["sessions"]]
    assert not any(s.get("eased_for") or s.get("moved_for_fixed") or s.get("was") for s in flat)


def test_race_week_only_when_chosen(runtime) -> None:
    moment = {"day": 1, "kind": "yoga", "name": "Yoga", "minutes": 60}
    _settings(runtime, [moment])
    assert not any(s.get("fixed") for s in _weeks(runtime)[-1]["sessions"])
    _settings(runtime, [{**moment, "in_race_week": True}])
    assert any(s.get("fixed") for s in _weeks(runtime)[-1]["sessions"])


def test_a_counted_moment_stays_within_the_weeks_hours(runtime) -> None:
    long_ride = {"day": 6, "kind": "ride", "name": "Club ride", "minutes": 120}
    _settings(runtime, [long_ride])
    counted = _weeks(runtime)
    _settings(runtime, [{**long_ride, "counts_toward_hours": False}])
    extra = _weeks(runtime)

    def rides(week: dict[str, Any]) -> int:
        return sum(s["minutes"] for s in week["sessions"] if s["sport"] == "ride")

    assert rides(counted[0]) < rides(extra[0])
    for week in counted:
        for s in week["sessions"]:
            assert not workout_model.parse_intervals(s["description"]).unparsed


# --- the workout and the plan ------------------------------------------------------------


def test_a_sport_moment_without_a_kb_template_is_one_open_timed_step(runtime) -> None:
    _set_method(runtime, _without(_article(runtime), "fixed_templates"))
    moment = {"day": 5, "kind": "open_water", "name": "Lake swim", "minutes": 45, "time": "morning"}
    _settings(runtime, [moment])
    (session,) = [s for s in _on(_weeks(runtime)[0], 5) if s.get("fixed")]
    assert session["sport"] == "OpenWaterSwim"
    assert "ochtend" in session["description"] and "gemiddeld" in session["description"]
    parsed = workout_model.parse_intervals(session["description"])
    assert not parsed.unparsed and round(workout_model.total_seconds(parsed.steps) / 60) == 45


def test_the_shipped_method_names_a_template_per_sport_and_load() -> None:
    found = workout_method.seed_method().settings["fixed_templates"]
    assert {sport: set(loads) for sport, loads in found.items()} == {
        sport: {"easy", "moderate", "hard"} for sport in ("run", "ride", "swim")
    }


def test_a_sport_moment_uses_the_kb_template_at_its_load(runtime) -> None:
    table = '[fixed_templates]\nrun = { easy = "run_easy" }\n'
    body = _with(_without(_article(runtime), "fixed_templates"), table)
    _set_method(runtime, body)
    method = workout_method.load(runtime.engine)
    assert method.settings["fixed_templates"] == {"run": {"easy": "run_easy"}}
    assert workout_method.lint_body(body) == []
    moment = {"day": 2, "kind": "trail_run", "name": "Trail group", "minutes": 50, "load": "easy"}
    _settings(runtime, [moment])
    (session,) = [s for s in _on(_weeks(runtime)[0], 2) if s.get("fixed")]
    assert session["name"] == "Trail group" and session["minutes"] == 50
    assert "Rustig, praattempo." in session["description"]


def test_a_template_that_cannot_reach_the_moments_length_is_not_used(runtime) -> None:
    moment = {"day": 2, "kind": "run", "name": "Track", "minutes": 90, "load": "hard"}
    _settings(runtime, [moment])
    (session,) = [s for s in _on(_weeks(runtime)[0], 2) if s.get("fixed")]
    assert session["minutes"] == 90
    parsed = workout_model.parse_intervals(session["description"])
    assert not parsed.unparsed and round(workout_model.total_seconds(parsed.steps) / 60) == 90


def test_apply_writes_each_kind_and_garmin_gets_its_type(runtime) -> None:
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 12 - 1),
        reason="new season",
        author="athlete",
    )
    moments = [
        {"day": 0, "kind": "pilates", "name": "Pilates", "minutes": 60},
        {"day": 1, "kind": "core", "name": "Core", "minutes": 30},
        {"day": 2, "kind": "group_class", "name": "Spinning", "minutes": 45},
        {"day": 3, "kind": "coaching", "name": "Run group", "minutes": 75},
        {"day": 4, "kind": "mobility", "name": "Stretch class", "minutes": 30},
        {"day": 6, "kind": "walk", "name": "Walk", "minutes": 60},
    ]
    _settings(runtime, moments)
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="Vaste momenten",
        author="athlete",
        cause={"kind": "settings"},
        horizon_end=TODAY + timedelta(days=21),
    )
    with runtime.engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(plan_session.c.date < TODAY + timedelta(days=14))
            ).mappings()
        ]
    fixed = {
        r["name"]: r for r in rows if (r["workout"].get("template") or {}).get("id") == "fixed"
    }
    assert set(fixed) == {
        "Pilates",
        "Core",
        "Spinning",
        "Training geven Run group",
        "Stretch class",
        "Walk",
    }
    assert fixed["Walk"]["sport"] == "Walk" and fixed["Spinning"]["sport"] == "Workout"
    wanted = garmin_strength.desired(runtime.engine, TODAY, mark={})
    types = {
        w["name"].split(" ", 1)[-1]: w["workout"]["sportType"]["sportTypeKey"]
        for w in wanted.values()
    }
    assert types["Pilates"] == "pilates"
    assert types["Core"] == "strength_training"
    assert types["Spinning"] == "cardio_training"
    assert types["Stretch class"] == "mobility"
    # A class is one open step that ends with the lap button.
    pilates = next(w for w in wanted.values() if w["name"].endswith("Pilates"))
    (step,) = pilates["workout"]["workoutSegments"][0]["workoutSteps"]
    assert step["endCondition"]["conditionTypeKey"] == "lap.button"
    # A re-render leaves fixed moments as they are; the next build may replace them.
    found = workout_rerender.changes(runtime.engine, TODAY, TODAY)
    assert not [c for c in found["changes"] if c["name"] in fixed]


def test_a_changed_moment_replaces_the_one_in_the_plan(runtime) -> None:
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 12 - 1),
        reason="new season",
        author="athlete",
    )
    yoga = {"day": 0, "kind": "yoga", "name": "Yoga", "minutes": 60}
    _settings(runtime, [yoga])
    args = {
        "reason": "r",
        "author": "athlete",
        "cause": {"kind": "settings"},
        "horizon_end": TODAY + timedelta(days=21),
    }
    plan_builder.apply(runtime.engine, runtime.settings.data_dir, TODAY, **args)
    _settings(runtime, [{**yoga, "minutes": 75}])
    preview = plan_changes.preview(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        [{"subject": "settings", "settings": {"fixed": [{**yoga, "minutes": 75}]}}],
    )
    assert preview["sessions"]["changed"] > 0
    plan_builder.apply(runtime.engine, runtime.settings.data_dir, TODAY, **args)
    with runtime.engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.duration_s).where(
                plan_session.c.sport == "Yoga", plan_session.c.status == "planned"
            )
        ).all()
    assert rows and {r.duration_s for r in rows} == {75 * 60}


def test_the_builder_lists_the_kinds_and_their_defaults(runtime) -> None:
    _settings(runtime, [{"day": 1, "sport": "run", "name": "Run group", "minutes": 90}])
    info = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)
    choices = info["choices"]["fixed"]
    assert set(choices["kinds"]) == set(plan_builder.FIXED_KINDS)
    assert choices["kinds"]["coaching"] == {"load": "easy", "counts_toward_hours": True}
    assert info["settings"]["fixed"][0]["kind"] == "run"


def test_strength_stays_on_an_optional_moments_day(runtime) -> None:
    """#275: an optional moment no longer moves strength off its day."""
    _settings(runtime, [])
    plain = _weeks(runtime)[0]
    strength_day = next(
        date.fromisoformat(s["date"]).weekday()
        for s in plain["sessions"]
        if s["sport"] == "strength"
    )
    maybe = {
        "day": strength_day,
        "kind": "run",
        "name": "Stand-in",
        "minutes": 60,
        "frequency": "optional",
    }
    _settings(runtime, [maybe])
    week = _weeks(runtime)[0]
    assert [s for s in _on(week, strength_day) if s["sport"] == "strength"]
    assert not any(s.get("moved_for_fixed") for s in week["sessions"])
    assert week["sessions"] == plain["sessions"]
