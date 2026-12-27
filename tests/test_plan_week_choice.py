"""The week's "target vs. feasible" choices (#679 P04): the target moves to the nearest limit
of the feasible range as one revision with undo, "leave it" is remembered per week, and the
plan page gets the line's fields. Synthetic plan and numbers only."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from vibesynergy.portal import prefs
from vibesynergy.query import plan_model, plan_revision, plan_week_choice
from vibesynergy.store.schema import plan_target, plan_week

TODAY = date(2026, 11, 9)  # a Monday
HORIZON_END = TODAY + timedelta(days=13)
MONDAY = TODAY + timedelta(days=7)
TOO_LITTLE_ROOM = {
    "target_min": 720.0,
    "feasible_min": 300.0,
    "feasible_max": 630.0,
    "counted_min": 630.0,
    "non_counting_min": 40.0,
    "covers": "all",
    "reason": "maxima_below_target",
}
TOO_MUCH = {
    **TOO_LITTLE_ROOM,
    "target_min": 210.0,
    "feasible_min": 269.0,
    "reason": "minima_above_target",
}


@pytest.fixture
def plan(runtime, monkeypatch):
    found = plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 4 - 1),
        reason="new season",
        author="athlete",
    )
    plan_model.set_week(
        runtime.engine, week=2, reason="hours", author="athlete", hours={"run": 8.0, "bike": 4.0}
    )
    shown = {"detail": TOO_LITTLE_ROOM}
    monkeypatch.setattr(
        plan_model,
        "hours_details",
        lambda engine, data_dir, plan_id: {MONDAY.isoformat(): shown["detail"]},
    )
    return found["plan_id"], shown


def _hours(runtime) -> dict[str, float]:
    with runtime.engine.connect() as conn:
        return dict(
            conn.execute(select(plan_week.c.hours).where(plan_week.c.monday == MONDAY)).scalar_one()
        )


def _choose(runtime, choice: str) -> dict:
    return plan_week_choice.choose(
        runtime.engine,
        runtime.settings.data_dir,
        monday=MONDAY,
        choice=choice,
        today=TODAY,
        horizon_end=HORIZON_END,
        language="en",
    )


def test_the_target_moves_to_the_nearest_limit(plan) -> None:
    assert plan_week_choice.goal(TOO_LITTLE_ROOM) == 630.0
    assert plan_week_choice.goal(TOO_MUCH) == 269.0
    assert plan_week_choice.goal({**TOO_MUCH, "reason": None}) is None
    assert plan_week_choice.scaled({"run": 8.0, "bike": 4.0}, 630.0) == {"run": 7.0, "bike": 3.5}
    with pytest.raises(ValueError, match="no hours per sport"):
        plan_week_choice.scaled({}, 100.0)


def test_lowering_the_target_is_one_revision_with_undo(runtime, plan) -> None:
    done = _choose(runtime, "target")
    assert done["target_min"] == 630.0
    assert _hours(runtime) == {"run": 7.0, "bike": 3.5}
    revision = plan_revision.get(runtime.engine, done["revision"])
    assert revision["author"] == "athlete"
    assert "lowered to 10.5 h" in revision["reason"]
    assert not [f for f in revision["flags"] if f["kind"] == "no_clear_cause"]
    plan_revision.revert(
        runtime.engine, done["revision"], author="portal", today=TODAY, reason="undone"
    )
    assert _hours(runtime) == {"run": 8.0, "bike": 4.0}


def test_a_target_can_go_down_to_nothing(runtime, plan) -> None:
    _, shown = plan
    plan_model.set_week(
        runtime.engine,
        week=2,
        reason="goal",
        author="athlete",
        targets={"run": {"time_s": 28800}, "bike": {"time_s": 14400, "distance_m": 90000}},
    )
    shown["detail"] = {**TOO_LITTLE_ROOM, "feasible_min": 0.0, "feasible_max": 0.0}
    assert _choose(runtime, "target")["target_min"] == 0.0
    with runtime.engine.connect() as conn:
        left = conn.execute(select(plan_target.c.sport, plan_target.c.time_s)).all()
    assert [tuple(r) for r in left] == [("bike", None)]


def test_raising_the_target_when_the_sessions_need_more(runtime, plan) -> None:
    _, shown = plan
    shown["detail"] = TOO_MUCH
    done = _choose(runtime, "target")
    assert done["target_min"] == 269.0
    assert round(sum(_hours(runtime).values()) * 60) == 269


def test_a_week_that_agrees_or_a_wrong_choice_is_refused(runtime, plan) -> None:
    _, shown = plan
    with pytest.raises(ValueError, match="choice is one of"):
        _choose(runtime, "delete")
    shown["detail"] = {**TOO_LITTLE_ROOM, "reason": None}
    with pytest.raises(ValueError, match="agree"):
        _choose(runtime, "target")


def test_leave_it_is_remembered_until_the_numbers_change(runtime, plan) -> None:
    _, shown = plan
    kept = _choose(runtime, "keep")
    assert _hours(runtime) == {"run": 8.0, "bike": 4.0}  # nothing is changed
    weeks = [{"start": MONDAY.isoformat(), "kind": "load", "when": "future"}]
    plan_week_choice.annotate(
        runtime.engine, runtime.settings.data_dir, weeks, {kept["monday"]: kept["kept"]}
    )
    assert weeks[0]["hours_detail"]["kept"] is True
    assert weeks[0]["hours_detail"]["target_to"] == 630.0
    # The target changes: the line is back.
    shown["detail"] = {**TOO_LITTLE_ROOM, "target_min": 780.0}
    weeks = [{"start": MONDAY.isoformat(), "kind": "load", "when": "future"}]
    plan_week_choice.annotate(
        runtime.engine, runtime.settings.data_dir, weeks, {kept["monday"]: kept["kept"]}
    )
    assert weeks[0]["hours_detail"]["kept"] is False


def test_race_and_past_weeks_and_agreeing_weeks_get_no_line(runtime, plan) -> None:
    _, shown = plan
    start = MONDAY.isoformat()
    for week in (
        {"start": start, "kind": "race", "when": "future"},
        {"start": start, "kind": "load", "when": "past"},
        {"start": "2026-01-05", "kind": "load", "when": "future"},
    ):
        plan_week_choice.annotate(runtime.engine, runtime.settings.data_dir, [week], {})
        assert "hours_detail" not in week
    shown["detail"] = {**TOO_LITTLE_ROOM, "reason": None}
    week = {"start": start, "kind": "load", "when": "future"}
    plan_week_choice.annotate(runtime.engine, runtime.settings.data_dir, [week], {})
    assert "hours_detail" not in week


def test_the_kept_preference_is_checked() -> None:
    assert prefs.VALIDATORS["plan_hours_kept"]({"2026-11-16": "720|300|630"}) == {
        "2026-11-16": "720|300|630"
    }
    with pytest.raises(ValueError, match="dates"):
        prefs.VALIDATORS["plan_hours_kept"]({"monday": "x"})
    with pytest.raises(ValueError, match="object"):
        prefs.VALIDATORS["plan_hours_kept"]("x")


def test_the_routes_give_the_line_apply_a_choice_and_remember_leave_it(
    runtime, plan, monkeypatch
) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app
    from vibesynergy.query import plan_week_choice as module

    monkeypatch.setattr("vibesynergy.portal.routes.views.today", lambda: TODAY, raising=False)
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    write = {"x-vibesynergy": "portal", "origin": "http://localhost"}
    seen = {}
    real = module.annotate

    def spy(engine, data_dir, weeks, kept=None):
        seen["weeks"] = [w["start"] for w in weeks]
        return real(engine, data_dir, weeks, kept)

    monkeypatch.setattr(module, "annotate", spy)
    page = api.get("/api/planning", params={"week": MONDAY.isoformat()})
    assert page.status_code == 200
    # Only the chosen week is read; nothing is added to a page without a week.
    assert seen["weeks"] in ([], [MONDAY.isoformat()])
    refused = api.post(
        "/api/plan/week/hours-choice",
        json={"monday": MONDAY.isoformat(), "choice": "delete"},
        headers=write,
    )
    assert refused.status_code == 400
    kept = api.post(
        "/api/plan/week/hours-choice",
        json={"monday": MONDAY.isoformat(), "choice": "keep"},
        headers=write,
    )
    assert kept.status_code == 200, kept.text
    assert prefs.load(runtime.settings.data_dir)["plan_hours_kept"] == {
        MONDAY.isoformat(): "720|300|630"
    }


def test_the_targets_per_sport_move_with_the_hours_and_back(runtime, plan) -> None:
    for sport, hours in (("run", 8.0), ("bike", 4.0)):
        plan_model.set_target(
            runtime.engine,
            week=2,
            sport=sport,
            time_s=hours * 3600,
            distance_m=1000.0,
            reason="targets",
            author="athlete",
        )

    def targets() -> dict[str, tuple[float, float]]:
        with runtime.engine.connect() as conn:
            rows = conn.execute(select(plan_target).where(plan_target.c.week == 2)).mappings()
            return {r["sport"]: (r["time_s"] / 3600, r["distance_m"]) for r in rows}

    before = targets()
    done = _choose(runtime, "target")
    assert targets() == {"run": (7.0, 1000.0), "bike": (3.5, 1000.0)}
    plan_revision.revert(runtime.engine, done["revision"], author="portal", today=TODAY)
    assert targets() == before
