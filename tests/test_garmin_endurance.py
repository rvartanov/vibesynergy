"""Endurance workouts straight to Garmin: swim first."""

from __future__ import annotations

import json
import re
from datetime import date

import pytest
from tests_helpers import adopt_icu_plan

from vibesynergy.normalize.normaliser import write_records
from vibesynergy.query import garmin_endurance as ge
from vibesynergy.query import garmin_strength as gs
from vibesynergy.query import knowledge, thresholds, workout_method
from vibesynergy.query.workout_model import parse_intervals
from vibesynergy.sources.intervals_icu.mappers import map_events

SWIM = """Rustige duur.

Warmup
- Licht 300mtr Z1 Pace

Main set
3x
- Middel 300mtr Z2 Pace
- 30s intensity=rest

Cooldown
- Licht 200mtr Z1 Pace"""
TODAY = date(2026, 11, 5)


TABLE = {
    "words": {"Licht": "easy", "Middel": "moderate", "Zwaar": "hard"},
    "pace_zone": {"1": "easy", "2": "moderate"},
}


def _speeds(steps):
    """Every target on the steps, primary and secondary (a pace target in m/s shows as km/h)."""
    for step in steps:
        if step["type"] == "RepeatGroupDTO":
            yield from _speeds(step["workoutSteps"])
        else:
            yield step["targetType"]["workoutTargetTypeKey"]
            yield (step.get("secondaryTargetType") or {}).get("workoutTargetTypeKey")


def test_swim_steps_get_garmins_swim_intensity_never_a_speed() -> None:
    """#244: Licht/Middel become Garmin's Easy/Moderate swim intensity, as Garmin's own swim
    editor writes it: no primary target, the intensity as the secondary target."""
    workout = ge.build_swim("🏊 Zwemmen", parse_intervals(SWIM), TABLE)
    assert workout["sportType"]["sportTypeKey"] == "swimming" and workout["poolLength"] == 25.0
    assert workout["poolLengthUnit"]["unitKey"] == "meter"
    steps = workout["workoutSegments"][0]["workoutSteps"]
    assert "pace.zone" not in set(_speeds(steps))
    warm, repeat, cool = steps
    assert warm["stepType"]["stepTypeKey"] == "warmup"
    assert (warm["endCondition"]["conditionTypeKey"], warm["endConditionValue"]) == (
        "distance",
        300.0,
    )
    assert warm["preferredEndConditionUnit"]["unitKey"] == "meter"
    assert warm["targetType"]["workoutTargetTypeKey"] == "no.target"
    assert warm["secondaryTargetType"] == {
        "workoutTargetTypeId": 18,
        "workoutTargetTypeKey": "swim.instruction",
    }
    assert warm["secondaryTargetValueOne"] == 3.0  # Easy
    assert warm["strokeType"]["strokeTypeKey"] == "any_stroke"
    assert warm["description"] == "Licht"
    work, rest = repeat["workoutSteps"]
    assert repeat["numberOfIterations"] == 3 and work["stepType"]["stepTypeKey"] == "interval"
    assert work["secondaryTargetValueOne"] == 4.0  # Moderate
    # A rest at the wall, as Garmin's swim editor makes it: not 30 s of swimming.
    assert rest["stepType"]["stepTypeKey"] == "rest"
    assert (rest["endCondition"], rest["endConditionValue"]) == (
        {"conditionTypeId": 8, "conditionTypeKey": "fixed.rest"},
        30.0,
    )
    assert rest["targetType"]["workoutTargetTypeKey"] == "no.target"
    assert "secondaryTargetType" not in rest and "strokeType" not in rest
    assert cool["stepType"]["stepTypeKey"] == "cooldown" and cool["secondaryTargetValueOne"] == 3.0


def test_a_swim_step_without_a_word_takes_its_zone_and_the_word_goes_first() -> None:
    text = "Main set\n- Catch-up 50mtr Z2 Pace\n- Zwaar 100mtr Z1 Pace\n- 100mtr Z3 Pace"
    drill, hard, unknown = ge.build_swim("x", parse_intervals(text), TABLE)["workoutSegments"][0][
        "workoutSteps"
    ]
    assert drill["secondaryTargetValueOne"] == 4.0 and drill["description"] == "Catch-up"
    assert hard["secondaryTargetValueOne"] == 5.0  # the word, not zone 1
    # Zone 3 is not in the table: no target, never a guess.
    assert "secondaryTargetType" not in unknown
    assert unknown["targetType"]["workoutTargetTypeKey"] == "no.target"


