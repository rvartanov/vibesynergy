"""Why a day of the plan has no session (#964). Synthetic plan only."""

from __future__ import annotations

from datetime import date, timedelta

import anyio
import pytest
from mcp import Client

from vibesynergy.core.timeutil import user_today
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal import prefs
from vibesynergy.query import empty_days, plan_model, plan_revision

RUN = "Easy.\n\n- 40m Z2 Pace"


@pytest.fixture
def day() -> date:
    return user_today() + timedelta(days=3)


@pytest.fixture
def plan(runtime, day) -> str:
    plan_model.create_plan(
        runtime.engine, name="Plan", start=day - timedelta(weeks=4), end=day + timedelta(weeks=20),
        reason="r", author="athlete",
    )  # fmt: skip
    return str(plan_model.current_plan_id(runtime.engine))


def _run(rt, day: date, slot: str = "run") -> str:
    return plan_model.set_session(
        rt.engine, session_id=None, day=day, name="Easy run", sport="Run", description=RUN,
        reason="r", author="Claude", slot=slot,
    )["session_id"]  # fmt: skip


def _revise(rt, plan: str, sessions: list[dict], reason: str) -> int:
    today = user_today()
    return plan_revision.apply(
        rt.engine, plan_id=plan, sessions=sessions, cause={"kind": "test"}, author="plan_builder",
        reason=reason, today=today, horizon_end=today + timedelta(days=9),
    )["revision"]  # fmt: skip


def _one(rt, day: date) -> dict:
    found = empty_days.explain(rt.engine, day, day, rt.settings.data_dir)
    assert found is not None
    (only,) = found["days"]
    return only


def test_a_day_with_a_session_needs_no_reason(runtime, plan, day) -> None:
    _run(runtime, day)
    assert empty_days.explain(runtime.engine, day, day) is None


def test_the_fine_tuning_that_took_a_session_out_says_why(runtime, plan, day) -> None:
    ident = _run(runtime, day)
    revision = _revise(
        runtime, plan, [{"id": f"{plan}:x", "date": day + timedelta(days=1), "name": "Ride",
                         "sport": "Ride", "description": "Ride.\n\n- 60m 65%"}], "New season",
    )  # fmt: skip
    today = user_today()
    plan_revision.amend(
        runtime.engine, revision, reason="A recovery week after a long race", author="Claude",
        today=today, horizon_end=today + timedelta(days=9),
        sessions=[{"id": ident, "remove": True}],
    )  # fmt: skip
    (out,) = _one(runtime, day)["taken_out"]
    assert (out["name"], out["by"]) == ("Easy run", "Claude")
    assert out["why"] == "A recovery week after a long race"


def test_only_the_last_change_of_the_day_counts(runtime, plan, day) -> None:
    first, second = _run(runtime, day), _run(runtime, day, "run-2")
    for ident, reason in ((first, "An old reason"), (second, "The newest reason")):
        _revise(runtime, plan, [{"id": ident, "remove": True}], reason)
    assert [x["why"] for x in _one(runtime, day)["taken_out"]] == ["The newest reason"]


def test_a_moved_session_names_its_new_day(runtime, plan, day) -> None:
    ident = _run(runtime, day)
    later = day + timedelta(days=2)
    plan_model.move_session(
        runtime.engine, session_id=ident, day=later, reason="Away that day", author="portal"
    )
    (out,) = _one(runtime, day)["taken_out"]
    assert (out["moved_to"], out["why"], out["by"]) == (
        later.isoformat(),
        "Away that day",
        "portal",
    )


def test_a_free_day_nothing_was_taken_from(runtime, plan, day) -> None:
    assert _one(runtime, day)["taken_out"] == [] and not _one(runtime, day)["chosen_rest_day"]
    free = [d for d in range(7) if d != day.weekday()]
    prefs.save(runtime.settings.data_dir, {"plan_builder": {"training_days": free}})
    assert _one(runtime, day)["chosen_rest_day"]


