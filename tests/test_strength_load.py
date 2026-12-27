"""Strength loads (#448): every weight follows the knowledge base's decision order.

Synthetic history only: made-up sessions, weights and ids.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import anyio
import pytest
from mcp import Client

from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.query import exercise_library, garmin_strength, plan_lint, plan_model
from vibesynergy.query import strength_load as sl
from vibesynergy.sources.garmin import mappers
from vibesynergy.store.raw import RawRecord
from vibesynergy.store.schema import activity

DAY = date(2026, 11, 30)  # the planned session
GOBLET = ("SQUAT", "GOBLET_SQUAT")
BACK = ("SQUAT", "BARBELL_BACK_SQUAT")


def _session(rt, source_id: str, day: date, sets: list[tuple], rpe: int | None = None) -> None:
    """A done Garmin strength session: sets of (exercise, weight kg, reps)."""
    stored = rt.raw.put(
        source="garmin",
        dataset="activities",
        item_key=source_id,
        payload=json.dumps({"id": source_id}).encode(),
        content_type="application/json",
    )
    loads = [{"category": c, "name": n, "reps": reps, "weight_kg": kg} for (c, n), kg, reps in sets]
    extra: dict = {"exercise_loads": loads}
    if rpe is not None:
        extra["rpe"] = rpe * 10  # Garmin's 10-100
    start = datetime(day.year, day.month, day.day, 17, tzinfo=UTC)
    with rt.engine.begin() as conn:
        conn.execute(
            activity.insert().values(
                source="garmin",
                source_id=source_id,
                subject_id=1,
                start_utc=start,
                tz_offset_s=3600,
                local_date=day,
                sport="strength_training",
                name="Kracht",
                elapsed_s=2700,
                moving_s=2700,
                extra=extra,
                raw_item_id=stored.id,
                updated_at=start,
            )
        )


def _suggest(rt, exercise: str, reps: int = 8, on: date = DAY) -> dict:
    data = sl.loads(rt.engine, on, exercise=exercise, reps=reps)
    (found,) = data["loads"]
    return found


def test_the_method_reads_from_its_seed() -> None:
    method = sl.load(None)
    assert method.source == "seed"
    assert method.percent(10) == 75
    assert method.percent(11) == pytest.approx(72.5)  # between the table's rows
    assert method.rir(8) == 2 and method.rir(None) == 2 and method.rir(3) == 5


def test_a_broken_article_names_its_problems() -> None:
    values, problems = sl.parse("```toml\n[windows]\nrecent_weeks = 6\n```\n")
    assert values is None
    assert "windows.history_weeks must be a number" in problems


def test_step_1_recent_converts_the_last_set(runtime) -> None:
    # 20 kg x 12 at RPE 7 (3 in reserve) two weeks ago: 15 to failure, 65 % of 1RM.
    _session(runtime, "1001", DAY - timedelta(days=14), [(GOBLET, 20.0, 12)], rpe=7)
    found = _suggest(runtime, "goblet_squat", reps=8)
    # 8 reps with 2 in reserve is 75 %: 30.8 kg x 0.75 = 23.1, rounded down to 22.5.
    assert (found["step"], found["source"], found["weight_kg"]) == (1, "recent", 22.5)
    assert found["tokens"] == "weight=22.5kg src=recent"
    assert found["from"]["weight_kg"] == 20.0 and found["from"]["effort_known"]


def test_the_athletes_own_weights_decide_the_load(runtime, monkeypatch) -> None:
    from vibesynergy.core import localisation
    from vibesynergy.portal import prefs

    monkeypatch.setattr(localisation, "_active", runtime.settings)
    monkeypatch.setattr(localisation, "_cache", None)
    _session(runtime, "1", DAY - timedelta(days=7), [(GOBLET, 20.0, 10)], rpe=8)
    usual = _suggest(runtime, "goblet_squat")["weight_kg"]
    for own, weight in (([8, 14, 20, 24], "20kg"), ([24, 32], "bw"), ([], f"{usual:g}kg")):
        choice = {"equipment": {"weights": {"dumbbells": own}}}
        prefs.save(runtime.settings.data_dir, {"plan_builder": choice})
        found = _suggest(runtime, "goblet_squat")
        assert found["tokens"] == f"weight={weight} src=recent"
        assert ("too heavy" in found["why"]) == found["too_heavy"] == (weight == "bw")


def test_step_ups_go_without_weight_when_the_dumbbells_are_switched_off(
    runtime, monkeypatch
) -> None:
    from vibesynergy.core import localisation
    from vibesynergy.portal import prefs

    monkeypatch.setattr(localisation, "_active", runtime.settings)
    monkeypatch.setattr(localisation, "_cache", None)
    code = "SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS"
    library = exercise_library.load(None)
    _session(runtime, "1", DAY - timedelta(days=7), [(tuple(code.split("/")), 10.0, 15)], rpe=8)
    exercise = sl.resolve(library, code)
    assert _suggest(runtime, exercise)["weight_kg"]
    prefs.save(runtime.settings.data_dir, {"plan_builder": {"equipment": {"off": ["dumbbells"]}}})
    assert _suggest(runtime, exercise)["tokens"].startswith("weight=bw ")


def test_a_light_weight_is_never_rounded_up() -> None:
    method, library = sl.load(None), exercise_library.load(None)
    known = sl.History(DAY)
    for last, allowed in ((2.0, 2.0), (0.04, None)):
        known.records["goblet_squat"] = [
            sl.Record("goblet_squat", DAY - timedelta(days=7), last, 8, 2.0, "session")
        ]
        held = sl.suggest(method, library, known, "goblet_squat", reps=6, hold=True)
        assert held["weight_kg"] == allowed


def test_a_later_day_goes_by_what_the_athlete_has_that_day(runtime, monkeypatch) -> None:
    from vibesynergy.query import equipment

    today = date.today()
    _session(runtime, "1", today - timedelta(days=7), [(GOBLET, 20.0, 10)], rpe=8)
    asked = []
    monkeypatch.setattr(
        equipment, "liftable", lambda kg, codes, needs, choice, day: asked.append(day) or (True, kg)
    )
    method, library = sl.load(None), exercise_library.load(None)
    method.equipment = {"off": ["bench"]}
    later = today + timedelta(days=20)
    known = sl.history(runtime.engine, later, library, method)
    found = sl.suggest(method, library, known, "goblet_squat", reps=8)
    assert asked == [later] and found["reduced_percent"] == 0


def test_an_exercise_a_limit_names_as_fine_is_not_held_back(runtime) -> None:
    from vibesynergy.query import limits

    limits.add(runtime.engine, "no squats, goblet squat is fine", author="portal", today=DAY)
    situation, library = sl.Situation(runtime.engine), exercise_library.load(None)
    back = sl.resolve(library, "SQUAT/BARBELL_BACK_SQUAT")
    assert situation.limits(library, back, DAY)
    assert not situation.limits(library, "goblet_squat", DAY)


def test_step_1_never_jumps_far_above_the_last_load() -> None:
    import copy

    method = sl.load(None)
    values = copy.deepcopy(method.values)
    values["effort"]["max_rir"] = 8
    values["progression"]["round_kg"] = 0.5
    loose = sl.Method(values, "seed")
    library = exercise_library.load(None)
    known = sl.History(DAY)
    # 25 kg x 8 that felt very easy (8 in reserve): converted it would be 29.5 kg.
    known.records["goblet_squat"] = [
        sl.Record("goblet_squat", DAY - timedelta(days=7), 25.0, 8, 8.0, "session")
    ]
    # At most 10 % above the last load, also with fewer reps (#963).
    assert sl.suggest(loose, library, known, "goblet_squat", reps=6)["weight_kg"] == 27.5
    assert sl.suggest(loose, library, known, "goblet_squat", reps=8)["weight_kg"] == 27.5
    # A recovery week, or a limit on the exercise: not above the last load.
    held = sl.suggest(loose, library, known, "goblet_squat", reps=6, hold=True)
    assert held["weight_kg"] == 25.0


def test_step_2_older_is_reduced_per_period(runtime) -> None:
    _session(runtime, "1003", DAY - timedelta(weeks=14), [(GOBLET, 20.0, 12)], rpe=7)
    found = _suggest(runtime, "goblet_squat", reps=8)
    # 8 weeks beyond the 6 recent ones: 2 periods of 4 weeks, 5 % each.
    assert (found["step"], found["source"], found["reduced_percent"]) == (2, "older", 10)
    assert found["weight_kg"] == 20.0  # 23.1 x 0.9 = 20.8, rounded down


def test_history_beyond_the_window_is_no_history(runtime) -> None:
    _session(runtime, "1004", DAY - timedelta(weeks=60), [(GOBLET, 20.0, 12)], rpe=7)
    assert _suggest(runtime, "goblet_squat")["step"] == 4


def test_step_3_related_uses_the_library_factor_on_the_low_side(runtime) -> None:
    # Back squat 60 kg x 5 at RPE 8: 7 to failure, 83 % of 1RM (72.3 kg).
    _session(runtime, "1005", DAY - timedelta(days=10), [(BACK, 60.0, 5), (BACK, 40.0, 8)], rpe=8)
    found = _suggest(runtime, "goblet_squat", reps=8)
    # 72.3 x 0.35 (library) x 0.9 (margin) x 0.75 = 17.1, rounded down.
    assert (found["step"], found["source"], found["estimate"]) == (3, "related", True)
    assert found["weight_kg"] == 15.0 and found["from"]["exercise"] == "back_squat"


def test_step_4_none_gives_no_weight_but_the_basics(runtime) -> None:
    found = _suggest(runtime, "goblet_squat")
    assert (found["step"], found["weight_kg"], found["ask"]) == (4, None, "baseline_or_test")
    assert found["tokens"] == "weight=bw src=basic"
    assert "src=test" in found["test"]["tokens"]


def test_a_stored_baseline_is_used_by_the_next_suggestion(runtime) -> None:
    sl.set_baseline(
        runtime.engine,
        "Goblet squat",
        weight_kg=16.0,
        reps=10,
        rpe=8,
        lifted_on=DAY - timedelta(days=3),
        author="test",
        today=DAY,
    )
    found = _suggest(runtime, "goblet_squat", reps=10)
    assert (found["step"], found["source"], found["weight_kg"]) == (1, "baseline", 15.0)
    # A session after it is the newer starting point (part 5: learning from done sessions).
    _session(runtime, "1006", DAY - timedelta(days=1), [(GOBLET, 20.0, 10)], rpe=8)
    assert _suggest(runtime, "goblet_squat", reps=10)["source"] == "recent"


def test_a_baseline_with_wrong_numbers_is_refused(runtime) -> None:
    with pytest.raises(sl.LoadError, match="reps"):
        sl.set_baseline(
            runtime.engine, "goblet_squat", weight_kg=16, reps=0, lifted_on=DAY,
            author="test", today=DAY,
        )  # fmt: skip
    with pytest.raises(sl.LoadError, match="no exercise"):
        sl.set_baseline(
            runtime.engine, "no such lift", weight_kg=16, reps=8, lifted_on=DAY,
            author="test", today=DAY,
        )  # fmt: skip


def test_the_baseline_over_mcp_feeds_the_loads_read(runtime, monkeypatch) -> None:
    monkeypatch.setattr("vibesynergy.mcp.server.today_in", lambda tz: DAY)

    async def go(name: str, **args):
        tokens = set_connection("client-1", scopes=frozenset({"read", "diary.write"}), role="own")
        try:
            async with Client(build_server(runtime)) as client:
                return await client.call_tool(name, args)
        finally:
            reset_connection(tokens)

    before = anyio.run(lambda: go("vibesynergy_strength_loads", exercise="goblet_squat"))
    assert before.structured_content["data"]["loads"][0]["step"] == 4
    saved = anyio.run(
        lambda: go(
            "vibesynergy_strength_baseline_set",
            exercise="SQUAT/GOBLET_SQUAT",
            weight_kg=16,
            reps=10,
            rir=2,
        )
    )
    assert saved.structured_content["data"]["stored"]["exercise"] == "goblet_squat"
    after = anyio.run(lambda: go("vibesynergy_strength_loads", exercise="goblet_squat", reps=10))
    assert after.structured_content["data"]["loads"][0]["source"] == "baseline"
    refused = anyio.run(
        lambda: go("vibesynergy_strength_baseline_set", exercise="goblet_squat", reps=10, rpe=11)
    )
    assert refused.is_error


def test_the_block_read_gives_one_load_per_loaded_line(runtime) -> None:
    block = (
        "[garmin]\n"
        'warmup time=5m "Fietsen"\n'
        'HIP_RAISE/HIP_RAISE sets=1 reps=10 weight=bw "Bilbrug"\n'
        'SQUAT/GOBLET_SQUAT sets=3 reps=6 rest=120s "Goblet squat"\n'
    )
    data = sl.loads(runtime.engine, DAY, block=block)
    assert [(x["exercise"], x["reps"]) for x in data["loads"]] == [("goblet_squat", 6)]


# --- the plan check ------------------------------------------------------------------------


def _strength(runtime, line: str) -> dict:
    plan_model.create_plan(
        runtime.engine, name="Plan", start=date(2026, 11, 2), end=date(2027, 7, 3),
        reason="r", author="athlete",
    )  # fmt: skip
    text = (
        "Kracht.\n\n[garmin]\n"
        'warmup time=8m "Fietsen"\n'
        'CORE/INCHWORM sets=1 reps=6 weight=bw "Inchworm"\n'
        'HIP_RAISE/HIP_RAISE sets=1 reps=10 weight=bw "Bilbrug"\n'
        f"{line}\n"
    )
    return plan_model.set_session(
        runtime.engine, session_id=None, day=DAY, name="Kracht", sport="WeightTraining",
        description=text, reason="r", author="Claude", slot="s",
    )  # fmt: skip


def _loads(found: list[dict]) -> list[dict]:
    return [f for f in found if f["code"] == "strength_load"]


def test_a_loaded_line_without_weight_or_source_gets_the_suggestion(runtime) -> None:
    _session(runtime, "1007", DAY - timedelta(days=14), [(GOBLET, 20.0, 12)], rpe=7)
    out = _strength(runtime, 'SQUAT/GOBLET_SQUAT sets=3 reps=8 rest=90s "Goblet squat"')
    (finding,) = _loads(out["checks"])
    assert finding["level"] == "warning" and finding["rule"] == "SLOAD-1"
    assert finding["params"]["suggested"] == "weight=22.5kg src=recent"
    assert "weight=22.5kg src=recent" in finding["message"]


def test_without_history_the_finding_asks_for_a_baseline_or_the_test(runtime) -> None:
    out = _strength(runtime, 'SQUAT/GOBLET_SQUAT sets=3 reps=8 weight=16kg "Goblet squat"')
    (finding,) = _loads(out["checks"])
    assert finding["params"]["ask"] == "baseline_or_test"
    assert "baseline" in finding["message"] and "initial test" in finding["message"]


def test_a_source_without_history_behind_it_is_a_finding(runtime) -> None:
    out = _strength(runtime, 'SQUAT/GOBLET_SQUAT sets=3 reps=8 weight=16kg src=recent "Goblet"')
    (finding,) = _loads(out["checks"])
    assert finding["params"]["problem"] == "unfounded"


def test_a_backed_load_and_the_basics_are_clean(runtime) -> None:
    _session(runtime, "1008", DAY - timedelta(days=14), [(GOBLET, 20.0, 12)], rpe=7)
    out = _strength(runtime, 'SQUAT/GOBLET_SQUAT sets=3 reps=8 weight=22.5kg src=recent "Goblet"')
    assert _loads(out["checks"]) == []
    assert _loads(plan_lint.lint(runtime.engine, DAY, DAY)) == []


def test_the_basic_level_without_history_is_clean(runtime) -> None:
    out = _strength(runtime, 'SQUAT/GOBLET_SQUAT sets=3 reps=8 weight=bw src=basic "Goblet"')
    assert _loads(out["checks"]) == []


# --- parsing and the library ---------------------------------------------------------------


def test_src_is_read_and_never_reaches_the_watch() -> None:
    plain = '[garmin]\nSQUAT/GOBLET_SQUAT sets=3 reps=8 weight=20kg "Goblet"\n'
    sourced = '[garmin]\nSQUAT/GOBLET_SQUAT sets=3 reps=8 weight=20kg src=recent "Goblet"\n'
    a, b = garmin_strength.parse_block(plain), garmin_strength.parse_block(sourced)
    assert a is not None and b is not None and b.steps[0].source == "recent"
    assert garmin_strength.fingerprint("K", DAY, a, plain) == garmin_strength.fingerprint(
        "K", DAY, b, sourced
    )
    with pytest.raises(garmin_strength.BlockError, match="src is one of"):
        garmin_strength.parse_block('[garmin]\nSQUAT/GOBLET_SQUAT reps=8 src=guess "G"\n')


def test_the_library_marks_loads_and_references() -> None:
    library = exercise_library.load(None)
    assert not library.problems
    goblet = library.entries["goblet_squat"]
    assert goblet["loaded"] and goblet["reference"] == "back_squat" and 0 < goblet["factor"] < 1
    entry = {k: v for k, v in goblet.items() if k not in ("id", "article")}
    assert exercise_library.check_entry("x", entry) == []
    wrong = {k: v for k, v in entry.items() if k != "factor"}
    assert "x.reference and factor go together" in exercise_library.check_entry("x", wrong)


def test_the_mapper_keeps_the_load_per_set() -> None:
    sets = {
        "exerciseSets": [
            {"setType": "ACTIVE", "repetitionCount": 10, "weight": 20000.0,
             "exercises": [{"category": "SQUAT", "name": "GOBLET_SQUAT", "probability": 1}]},
            {"setType": "REST", "weight": None},
            {"setType": "ACTIVE", "repetitionCount": None, "weight": 20000.0,
             "exercises": [{"category": "SQUAT", "name": "GOBLET_SQUAT"}]},
        ]
    }  # fmt: skip
    payload = {
        "summary": {
            "activityId": 9,
            "startTimeGMT": "2026-11-20 17:00:00",
            "startTimeLocal": "2026-11-20 18:00:00",
            "activityType": {"typeKey": "strength_training"},
        },
        "exercise_sets": sets,
    }
    raw = RawRecord(
        "r1", "garmin", "activities", "9", "x", "application/json", {}, None, None,
        datetime(2026, 11, 20, tzinfo=UTC), None, json.dumps(payload).encode(),
    )  # fmt: skip
    record = next(mappers.map_activity(raw))
    assert record.extra["exercise_loads"] == [
        {"category": "SQUAT", "name": "GOBLET_SQUAT", "reps": 10, "weight_kg": 20.0}
    ]


def test_a_max_gives_the_weights_and_never_runs_out(runtime) -> None:
    sl.set_baseline(
        runtime.engine, "back_squat", weight_kg=100.0, reps=3, basis="max",
        lifted_on=DAY - timedelta(weeks=70), author="test", today=DAY,
    )  # fmt: skip
    found = _suggest(runtime, "back_squat", reps=5)
    # 5 reps with 2 in reserve is 7 to failure, 83 % of 100 kg, less 20 % for the weeks
    assert (found["source"], found["from"]["reps"], found["from"]["rir"]) == ("max", 1, 0.0)
    assert found["weight_kg"] == 65.0 and found["tokens"] == "weight=65kg src=max"


def test_a_test_result_gives_the_max_with_the_same_table(runtime) -> None:
    sl.set_baseline(
        runtime.engine, "back_squat", weight_kg=60.0, reps=8, rir=2, basis="test",
        lifted_on=DAY - timedelta(days=3), author="test", today=DAY,
    )  # fmt: skip
    method = sl.load(runtime.engine)
    library = exercise_library.load(runtime.engine)
    known = sl.history(runtime.engine, DAY, library, method)
    # 8 reps with 2 in reserve is 10 to failure, 75 %: 60 / 0.75 = 80 kg
    assert sl.max_of(method, library, known, "back_squat") == {
        "kg": 80.0,
        "source": "test",
        "date": (DAY - timedelta(days=3)).isoformat(),
    }


def test_an_estimate_needs_its_why_and_is_marked(runtime) -> None:
    with pytest.raises(sl.LoadError, match="note"):
        sl.set_baseline(
            runtime.engine, "goblet_squat", weight_kg=12.0, reps=10, basis="estimate",
            lifted_on=DAY, author="test", today=DAY,
        )  # fmt: skip
    sl.set_baseline(
        runtime.engine, "goblet_squat", weight_kg=12.0, reps=10, rir=2, basis="estimate",
        note="from your squat, low side", lifted_on=DAY, author="test", today=DAY,
    )  # fmt: skip
    found = _suggest(runtime, "goblet_squat", reps=10)
    assert (found["source"], found["estimate"]) == ("estimate", True)
    assert found["why"].endswith("from your squat, low side")


def test_the_initial_test_is_a_session_from_the_method(runtime) -> None:
    session = sl.test_session(runtime.engine, "en")
    assert [i["id"] for i in session["exercises"]] == sl.load(runtime.engine).test_exercises()
    assert (session["reps"], session["rir"], session["max_sets"]) == (8, 2, 5)
    block = garmin_strength.parse_block(session["block"])
    assert block is not None and len(block.steps) == len(session["exercises"])
    assert all(step.source == "test" for step in block.steps)
    assert sl.loads(runtime.engine, DAY, test=True)["test_session"]["block"] == session["block"]


def test_the_method_needs_its_scope_and_test_exercises() -> None:
    values, problems = sl.parse(sl._seed_body())
    assert values is not None and not problems
    assert values["scope"] == {"plan_weeks": 4, "done_weeks": 13}
    broken = (sl._seed_body() or "").replace("exercises = [", "other = [")
    assert "test.exercises must be a list of exercise ids" in sl.parse(broken)[1]


def test_a_chest_press_weight_is_kept_and_a_refusal_names_what_is_close(runtime) -> None:
    today = date(2026, 11, 5)
    saved = sl.set_baseline(
        runtime.engine, "chest press", weight_kg=30, reps=12, rir=2, lifted_on=today,
        author="athlete", today=today,
    )  # fmt: skip
    assert "chest_press" in str(saved)
    with pytest.raises(sl.LoadError, match="LEG_PRESS"):
        sl.set_baseline(
            runtime.engine, "leg press machine", weight_kg=80, reps=8, lifted_on=today,
            author="athlete", today=today,
        )  # fmt: skip


@pytest.mark.parametrize(
    ("own", "last", "expected"),
    [
        ({}, 47.5, 45.0),  # plates of 2.5 kg on both sides
        ({"weights": {"plate": 5}}, 47.5, 40.0),
        ({"weights": {"plate": 1.25}}, 47.5, 47.5),
        ({"off": ["barbell"]}, 47.5, 47.5),  # no barbell: the step for the rest
    ],
)
def test_a_barbell_weight_is_one_the_plates_can_make(own, last, expected) -> None:
    method, library = sl.load(None), exercise_library.load(None)
    method.equipment = own
    for exercise in ("back_squat", "DEADLIFT/ROMANIAN_DEADLIFT"):
        key = sl.resolve(library, exercise)
        known = sl.History(DAY)
        known.records[key] = [sl.Record(key, DAY - timedelta(days=7), last, 8, 2.0, "session")]
        found = sl.suggest(method, library, known, key, reps=8, rir=2, hold=True)
        assert found["weight_kg"] == expected, exercise


def test_a_big_step_of_the_plates_never_holds_the_weight_back() -> None:
    method, library = sl.load(None), exercise_library.load(None)
    method.equipment = {"weights": {"plate": 5}}
    known = sl.History(DAY)
    # 40 kg x 10 with four in reserve is worth 50 kg now; ten percent more would stay at 40.
    known.records["back_squat"] = [
        sl.Record("back_squat", DAY - timedelta(days=7), 40.0, 10, 4.0, "session")
    ]
    found = sl.suggest(method, library, known, "back_squat", reps=5, rir=1)
    assert found["weight_kg"] == 50.0


def test_an_article_without_the_barbell_step_reads_it_from_the_seed() -> None:
    assert ("progression", "round_barbell_kg") in sl._LATER
    values, problems = sl.parse(sl._seed_body().replace("round_barbell_kg = 5\n", ""))
    assert values is not None and problems == []
