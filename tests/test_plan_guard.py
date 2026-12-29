"""The check before a plan is stored (docs/design/plan-templates.md): no half combined
workouts, no blocks that are only in the name, and never over a plan that moved. Made-up data."""

from __future__ import annotations

import contextlib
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


def _changes(*items) -> dict:
    return {"sessions": [{"id": i, "before": b, "after": a} for i, b, a in items]}


def _row(ident: str, slot: str, sport: str, template: str | None = None, **more) -> dict:
    stamp = {"template": {"id": template, "params": {}}} if template else {}
    return {
        "id": ident,
        "date": DAY.isoformat(),
        "slot": slot,
        "sport": sport,
        "name": ident,
        "status": "planned",
        "workout": stamp,
        **more,
    }


def _lost(row: dict) -> str | None:
    found = plan_guard.lack(row)
    return found[1] if found else None


def test_blocks_that_are_only_in_the_name_are_found():
    assert _lost(_ride(2)) is None
    assert _lost(_ride(0)) == "0 of 2 blocks of 45 min"
    assert _lost(_ride(2, minutes=30, reps=3)) == "2 of 3 blocks of 30 min"
    repeat = {"kind": "repeat", "times": 4, "steps": [{"kind": "work", "duration_s": 480}]}
    params = {"reps": 4, "work_min": 8}
    row = {"workout": {"steps": [repeat], "template": {"id": "run_threshold", "params": params}}}
    assert _lost(row) is None


def test_a_session_without_blocks_or_template_promises_nothing():
    steps = [{"kind": "work", "duration_s": 3600}]
    assert _lost({"workout": {"steps": steps}}) is None
    stamp = {"id": "run_easy", "params": {"minutes": 60}}
    assert _lost({"workout": {"steps": steps, "template": stamp}}) is None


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
    _apply(engine, [{"id": ids["ms3-run"], "remove": True}], limit=True)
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
    assert _undoable(engine, done["revision"]) is False  # and the button says so (one rule)
    with pytest.raises(ValueError, match="nothing of plan revision"):
        plan_revision.revert(engine, done["revision"], author="athlete", today=TODAY)
    assert set(_ids(engine)) == {"ms2-ride"}


def _undoable(engine, revision: int) -> bool:
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_revision as table

    with engine.connect() as conn:
        row = conn.execute(select(table).where(table.c.id == revision)).mappings().one()
        return plan_revision.undo_check(conn, row, TODAY)["available"]


def _item(slot: str, sport: str, minutes: int = 30, ident: str | None = None) -> dict:
    out = {"date": DAY, "slot": slot, "sport": sport, "name": f"Part {sport}"}
    text = f"Main set\n- {minutes}m free"
    return {**out, "description": text, **({"id": ident} if ident else {})}


def test_an_undo_never_leaves_a_leg_added_later_alone(runtime):
    engine = runtime.engine
    plan_model.create_plan(
        engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(weeks=8),
        reason="test",
        author="athlete",
    )
    made = _apply(engine, [_item("ms1-swim", "Swim"), _item("ms2-ride", "Ride")])
    assert _undoable(engine, made["revision"])
    plan_model.set_session(
        engine,
        session_id=None,
        day=DAY,
        slot="ms3-run",
        sport="Run",
        description="Main set\n- 20m free",
        name="Own run",
        author="athlete",
        reason="test",
    )
    assert _undoable(engine, made["revision"]) is False
    with pytest.raises(ValueError, match="nothing of plan revision"):
        plan_revision.revert(engine, made["revision"], author="athlete", today=TODAY)
    assert set(_ids(engine)) == {"ms1-swim", "ms2-ride", "ms3-run"}


def _amend(engine, revision, sessions, **more):
    return plan_revision.amend(
        engine,
        revision,
        reason="made-up tuning",
        author="agent-a",
        today=TODAY,
        horizon_end=TODAY + timedelta(days=14),
        sessions=sessions,
        **more,
    )