def test_without_the_method_table_a_swim_has_no_target_and_keeps_its_text() -> None:
    steps = ge.build_swim("x", parse_intervals(SWIM))["workoutSegments"][0]["workoutSteps"]
    assert set(_speeds(steps)) == {"no.target", None}
    assert steps[0]["description"] == "Licht" and steps[0]["endConditionValue"] == 300.0


def _read_back(step: dict) -> dict:
    """What Garmin's API gives back for a step, in the shape the athlete's Garmin MCP shows
    (the issue's example): end condition, value, target and its unit."""
    out = {
        "type": step["stepType"]["stepTypeKey"],
        "end_condition": step["endCondition"]["conditionTypeKey"],
        "end_condition_value": step.get("endConditionValue"),
        "target_type": step["targetType"]["workoutTargetTypeKey"],
    }
    if step["targetType"]["workoutTargetTypeKey"] == "pace.zone":
        out["target_value_unit"] = "meters_per_second"
    if step.get("preferredEndConditionUnit"):
        out["end_condition_unit"] = step["preferredEndConditionUnit"]["unitKey"]
    if step.get("secondaryTargetType"):
        out["secondary_target_type"] = step["secondaryTargetType"]["workoutTargetTypeKey"]
        out["secondary_target_value_low"] = step["secondaryTargetValueOne"]
    return out


def test_the_read_back_shape_is_metres_and_intensities() -> None:
    """A fake Garmin keeps what it was given and gives it back: every distance in metres in a
    25 m pool, rests at the wall, no step with a speed target."""
    stored: dict = {}

    class Garmin:
        def upload_workout(self, workout):
            stored[7] = json.loads(json.dumps(workout))
            return {"workoutId": 7}

        def get_workout_by_id(self, workout_id):
            return stored[workout_id]

    api = Garmin()
    api.upload_workout(ge.build_swim("x", parse_intervals(SWIM), TABLE))
    back = api.get_workout_by_id(7)
    assert (back["poolLength"], back["poolLengthUnit"]["unitKey"]) == (25.0, "meter")
    warm, repeat, cool = back["workoutSegments"][0]["workoutSteps"]
    work, rest = repeat["workoutSteps"]
    assert _read_back(work) == {
        "type": "interval",
        "end_condition": "distance",
        "end_condition_value": 300.0,
        "end_condition_unit": "meter",
        "target_type": "no.target",
        "secondary_target_type": "swim.instruction",
        "secondary_target_value_low": 4.0,
    }
    assert _read_back(rest) == {
        "type": "rest",
        "end_condition": "fixed.rest",
        "end_condition_value": 30.0,
        "target_type": "no.target",
    }
    for step in (warm, cool):
        assert _read_back(step)["end_condition_unit"] == "meter"
        assert step["endConditionValue"] % back["poolLength"] == 0


