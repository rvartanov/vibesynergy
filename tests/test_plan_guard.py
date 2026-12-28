"""The check before a plan is stored (docs/design/plan-templates.md): no half combined
workouts, no blocks that are only in the name, and never over a plan that moved. Made-up data."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from vibesynergy.query import plan_guard, plan_model, plan_revision

TODAY = date(2027, 1, 4)
DAY = TODAY + timedelta(days=12)


def _ride(blocks: int, minutes: int = 45, reps: int = 2) -> dict:
    steps = [{"kind": "warmup", "duration_s": 900}, {"kind": "work", "duration_s": 6000}]
    steps += [{"kind": "work", "duration_s": minutes * 60}] * blocks
    params = {"minutes": 240, "reps": reps, "work_min": minutes}
    return {"workout": {"steps": steps, "template": {"id": "ride_brick", "params": params}}}


def test_blocks_that_are_only_in_the_name_are_found():
    assert plan_guard.lost_stimulus(_ride(2)) is None
    assert plan_guard.lost_stimulus(_ride(0)) == "0 of 2 blocks of 45 min"
    assert plan_guard.lost_stimulus(_ride(2, minutes=60, reps=3)) == "2 of 3 blocks of 60 min"
    repeat = {"kind": "repeat", "times": 4, "steps": [{"kind": "work", "duration_s": 480}]}
    params = {"reps": 4, "work_min": 8}
    row = {"workout": {"steps": [repeat], "template": {"id": "run_threshold", "params": params}}}
    assert plan_guard.lost_stimulus(row) is None


def test_a_session_without_blocks_or_template_promises_nothing():
    steps = [{"kind": "work", "duration_s": 3600}]
    assert plan_guard.lost_stimulus({"workout": {"steps": steps}}) is None
    stamp = {"id": "run_easy", "params": {"minutes": 60}}
    assert plan_guard.lost_stimulus({"workout": {"steps": steps, "template": stamp}}) is None


def _plan(engine) -> None:
    plan_model.create_plan(
        engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(weeks=8),
        reason="test",
        author="athlete",
    )
    for slot, sport in (("ms1-swim", "Swim"), ("ms2-ride", "Ride"), ("ms3-run", "Run")):
        plan_model.set_session(
            engine,
            session_id=None,
            day=DAY,
            slot=slot,
            sport=sport,
            description="Main set\n- 30m free",
            name=f"Part {sport}",
            author="athlete",
            reason="test",
        )


def _ids(engine) -> dict[str, str]:
    found = plan_model.current_plan_id(engine)
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_session as s

    with engine.connect() as conn:
        rows = conn.execute(
            select(s.c.slot, s.c.id).where(s.c.plan_id == found, s.c.status == "planned")
        )
        return {r.slot: r.id for r in rows}


def _apply(engine, sessions, **more):
    return plan_revision.apply(
        engine,
        reason="made-up change",
        author="builder",
        today=TODAY,
        horizon_end=TODAY + timedelta(days=14),
        sessions=sessions,
        **{"cause": {"kind": "build"}, **more},
    )


@pytest.mark.parametrize("part", ["ms1-swim", "ms2-ride", "ms3-run"])
def test_a_combined_workout_never_loses_one_part(runtime, part):
    engine = runtime.engine
    _plan(engine)
    before = _ids(engine)
    with pytest.raises(plan_guard.Broken, match="would lose a part"):
        _apply(engine, [{"id": before[part], "remove": True}])
    assert _ids(engine) == before


def test_it_can_go_as_a_whole_or_give_way_to_a_limit(runtime):
    engine = runtime.engine
    _plan(engine)
    ids = _ids(engine)
    _apply(engine, [{"id": ids["ms3-run"], "remove": True}], cause={"kind": "limit"})
    assert "ms3-run" not in _ids(engine)
    _apply(engine, [{"id": i, "remove": True} for i in _ids(engine).values()])
    assert _ids(engine) == {}


def test_a_group_made_smaller_on_purpose_is_stored(runtime):
    engine = runtime.engine
    _plan(engine)
    ids = _ids(engine)
    rest = [
        {
            "id": ids[slot],
            "date": DAY,
            "slot": slot,
            "sport": sport,
            "name": f"Part {sport}",
            "description": "Main set\n- 25m free",
        }
        for slot, sport in (("ms1-swim", "Swim"), ("ms2-ride", "Ride"))
    ]
    assert _apply(engine, [{"id": ids["ms3-run"], "remove": True}, *rest])["revision"]


def test_an_undo_never_leaves_half_a_group(runtime):
    engine = runtime.engine
    _plan(engine)
    ids = _ids(engine)
    done = _apply(engine, [{"id": i, "remove": True} for i in ids.values()])
    plan_model.set_session(  # one of its places is taken since
        engine,
        session_id=ids["ms2-ride"],
        day=DAY,
        slot="ms2-ride",
        sport="Ride",
        description="Main set\n- 50m free",
        name="Another ride",
        author="athlete",
        reason="test",
    )
    with pytest.raises(ValueError, match="nothing of plan revision"):
        plan_revision.revert(engine, done["revision"], author="athlete", today=TODAY)
    assert set(_ids(engine)) == {"ms2-ride"}


def test_a_plan_that_moved_is_not_written_over(runtime, monkeypatch):
    engine = runtime.engine
    _plan(engine)
    ids = _ids(engine)
    real = plan_revision.flags

    def meanwhile(*args, **kwargs):
        plan_model.set_session(
            engine,
            session_id=None,
            day=DAY + timedelta(days=1),
            slot="run",
            sport="Run",
            description="Main set\n- 40m free",
            name="Own run",
            author="athlete",
            reason="test",
        )
        return real(*args, **kwargs)

    monkeypatch.setattr(plan_revision, "flags", meanwhile)
    with pytest.raises(plan_model.PlanMoved):
        _apply(engine, [{"id": i, "remove": True} for i in ids.values()])
    assert {"run", *ids} == set(_ids(engine))
