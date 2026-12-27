"""What the athlete cannot use shapes the swim drills (#256)."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, timedelta
from functools import partial
from pathlib import Path

import pytest
from sqlalchemy import select

from vibesynergy.query import equipment, plan_builder, swim_drills, workout_library, workout_method

DAY = date(2027, 1, 6)
FINS_AWAY = {"away": [{"item": "fins", "from": "2027-01-04", "to": "2027-01-10"}]}


def _week_of(focus_item: str) -> int:
    """An ISO week whose drill focus names ``focus_item``."""
    plan = workout_method.load(None).settings[workout_method.SWIM_DRILLS]
    for week, focus in enumerate(plan["foci"], start=1):
        if any(focus_item in d["equipment"] for d in plan["focus"][focus]["drills"]):
            return week
    raise AssertionError(focus_item)


def _render(choice: dict, on: date) -> str:
    method = replace(workout_method.load(None), equipment=choice)
    return workout_library.render("swim_technique", "en", method, on=on, week=_week_of("fins"))[
        "text"
    ]


def test_an_item_switched_off_takes_the_plain_cue() -> None:
    method = workout_method.load(None)
    plan = method.settings[workout_method.SWIM_DRILLS]
    focus = swim_drills.focus_for_week(plan, _week_of("fins"))
    drill = next(d for d in plan["focus"][focus]["drills"] if d["equipment"] == ["fins"])
    full = _render({}, DAY)
    without = _render({"off": ["fins"]}, DAY)
    assert drill["cue"]["en"] in full
    assert drill["cue"]["en"] not in without
    assert drill["plain"]["en"] in without
    assert "fins" not in without.splitlines()[0].lower()  # the gear line


def test_a_period_applies_only_on_its_dates() -> None:
    off = _render({"off": ["fins"]}, DAY)
    assert _render(FINS_AWAY, DAY) == off
    assert _render(FINS_AWAY, date(2027, 1, 11)) == _render({}, DAY)


def test_the_setting_is_checked_and_stored() -> None:
    stored = plan_builder.validate({"equipment": {"off": ["fins", "fins"], **FINS_AWAY}})
    assert stored["equipment"] == {"off": ["fins"], **FINS_AWAY}
    for wrong in (
        {"off": "fins"},
        {"off": ["<script>"]},
        {"other": []},
        {"away": [{"item": "fins", "from": "2027-01-10", "to": "2027-01-04"}]},
        {"weights": {"dumbbells": [4, -1]}},
        {"weights": {"plate": 0}},
        {"weights": {"plate": 0.004}},
        {"weights": {"bar": 20}},
    ):
        with pytest.raises(ValueError):
            plan_builder.validate({"equipment": wrong})


def test_a_method_without_data_dir_stays_as_it_is() -> None:
    method = workout_method.load(None)
    assert equipment.athlete(method, None) is method


def test_the_plan_form_saves_the_ticks() -> None:
    from vibesynergy.coach_runner import functions
    from vibesynergy.query import chat_results

    details = functions.clean_details({"settings": {"equipment": {"off": ["fins"]}}})
    change = chat_results.settings_change({"details": details}, {})
    assert change["equipment"] == {"off": ["fins"]}


# --- strength exercises ----------------------------------------------------------------------

NOTHING = {"off": ["barbell", "dumbbells", "cable_machine", "pull_up_bar"]}


def _strength(template: str, choice: dict, on: date = DAY, **params) -> dict:
    method = replace(workout_method.load(None), equipment=choice)
    return workout_library.render(template, "en", method, on=on, **params)


def _line(text: str, code: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(code + " "))


def test_a_strength_workout_without_a_barbell_takes_the_methods_substitute() -> None:
    full = _strength("strength_ms", {})
    without = _strength("strength_ms", {"off": ["barbell"]})
    assert "Fits what you can use" not in full["text"]
    assert "SQUAT/BARBELL_BACK_SQUAT " not in without["text"]
    # The lighter exercise goes with its own repetitions and rest, and the method's sets.
    goblet = _line(without["text"], "SQUAT/GOBLET_SQUAT")
    assert "sets=4 reps=12 rest=90s" in goblet
    assert "DEADLIFT/ROMANIAN_DEADLIFT " in without["text"]  # dumbbells do as well
    assert "Fits what you can use: Goblet squat instead of Back squat, heavy" in without["text"]
    assert abs(without["seconds"] - full["seconds"]) <= 180  # lighter, so shorter rests


def test_a_substitute_you_cannot_use_either_takes_its_own_and_none_is_twice() -> None:
    done = _strength("strength_aa", NOTHING)
    text = done["text"]
    for code in ("SQUAT/GOBLET_SQUAT ", "DEADLIFT/", "PULL_UP/", "ROW/"):
        assert code not in text
    # The goblet squat's and the deadlift's substitutes are in the workout already.
    assert text.count("SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS ") == 1
    assert text.count("HIP_RAISE/SINGLE_LEG_HIP_RAISE ") == 1
    assert "Prone Y raise instead of Lat pulldown; without Goblet squat, Romanian deadlift" in text
    two_down = _strength("strength_ms", NOTHING)["text"]
    assert "SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS " in two_down


def test_strength_equipment_away_applies_on_its_dates_only() -> None:
    away = {"away": [{"item": "barbell", "from": "2027-01-04", "to": "2027-01-10"}]}
    assert _strength("strength_ms", away) == _strength("strength_ms", {"off": ["barbell"]})
    after = _strength("strength_ms", away, on=date(2027, 1, 11))
    assert after["text"] == _strength("strength_ms", {})["text"]


def test_a_limit_also_holds_for_the_substitute() -> None:
    from vibesynergy.query import limits

    rules = [
        {
            "id": "l1",
            "text": "no squats",
            "exercises": [{"code": "SQUAT/GOBLET_SQUAT", "action": limits.EXCLUDE}],
        }
    ]
    method = replace(workout_method.load(None), equipment={"off": ["barbell"]})
    text = workout_library.render("strength_ms", "en", method, limits=rules, on=DAY)["text"]
    assert "SQUAT/" not in text


def test_every_template_keeps_an_exercise_and_every_code_reads() -> None:
    from vibesynergy.query import exercise_library, garmin_strength

    method = workout_method.load(None)
    kit = method.settings[workout_method.STRENGTH_KIT]
    known = {
        code for e in exercise_library.load(None).entries.values() for code in e.get("garmin", [])
    }
    for code, need in kit["needs"].items():
        assert code in known
        assert set(need["any"]) <= set(kit["equipment"])
        if "instead" in need:
            assert need["instead"]["code"] in known
    for tid in method.templates:
        if tid.startswith("strength_"):
            text = _strength(tid, NOTHING)["text"]
            assert garmin_strength.parse_block(text)


def test_an_article_without_the_table_takes_the_seeds() -> None:
    body = workout_method.seed_body()
    start = body.index("\n[strength_kit]\n")
    end = body.index("\n[strength_aa]\n")
    older = workout_method.from_body(body[:start] + body[end:], version=3)
    seed = workout_method.seed_method().settings[workout_method.STRENGTH_KIT]
    assert older.settings[workout_method.STRENGTH_KIT] == seed
    broken = workout_method.from_body(
        body.replace('any = ["barbell"]', 'any = "barbell"', 1), version=3
    )
    assert broken.settings[workout_method.STRENGTH_KIT] == seed
    assert any(p.startswith("strength_kit.needs") for p in broken.problems)


def test_a_limits_own_substitute_also_fits_the_equipment() -> None:
    from vibesynergy.query import limits

    goblet = {"code": "SQUAT/GOBLET_SQUAT", "label": "Goblet squat"}
    rule = {"code": "SQUAT/BARBELL_BACK_SQUAT", "action": limits.EXCLUDE, "instead": goblet}
    rules = [{"id": "l1", "text": "no back squat", "exercises": [rule]}]
    method = replace(workout_method.load(None), equipment={"off": ["dumbbells"]})
    text = workout_library.render("strength_ms", "nl", method, limits=rules, on=DAY)["text"]
    assert "SQUAT/GOBLET_SQUAT " not in text
    assert "SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS " in text
    assert "Aangepast aan je materiaal: Step-ups kniehoogte in plaats van Goblet squat." in text


def _swap_to_goblet(**step_ups) -> list[dict]:
    from vibesynergy.query import limits

    goblet = {"code": "SQUAT/GOBLET_SQUAT", "label": "Goblet squat"}
    swap = {"code": "SQUAT/BARBELL_BACK_SQUAT", "action": limits.EXCLUDE, "instead": goblet}
    other = {"code": "SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS", **step_ups}
    return [{"id": "l1", "text": "my knee", "exercises": [swap, other]}]


def test_a_limit_also_holds_for_what_the_equipment_puts_in_its_substitutes_place() -> None:
    from vibesynergy.query import limits

    method = replace(workout_method.load(None), equipment={"off": ["dumbbells"]})
    rules = _swap_to_goblet(action=limits.EXCLUDE)
    text = workout_library.render("strength_ms", "en", method, limits=rules, on=DAY)["text"]
    assert "SQUAT/" not in text
    assert "without Goblet squat" in text
    rules = _swap_to_goblet(action=limits.ADJUST, said="slowly down")
    text = workout_library.render("strength_ms", "en", method, limits=rules, on=DAY)["text"]
    assert "slowly down" in _line(text, "SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS")


def test_a_fitted_workout_is_recognised_as_the_templates() -> None:
    from vibesynergy.query import workout_rerender

    methods = [workout_method.load(None)]
    for lang in ("nl", "en"):
        method = replace(methods[0], equipment={"off": ["barbell", "pull_up_bar"]})
        done = workout_library.render("strength_mt_a", lang, method, on=DAY)
        found = workout_rerender.recognise(done["name"], DAY, done["text"], methods)
        assert found and found["id"] == "strength_mt_a" and found["lang"] == lang
        by_hand = done["text"].replace("SQUAT/GOBLET_SQUAT sets=3", "SQUAT/GOBLET_SQUAT sets=9")
        assert by_hand != done["text"]
        assert workout_rerender.recognise(done["name"], DAY, by_hand, methods) is None


def test_a_session_moved_or_eased_after_writing_is_written_for_its_new_day() -> None:
    away = {"away": [{"item": "barbell", "from": "2027-01-04", "to": "2027-01-04"}]}
    method = replace(workout_method.load(None), equipment=away)
    monday, tuesday = date(2027, 1, 4), date(2027, 1, 5)
    made = plan_builder._render(monday, 0, "strength", "strength_ms", {}, method)
    assert "SQUAT/GOBLET_SQUAT " in made["description"]
    moved, eased = equipment.refit(
        [{**made, "date": tuesday.isoformat()}, plan_builder._ease(made, method)], method
    )
    assert "SQUAT/BARBELL_BACK_SQUAT " in moved["description"]
    assert eased["template"] == "strength_sm" and "SQUAT/GOBLET_SQUAT " in eased["description"]


def test_the_season_fits_every_session_to_the_day_it_ends_up_on(runtime) -> None:
    """With a barbell that is away on Mondays and Tuesdays only."""
    from datetime import timedelta

    from strength_kb import seed_strength

    from vibesynergy.portal import prefs

    seed_strength(runtime)
    data_dir = runtime.settings.data_dir
    first = date(2027, 1, 4)  # a Monday
    away = [
        {
            "item": "barbell",
            "from": (first + timedelta(weeks=w)).isoformat(),
            "to": (first + timedelta(weeks=w, days=1)).isoformat(),
        }
        for w in range(20)
    ]
    settings = {
        "goal": {"new": {"name": "Hometown 70.3", "date": "2027-05-16"}},
        "sport": "triathlon",
        "distance": "middle",
        "type": "road",
        "hours_min": 6,
        "hours_max": 10,
        "rhythm": "3:1",
        "taper_weeks": 2,
        "strength": True,
        "equipment": {"away": away},
    }
    prefs.save(data_dir, {"plan_builder": settings})
    season = plan_builder.draft(runtime.engine, data_dir, date(2027, 1, 1))
    seen = {True: 0, False: 0}
    for s in (s for w in season["weeks"] for s in w["sessions"] if s["sport"] == "strength"):
        off = equipment.unavailable({"away": away}, date.fromisoformat(s["date"]))
        seen[bool(off)] += 1
        if off:
            assert "SQUAT/BARBELL_BACK_SQUAT " not in s["description"], s["date"]
        else:
            assert "Aangepast aan je materiaal" not in s["description"], s["date"]
    assert all(seen.values()), seen


STEP_UPS = "SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS"
OWN = {"weights": {"dumbbells": [4, 7.5, 12.5], "plate": 2.5}}
BARBELL_AWAY = {"away": [{"item": "barbell", "from": "2027-01-04", "to": "2027-01-10"}]}


@pytest.mark.parametrize(
    ("code", "choice", "kg", "expected"),
    [
        ("SQUAT/GOBLET_SQUAT", OWN, 11.0, (True, 7.5)),
        ("SQUAT/GOBLET_SQUAT", OWN, 12.5, (True, 12.5)),
        ("SQUAT/GOBLET_SQUAT", OWN, 3.0, (True, None)),  # the lightest is too heavy
        ("SQUAT/BARBELL_BACK_SQUAT", OWN, 63.0, (True, 60.0)),  # two plates of 2.5 kg
        ("DEADLIFT/ROMANIAN_DEADLIFT", OWN, 63.0, (True, 60.0)),
        ("DEADLIFT/ROMANIAN_DEADLIFT", OWN | {"off": ["barbell"]}, 11.0, (True, 7.5)),
        # Away for a while: the history is the barbell's, no guide for one dumbbell.
        ("DEADLIFT/ROMANIAN_DEADLIFT", OWN | BARBELL_AWAY, 62.0, (False, None)),
        ("PULL_UP/LAT_PULLDOWN", OWN, 11.0, (False, None)),  # a machine
        ("SQUAT/BARBELL_BACK_SQUAT", {"weights": {"dumbbells": [4]}}, 63.0, (False, None)),
        ("SQUAT/GOBLET_SQUAT", {"weights": {"plate": 2.5}}, 11.0, (False, None)),
        # 10 lb, kept as 4.54 kg, against a load of exactly 10 lb.
        ("SQUAT/GOBLET_SQUAT", {"weights": {"dumbbells": [4.54]}}, 4.5359237, (True, 4.54)),
        # Step-ups need nothing by the method; with dumbbells switched off: without weight.
        (STEP_UPS, {"off": ["dumbbells"]}, 10.0, (True, None)),
        (STEP_UPS, OWN, 10.0, (True, 7.5)),
        (STEP_UPS, {}, 10.0, (False, None)),
    ],
)
def test_a_load_is_rounded_down_to_the_athletes_own_weights(code, choice, kg, expected) -> None:
    needs = workout_method.load(None).settings[workout_method.STRENGTH_KIT]["needs"]
    assert equipment.liftable(kg, [code], needs, choice, DAY) == expected


def test_own_weights_are_stored_in_order_once_and_a_change_keeps_the_rest() -> None:
    stored = equipment.validate({"weights": {"dumbbells": [10, 4, 10.0], "plate": 1.25}})
    assert stored == {"weights": {"dumbbells": [4.0, 10.0], "plate": 1.25}}
    change = plan_builder.validate({"equipment": {"weights": {"plate": 2.5}}})
    after = plan_builder.merge_settings({"equipment": {"off": ["fins"], **stored}}, change)
    assert after["equipment"] == {
        "off": ["fins"],
        "weights": {"dumbbells": [4.0, 10.0], "plate": 2.5},
    }
    cleared = equipment.validate({"weights": {"dumbbells": [], "plate": None}})
    after = equipment.merge(stored, cleared)
    assert after == {"weights": {"dumbbells": [], "plate": None}}
    needs = workout_method.load(None).settings[workout_method.STRENGTH_KIT]["needs"]
    for code in ("SQUAT/GOBLET_SQUAT", "SQUAT/BARBELL_BACK_SQUAT"):
        assert equipment.liftable(20, [code], needs, after, DAY) == (False, None)


# --- mobility and core ------------------------------------------------------------------------

LIGHT = {"off": ["band", "foam_roller"]}


def _light_templates(method) -> list[str]:
    return [t for t in method.templates if t.startswith(("mobility_", "core_"))]


def test_a_mobility_session_without_a_band_or_roller_takes_the_methods_substitute() -> None:
    full, without = _strength("mobility_ankle", {}), _strength("mobility_ankle", LIGHT)
    assert "Gear: mat, band, foam roller" in full["text"]
    assert "Gear: mat\n" in without["text"]
    assert (
        "Fits what you can use: Single-leg calf raise instead of Foam roll calf; "
        "Knee to wall instead of Knee to wall with a band on the ankle." in without["text"]
    )
    assert "CALF_RAISE/SINGLE_LEG_STANDING_CALF_RAISE sets=2 reps=10 side=both" in without["text"]
    assert abs(full["seconds"] - without["seconds"]) <= 120


def test_an_exercise_without_a_substitute_is_left_out_and_the_cue_follows() -> None:
    text = _strength("mobility_activate_swim", {"off": ["band"]})["text"]
    assert "with a light band" not in text.split("[garmin]")[0]
    assert "BANDED_EXERCISES/EXTERNAL_ROTATION" not in text
    assert "without Band external rotation, elbow against your side.\n" in text


def test_no_light_session_names_what_you_do_not_have() -> None:
    from vibesynergy.query import exercise_library, garmin_strength, gear_line

    method = workout_method.load(None)
    library = exercise_library.load(None)
    assert set(workout_method.light_kit(method)) == {"band", "foam_roller", "dumbbells"}
    kinds = {"band": "band", "foam roller": "foam_roller"}
    for tid in _light_templates(method):
        for exercise in method.values(tid)["exercises"]:
            for lang in ("nl", "en"):
                label = workout_method.word(exercise["label"], lang)
                # "Easier: no band" is a variant, not a need.
                named = gear_line.found([{"cue": label}], tid.split("_")[0])
                needs = {kinds[g] for g in named if g in kinds}
                assert needs <= set((exercise.get("kit") or {}).get("any", [])), (tid, label)
                swap = (exercise.get("kit") or {}).get("instead")
                if swap:
                    label = workout_method.word(swap["label"], lang)
                    assert exercise_library.resolve(library, swap["code"], label), (tid, label)
        for lang in ("nl", "en"):
            fitted = replace(method, equipment=LIGHT)
            text = workout_library.render(tid, lang, fitted, on=DAY)["text"]
            block = text.split("[garmin]\n")[1]
            assert garmin_strength.parse_block(text)
            assert not set(gear_line.found([{"cue": block}], tid.split("_")[0])) & set(kinds)
            first = text.splitlines()[0]
            assert not any(word in first for word in ("band", "roller")), (tid, first)


def test_a_band_that_is_away_applies_on_its_dates_only() -> None:
    away = {"away": [{"item": "band", "from": "2027-01-04", "to": "2027-01-04"}]}
    method = replace(workout_method.load(None), equipment=away)
    monday, tuesday = date(2027, 1, 4), date(2027, 1, 5)
    made = plan_builder._render(monday, 0, "core", "core_hip_stability", {}, method)
    assert "LATERAL_BAND_WALKS" not in made["description"]
    (moved,) = equipment.refit([{**made, "date": tuesday.isoformat()}], method)
    assert "LATERAL_BAND_WALKS" in moved["description"]


def test_a_fitted_light_workout_is_recognised_as_the_templates() -> None:
    from vibesynergy.query import workout_rerender

    methods = [workout_method.load(None)]
    method = replace(methods[0], equipment={"off": ["foam_roller", "fins"]})
    done = workout_library.render("mobility_ankle", "nl", method, on=DAY)
    found = workout_rerender.recognise(done["name"], DAY, done["text"], methods)
    assert found and found["id"] == "mobility_ankle"


def test_a_kit_in_the_wrong_form_is_reported() -> None:
    body = workout_method.seed_body().replace('any = ["foam_roller"]', 'any = "foam_roller"', 1)
    broken = workout_method.from_body(body, version=3)
    assert "mobility_ankle.exercises has the wrong form" in broken.problems


# --- a ride without a power meter ---------------------------------------------------------------

NO_POWER = {"off": ["power_meter"]}


def _ride(template: str, choice: dict, lang: str = "en") -> str:
    method = replace(workout_method.load(None), equipment=choice)
    return workout_library.render(template, lang, method, on=DAY)["text"]


def test_a_ride_goes_by_heart_rate_without_a_power_meter() -> None:
    full, without = (_ride("ride_endurance", choice) for choice in ({}, NO_POWER))
    assert "62-72%" in full and "LTHR" not in full and not equipment.touched(full)
    # 62-72% FTP lies in Coggan's level 2: 69-83% of the threshold heart rate.
    assert "73-81% LTHR" in without and "62-72%" not in without
    assert "Fits what you can use: by heart rate instead of power." in without
    assert "op hartslag in plaats van vermogen" in _ride("ride_endurance", NO_POWER, "nl")
    away = {"away": [{"item": "power_meter", "from": "2027-01-04", "to": "2027-01-10"}]}
    assert _ride("ride_endurance", away) == without


def test_the_hardest_ride_goes_on_feel_and_a_single_value_becomes_a_range() -> None:
    text = _ride("ride_vo2", NO_POWER)
    assert "100-108%" not in text and "RPE 8-9" in text
    assert "55-62% LTHR" in text or "LTHR" in text
    for template in workout_method.load(None).templates:
        if template.startswith("ride_") and template != "ride_ftp_test":
            for line in _ride(template, NO_POWER).splitlines():
                assert not line.startswith("- ") or "%" not in line or "LTHR" in line, line


def test_an_ftp_test_is_not_converted() -> None:
    assert _ride("ride_ftp_test", NO_POWER) == _ride("ride_ftp_test", {})


def test_a_wrong_ride_power_table_takes_the_seeds() -> None:
    seed = workout_method.seed_method()
    body = workout_method.seed_body() or ""
    for wrong in ("band = 5\nnote", "heart_rate = [[45, 55], [55, 68]"):
        found = workout_method.from_body(body.replace(wrong, "x = 1\n" + wrong, 1), version=2)
        assert found.settings[workout_method.RIDE_POWER] == seed.settings[workout_method.RIDE_POWER]
        assert "ride_power has the wrong form" in found.problems


def test_no_ftp_test_is_planned_without_a_power_meter(runtime) -> None:
    from test_recent_start import _kb, _plan, _season, _settings

    _kb(runtime)
    _plan(runtime, [("base", "recovery")])
    found = {}
    for name, choice in (("with", {}), ("without", NO_POWER)):
        _settings(runtime, equipment=choice)
        season = _season(runtime)
        sessions = [s for w in season["weeks"] for s in w["sessions"]]
        found[name] = {s["template"] for s in sessions}
        rides = [s["description"] for s in sessions if s["template"] == "ride_endurance"]
        assert rides and all(("LTHR" in text) is bool(choice) for text in rides)
    assert "ride_ftp_test" in found["with"]
    assert "ride_ftp_test" not in found["without"]


def test_a_method_that_needs_power_is_greyed_with_its_reason() -> None:
    options = {"method": [{"value": "a", "no_power": True}, {"value": "b"}]}
    found = plan_builder.form_reasons("method", options, {}, DAY)
    assert list(found) == ["a"]
    assert found["a"]["text"] == "Needs a power meter or smart trainer."


def test_the_watch_gets_a_rides_heart_rate_in_beats() -> None:
    from vibesynergy.query import garmin_endurance

    step = {"kind": "work", "target": {"type": "pct_lthr", "low": 70, "high": 80}}
    assert garmin_endurance._target(step, "ride", {"lthr": 160.0})["range"] == (112.0, 128.0)


def test_an_ftp_test_moves_off_a_day_without_a_power_meter() -> None:
    iso = DAY.isoformat()
    away = {"away": [{"item": "power_meter", "from": iso, "to": iso}]}
    method = replace(workout_method.load(None), equipment=away)
    no_power = partial(plan_builder._no_test, DAY, method)
    assert no_power("ride_ftp_test") == {0}
    for sport, test, stays in (
        ("ride:test", "ride_ftp_test", False),
        ("ride:test", "ride_endurance", True),  # one by heart rate
        ("run:test", "run_test", True),
    ):
        specs = [(0, sport, test, None, "test")]
        found = plan_builder._test_days(specs, {}, frozenset(), no_power)
        assert (found[0][0] == 0) is stays


def test_a_fixed_ride_goes_by_what_is_there_on_its_own_day() -> None:
    iso = DAY.isoformat()
    away = {"away": [{"item": "power_meter", "from": iso, "to": iso}]}
    method = replace(workout_method.load(None), equipment=away)
    moment = {"kind": "ride", "name": "Club", "time": "morning", "load": "easy", "minutes": 90}
    texts = [plan_builder._moment_text(moment, method, DAY + timedelta(days=n))[0] for n in (0, 1)]
    assert ["LTHR" in text for text in texts] == [True, False]


def test_a_hard_step_on_feel_keeps_its_load() -> None:
    from vibesynergy.query import own_load, planned_load

    inputs = own_load.Inputs(250.0, None, None, {}, {}, 50.0)
    felt = {"kind": "work", "duration_s": 480, "cue": "RPE 8-9"}
    power = {
        "kind": "work",
        "duration_s": 480,
        "target": {"type": "pct_ftp", "low": 100, "high": 108},
    }
    loads = [planned_load.step_load(step, "ride", inputs) for step in (felt, power)]
    assert abs(loads[0] - loads[1]) < 1
    assert planned_load.step_load(felt, "run", inputs) < loads[0]


def test_a_ride_without_a_known_lthr_says_what_it_asks() -> None:
    from vibesynergy.query import garmin_endurance

    step = {"kind": "work", "duration_s": 60, "target": {"type": "pct_lthr", "low": 70, "high": 80}}
    assert garmin_endurance._step(step, ("ride", {}))["description"] == "70-80% LTHR"


def test_an_ftp_test_without_another_day_becomes_the_ride_for_it() -> None:
    away = {"away": [{"item": "power_meter", "from": "2027-01-04", "to": "2027-01-09"}]}
    method = replace(workout_method.load(None), equipment=away)
    done = workout_library.render("ride_ftp_test", method.lang, method)
    week = [
        {
            "date": day,
            "template": "ride_ftp_test",
            "params": done["params"],
            "role": "test",
            "description": done["text"],
        }
        for day in ("2027-01-09", "2027-01-10")
    ]
    swapped, kept = equipment.refit(week, method)
    assert (swapped["template"], swapped["role"]) == ("ride_endurance", "easy")
    assert swapped["instead_of"]["id"] == "ride_ftp_test"
    assert kept == week[1]


def test_a_zone_ride_gets_no_target_from_the_running_lthr() -> None:
    from vibesynergy.query import garmin_endurance

    zone = {"target": {"type": "hr_zone", "low": 1, "high": 2}}
    share = {"target": {"type": "pct_lthr", "low": 70, "high": 80}}
    assert garmin_endurance._target(zone, "ride", {"run_lthr": 160.0}) == {}
    assert garmin_endurance._target(share, "ride", {"run_lthr": 160.0})["range"] == (112.0, 128.0)


def test_a_hill_session_goes_on_the_flat_without_a_hill() -> None:
    from vibesynergy.query import safety_floor

    found = workout_method.load(None)
    templates = dict(found.templates)
    for article in ("method-lydiard", "method-norwegian"):
        path = Path(__file__).parents[1] / "docs/plan-methods" / f"{article}.md"
        data, _ = workout_method.parse(path.read_text())
        templates |= (data or {})["templates"]
    base = replace(found, lang="en", templates=templates)
    away = {"away": [{"item": "hills", "from": DAY.isoformat(), "to": DAY.isoformat()}]}
    for tid in ("run_hills", "lydiard_hills", "nor_hills"):
        up = workout_library.render(tid, "en", base, on=DAY)
        flat = workout_library.render(tid, "en", replace(base, equipment=away), on=DAY)
        assert flat["name"].startswith("Flat intervals")
        assert safety_floor.title_band(flat["name"]) == "hard"
        assert (
            "Uphill" not in flat["text"]
            and "Hill" not in flat["text"]
            and equipment.touched(flat["text"])
        )
        assert (flat["seconds"], flat["params"]) == (up["seconds"], up["params"])
        week = [{"date": DAY.isoformat(), "template": tid, **up, "description": up["text"]}]
        [there] = equipment.refit(week, replace(base, equipment=away))
        assert (there["name"], there["description"]) == (flat["name"], flat["text"])


def test_a_week_without_a_pool_keeps_its_swims_apart() -> None:
    away = {"away": [{"item": "pool", "from": "2027-01-04", "to": "2027-01-06"}]}
    method = replace(workout_method.load(None), equipment=away)
    week = [
        {"date": "2027-01-06", "sport": "swim"},
        {"date": "2027-01-06", "sport": "swim", "fixed": True},
        {"date": "2027-01-06", "sport": "run"},
        {"date": "2027-01-07", "sport": "swim"},
    ]
    assert equipment.without_pool(week, method) == (week[1:], week[:1])
    assert equipment.without_pool(week, None) == (week, [])
    assert plan_builder._no_test(date(2027, 1, 4), method, "swim_css_test") == {0, 1, 2}


def test_a_season_leaves_the_swims_out_without_a_pool_and_keeps_them_for_later(runtime) -> None:
    from vibesynergy.portal import prefs
    from vibesynergy.query import equipment_plan, plan_checks, plan_model
    from vibesynergy.query.plan_revision import LEFT_OUT
    from vibesynergy.store.schema import plan_week

    data_dir, today = runtime.settings.data_dir, date(2027, 1, 1)
    first, last = date(2027, 1, 11), date(2027, 1, 24)
    away = [{"item": "pool", "from": first.isoformat(), "to": last.isoformat()}]
    settings = {
        "goal": {"new": {"name": "Hometown 70.3", "date": "2027-05-16"}},
        "sport": "triathlon",
        "distance": "middle",
        "type": "road",
        "hours_min": 6,
        "hours_max": 10,
        "rhythm": "3:1",
        "taper_weeks": 2,
        "strength": False,
        "tests": True,
    }
    prefs.save(data_dir, {"plan_builder": settings})
    whole = plan_builder.draft(runtime.engine, data_dir, today)
    prefs.save(data_dir, {"plan_builder": {**settings, "equipment": {"away": away}}})
    season = plan_builder.draft(runtime.engine, data_dir, today)
    for w, full in zip(season["weeks"], whole["weeks"], strict=True):
        swims = [s for s in w["sessions"] if s["sport"] == "swim"]
        if first.isoformat() <= w["start"] <= last.isoformat():
            assert not swims and w["left_out"]
            assert w["hours"] < full["hours"]
        else:
            assert swims or not [s for s in full["sessions"] if s["sport"] == "swim"]
            assert not w["left_out"]
    assert [n for n in season["notes"] if n["kind"] == "equipment"]

    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=date(2026, 12, 28),
        end=date(2027, 5, 16),
        reason="new season",
        author="athlete",
    )
    build = partial(
        plan_builder.apply,
        runtime.engine,
        data_dir,
        today,
        reason="made up",
        author="athlete",
        cause={"kind": "settings"},
        horizon_end=date(2027, 1, 31),
    )
    build()
    plan_id = plan_model.current_plan_id(runtime.engine)

    def swims(marked: bool = False) -> dict[str, str]:
        rows = equipment_plan._rows(runtime.engine, plan_id, first, last, status=None)
        return {
            k: r["status"]
            for k, r in rows.items()
            if r["sport"] == "Swim" and (not marked or r["workout"].get(LEFT_OUT))
        }

    def hours() -> list[float]:
        with runtime.engine.connect() as conn:
            query = select(plan_week.c.hours, plan_week.c.monday).order_by(plan_week.c.monday)
            return [
                r.hours.get("swim", 0) for r in conn.execute(query) if first <= r.monday <= last
            ]

    assert swims() and set(swims().values()) == {"skipped"}
    assert build()["revision"] is None  # the same choice changes nothing
    low = hours()
    # The plan check judges those weeks, without the rules about their swims.
    read = plan_checks.stored(runtime.engine, data_dir)
    assert not read.closed_weeks
    found = plan_checks.plan_findings(read)["findings"]
    weeks = {"2027-01-11", "2027-01-18"}
    assert not [
        f
        for f in found
        if f["id"] == "week.complete" and f["where"].get("monday") in weeks and "swim" in f["seen"]
    ]
    assert [w["start"] for w in read.season["weeks"] if w["left_out"]] == [
        "2027-01-11",
        "2027-01-18",
    ]

    # Swims the season no longer wants stay out when the pool is back.
    def day(ident: str) -> int:
        return date.fromisoformat(ident.split(":")[1]).weekday()

    old = day(min(swims()))
    settings["training_days"] = [d for d in range(7) if d != old]
    prefs.save(data_dir, {"plan_builder": {**settings, "equipment": {"away": away}}})
    build()
    out = {k for k, v in swims(marked=True).items() if v == "skipped"}
    assert out and old not in {day(k) for k in out}
    done = equipment_plan.save(runtime, [], [], today)
    assert done["back"] == len(out)
    assert {k for k, v in swims().items() if v == "planned"} == out
    # The week's hours are those of a plan built with a pool.
    built = plan_builder.draft(runtime.engine, data_dir, today)["weeks"]
    full = [
        w["sports"]["swim"] for w in built if first.isoformat() <= w["start"] <= last.isoformat()
    ]
    assert hours() == pytest.approx(full, abs=0.05) and low != full


def test_a_method_that_needs_a_pool_is_greyed_with_its_reason() -> None:
    options = {"method": [{"value": "a", "no_pool": True}, {"value": "b"}]}
    found = plan_builder.form_reasons("method", options, {}, DAY)
    assert list(found) == ["a"] and found["a"]["text"] == "Needs a swimming pool."


def test_a_plan_without_a_pool_says_so_and_keeps_its_swim_tests_for_later(runtime) -> None:
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_changes, plan_revision

    data_dir, today = runtime.settings.data_dir, date(2027, 1, 1)
    settings = {
        "goal": {"new": {"name": "Hometown 70.3", "date": "2027-05-16"}},
        "sport": "triathlon",
        "distance": "middle",
        "type": "road",
        "hours_min": 6,
        "hours_max": 10,
        "rhythm": "3:1",
        "taper_weeks": 2,
        "strength": False,
        "tests": True,
    }
    prefs.save(data_dir, {"plan_builder": settings})
    whole = plan_builder.draft(runtime.engine, data_dir, today)
    prefs.save(data_dir, {"plan_builder": {**settings, "equipment": {"off": ["pool"]}}})
    season = plan_builder.draft(runtime.engine, data_dir, today)

    def tests(weeks, key: str) -> list[str]:
        return [
            s["date"]
            for w in weeks
            for s in w[key]
            if s["sport"] == "swim" and s.get("role") == "test"
        ]

    assert tests(whole["weeks"], "sessions")
    assert tests(season["weeks"], "left_out") == tests(whole["weeks"], "sessions")
    # The week is short of its hours for want of a pool, not of the limits.
    assert not [
        n for n in season["notes"] if n["kind"] == "limits" and "zwem" in str(n.get("text")).lower()
    ]
    [note] = [n for n in season["notes"] if n["kind"] == "equipment"]
    assert note["text"] in plan_revision._entry_text("made up", [note])
    assert [w["text"] for w in plan_changes._warnings([note])] == [note["text"]]


def test_the_length_of_the_pool() -> None:
    from vibesynergy.query.plan_builder import InputError

    assert equipment.validate({"pool_m": 33.333})["pool_m"] == 33.33
    assert equipment.validate({"pool_m": None})["pool_m"] is None
    assert equipment.pool_m({}) == equipment.pool_m({"pool_m": None}) == 25
    for wrong in (9, 101, True, "25", float("nan")):
        with pytest.raises(InputError):
            equipment.validate({"pool_m": wrong})
    assert [equipment.whole_lengths(m, 33.33) for m in (10, 50, 100, 400)] == [33, 67, 100, 400]
    assert [equipment.whole_lengths(m, 20) for m in (50, 100)] == [60, 100]


def test_swims_on_whole_lengths_but_a_test_keeps_its_distances() -> None:
    method = workout_method.load(None)
    for name in ("swim_css_test", "swim_endurance", "swim_technique", "swim_continuous"):
        usual = workout_library.render(name, "en", method, on=DAY)
        for pool in (20, 25, 30, 33.33, 50):
            fitted = replace(method, equipment={"pool_m": pool})
            done = workout_library.render(name, "en", fitted, on=DAY)
            if name == "swim_css_test":
                assert (done["text"], done["name"]) == (usual["text"], usual["name"])
                continue
            assert done["pool_m"] == pool
            sets = [int(m) for m in re.findall(r"(\d+)mtr", done["text"])]
            assert sets and all(abs(m - round(m / pool) * pool) < 1 for m in sets)
    fitted = replace(method, equipment={"pool_m": 30})
    assert "2490 m" in workout_library.render("swim_continuous", "en", fitted)["name"]


def test_a_swim_for_another_pool_is_recognised_without_its_stamp() -> None:
    from vibesynergy.query import workout_rerender

    method = workout_method.load(None)
    for pool in (20, 30, 33, 33.33, 50):
        for name in ("swim_endurance", "swim_technique"):
            fitted = replace(method, equipment={"pool_m": pool})
            week = {"week": DAY.isocalendar()[1]} if name == "swim_technique" else {}
            done = workout_library.render(name, "en", fitted, on=DAY, **week)
            found = workout_rerender.recognise(done["name"], DAY, done["text"], [method])
            assert found and found["id"] == name, (pool, name)


def test_the_swims_of_a_built_season_follow_another_pool(runtime) -> None:
    from vibesynergy.portal import prefs
    from vibesynergy.query import equipment_plan, plan_model

    data_dir, today = runtime.settings.data_dir, date(2027, 1, 1)
    settings = {
        "goal": {"new": {"name": "Hometown 70.3", "date": "2027-05-16"}},
        "sport": "triathlon",
        "distance": "middle",
        "type": "road",
        "hours_min": 6,
        "hours_max": 10,
        "strength": False,
        "tests": False,
        "equipment": {"pool_m": 30},
    }
    prefs.save(data_dir, {"plan_builder": settings})
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=date(2026, 12, 28),
        end=date(2027, 5, 16),
        reason="new season",
        author="athlete",
    )
    plan_builder.apply(
        runtime.engine,
        data_dir,
        today,
        reason="made up",
        author="athlete",
        cause={"kind": "settings"},
        horizon_end=date(2027, 1, 31),
    )
    plan_id = plan_model.current_plan_id(runtime.engine)

    def swims() -> list[dict]:
        rows = equipment_plan._rows(
            runtime.engine, plan_id, date(2027, 1, 2), date(2027, 1, 15)
        ).values()
        return [r for r in rows if r["sport"] == "Swim"]

    before = swims()
    assert before and all(r["workout"]["template"]["pool_m"] == 30 for r in before)
    assert equipment_plan.save(runtime, [], [], today, pool_m=50)["changed"] == len(before)
    for row in swims():
        metres = [int(m) for m in re.findall(r"(\d+)mtr", plan_model.session_text(row))]
        assert metres and all(m % 50 == 0 for m in metres)
        assert all(int(n) % 50 == 0 for n in re.findall(r"x(\d+)", row["name"]))