def _swim_event(runtime) -> None:
    event = {
        "id": 4001,
        "category": "WORKOUT",
        "type": "Swim",
        "start_date_local": "2026-11-11T00:00:00",
        "name": "Zwemmen duur 40'",
        "description": SWIM,
        "updated": "2026-11-04T08:00:00Z",
    }
    stored = runtime.raw.put(
        source="intervals_icu",
        dataset="events",
        item_key="calendar",
        payload=json.dumps([event]).encode(),
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        write_records(
            conn,
            list(map_events(runtime.raw.load(stored.id))),
            source="intervals_icu",
            raw_item_id=stored.id,
        )
    adopt_icu_plan(runtime.engine)  # the plan is VibeSynergy's (#111)


def test_swim_is_delivered_only_when_switched_on(runtime) -> None:
    thresholds.set_value(runtime.engine, sport="swim", metric="css", value=120, today=TODAY)
    _swim_event(runtime)
    assert ge.desired(runtime.engine, TODAY, (), 21) == {}
    found = ge.desired(runtime.engine, TODAY, ("swim",), 21)
    (entry,) = found.values()
    assert entry["name"] == "⚡ Zwemmen duur 40'" and entry["date"] == date(2026, 11, 11)

    class Garmin:
        def __init__(self):
            self.calls = []

        def upload_workout(self, workout):
            self.calls.append(("upload", workout["workoutName"]))
            return {"workoutId": 9}

        def schedule_workout(self, workout_id, day):
            self.calls.append(("schedule", workout_id, day))
            return {"workoutScheduleId": 19}

    api = Garmin()
    assert gs.reconcile(runtime.engine, lambda: api, TODAY)["delivered"] == 0
    result = gs.reconcile(runtime.engine, lambda: api, TODAY, ("swim",))
    assert result["delivered"] == 1
    assert api.calls == [("upload", "⚡ Zwemmen duur 40'"), ("schedule", 9, "2026-11-11")]


def _method_without_garmin_swim(runtime) -> None:
    """The workout-method article as an install has it before #244: no [garmin_swim]."""
    body = knowledge.get_article(runtime.engine, workout_method.SLUG)["body_md"]
    head, sep, block = body.partition("```toml\n")
    toml, end, tail = block.rpartition("```")
    kept = [t for t in re.split(r"(?m)^(?=\[)", toml) if not t.startswith("[garmin_swim]")]
    knowledge.upsert_article(
        runtime.engine,
        slug=workout_method.SLUG,
        title=workout_method.TITLE,
        topic=workout_method.TOPIC,
        body_md=head + sep + "".join(kept) + end + tail,
        author="athlete",
        status="active",
    )


@pytest.mark.parametrize("zone", [3, 4, 5])
def test_a_word_with_a_mark_after_it_says_how_hard_a_swim_is(zone) -> None:
    table = workout_method.load(None).settings[workout_method.GARMIN_SWIM]
    told = {}
    for cue in ("Hard: at CSS pace", "Zwaar: op CSS-tempo", "Moderate: even", "Middel, rustig"):
        (step,) = ge.build_swim(
            "x", parse_intervals(f"Main set\n- {cue} 100mtr Z{zone} Pace"), table
        )["workoutSegments"][0]["workoutSteps"]
        told[cue] = step["secondaryTargetValueOne"]
    hard, moderate = ge.SWIM_INTENSITY_IDS["hard"], ge.SWIM_INTENSITY_IDS["moderate"]
    assert list(told.values()) == [hard, hard, moderate, moderate]


def test_reading_such_a_word_sends_no_swim_to_the_watch_again(runtime, monkeypatch) -> None:
    monkeypatch.setitem(globals(), "SWIM", "Main set\n4x\n- Hard: at CSS pace 100mtr Z4 Pace")
    _swim_event(runtime)
    (now,) = ge.desired(runtime.engine, TODAY, ("swim",), 21).values()
    read = ge.swim_intensity
    monkeypatch.setattr(
        ge, "swim_intensity", lambda step, table, bare=False: read(step, table, bare=True)
    )
    (before,) = ge.desired(runtime.engine, TODAY, ("swim",), 21).values()
    assert now["workout"] != before["workout"]
    assert now["fingerprint"] == before["fingerprint"]


def test_a_delivered_swim_is_rebuilt_when_its_targets_change(runtime) -> None:
    """#244: the new targets change the fingerprint, so a swim already on Garmin (here: built
    without the method's table) is replaced by one with the swim intensities."""
    _swim_event(runtime)
    _method_without_garmin_swim(runtime)
    assert workout_method.load(runtime.engine).settings.get("garmin_swim") is None
    assert (
        workout_method.lint_body(
            knowledge.get_article(runtime.engine, workout_method.SLUG)["body_md"]
        )
        == []
    )  # leaving the table out is no lint warning
    (before,) = ge.desired(runtime.engine, TODAY, ("swim",), 21).values()
    steps = before["workout"]["workoutSegments"][0]["workoutSteps"]
    assert set(_speeds(steps)) == {"no.target", None}

    class Garmin:
        def __init__(self):
            self.calls = []
            self.next = 40

        def upload_workout(self, workout):
            self.next += 1
            self.calls.append(("upload", workout["workoutName"]))
            return {"workoutId": self.next}

        def schedule_workout(self, workout_id, day):
            self.calls.append(("schedule", workout_id, day))
            return {"workoutScheduleId": workout_id + 100}

        def unschedule_workout(self, scheduled_id):
            self.calls.append(("unschedule", scheduled_id))

        def delete_workout(self, workout_id):
            self.calls.append(("delete", workout_id))

    api = Garmin()
    assert gs.reconcile(runtime.engine, lambda: api, TODAY, ("swim",))["delivered"] == 1

    knowledge.upsert_article(
        runtime.engine,
        slug=workout_method.SLUG,
        title=workout_method.TITLE,
        topic=workout_method.TOPIC,
        body_md=workout_method.seed_body() or "",
        author="athlete",
        status="active",
    )
    (after,) = ge.desired(runtime.engine, TODAY, ("swim",), 21).values()
    assert after["fingerprint"] != before["fingerprint"]
    assert "swim.instruction" in set(
        _speeds(after["workout"]["workoutSegments"][0]["workoutSteps"])
    )
    api.calls.clear()
    gs.reconcile(runtime.engine, lambda: api, TODAY, ("swim",))
    assert api.calls[:2] == [("unschedule", 141), ("delete", 41)]
    assert api.calls[2] == ("upload", "⚡ Zwemmen duur 40'")


def test_run_steps_get_heart_rate_targets_from_lthr_zones() -> None:
    run = parse_intervals(
        "Rustig.\n\nWarmup\n- 5m Z1 HR\n\nMain set\n- 30m Z2 HR\n\n3x\n- 4m 95-100% LTHR\n"
        "- 2m Z1 HR intensity=recovery\n\nCooldown\n- 5m Z1 HR"
    )
    workout = ge.build_run("🏃 Duurloop", run, {"lthr": 170, "max_hr": 190})
    assert workout["sportType"]["sportTypeKey"] == "running"
    warm, main, repeat, cool = workout["workoutSegments"][0]["workoutSteps"]
    assert (main["targetType"]["workoutTargetTypeKey"], main["targetValueOne"]) == (
        "heart.rate.zone",
        145.0,
    )
    assert main["targetValueTwo"] == 151.0 and main["stepType"]["stepTypeKey"] == "interval"
    work, easy = repeat["workoutSteps"]
    assert (work["targetValueOne"], work["targetValueTwo"]) == (162.0, 170.0)
    assert easy["stepType"]["stepTypeKey"] == "recovery" and easy["targetValueTwo"] == 144.0
    assert (
        warm["stepType"]["stepTypeKey"] == "warmup"
        and cool["stepType"]["stepTypeKey"] == "cooldown"
    )


def test_ride_steps_get_power_from_ftp_and_mtb_heart_rate() -> None:
    ride = parse_intervals(
        "Warmup\n- 15m 50-65% 90rpm\n\nMain set\n4x\n- 6m 75-85% 50-60rpm\n- 3m 55% 90rpm"
    )
    workout = ge.build_ride("🚴 Kracht op de fiets", ride, {"ftp": 300})
    assert workout["sportType"]["sportTypeKey"] == "cycling"
    warm, repeat = workout["workoutSegments"][0]["workoutSteps"]
    assert (warm["targetValueOne"], warm["targetValueTwo"]) == (150.0, 195.0)
    assert warm["targetType"]["workoutTargetTypeKey"] == "power.zone"
    work, easy = repeat["workoutSteps"]
    assert (work["targetValueOne"], work["targetValueTwo"]) == (225.0, 255.0)
    assert work["description"] == "50-60 rpm"
    assert (easy["targetValueOne"], easy["targetValueTwo"]) == (157.0, 173.0)  # 55% ±5%
    mtb = ge.build_ride("🚴 MTB", parse_intervals("- 55m Z1-Z2 HR"), {"lthr": 140, "max_hr": 190})
    (step,) = mtb["workoutSegments"][0]["workoutSteps"]
    assert step["targetType"]["workoutTargetTypeKey"] == "heart.rate.zone"
    assert step["targetValueTwo"] == 124.0


def _events(runtime, events) -> None:
    stored = runtime.raw.put(
        source="intervals_icu",
        dataset="events",
        item_key="calendar",
        payload=json.dumps(events).encode(),
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        write_records(
            conn,
            list(map_events(runtime.raw.load(stored.id))),
            source="intervals_icu",
            raw_item_id=stored.id,
        )
    adopt_icu_plan(runtime.engine)  # the plan is VibeSynergy's (#111)


def test_a_brick_becomes_one_multisport_workout_next_to_its_parts(runtime) -> None:
    thresholds.set_value(runtime.engine, sport="bike", metric="ftp", value=300, today=TODAY)
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=170, today=TODAY)
    base = {"category": "WORKOUT", "start_date_local": "2026-11-08T00:00:00"}
    _events(
        runtime,
        [
            {
                **base,
                "id": 1,
                "type": "Ride",
                "name": "Lange rit Z2 1u45",
                "external_id": "race27:2026-11-07:ride",
                "description": "Gelijkmatig.\n\nWarmup\n- 15m 50-65%\n\nMain set\n- 80m 62-72%",
            },
            {**base, "id": 2, "type": "Ride", "name": "Koffierit", "description": "- 30m 55%"},
            {
                **base,
                "id": 3,
                "type": "Run",
                "name": "Brickloop Z2 20'",
                "external_id": "race27:2026-11-07:brick-run",
                "description": "- 20m Z2 HR",
            },
        ],
    )
    found = ge.desired(runtime.engine, TODAY, ("ride", "run"), 21)
    # Keyed by plan session (#232); the longest ride that day, not the coffee ride.
    brick = found["brick:race27:2026-11-07:ride+race27:2026-11-07:brick-run"]
    assert brick["name"] == "⚡ Lange rit Z2 1u45 + Brickloop Z2 20'"
    assert brick["parts"] == ["race27:2026-11-07:ride", "race27:2026-11-07:brick-run"]
    workout = brick["workout"]
    assert workout["sportType"]["sportTypeKey"] == "multi_sport"
    assert workout["isSessionTransitionEnabled"] is True
    ride, run = workout["workoutSegments"]
    assert (
        ride["sportType"]["sportTypeKey"] == "cycling"
        and run["sportType"]["sportTypeKey"] == "running"
    )
    assert [s["stepOrder"] for s in ride["workoutSteps"]] == [1, 2]
    assert [s["stepOrder"] for s in run["workoutSteps"]] == [3]
    separate = {"race27:2026-11-07:ride", "race27:icu:2", "race27:2026-11-07:brick-run"}
    assert separate <= set(found)  # the separate copies stay (PLAN-7)
    # One sport switched on: no brick.
    assert not any(k.startswith("brick") for k in ge.desired(runtime.engine, TODAY, ("run",), 21))


def test_no_timed_recovery_right_before_lap_or_the_end() -> None:
    """#57: a repeat followed by a lap step skips its last recovery (Garmin's own option)."""
    text = (
        "Warmup\n- Press lap 15m Z1 HR\n\n"
        "Main set\n5x\n- 4m Z3 HR\n- 2m Z1 HR intensity=recovery\n\n"
        "3x\n- 1m Z4 HR\n- 1m intensity=rest\n\n"
        "Cooldown\n- Press lap 10m Z1 HR"
    )
    steps = parse_intervals(text).steps
    trimmed = ge.trim_rest_before_lap(steps)
    # The first repeat is followed by another repeat: unchanged.
    assert [(s["kind"], s.get("times"), s.get("skip_last_rest")) for s in trimmed] == [
        ("warmup", None, None),
        ("repeat", 5, None),
        ("repeat", 3, True),
        ("cooldown", None, None),
    ]
    built = ge._steps(trimmed, ("run", {}))
    assert "skipLastRestStep" not in built[1] and built[2]["skipLastRestStep"] is True
    lone = [{"kind": "work", "duration_s": 60}, {"kind": "rest", "duration_s": 60}]
    assert ge.trim_rest_before_lap(lone) == [{"kind": "work", "duration_s": 60}]


def test_a_triathlon_linked_by_slot_becomes_one_multisport_workout(runtime) -> None:
    """#74: ms1-swim, ms2-ride, ms3-run on one day are one workout in that order."""
    thresholds.set_value(runtime.engine, sport="bike", metric="ftp", value=300, today=TODAY)
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=170, today=TODAY)
    base = {"category": "WORKOUT", "start_date_local": "2026-11-08T00:00:00"}
    _events(
        runtime,
        [
            {**base, "id": 13, "type": "Run", "name": "Loop 20'",
             "external_id": "tri27:2026-11-08:ms3-run", "description": "- 20m Z2 HR"},
            {**base, "id": 11, "type": "Swim", "name": "Zwem 1500",
             "external_id": "tri27:2026-11-08:ms1-swim", "description": "- 1500mtr Z2 Pace"},
            {**base, "id": 12, "type": "Ride", "name": "Fiets 1u",
             "external_id": "tri27:2026-11-08:ms2-ride", "description": "- 60m 70%"},
            {**base, "id": 14, "type": "Ride", "name": "Koffierit", "description": "- 30m 55%"},
        ],
    )  # fmt: skip
    found = ge.desired(runtime.engine, TODAY, ("swim", "ride", "run"), 21)
    parts = ["tri27:2026-11-08:ms1-swim", "tri27:2026-11-08:ms2-ride", "tri27:2026-11-08:ms3-run"]
    tri = found["brick:" + "+".join(parts)]
    assert tri["parts"] == parts
    assert tri["name"] == "⚡ Zwem 1500 + Fiets 1u + Loop 20'"
    workout = tri["workout"]
    assert workout["sportType"]["sportTypeKey"] == "multi_sport"
    assert workout["isSessionTransitionEnabled"] is True and "poolLength" not in workout
    segments = workout["workoutSegments"]
    assert [s["sportType"]["sportTypeKey"] for s in segments] == ["swimming", "cycling", "running"]
    assert [s["segmentOrder"] for s in segments] == [1, 2, 3]
    assert [s["workoutSteps"][0]["stepOrder"] for s in segments] == [1, 2, 3]
    assert {*parts, "tri27:icu:14"} <= set(found)  # the separate copies stay
    assert sum(k.startswith("brick:") for k in found) == 1  # the coffee ride is no brick
    # Swim not delivered: no half triathlon, and the ride and run are no brick either.
    rest = ge.desired(runtime.engine, TODAY, ("ride", "run"), 21)
    assert not any(k.startswith("brick:") for k in rest)