def test_a_limit_holds_at_once_and_gives_no_way_out_to_a_later_change(runtime):
    engine = runtime.engine
    _plan(engine)
    ids = _ids(engine)
    run = {**_item("run", "Run"), "date": DAY + timedelta(days=2)}
    made = _apply(engine, [run])["revision"]
    _amend(engine, made, [{"id": ids["ms3-run"], "remove": True}], limit=True)
    assert "ms3-run" not in _ids(engine)
    limited = _apply(engine, [{**run, "slot": "run-2"}], cause={"kind": "limit"})["revision"]
    with pytest.raises(plan_guard.Broken):
        _amend(engine, limited, [{"id": ids["ms1-swim"], "remove": True}])


def test_a_revision_undone_meanwhile_is_not_tuned(runtime, monkeypatch):
    engine = runtime.engine
    _plan(engine)
    run = {**_item("run", "Run"), "date": DAY + timedelta(days=2)}
    made = _apply(engine, [run])["revision"]
    real = plan_revision.flags

    def meanwhile(*args, **kwargs):
        monkeypatch.setattr(plan_revision, "flags", real)
        plan_revision.revert(engine, made, author="athlete", today=TODAY)
        return real(*args, **kwargs)

    monkeypatch.setattr(plan_revision, "flags", meanwhile)
    with pytest.raises(plan_model.PlanMoved):
        _amend(engine, made, [{**run, "slot": "run-2"}])
    assert not {"run", "run-2"} & set(_ids(engine))


def test_a_plan_read_before_an_edit_is_not_written_over(runtime):
    engine = runtime.engine
    _plan(engine)
    read_at = plan_model.version_now(engine, plan_model.current_plan_id(engine))
    ids = _ids(engine)
    plan_model.set_session(  # the athlete's own edit, after the caller read the plan
        engine,
        session_id=ids["ms3-run"],
        day=DAY,
        slot="ms3-run",
        sport="Run",
        description="Main set\n- 45m free",
        name="Own run",
        author="athlete",
        reason="test",
    )
    with pytest.raises(plan_model.PlanMoved):
        _apply(engine, [_item("ms3-run", "Run", ident=ids["ms3-run"])], read_at=read_at)


def test_two_versions_at_once_never_get_one_number(runtime):
    engine = runtime.engine
    _plan(engine)
    plan_id = plan_model.current_plan_id(engine)
    now = plan_model.version_now(engine, plan_id)
    with (
        plan_model.checked_at(now - 1),
        pytest.raises(plan_model.PlanMoved),
        engine.begin() as conn,
    ):
        plan_model._bump(conn, plan_id, author="athlete", reason="test", summary={})
    assert plan_model.version_now(engine, plan_id) == now


def test_an_incomplete_group_from_before_blocks_no_other_change(runtime):
    engine = runtime.engine
    _plan(engine)
    ids = _ids(engine)
    _apply(engine, [{"id": ids["ms1-swim"], "remove": True}], limit=True)
    assert _apply(engine, [_item("ms2-ride", "Ride", 50, ids["ms2-ride"])])["revision"]


def test_a_dry_run_says_what_it_would_break(runtime):
    engine = runtime.engine
    _plan(engine)
    found = _apply(engine, [{"id": _ids(engine)["ms3-run"], "remove": True}], dry_run=True)
    assert [f["kind"] for f in found["faults"]] == [plan_guard.GROUP]


def test_the_builders_brick_is_one_workout_too():
    ride = _row("a", "ride", "Ride", "ride_brick")
    run = _row("b", "run", "Run", "run_brick")
    alone = plan_guard.faults([ride, run], _changes(("b", run, None)))
    assert [f["kind"] for f in alone] == [plan_guard.GROUP]
    assert plan_guard.faults([ride, run], _changes(("a", ride, None), ("b", run, None))) == []


def test_two_parts_never_get_one_place():
    rows = [_row("a", "ms1-swim", "Swim"), _row("b", "ms2-ride", "Ride")]
    twice = _changes(("c", None, _row("c", "ms2-run", "Run")))
    assert "two parts in one place" in plan_guard.faults(rows, twice)[0]["text"]


def test_a_worse_loss_is_not_excused_by_an_earlier_one():
    def ride(blocks: int) -> dict:
        return _row("a", "ride", "Ride", **_ride(blocks, minutes=20, reps=3))

    assert plan_guard.faults([], _changes(("a", ride(2), ride(2)))) == []
    assert plan_guard.faults([], _changes(("a", ride(1), ride(2)))) == []
    assert plan_guard.faults([], _changes(("a", ride(2), ride(0))))


