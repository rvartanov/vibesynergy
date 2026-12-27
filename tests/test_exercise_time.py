"""The planned length of an exercise session follows its exercises (#1111). Synthetic data."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from vibesynergy.core.timeutil import user_today
from vibesynergy.query import (
    exercise_time,
    garmin_strength,
    plan_model,
    strength_fill,
    workout_library,
    workout_method,
    workout_rerender,
)
from vibesynergy.query import plan as plan_q
from vibesynergy.query.strength_load import SUMMARY
from vibesynergy.store.schema import activity, plan_session

LINES = (
    'HIP_RAISE/HIP_RAISE sets=2 reps=12 rest=15s "Bridge"',
    'BANDED_EXERCISES/CLAM_SHELLS sets=2 reps=15 side=both rest=15s "Clamshell"',
    'timed sets=2 time=30s side=both rest=15s "Balance"',
)
# Two sets of each, and both sides apart: 2 + 4 + 4.
SETS = {("HIP_RAISE", "HIP_RAISE"): 2, ("BANDED_EXERCISES", "CLAM_SHELLS"): 4, ("POSE", "TREE"): 4}


@pytest.fixture
def today() -> date:
    return user_today()


def _plan(rt, today: date) -> None:
    plan_model.create_plan(
        rt.engine, name="Plan", start=today - timedelta(weeks=8), end=today + timedelta(weeks=30),
        reason="r", author="athlete",
    )  # fmt: skip


def _write(rt, day: date, lines=LINES, name="Core 20'", minutes=20) -> str:
    return plan_model.set_session(
        rt.engine, session_id=None, day=day, name=name, sport="WeightTraining", reason="r",
        author="Claude", slot="core",
        description="Core.\n\n[garmin]\nsport core\n" + "\n".join(lines) + f"\n\n- {minutes}m free",
    )["session_id"]  # fmt: skip


def _done(rt, ident: str, day: date, seconds: int, sets=None) -> None:
    stored = rt.raw.put(
        source="garmin", dataset="activities", item_key=ident,
        payload=json.dumps({"id": ident}).encode(), content_type="application/json",
    )  # fmt: skip
    start = datetime(day.year, day.month, day.day, 9, tzinfo=UTC)
    summary = [
        {"category": c, "subCategory": n, "sets": k, "reps": 0, "maxWeight": 0}
        for (c, n), k in (sets or SETS).items()
    ]
    with rt.engine.begin() as conn:
        conn.execute(
            activity.insert().values(
                source="garmin", source_id=ident, subject_id=1, start_utc=start, tz_offset_s=0,
                local_date=day, sport="strength_training", name="Core", elapsed_s=seconds,
                moving_s=seconds, raw_item_id=stored.id, updated_at=start,
                extra={SUMMARY: summary},
            )
        )  # fmt: skip


def _row(rt, ident: str) -> dict:
    with rt.engine.connect() as conn:
        return dict(
            conn.execute(select(plan_session).where(plan_session.c.id == ident)).mappings().one()
        )


def _seconds(*lines: str) -> int | None:
    return exercise_time.seconds(exercise_time.block_of("\n".join(lines)))


def test_sets_sides_rests_and_change_overs_count() -> None:
    # 2 x 12 reps, 2 x 15 both sides, 2 x 30 s both sides, and all rests but the last.
    assert _seconds("sport core", *LINES) == round(24 * 2.5 + 60 * 2.5 + 120 + 6 * 15 - 15)
    # A strength exercise has a station to walk to: the warm-up, then two stations.
    press = 'SQUAT/LEG_PRESS sets=2 reps=10 rest=60s "Press"'
    row = 'ROW/INVERTED_ROW sets=1 reps=10 "Row"'
    assert _seconds('warmup time=5m "Bike"', press, row) == 300 + 60 + 2 * (40 + 60) + 60 + 40
    # A class lasts as long as the class does.
    assert _seconds('pilates "Class"') is None


def test_a_template_gets_the_sets_that_come_closest_and_says_its_real_length() -> None:
    method = workout_method.seed_method()
    ids = [
        t["id"]
        for t in workout_library.catalogue("nl", method)
        if t["sport"] in ("core", "mobility", "strength")
    ]
    assert ids
    for tid in ids:
        done = workout_library.render(tid, "nl", method)
        taken = exercise_time.minutes(done["text"])
        assert taken and done["seconds"] == taken * 60, tid
        assert f"- {taken}m free" in done["text"], tid
        # Built again from what it says it is the same workout.
        again = workout_library.render(tid, "nl", method, **done["params"])
        assert (again["text"], again["name"]) == (done["text"], done["name"]), tid
    long = workout_library.render("core_hip_stability", "nl", method, minutes=20)
    short = workout_library.render("core_hip_stability", "nl", method, minutes=12)
    assert abs(long["seconds"] - 1200) <= 180
    assert abs(short["seconds"] - 720) <= 120
    block = garmin_strength.parse_block(short["text"])
    assert block and {s.sets for s in block.steps} == {2}


def test_a_written_session_says_what_its_exercises_take(runtime, today) -> None:
    _plan(runtime, today)
    row = _row(runtime, _write(runtime, today + timedelta(days=2)))
    assert (row["name"], row["duration_s"]) == ("Core 7'", 420)
    assert row["workout"]["steps"][0]["duration_s"] == 420


def test_the_real_time_counts_after_two_complete_sessions_and_the_sets_stay(runtime, today) -> None:
    _plan(runtime, today)
    coming = _write(runtime, today + timedelta(days=2))
    before = _row(runtime, coming)
    days = [today - timedelta(days=n) for n in (9, 6, 3)]
    for day in days:
        _write(runtime, day)
    _done(runtime, "1", days[0], 640)
    _done(runtime, "2", days[1], 300, {("HIP_RAISE", "HIP_RAISE"): 2})  # broken off
    assert exercise_time.learned(runtime.engine, today) == {}
    assert strength_fill.refresh(runtime.engine, today) == []
    # The same exercises in another order are the same training.
    _done(runtime, "3", days[2], 680)
    assert strength_fill.refresh(runtime.engine, today) == [coming]
    row = _row(runtime, coming)
    assert (row["name"], row["duration_s"]) == ("Core 11'", 660)
    assert row["workout"]["garmin_block"] == before["workout"]["garmin_block"]
    # What was learned is no edit of the session, and nothing is left to do.
    assert strength_fill.unfilled(row) == strength_fill.unfilled(before)
    assert strength_fill.refresh(runtime.engine, today) == []


def test_order_wording_and_weight_make_no_other_training() -> None:
    a = exercise_time.block_of("sport core\n" + "\n".join(LINES))
    b = exercise_time.block_of("sport core\n" + "\n".join(reversed(LINES)).replace("Bridge", "Hip"))
    c = exercise_time.block_of("sport core\n" + "\n".join(LINES).replace("sets=2", "sets=3"))
    assert a and b and c
    assert exercise_time.signature(a) == exercise_time.signature(b) != exercise_time.signature(c)


def test_a_session_with_every_set_done_is_not_shorter_than_planned(runtime, today) -> None:
    _plan(runtime, today)
    days = [today - timedelta(days=n) for n in (4, 2)]
    for day in days:
        ident = _write(runtime, day)
        with runtime.engine.begin() as conn:  # stored before the length followed the exercises
            conn.execute(
                plan_session.update().where(plan_session.c.id == ident).values(duration_s=1200)
            )
    _done(runtime, "1", days[0], 700)
    _done(runtime, "2", days[1], 700, {("HIP_RAISE", "HIP_RAISE"): 2})
    runtime.derive()
    items = plan_q.plan(runtime.engine, plan_q.Window(days[0], today), today)["items"]
    found = {i["date"]: (i["status"], (i.get("deviation") or {}).get("kind")) for i in items}
    assert found[days[0].isoformat()] == ("done", None)
    assert found[days[1].isoformat()] == ("changed", "shorter")


def test_a_corrected_length_keeps_a_template_session_as_it_is(runtime, today) -> None:
    _plan(runtime, today)
    method = workout_method.load(runtime.engine)
    made = workout_library.render("core_hip_stability", "nl", method, minutes=12)
    day = today + timedelta(days=3)
    ident = plan_model.set_session(
        runtime.engine, session_id=None, day=day, name=made["name"], sport="WeightTraining",
        reason="r", author="Claude", slot="core", description=made["text"],
        template=workout_rerender.stamp(made, method, "nl"),
    )["session_id"]  # fmt: skip
    row = _row(runtime, ident)
    block = exercise_time.block_of(row["workout"]["garmin_block"])
    assert block
    longer = {exercise_time.signature(block): 16 * 60}
    fitted = exercise_time.fit(row, longer)
    assert fitted["name"].endswith("16'")
    with runtime.engine.begin() as conn:
        conn.execute(plan_session.update().where(plan_session.c.id == ident).values(**fitted))
    found = workout_rerender.changes(runtime.engine, day, today)
    assert [c for c in found["changes"] if c["session_id"] == ident] == []


@pytest.mark.parametrize(
    "template", ["core_runner", "core_swimmer", "core_anti_rotation", "core_hip_stability"]
)
def test_a_core_session_of_the_method_holds_the_minutes_it_plans(template: str) -> None:
    """The method's own length (20 minutes) is what the exercises of the session take."""
    planned = workout_method.seed_method().settings["core"]["minutes"]
    done = workout_library.render(template, "en", workout_method.seed_method(), minutes=planned)
    assert abs((exercise_time.minutes(done["text"]) or 0) - planned) <= 2