def test_no_plan_or_a_long_window_gives_nothing(runtime, day) -> None:
    assert empty_days.explain(runtime.engine, day, day) is None


def test_every_read_a_coach_uses_for_the_plan_carries_it(runtime, plan, day) -> None:
    ident = _run(runtime, day)
    plan_model.skip_session(runtime.engine, session_id=ident, reason="Too much", author="portal")
    week = f"{day.isocalendar().year}-W{day.isocalendar().week:02d}"
    span = {"start": day.isoformat(), "end": day.isoformat()}

    async def go(name: str, args: dict):
        tokens = set_connection("client-1", scopes=frozenset({"read"}), role="own")
        try:
            async with Client(build_server(runtime)) as client:
                return (await client.call_tool(name, args)).structured_content["data"]
        finally:
            reset_connection(tokens)

    for name, args in (
        ("vibesynergy_plan_model", span),
        ("vibesynergy_calendar_items", span),
        ("vibesynergy_week", {"week": week}),
    ):
        data = anyio.run(go, name, args)
        found = {d["date"]: d for d in data["empty_days"]["days"]}[day.isoformat()]
        assert found["taken_out"][0]["why"] == "Too much", name


def test_a_moved_session_keeps_the_reason_of_its_own_change(runtime, plan, day) -> None:
    moved, other = _run(runtime, day), _run(runtime, day + timedelta(days=4))
    away = {"id": moved, "date": day + timedelta(days=1), "name": "Easy run", "sport": "Run",
            "description": RUN, "slot": "run"}  # fmt: skip
    revision = _revise(runtime, plan, [away], "The builder's reason")
    today = user_today()
    plan_revision.amend(
        runtime.engine, revision, reason="About another session", author="Claude", today=today,
        horizon_end=today + timedelta(days=9), sessions=[{"id": other, "remove": True}],
    )  # fmt: skip
    (out,) = _one(runtime, day)["taken_out"]
    assert out["why"] == "The builder's reason"
    # Fine-tuned itself: both reasons, since the record does not tell them apart.
    plan_revision.amend(
        runtime.engine, revision, reason="Shorter", author="Claude", today=today,
        horizon_end=today + timedelta(days=9),
        sessions=[{**away, "description": "Easy.\n\n- 30m Z2 Pace"}],
    )  # fmt: skip
    (out,) = _one(runtime, day)["taken_out"]
    assert out["why"] == "The builder's reason / Shorter"
    # Moved on again: the day it is on now.
    last = day + timedelta(days=2)
    plan_model.move_session(
        runtime.engine, session_id=moved, day=last, reason="Later", author="portal"
    )
    assert _one(runtime, day)["taken_out"][0]["moved_to"] == last.isoformat()


def test_an_undone_revision_that_had_filled_the_day(runtime, plan, day) -> None:
    ident = _run(runtime, day + timedelta(days=1))
    here = {"id": ident, "date": day, "name": "Easy run", "sport": "Run", "description": RUN,
            "slot": "run"}  # fmt: skip
    revision = _revise(runtime, plan, [here], "New season")
    plan_revision.revert(
        runtime.engine, revision, author="portal", today=user_today(), reason="Put it back"
    )
    assert _one(runtime, day)["taken_out"][0]["why"] == "Put it back"


def test_a_failure_never_takes_the_plan_read_with_it(runtime, plan, day, monkeypatch) -> None:
    def broken(*_args):
        raise KeyError("made up")

    monkeypatch.setattr(empty_days, "_explain", broken)
    assert empty_days.explain(runtime.engine, day, day) is None


