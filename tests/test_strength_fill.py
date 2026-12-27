"""No strength session in the plan without its weights (#963). Synthetic data only."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, update

from vibesynergy.core.timeutil import user_today
from vibesynergy.query import (
    chat_approval,
    garmin_strength,
    plan_builder,
    plan_lint,
    plan_model,
    plan_revision,
    strength_fill,
    workout_library,
    workout_method,
    workout_rerender,
)
from vibesynergy.query import strength_load as sl
from vibesynergy.store.schema import activity, plan_session, plan_version, plan_week

PRESS = 'SQUAT/LEG_PRESS sets=2 reps=10 rest=90s "Leg press"'


@pytest.fixture
def today() -> date:
    return user_today()


def _guided(rt, source_id: str, day: date, *sets: tuple[str, str, float], rpe: int = 8) -> None:
    """A guided session as Garmin gives it: the heaviest weight per exercise, no reps."""
    stored = rt.raw.put(
        source="garmin",
        dataset="activities",
        item_key=source_id,
        payload=json.dumps({"id": source_id}).encode(),
        content_type="application/json",
    )
    start = datetime(day.year, day.month, day.day, 17, tzinfo=UTC)
    summary = [
        {"category": c, "subCategory": n, "maxWeight": kg * 1000, "sets": 2, "reps": 0}
        for c, n, kg in sets
    ]
    with rt.engine.begin() as conn:
        conn.execute(
            activity.insert().values(
                source="garmin", source_id=source_id, subject_id=1, start_utc=start,
                tz_offset_s=0, local_date=day, sport="strength_training", name="Strength",
                elapsed_s=2700, moving_s=2700, raw_item_id=stored.id, updated_at=start,
                extra={sl.SUMMARY: summary, "rpe": rpe * 10},
            )
        )  # fmt: skip


def _plan(rt, today: date) -> None:
    plan_model.create_plan(
        rt.engine, name="Plan", start=today - timedelta(weeks=8), end=today + timedelta(weeks=30),
        reason="r", author="athlete",
    )  # fmt: skip


def _write(rt, day: date, *lines: str, **more) -> dict:
    return plan_model.set_session(
        rt.engine, session_id=more.pop("session_id", None), day=day, name="Kracht",
        sport="WeightTraining", reason="r", author="Claude", slot="s",
        description="Kracht.\n\n[garmin]\n" + "\n".join(lines) + "\n", **more,
    )  # fmt: skip


def _row(rt, ident: str) -> dict:
    with rt.engine.connect() as conn:
        found = conn.execute(select(plan_session).where(plan_session.c.id == ident)).mappings()
        return dict(found.one())


def _block(rt, ident: str) -> str:
    return _row(rt, ident)["workout"]["garmin_block"]


def test_a_guided_session_counts_with_the_reps_of_its_plan(runtime, today) -> None:
    _plan(runtime, today)
    done = today - timedelta(days=7)
    _write(runtime, done, PRESS)
    _guided(runtime, "1", done, ("SQUAT", "LEG_PRESS", 90.0), ("LUNGE", "DUMBBELL_LUNGE", 12.0))
    found = sl.loads(runtime.engine, today, exercise="SQUAT/LEG_PRESS", reps=10)["loads"][0]
    assert (found["source"], found["from"]["reps"], found["from"]["reps_known"]) == (
        "recent", 10, True,
    )  # fmt: skip
    assert found["weight_kg"] == 90.0
    # Not in the plan that day: the reps are unknown, so never above that weight.
    lunge = sl.loads(runtime.engine, today, exercise="LUNGE/DUMBBELL_LUNGE", reps=3)["loads"][0]
    assert not lunge["from"]["reps_known"] and lunge["weight_kg"] == 10.0
    assert "reps are not known" in lunge["why"]


def test_a_session_gets_its_missing_weights_when_it_is_written(runtime, today) -> None:
    _plan(runtime, today)
    done = today - timedelta(days=7)
    _write(runtime, done, PRESS)
    _guided(runtime, "1", done, ("SQUAT", "LEG_PRESS", 90.0))
    own = 'SQUAT/GOBLET_SQUAT sets=2 reps=8 weight=14kg src=basic "Goblet squat"'
    out = _write(
        runtime, today + timedelta(days=2),
        'warmup time=5m "Fietsen"', PRESS, own, 'HIP_STABILITY/DEAD_BUG sets=2 reps=8 "Dead bug"',
    )  # fmt: skip
    text = _block(runtime, out["session_id"])
    assert 'SQUAT/LEG_PRESS sets=2 reps=10 rest=90s weight=90kg src=recent "Leg press"' in text
    assert own in text and 'HIP_STABILITY/DEAD_BUG sets=2 reps=8 "Dead bug"' in text
    assert len(out["weights_filled"]) == 1
    assert [c for c in out["checks"] if c["code"] == "strength_load"] == []


def test_without_history_the_line_says_how_heavy_it_should_feel(runtime, today) -> None:
    _plan(runtime, today)
    out = _write(runtime, today + timedelta(days=2), PRESS)
    text = _block(runtime, out["session_id"])
    assert "weight=bw src=basic" in text
    assert '"Leg press: kies een gewicht waarmee je nog 2 herhalingen over hebt"' in text
    parsed = garmin_strength.parse_block(text)
    assert parsed is not None and parsed.steps[0].bodyweight


def test_no_increase_in_a_recovery_week(runtime, today) -> None:
    _plan(runtime, today)
    done = today - timedelta(days=7)
    _write(runtime, done, PRESS)
    _guided(runtime, "1", done, ("SQUAT", "LEG_PRESS", 90.0), rpe=5)
    day = today + timedelta(days=2)
    monday = day - timedelta(days=day.weekday())
    ident = _write(runtime, day, PRESS)["session_id"]
    assert "weight=95kg" in _block(runtime, ident)
    with runtime.engine.begin() as conn:
        conn.execute(
            plan_week.insert().values(
                plan_id=ident.split(":")[0], n=99, monday=monday, kind="recovery", version=1
            )
        )
    assert strength_fill.refresh(runtime.engine, today) == [ident]
    assert "weight=90kg" in _block(runtime, ident)


def test_refresh_follows_a_done_session_and_leaves_written_weights(runtime, today) -> None:
    _plan(runtime, today)
    first = _write(runtime, today + timedelta(days=2), PRESS)["session_id"]
    far = _write(runtime, today + timedelta(weeks=6), PRESS)["session_id"]
    written = PRESS.replace("rest", "weight=50kg src=baseline rest")
    own = plan_model.set_session(
        runtime.engine, session_id=None, day=today + timedelta(days=3), name="Own",
        sport="WeightTraining", description=f"Own.\n\n[garmin]\n{written}\n", reason="r",
        author="portal", slot="own",
    )["session_id"]  # fmt: skip
    assert "weight" not in _block(runtime, far)  # it gets them when it comes near
    _guided(runtime, "1", today - timedelta(days=1), ("SQUAT", "LEG_PRESS", 80.0))
    before = _row(runtime, first)["version"]
    assert strength_fill.refresh(runtime.engine, today) == [first]
    assert "weight=72.5kg src=recent" in _block(runtime, first)  # reps unknown: taken as 8
    assert "kies een gewicht" not in _block(runtime, first)
    assert _row(runtime, first)["version"] == before
    assert "weight=50kg src=baseline" in _block(runtime, own)
    with runtime.engine.connect() as conn:
        newest = conn.execute(select(plan_version).order_by(plan_version.c.n.desc())).first()
    assert newest is not None and newest.author == "VibeSynergy" and "Kracht" in newest.reason
    assert strength_fill.refresh(runtime.engine, today) == []


def test_a_session_from_before_gets_its_weights_too(runtime, today) -> None:
    _plan(runtime, today)
    ident = _write(runtime, today + timedelta(days=2), PRESS)["session_id"]
    with runtime.engine.begin() as conn:
        conn.execute(
            update(plan_session)
            .where(plan_session.c.id == ident)
            .values(workout={"steps": [], "garmin_block": f"[garmin]\n{PRESS}"})
        )
    assert strength_fill.refresh(runtime.engine, today) == [ident]
    assert "src=basic" in _block(runtime, ident)


def test_a_filled_weight_is_no_hand_edit(runtime, today) -> None:
    """The template is still recognised, so a rebuild may replace the session, and sending the
    filled text back keeps the weights VibeSynergy's own."""
    _plan(runtime, today)
    method = workout_method.load(runtime.engine)
    template = next(t for t in workout_library.TEMPLATES if t.sport == "strength")
    made = workout_library.render(template.id, "nl", method)
    day = today + timedelta(days=2)
    ident = plan_model.set_session(
        runtime.engine, session_id=None, day=day, name=made["name"], sport="WeightTraining",
        description=made["text"], reason="r", author="Claude", slot="s",
    )["session_id"]  # fmt: skip
    row = _row(runtime, ident)
    assert row["workout"][strength_fill.KEY]
    del row["workout"]["template"]
    assert not plan_builder._hand_made(runtime.engine, row, [method])
    assert workout_rerender.changes(runtime.engine, day, today)["changes"] == []
    plan_model.set_session(
        runtime.engine, session_id=ident, day=day, name=made["name"], sport="WeightTraining",
        description=plan_model.session_text(_row(runtime, ident)), reason="r", author="Claude",
    )  # fmt: skip
    again = _row(runtime, ident)["workout"]
    assert again[strength_fill.KEY] == row["workout"][strength_fill.KEY]
    assert again["template"]["id"] == template.id
    assert [f for f in plan_lint.lint(runtime.engine, day, day) if f["code"] == sl.CODE] == []