def _promised(rt, today: date, in_days: int, minutes: int, says: int) -> str:
    """A stored core session of ``minutes`` in content whose name and time say ``says``."""
    method = workout_method.load(rt.engine)
    made = workout_library.render("core_hip_stability", "nl", method, minutes=minutes)
    stamp = workout_rerender.stamp(made, method, "nl")
    ident = plan_model.set_session(
        rt.engine, session_id=None, day=today + timedelta(days=in_days), name=made["name"],
        sport="WeightTraining", reason="r", author="Claude", slot="core",
        description=made["text"], template=stamp,
    )["session_id"]  # fmt: skip
    row = _row(rt, ident)
    template = {**row["workout"]["template"], "params": {"minutes": says}}
    with rt.engine.begin() as conn:
        conn.execute(
            plan_session.update()
            .where(plan_session.c.id == ident)
            .values(
                name=f"Heupstabiliteit {says}'",
                duration_s=says * 60,
                workout={**row["workout"], "template": template},
            )
        )
    return ident


def test_a_session_that_plans_more_time_is_filled_and_not_shortened(runtime, today) -> None:
    _plan(runtime, today)
    short = _promised(runtime, today, 3, minutes=12, says=20)
    meant = _promised(runtime, today, 4, minutes=12, says=12)
    now = _promised(runtime, today, 0, minutes=12, says=20)
    own = _write(runtime, today + timedelta(days=5))
    before = {i: _row(runtime, i) for i in (meant, now, own)}
    data_dir = runtime.settings.data_dir
    assert exercise_time.most_sets(strength_fill.unfilled(_row(runtime, short))) == 2

    assert strength_fill.fill_up(runtime.engine, today, data_dir) == [short]
    row = _row(runtime, short)
    assert exercise_time.most_sets(strength_fill.unfilled(row)) == 3
    assert abs(row["duration_s"] - 20 * 60) <= 120
    assert row["name"] == f"Heupstabiliteit {row['duration_s'] / 60:.0f}'"
    # A session that is short on purpose, the one of today and a written one stay.
    for ident, was in before.items():
        assert strength_fill.unfilled(_row(runtime, ident)) == strength_fill.unfilled(was)
    assert strength_fill.fill_up(runtime.engine, today, data_dir) == []


def test_new_data_fills_a_session_before_its_time_follows(runtime, today) -> None:
    _plan(runtime, today)
    short = _promised(runtime, today, 3, minutes=12, says=20)
    assert strength_fill.after_derive(runtime) == [short]
    row = _row(runtime, short)
    assert exercise_time.most_sets(strength_fill.unfilled(row)) == 3
    assert abs(row["duration_s"] - 20 * 60) <= 120


def test_a_learned_time_adds_no_sets(runtime, today) -> None:
    """The time really taken may be longer than the estimate: that is no room to fill."""
    _plan(runtime, today)
    ident = _promised(runtime, today, 3, minutes=12, says=16)
    block = exercise_time.block_of(_row(runtime, ident)["workout"]["garmin_block"])
    assert block
    with pytest.MonkeyPatch.context() as patch:
        known = {exercise_time.signature(block): 16 * 60}
        patch.setattr(exercise_time, "learned", lambda *_: known)
        assert strength_fill.fill_up(runtime.engine, today, runtime.settings.data_dir) == []