def test_a_brick_too_short_for_blocks_promises_none():
    from vibesynergy.query import workout_library

    params = {"minutes": 105, "reps": 2, "work_min": 30}
    steps = workout_library.steps_of("ride_brick", params)
    stamp = {"id": "ride_brick", "params": params}
    assert _lost({"workout": {"steps": steps, "template": stamp}}) is None


def test_the_method_in_use_says_what_a_template_leaves_out(runtime, monkeypatch):
    """The seed has no room for these blocks, the athlete's own method has."""
    from vibesynergy.query import workout_library, workout_method

    params = {"minutes": 150, "reps": 2, "work_min": 30}
    plain = [{"kind": "work", "duration_s": 9000}]
    workout = {"steps": plain, "template": {"id": "ride_brick", "params": params}}
    row = _row("a", "ride", "Ride", workout=workout)
    real, own, seed = workout_library.steps_of, object(), workout_method.load(None)
    seen: list = []

    def steps_of(ident, given, method=None):
        seen.append(method)
        return real(ident, {**given, "minutes": 240 if method is own else 105}, seed)

    monkeypatch.setattr(workout_library, "steps_of", steps_of)
    assert plan_guard.faults([], _changes(("a", None, row))) == []
    _plan(runtime.engine)
    monkeypatch.setattr(workout_method, "load", lambda engine: own)
    plan = plan_model.current_plan_id(runtime.engine)
    with runtime.engine.connect() as conn:
        found = plan_guard.check(runtime.engine, conn, plan, _changes(("a", None, row)))
    assert [f["kind"] for f in found] == [plan_guard.STIMULUS] and seen[-1] is own


def test_a_swim_is_compared_in_the_lengths_of_its_pool():
    def swim(times: int) -> dict:
        one = {"kind": "work", "distance_m": 99.99}
        steps = [{"kind": "repeat", "times": times, "steps": [one]}]
        params = {"reps": 6, "metres": 100}
        return {
            "workout": {
                "steps": steps,
                "template": {"id": "no_such_swim", "params": params, "pool_m": 33.33},
            }
        }

    assert _lost(swim(6)) is None
    assert _lost(swim(2))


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


def test_fine_tuning_elsewhere_does_not_hide_a_leg_added_since(runtime):
    engine = runtime.engine
    test_an_undo_never_leaves_a_leg_added_later_alone(runtime)
    with engine.connect() as conn:
        from sqlalchemy import select

        from vibesynergy.store.schema import plan_revision as table

        made = conn.execute(select(table.c.id).order_by(table.c.id)).scalars().first()
    _amend(engine, made, [], weeks=[{"monday": TODAY, "note": "Calm week."}])
    plan_revision.revert(engine, made, author="athlete", today=TODAY)
    assert set(_ids(engine)) == {"ms1-swim", "ms2-ride", "ms3-run"}


def _brick(ride_time: str | None, run_time: str | None) -> tuple[dict, dict]:
    ride = _row("a", "ride", "Ride", "ride_brick")
    run = _row("b", "run", "Run", "run_brick")
    ride["workout"]["template"]["time"] = ride_time
    run["workout"]["template"]["time"] = run_time
    return ride, run


@pytest.mark.parametrize("times", [("morning", None), (None, "evening"), ("morning", "morning")])
def test_a_brick_with_one_time_of_day_is_one_workout(times):
    ride, run = _brick(*times)
    assert plan_guard.together(ride, run)
    assert plan_guard.faults([ride, run], _changes(("b", run, None)))
    assert plan_guard.faults([ride, run], _changes(("a", ride, None)))


def test_a_ride_and_a_run_at_other_times_are_two_workouts():
    ride, run = _brick("morning", "evening")
    assert not plan_guard.together(ride, run)
    assert plan_guard.faults([ride, run], _changes(("b", run, None))) == []


def test_a_brick_gives_way_to_a_limit():
    ride, run = _brick(None, None)
    gone = _changes(("b", run, None))
    assert plan_guard.faults([ride, run], gone, may_go=lambda day, sport: sport == "Run") == []


