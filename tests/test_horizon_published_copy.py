"""#311: a session published inside the plan horizon and then moved beyond it has its old
copy removed, on intervals.icu and on Garmin. Only a session without a copy waits for the
horizon. Fakes only: nothing reaches a real service."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from test_garmin_strength import Garmin
from test_plan_model import _put

from vibesynergy.query import garmin_strength, icu_plan, plan_model, plan_revision
from vibesynergy.store.schema import garmin_strength_delivery, plan_link

TODAY = date(2026, 11, 9)  # a Monday
HORIZON_END = TODAY + timedelta(days=8)
NEAR, FAR = TODAY + timedelta(days=3), TODAY + timedelta(days=20)
NAME = "Duurloop 45'"


def _season_session(runtime) -> str:
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 12 - 1),
        reason="new season",
        author="athlete",
    )
    plan_revision.apply(
        runtime.engine,
        reason="season",
        author="ai-coach",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=HORIZON_END,
        sessions=[
            {
                "date": NEAR,
                "name": NAME,
                "sport": "Run",
                "description": "Rustig.\n\n- 45m Z2 HR",
                "layer": "season",
            }
        ],
    )
    return plan_model.view(runtime.engine, NEAR, NEAR)["sessions"][0]["session_id"]


def _fake_intervals(runtime, monkeypatch) -> list[tuple]:
    """intervals.icu as a fake: a created event lands in the local cache, as a sync would."""
    calls: list[tuple] = []

    def create(engine, client, **k: Any) -> dict[str, Any]:
        calls.append(("create", k["start_date"]))
        _put(
            runtime,
            [
                {
                    "id": 77,
                    "category": "WORKOUT",
                    "type": "Run",
                    "start_date_local": f"{k['start_date'].isoformat()}T00:00:00",
                    "name": k["name"],
                    "description": k["description"],
                    "updated": "2026-11-09T08:00:00Z",
                }
            ],
        )
        return {"event_id": "77", "version": "v1"}

    monkeypatch.setattr(icu_plan, "create_event", create)
    monkeypatch.setattr(
        icu_plan,
        "update_event",
        lambda engine, client, **k: calls.append(("update", k["event_id"])) or {},
    )
    monkeypatch.setattr(
        icu_plan,
        "delete_event",
        lambda engine, client, **k: calls.append(("delete", k["event_id"])) or {},
    )
    return calls


def _links(runtime) -> list[str]:
    with runtime.engine.connect() as conn:
        return list(
            conn.execute(select(plan_link.c.remote_id).where(plan_link.c.target == "intervals"))
            .scalars()
            .all()
        )


def test_a_published_session_moved_beyond_the_horizon_loses_its_old_copy(
    runtime, monkeypatch
) -> None:
    sid = _season_session(runtime)
    calls = _fake_intervals(runtime, monkeypatch)
    out = plan_model.mirror(runtime.engine, None, horizon_end=HORIZON_END)
    assert out["created"] == [sid] and calls == [("create", NEAR)] and _links(runtime) == ["77"]

    plan_model.move_session(runtime.engine, session_id=sid, day=FAR, reason="r", author="Claude")
    calls.clear()
    preview = plan_model.mirror(runtime.engine, None, dry_run=True, horizon_end=HORIZON_END)
    assert preview["removed"] == [sid] and calls == []
    out = plan_model.mirror(runtime.engine, None, horizon_end=HORIZON_END)
    # The old copy is gone, not moved to a day the horizon has not reached.
    assert calls == [("delete", "77")]
    assert out["removed"] == [sid] and out["later"] == 1 and _links(runtime) == []

    # Nothing left to do until the horizon reaches the session; then it is copied again.
    calls.clear()
    out = plan_model.mirror(runtime.engine, None, horizon_end=HORIZON_END)
    assert calls == [] and out["removed"] == [] and out["later"] == 1
    out = plan_model.mirror(runtime.engine, None, horizon_end=FAR)
    assert calls == [("create", FAR)] and out["created"] == [sid]


def test_an_unpublished_session_beyond_the_horizon_just_waits(runtime, monkeypatch) -> None:
    sid = _season_session(runtime)
    plan_model.move_session(runtime.engine, session_id=sid, day=FAR, reason="r", author="Claude")
    calls = _fake_intervals(runtime, monkeypatch)
    out = plan_model.mirror(runtime.engine, None, horizon_end=HORIZON_END)
    assert calls == [] and out["later"] == 1 and out["removed"] == [] and out["created"] == []


def test_a_garmin_delivery_moved_beyond_the_horizon_is_withdrawn(runtime) -> None:
    sid = _season_session(runtime)
    api = Garmin()
    lookahead = (HORIZON_END - TODAY).days
    result = garmin_strength.reconcile(runtime.engine, lambda: api, TODAY, ("run",), lookahead)
    assert result["delivered"] == 1

    plan_model.move_session(runtime.engine, session_id=sid, day=FAR, reason="r", author="Claude")
    api.calls.clear()
    result = garmin_strength.reconcile(runtime.engine, lambda: api, TODAY, ("run",), lookahead)
    assert result["withdrawn"] == 1 and result["delivered"] == 0
    assert [c[0] for c in api.calls if c[0] != "read"] == ["unschedule", "delete"]
    with runtime.engine.connect() as conn:
        state = conn.execute(
            select(garmin_strength_delivery.c.state).where(
                garmin_strength_delivery.c.session_id == sid
            )
        ).scalar()
    assert state == "withdrawn"