def test_new_data_refreshes_once(runtime, today, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(strength_fill, "refresh", lambda *a: calls.append(a) or [])
    strength_fill.after_derive(runtime)
    strength_fill.after_derive(runtime)
    assert len(calls) == 1
    _guided(runtime, "1", today, ("SQUAT", "LEG_PRESS", 80.0))
    strength_fill.after_derive(runtime)
    assert len(calls) == 2


def test_loads_names_lines_without_a_load_and_the_limits(runtime, today) -> None:
    block = f'[garmin]\n{PRESS}\nHIP_STABILITY/DEAD_BUG sets=2 reps=8 "Dead bug"\n'
    data = sl.loads(runtime.engine, today, block=block)
    assert [x["exercise"] for x in data["loads"]] == ["SQUAT/LEG_PRESS"]
    assert data["without_load"] == ["Dead bug"] and data["loads"][0]["limits"] == []


@pytest.mark.parametrize(
    "line",
    [
        'SQUAT/LEG_PRESS sets=2 "Leg press" reps=10 rest=90s',
        "SQUAT/LEG_PRESS sets=2 reps=10 'Leg press'",
        "SQUAT/LEG_PRESS sets=2 reps=10 src=recent",
        'SQUAT/LEG_PRESS sets=2 reps=10 "Leg \\"press\\""',
    ],
)
def test_every_way_to_write_a_line_stays_valid(runtime, today, line) -> None:
    _plan(runtime, today)
    text = _block(runtime, _write(runtime, today + timedelta(days=2), line)["session_id"])
    parsed = garmin_strength.parse_block(text)
    assert parsed is not None
    step = parsed.steps[0]
    assert (step.reps, step.bodyweight, step.source) == (10, True, "basic")
    assert step.label.endswith("kies een gewicht waarmee je nog 2 herhalingen over hebt")


def test_a_new_weight_keeps_the_undo_of_a_revision_and_of_a_chat_change(runtime, today) -> None:
    _plan(runtime, today)
    day = today + timedelta(days=2)
    ident = _write(runtime, day, PRESS)["session_id"]
    inverse = chat_approval.inverse(
        runtime.engine, "vibesynergy_plan_session_set", {"session_id": ident}
    )
    assert inverse is not None and "weight=" not in inverse["arguments"]["description"]
    changed = {
        "id": ident, "date": day, "name": "Kracht", "sport": "WeightTraining", "slot": "s",
        "description": f"Kracht.\n\n[garmin]\n{PRESS.replace('reps=10', 'reps=6')}\n",
    }  # fmt: skip
    done = plan_revision.apply(
        runtime.engine, plan_id=ident.split(":")[0], sessions=[changed], cause={"kind": "test"},
        author="Claude", reason="r", today=today, horizon_end=today + timedelta(days=9),
    )  # fmt: skip
    _guided(runtime, "1", today - timedelta(days=1), ("SQUAT", "LEG_PRESS", 80.0))
    assert strength_fill.refresh(runtime.engine, today) == [ident]
    back = plan_revision.revert(runtime.engine, done["revision"], author="portal", today=today)
    assert back["restored"]["sessions"] == 1 and "reps=10" in _block(runtime, ident)
    # The weight of then follows the newest history again.
    assert strength_fill.refresh(runtime.engine, today) == [ident]
    assert "weight=72.5kg" in _block(runtime, ident)


def test_a_failure_never_stops_what_follows_new_data(runtime, monkeypatch) -> None:
    def broken(*_args):
        raise RuntimeError("made up")

    monkeypatch.setattr(strength_fill, "refresh", broken)
    assert strength_fill.after_derive(runtime) == []


def test_a_running_revision_is_looked_at_again_later(runtime, today, monkeypatch) -> None:
    _plan(runtime, today)
    done = today - timedelta(days=7)
    ident = _write(runtime, today + timedelta(days=2), PRESS)["session_id"]
    _write(runtime, done, PRESS)
    _guided(runtime, "1", done, ("SQUAT", "LEG_PRESS", 90.0))
    with monkeypatch.context() as running:
        running.setattr(plan_model, "revision_in_progress", lambda *a: True)
        assert strength_fill.after_derive(runtime) == []
    assert strength_fill.after_derive(runtime) == [ident]


def test_an_edited_line_keeps_the_edit_and_its_weight_is_worked_out_again(runtime, today) -> None:
    _plan(runtime, today)
    done, day = today - timedelta(days=7), today + timedelta(days=2)
    ident = _write(runtime, day, PRESS)["session_id"]
    # The filled text comes back with other reps and another label, as a page or a chat sends it.
    text = plan_model.session_text(_row(runtime, ident)).replace("reps=10", "reps=8")
    text = text.replace('"Leg press: ', '"Leg press, rustig: ')
    plan_model.set_session(
        runtime.engine, session_id=ident, day=day, name="Kracht", sport="WeightTraining",
        reason="r", author="athlete", slot="s", description=text,
    )  # fmt: skip
    (line,) = _row(runtime, ident)["workout"]["filled"]
    assert line["was"] == 'SQUAT/LEG_PRESS sets=2 reps=8 rest=90s "Leg press, rustig"'
    _guided(runtime, "1", done, ("SQUAT", "LEG_PRESS", 90.0))
    assert strength_fill.refresh(runtime.engine, today) == [ident]
    assert "kg src=recent" in _block(runtime, ident)
    # A weight of the writer's own stays.
    own = _block(runtime, ident).replace("src=recent", "src=baseline")
    _write(runtime, day, *own.split("\n")[1:], session_id=ident)
    assert "filled" not in _row(runtime, ident)["workout"]


def test_an_own_workout_is_kept_without_the_filled_weight(runtime, today) -> None:
    from vibesynergy.query import own_workouts

    _plan(runtime, today)
    done = today - timedelta(days=7)
    _write(runtime, done, PRESS)
    _guided(runtime, "1", done, ("SQUAT", "LEG_PRESS", 90.0))
    ident = _write(runtime, today + timedelta(days=2), PRESS)["session_id"]
    assert "weight=90kg" in _block(runtime, ident)
    method = workout_method.load(runtime.engine)
    kept = own_workouts.from_session(
        runtime.engine, ident, lang="nl", method=method, author="athlete"
    )
    assert "LEG_PRESS" in json.dumps(kept) and "90kg" not in json.dumps(kept)


def test_a_core_block_gets_the_weights_the_plan_check_asks_for(runtime, today) -> None:
    _plan(runtime, today)
    out = _write(runtime, today + timedelta(days=2), "sport core", PRESS)
    assert "weight=" in _block(runtime, out["session_id"])
    assert [c for c in out["checks"] if c["code"] == "strength_load"] == []


def test_only_the_filled_line_of_the_block_loses_its_weight() -> None:
    was = 'SQUAT/LEG_PRESS sets=2 reps=10 "Leg press"'
    now = 'SQUAT/LEG_PRESS sets=2 reps=10 weight=90kg src=recent "Leg press"'
    filled = [{"was": was, "now": now}]
    second = now.replace("reps=10", "reps=6")  # the writer's own line, same weight
    intro = "SQUAT/LEG_PRESS is heavy today, weight=90kg src=recent as before"
    text = f"{intro}\n\n[garmin]\n{{}}\n{second}\n"
    assert strength_fill.restore(text.format(now), filled) == text.format(was)
    # Lines the block check refuses go there as they are.
    for odd in (f"{now[:-11]}Leg press heavy", now[:-1]):
        block = f"[garmin]\n{odd}\n"
        assert strength_fill.restore(block, filled) == block


def test_a_written_weight_stays_when_the_filled_line_beside_it_is_edited(runtime, today) -> None:
    _plan(runtime, today)
    day = today + timedelta(days=2)
    _guided(runtime, "1", today - timedelta(days=7), ("SQUAT", "LEG_PRESS", 90.0))
    ident = _write(runtime, day, PRESS)["session_id"]
    (line,) = _row(runtime, ident)["workout"]["filled"]
    own = line["now"].replace("reps=10", "reps=6")  # the writer's, with the same weight
    _write(runtime, day, PRESS, own, session_id=ident)
    block = _block(runtime, ident)
    assert line["now"] in block and own in block
    weight = next(p for p in own.split() if p.startswith("weight="))
    # Another weight on the filled line says nothing about the writer's.
    heavier = line["now"].replace(weight, "weight=70kg")
    _write(runtime, day, heavier, own, session_id=ident)
    assert _block(runtime, ident).split("\n")[1:] == [heavier, own]
    # Other reps on the filled line: only that weight is worked out again.
    _write(runtime, day, PRESS, own, session_id=ident)
    _write(runtime, day, line["now"].replace("reps=10", "reps=8"), own, session_id=ident)
    (again,) = _row(runtime, ident)["workout"]["filled"]
    assert again["was"] == PRESS.replace("reps=10", "reps=8")
    assert own in _block(runtime, ident)
    # Both changed: nobody can tell which was filled, so no weight goes.
    text = _block(runtime, ident).replace("sets=2", "sets=3")
    _write(runtime, day, *text.split("\n")[1:], session_id=ident)
    assert _block(runtime, ident) == text


def test_a_change_made_during_the_refresh_stays(runtime, today, monkeypatch) -> None:
    _plan(runtime, today)
    day = today + timedelta(days=2)
    ident = _write(runtime, day, PRESS)["session_id"]
    other = _write(runtime, day + timedelta(days=1), PRESS)["session_id"]
    _guided(runtime, "1", today - timedelta(days=7), ("SQUAT", "LEG_PRESS", 90.0))
    mine = PRESS.replace("rest=90s", "rest=90s weight=60kg")
    apply, written = strength_fill._apply, []

    def between(*args) -> None:
        apply(*args)
        if not written:
            written.append(ident)
            _write(runtime, day, mine, session_id=ident)

    monkeypatch.setattr(strength_fill, "_apply", between)
    assert strength_fill.refresh(runtime.engine, today) == [other]
    assert mine in _block(runtime, ident)


def test_the_plan_says_where_a_weight_comes_from(runtime, today) -> None:
    _plan(runtime, today)
    done, day = today - timedelta(days=7), today + timedelta(days=2)
    _write(runtime, done, PRESS)
    _guided(runtime, "1", done, ("SQUAT", "LEG_PRESS", 90.0))
    own = 'SQUAT/GOBLET_SQUAT sets=2 reps=8 weight=14kg src=baseline "Goblet squat"'
    _write(runtime, day, PRESS, own)
    view = plan_model.view(runtime.engine, today, day)
    (session,) = view["sessions"]
    weights = session["weights"]
    assert weights["filled_in"] == ["SQUAT/LEG_PRESS"]
    assert weights["written"] == ["SQUAT/GOBLET_SQUAT"]
    assert (weights["last_written"]["by"], weights["last_written"]["why"]) == ("Claude", "r")
    assert view["planned_through"] == day.isoformat()
    # A move says nothing about who chose the weights.
    plan_model.move_session(
        runtime.engine, session_id=session["session_id"], day=day + timedelta(days=1),
        reason="Away that day", author="portal",
    )  # fmt: skip
    (session,) = plan_model.view(runtime.engine, today, day + timedelta(days=1))["sessions"]
    assert session["weights"]["last_written"]["by"] == "Claude"