def test_a_swim_never_keeps_metres_its_pool_does_not_have():
    def swim(metres: int, **stamp) -> dict:
        steps = [{"kind": "repeat", "times": 6, "steps": [{"kind": "work", "distance_m": metres}]}]
        template = {"id": "no_such_swim", "params": {"reps": 6, "metres": 125}, **stamp}
        return {"workout": {"steps": steps, "template": template}}

    assert _lost(swim(150, pool_m=50)) is None
    assert _lost(swim(125, pool_m=50))
    assert _lost(swim(125)) is None  # a test has no pool in its stamp and keeps its own


def test_a_limit_holds_when_its_revision_is_undone_meanwhile(runtime, monkeypatch):
    from vibesynergy.query import limits, plan_changes

    engine = runtime.engine
    _plan(engine)
    made = _apply(engine, [_item("run", "Run") | {"date": DAY + timedelta(days=1)}])["revision"]
    ride = _ids(engine)["ms2-ride"]
    found = {"sessions": [{"id": ride, "remove": True}], "rebuilt": 0, "taken_out": 1}
    monkeypatch.setattr(limits, "plan_sessions", lambda *args, **kwargs: found)
    real = plan_revision.amend

    def undone_first(*args, **kwargs):
        plan_revision.revert(engine, made, author="athlete", today=TODAY)
        return real(*args, **kwargs)

    monkeypatch.setattr(plan_revision, "amend", undone_first)
    out = plan_changes.limit_sessions(
        engine,
        TODAY,
        reason="cycling paused",
        author="athlete",
        cause={"kind": "limit"},
        horizon_end=TODAY + timedelta(days=14),
        revision=made,
    )
    assert "error" not in out and out["revision"] not in (None, made)
    assert "ms2-ride" not in _ids(engine)


def test_a_rebuild_keeps_both_halves_of_a_brick():
    from vibesynergy.query import plan_builder

    ride, run = _brick("morning", None)
    kept = plan_builder._whole_groups([ride], {"b": run})
    assert kept == [(run, "multisport")]


def test_an_undo_holds_both_days_of_a_part_that_stays(runtime):
    engine = runtime.engine
    _plan(engine)
    ids, sunday = _ids(engine), DAY + timedelta(days=1)
    ride = {**_item("ms2-ride", "Ride", ident=ids["ms2-ride"]), "date": sunday}
    swim = {**_item("ms1-swim", "Swim"), "date": sunday}
    gone = [{"id": ids[slot], "remove": True} for slot in ("ms1-swim", "ms3-run")]
    done = _apply(engine, [ride, swim, *gone])["revision"]
    plan_model.set_session(  # the place of the first day's swim is taken since
        engine,
        session_id=ids["ms1-swim"],
        day=DAY,
        slot="ms1-swim",
        sport="Swim",
        description="Main set\n- 50m free",
        name="Another swim",
        author="athlete",
        reason="test",
    )
    before = _on(engine, sunday)
    assert len(before) == 2
    with contextlib.suppress(ValueError):
        plan_revision.revert(engine, done, author="athlete", today=TODAY)
    assert _on(engine, sunday) == before


def _on(engine, day) -> set[str]:
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_session

    c = plan_session.c
    with engine.connect() as conn:
        return set(conn.scalars(select(c.slot).where(c.date == day, c.status == "planned")))


def test_an_undo_leaves_only_the_workout_that_changed(runtime):
    """A brick run in the morning and a brick ride in the evening are two workouts."""
    engine = runtime.engine
    plan_model.create_plan(
        engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(weeks=8),
        reason="test",
        author="athlete",
    )

    def half(slot, sport, time):
        stamp = {"id": f"{slot}_brick", "params": {}, "time": time}
        return {**_item(slot, sport), "template": stamp}

    made = _apply(engine, [half("run", "Run", "morning"), half("ride", "Ride", "evening")])
    ids = _ids(engine)
    _apply(engine, [{**half("run", "Run", "morning"), "id": ids["run"], "name": "Other run"}])
    assert _undoable(engine, made["revision"])
    done = plan_revision.revert(engine, made["revision"], author="athlete", today=TODAY)
    assert done["restored"]["sessions"] == 1
    assert set(_ids(engine)) == {"run"}
