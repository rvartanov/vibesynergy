"""#968: a revision that only changes a week's sessions records that week's hours fields, without
counting the week as changed. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from test_recent_start import TODAY, _plan

from vibesynergy.query import plan_model, plan_revision
from vibesynergy.store.schema import plan_session

MONDAY = TODAY - timedelta(days=TODAY.weekday()) + timedelta(days=7)


def _detail(counted: float) -> dict:
    return {"target_min": 240.0, "counted_min": counted, "reason": None}


def _change(minutes: int) -> dict:
    return {
        "weeks": [{"monday": MONDAY, "note": "made up", "hours_detail": _detail(float(minutes))}],
        "sessions": [
            {
                "id": "s1",
                "date": MONDAY,
                "name": "Easy run",
                "sport": "run",
                "description": f"- {minutes}m Z2 HR",
            }
        ],
    }


def _apply(rt, minutes: int) -> dict:
    return plan_revision.apply(
        rt.engine,
        reason="made-up change",
        author="athlete",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=MONDAY + timedelta(days=28),
        **_change(minutes),
    )


def _shown(weeks: list[dict]) -> dict:
    return next(w for w in weeks if date.fromisoformat(w["monday"]) == MONDAY)


@pytest.fixture
def planned(runtime):
    _plan(runtime, [("base", "load"), ("base", "load")])
    _apply(runtime, 60)
    return runtime


def test_a_session_only_change_records_the_hours_fields(planned) -> None:
    done = _apply(planned, 90)
    assert done["counts"] == {"weeks": 0, "targets": 0, "sessions": 1}
    assert _shown(done["weeks"])["hours_detail"] == {
        "before": _detail(60.0),
        "after": _detail(90.0),
    }
    # The next revision goes on from what this one recorded.
    assert _shown(_apply(planned, 75)["weeks"])["hours_detail"]["before"] == _detail(90.0)


def test_the_hours_fields_never_stand_alone_and_leave_the_undo_as_it_is(planned) -> None:
    changed = _change(60)
    changed["weeks"][0]["hours_detail"] = _detail(61.0)
    same = plan_revision.apply(
        planned.engine,
        reason="made-up change",
        author="athlete",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=MONDAY,
        **changed,
    )
    assert same["revision"] is None
    done = _apply(planned, 90)
    back = plan_revision.revert(planned.engine, done["revision"], author="athlete", today=TODAY)
    assert back["restored"] == {"weeks": 0, "targets": 0, "sessions": 1}
    with planned.engine.connect() as conn:
        row = conn.execute(select(plan_session).where(plan_session.c.id == "s1")).mappings().one()
    assert "1h Z2" in plan_model.session_text(dict(row))


def test_fine_tuning_keeps_the_first_before_and_the_last_after(planned) -> None:
    done = _apply(planned, 90)
    tuned = plan_revision.amend(
        planned.engine,
        done["revision"],
        reason="made-up tuning",
        author="coach",
        today=TODAY,
        horizon_end=MONDAY,
        **_change(75),
    )
    assert tuned["counts"] == {"weeks": 0, "targets": 0, "sessions": 1}
    assert _shown(tuned["weeks"])["hours_detail"] == {
        "before": _detail(60.0),
        "after": _detail(75.0),
    }


def test_a_week_a_session_only_leaves_is_not_shown_empty(planned) -> None:
    moved = _change(60)
    moved["sessions"][0]["date"] = MONDAY + timedelta(days=7)
    moved["weeks"][0]["hours_detail"] = _detail(0.0)
    done = plan_revision.apply(
        planned.engine,
        reason="made-up change",
        author="athlete",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=MONDAY,
        **moved,
    )
    assert [w["monday"] for w in done["weeks"]] == [(MONDAY + timedelta(days=7)).isoformat()]
    # It is recorded all the same.
    assert _shown(_apply(planned, 75)["weeks"])["hours_detail"]["before"] == _detail(0.0)