def test_a_hand_move_keeps_its_reason_when_the_revision_is_undone(runtime, plan, day) -> None:
    ident = _run(runtime, day + timedelta(days=1))
    here = {"id": ident, "date": day, "name": "Easy run", "sport": "Run", "description": RUN,
            "slot": "run"}  # fmt: skip
    more = {"id": f"{plan}:x", "date": day + timedelta(days=2), "name": "Ride", "sport": "Ride",
            "description": "Ride.\n\n- 60m 65%"}  # fmt: skip
    revision = _revise(runtime, plan, [here, more], "New season")
    plan_model.move_session(
        runtime.engine, session_id=ident, day=day + timedelta(days=3), reason="Hand move",
        author="portal",
    )  # fmt: skip
    plan_revision.revert(
        runtime.engine, revision, author="portal", today=user_today(), reason="Put it back"
    )
    assert [x["why"] for x in _one(runtime, day)["taken_out"]] == ["Hand move"]


def test_a_move_after_the_undo_does_not_hide_the_undo(runtime, plan, day) -> None:
    ident = _run(runtime, day + timedelta(days=1))
    here = {"id": ident, "date": day, "name": "Easy run", "sport": "Run", "description": RUN,
            "slot": "run"}  # fmt: skip
    revision = _revise(runtime, plan, [here], "New season")
    plan_revision.revert(
        runtime.engine, revision, author="portal", today=user_today(), reason="Put it back"
    )
    plan_model.move_session(
        runtime.engine, session_id=ident, day=day + timedelta(days=3), reason="Later",
        author="portal",
    )  # fmt: skip
    assert [x["why"] for x in _one(runtime, day)["taken_out"]] == ["Put it back"]


def _easy(ident, day, slot="run"):
    return {"id": ident, "date": day, "name": "Easy run", "sport": "Run", "description": RUN,
            "slot": slot}  # fmt: skip


def test_a_later_rebuild_keeps_its_reason_when_an_older_one_is_undone(runtime, plan, day) -> None:
    ident = _run(runtime, day + timedelta(days=1))
    other = _run(runtime, day + timedelta(days=5), "run-2")
    first = _revise(
        runtime,
        plan,
        [_easy(ident, day), _easy(other, day + timedelta(days=6), "run-2")],
        "First rebuild",
    )
    _revise(runtime, plan, [_easy(ident, day + timedelta(days=2))], "Second rebuild")
    plan_revision.revert(
        runtime.engine, first, author="portal", today=user_today(), reason="Put it back"
    )
    assert [x["why"] for x in _one(runtime, day)["taken_out"]] == ["Second rebuild"]


def test_an_undo_after_fine_tuning_over_a_hand_move_is_the_reason(runtime, plan, day) -> None:
    ident = _run(runtime, day + timedelta(days=1))
    revision = _revise(runtime, plan, [_easy(ident, day)], "New season")
    plan_model.move_session(
        runtime.engine, session_id=ident, day=day + timedelta(days=3), reason="Hand move",
        author="portal",
    )  # fmt: skip
    today = user_today()
    plan_revision.amend(
        runtime.engine, revision, reason="Back", author="Claude", today=today,
        horizon_end=today + timedelta(days=9), sessions=[_easy(ident, day)],
    )  # fmt: skip
    plan_revision.revert(
        runtime.engine, revision, author="portal", today=today, reason="Put it back"
    )
    assert [x["why"] for x in _one(runtime, day)["taken_out"]] == ["Put it back"]


def test_a_move_the_undo_left_alone_keeps_its_reason(runtime, plan, day) -> None:
    ident = _run(runtime, day)
    more = {"id": f"{plan}:x", "date": day + timedelta(days=2), "name": "Ride", "sport": "Ride",
            "description": "Ride.\n\n- 60m 65%"}  # fmt: skip
    revision = _revise(runtime, plan, [_easy(ident, day + timedelta(days=1)), more], "New season")
    plan_model.move_session(
        runtime.engine, session_id=ident, day=day + timedelta(days=3), reason="Hand move",
        author="portal",
    )  # fmt: skip
    plan_revision.revert(
        runtime.engine, revision, author="portal", today=user_today(), reason="Put it back"
    )
    assert [x["why"] for x in _one(runtime, day)["taken_out"]] == ["New season"]