def test_a_duathlon_run_ride_run_keeps_its_order(runtime) -> None:
    base = {"category": "WORKOUT", "start_date_local": "2026-11-09T00:00:00"}
    _events(
        runtime,
        [
            {**base, "id": 21, "type": "Run", "name": "Run 1",
             "external_id": "tri27:2026-11-09:ms1-run", "description": "- 10m Z3 HR"},
            {**base, "id": 22, "type": "Ride", "name": "Ride",
             "external_id": "tri27:2026-11-09:ms2-ride", "description": "- 40m 75%"},
            {**base, "id": 23, "type": "Run", "name": "Run 2",
             "external_id": "tri27:2026-11-09:ms3-run", "description": "- 5m Z3 HR"},
        ],
    )  # fmt: skip
    found = ge.desired(runtime.engine, TODAY, ("ride", "run"), 21)
    (key,) = [k for k in found if k.startswith("brick:")]
    keys = [s["sportType"]["sportTypeKey"] for s in found[key]["workout"]["workoutSegments"]]
    order = ["tri27:2026-11-09:ms1-run", "tri27:2026-11-09:ms2-ride", "tri27:2026-11-09:ms3-run"]
    assert key == "brick:" + "+".join(order) and keys == ["running", "cycling", "running"]


def test_a_long_multisport_name_fits_garmins_80_characters(runtime) -> None:
    """#76: the shared prefix once, the mark included, every part still there."""
    base = {"category": "WORKOUT", "start_date_local": "2026-11-10T00:00:00"}
    sim = "Example-simulatie: "
    _events(
        runtime,
        [
            {**base, "id": 31, "type": "Swim", "name": sim + "zwemmen openwater 1900 m",
             "external_id": "tri27:2026-11-10:ms1-swim", "description": "- 1900mtr Z2 Pace"},
            {**base, "id": 32, "type": "Ride", "name": sim + "fietsen 2u30 op racetempo",
             "external_id": "tri27:2026-11-10:ms2-ride", "description": "- 150m 75%"},
            {**base, "id": 33, "type": "Run", "name": sim + "lopen 45' na de rit",
             "external_id": "tri27:2026-11-10:ms3-run", "description": "- 45m Z3 HR"},
        ],
    )  # fmt: skip
    found = ge.desired(runtime.engine, TODAY, ("swim", "ride", "run"), 21)
    (key,) = [k for k in found if k.startswith("brick:")]
    name = found[key]["name"]
    assert len(name) <= 80 and name.startswith("⚡ Example-simulatie: zwemmen")
    assert name.count(" + ") == 2 and name.count("Example") == 1
    assert found[key]["workout"]["workoutName"] == name


def test_a_swim_counts_with_the_length_of_the_athletes_pool() -> None:
    long = ge.build_swim("x", parse_intervals(SWIM), TABLE, 50)
    assert long["poolLength"] == 50
    third = ge.build_swim("x", parse_intervals("Main set\n- Middel 67mtr Z2 Pace"), TABLE, 33.33)
    (step,) = third["workoutSegments"][0]["workoutSteps"]
    assert (third["poolLength"], step["endConditionValue"]) == (33.33, 66.66)
