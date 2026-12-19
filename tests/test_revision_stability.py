"""#739: a settings change that is not about hours or days stays local to the sessions it
concerns, the day pattern of the rest of the season stays as it is, and superseded skipped
rows stay out of the plan model's default answer. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from test_mobility import RACE, TODAY, _plan, _settings

from vibesynergy.query import plan_builder, plan_model, plan_revision
from vibesynergy.store.schema import plan_session


def _apply(rt, cause: dict) -> dict:
    return plan_builder.apply(
        rt.engine,
        rt.settings.data_dir,
        TODAY,
        reason="made-up change",
        author="athlete",
        cause=cause,
        horizon_end=RACE,
    )


def _sessions(rt) -> dict[str, tuple]:
    with rt.engine.connect() as conn:
        return {
            r["id"]: (r["date"], r["slot"], r["name"], r["description"], r["status"])
            for r in conn.execute(select(plan_session)).mappings()
        }


def test_local_slots_reads_the_cause() -> None:
    def cause(*keys: str, kind: str = "settings") -> dict:
        return {"kind": kind, "items": [{"kind": kind, "settings": list(keys)}]}

    assert plan_builder.local_slots(cause("mobility")) == {"mobility"}
    assert plan_builder.local_slots(cause("mobility", "core")) == {"mobility", "core"}
    assert plan_builder.local_slots(cause("doubles")) == frozenset()
    assert plan_builder.local_slots(cause("mobility", "hours_max")) is None
    assert plan_builder.local_slots(cause("training_days")) is None
    assert plan_builder.local_slots(cause("mobility", kind="race")) is None
    assert plan_builder.local_slots({"kind": "settings"}) is None
    assert plan_builder.local_slots(None) is None


def test_a_mobility_change_touches_only_mobility_sessions(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    _apply(runtime, {"kind": "build"})
    before = _sessions(runtime)
    assert before and not [k for k in before if k.endswith(":mobility")]
    _settings(runtime, {"on": True})
    local = {"kind": "settings", "items": [{"kind": "settings", "settings": ["mobility"]}]}
    done = _apply(runtime, local)
    assert done["counts"]["weeks"] == 0 and done["counts"]["targets"] == 0
    after = _sessions(runtime)
    added = set(after) - set(before)
    assert added and all(k.endswith(":mobility") for k in added)
    # Every other session, and so the day pattern of every week, is exactly as it was.
    assert {k: v for k, v in after.items() if k in before} == before
    assert plan_revision.get(runtime.engine, done["revision"])["cause"]["kind"] == "settings"


def test_turning_mobility_off_again_takes_out_only_mobility(runtime) -> None:
    _plan(runtime)
    _settings(runtime, {"on": True})
    _apply(runtime, {"kind": "build"})
    before = _sessions(runtime)
    _settings(runtime, {"on": False})
    _apply(runtime, {"kind": "settings", "items": [{"kind": "settings", "settings": ["mobility"]}]})
    after = _sessions(runtime)
    gone = {k for k in before if after.get(k, ("", "", "", "", "skipped"))[4] != "planned"}
    assert gone and all(k.endswith(":mobility") for k in gone)
    assert {k: v for k, v in after.items() if not k.endswith(":mobility")} == {
        k: v for k, v in before.items() if not k.endswith(":mobility")
    }


def test_the_plan_model_leaves_out_what_a_revision_took_out(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    _apply(runtime, {"kind": "build"})
    window = (TODAY, TODAY + timedelta(days=60))
    with runtime.engine.connect() as conn:
        planned = [
            r["id"]
            for r in conn.execute(
                select(plan_session)
                .where(plan_session.c.status == "planned", plan_session.c.date > TODAY)
                .order_by(plan_session.c.date, plan_session.c.id)
            ).mappings()
        ]
    taken, by_hand = planned[0], planned[1]
    plan_revision.apply(
        runtime.engine,
        reason="made-up",
        author="athlete",
        cause={"kind": "settings"},
        today=TODAY,
        horizon_end=RACE,
        sessions=[{"id": taken, "remove": True}],
    )
    plan_model.skip_session(runtime.engine, session_id=by_hand, reason="made-up", author="athlete")
    default = {s["session_id"]: s for s in plan_model.view(runtime.engine, *window)["sessions"]}
    assert taken not in default  # superseded by a revision: out of the default answer
    assert default[by_hand]["status"] == "skipped"  # a hand skip is information
    full = {
        s["session_id"]: s
        for s in plan_model.view(runtime.engine, *window, include_superseded=True)["sessions"]
    }
    assert full[taken]["superseded"] is True and full[taken]["status"] == "skipped"
    assert "superseded" not in full[by_hand]
    assert len(full) == len(default) + 1
    assert date.fromisoformat(full[taken]["date"]) > TODAY


def _days(rt) -> dict[date, set[str]]:
    out: dict[date, set[str]] = {}
    with rt.engine.connect() as conn:
        for r in conn.execute(
            select(plan_session).where(plan_session.c.status == "planned")
        ).mappings():
            out.setdefault(r["date"], set()).add(str(r["slot"]).split("-")[0])
    return out


def test_fewer_hours_never_put_a_session_on_a_new_day(runtime) -> None:
    """The day pattern is stable across a rebuild: with fewer hours sessions may go, but none
    moves to a day that had none of its kind."""
    _plan(runtime)
    _settings(runtime, {"on": True})
    _apply(runtime, {"kind": "build"})
    before = _days(runtime)
    _settings(runtime, {"on": True}, hours_max=8)
    _apply(
        runtime, {"kind": "settings", "items": [{"kind": "settings", "settings": ["hours_max"]}]}
    )
    after = _days(runtime)
    moved = {
        d: kinds - before.get(d, set())
        for d, kinds in after.items()
        if kinds - before.get(d, set())
    }
    assert moved == {}
