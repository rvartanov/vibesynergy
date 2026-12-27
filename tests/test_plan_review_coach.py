"""What the plan review finds is work for the AI coach (#61): it corrects a text that is out of
date itself and proposes the rest; the athlete gets no list of findings. Synthetic data."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from test_coach_runner import KEY, FakeModel, done, tool_use
from test_replan_task import _planned, _season, _today, rt  # noqa: F401

from vibesynergy import alerts
from vibesynergy.coach_runner import replan, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import inbox, plan_proposals, plan_review, plan_revision, workout_model
from vibesynergy.store.schema import plan_session

MODEL = {"provider": "anthropic", "model": "claude-haiku-4-5-20251001"}


def _review(rt, key: str, *sessions: dict[str, Any], fix: str = "Haal die zin weg."):  # noqa: F811
    found = [
        {
            "level": "problem",
            "session_id": s["session_id"],
            "monday": None,
            "rule": None,
            "found": "De uitleg noemt iets dat niet meer geldt.",
            "fix": fix,
        }
        for s in sessions
    ]
    answer = {
        "content": [{"type": "text", "text": json.dumps({"findings": found})}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 10, "output_tokens": 10},
    }
    out = runner.run(rt, "plan_review", key, _today(rt), client=FakeModel(answer))
    assert out.status == "done", out.error


def _pending(rt) -> dict[str, Any]:  # noqa: F811
    return (replan.state(rt).get("pending") or {}).get("changes") or {}


def _handle(rt, key: str, *calls: dict[str, Any], also: Any = None) -> FakeModel:  # noqa: F811
    model = FakeModel(*(tool_use("vibesynergy_revision_tune", c) for c in calls), done())
    payload = {"changes": {"plan_review": _pending(rt)["plan_review"]}}
    out = runner.run(rt, "replan", key, _today(rt), trigger="replan", payload=payload, client=model)
    assert out.status == "done", out.error
    return model


@pytest.fixture
def season(rt):  # noqa: F811
    _season(rt)
    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True, "tasks": {"plan_review": MODEL}})
    soon = _today(rt) + timedelta(days=13)
    return [s for s in _planned(rt) if date.fromisoformat(str(s["date"])) <= soon]


def _item(session: dict[str, Any], **changes: Any) -> dict[str, Any]:
    keys = ("session_id", "name", "sport", "description")
    return {**{k: session[k] for k in keys}, "date": str(session["date"]), **changes}


def _training(session: dict[str, Any]) -> tuple[Any, str]:
    parsed = workout_model.parse_intervals(session["description"])
    return parsed.steps, parsed.garmin_block


def _with_text(session: dict[str, Any], text: str) -> str:
    parsed = workout_model.parse_intervals(session["description"])
    parsed.intro = text
    return workout_model.render_text(parsed)


def _stored(rt, session: dict[str, Any]) -> Any:  # noqa: F811
    with rt.engine.connect() as conn:
        return conn.execute(
            select(plan_session).where(plan_session.c.id == session["session_id"])
        ).one()


def test_a_text_out_of_date_is_corrected_at_once_without_a_notice(rt, season) -> None:  # noqa: F811
    session = season[0]
    _review(rt, "one", session)
    assert list(_pending(rt)) == ["plan_review"]
    assert not [n for n in inbox.inbox(rt, _today(rt))["notices"] if n["kind"] == "plan_review"]
    before, stored = utc_now(), _stored(rt, session)
    text = _with_text(session, "Rustig, met een nieuwe uitleg.")
    model = _handle(
        rt,
        "replan-r",
        {"reason": "De uitleg klopt weer.", "sessions": [_item(session, description=text)]},
    )
    asked = str(model.requests[0])
    assert "Haal die zin weg." in asked and "verandert niets aan het plan" not in asked
    assert plan_proposals.pending(rt.engine) == []
    now = next(s for s in _planned(rt) if s["session_id"] == session["session_id"])
    assert now["description"].startswith("Rustig, met een nieuwe uitleg.")
    assert _training(now) == _training(session)
    # Still a session of the plan builder, so a later replan does not take it for his own.
    after = _stored(rt, session)
    assert after.workout["template"] == stored.workout["template"] and after.slot == stored.slot
    newest = plan_revision.latest(rt.engine, 1)[0]
    assert newest["cause"]["kind"] == "plan_review" and newest["undo"]["available"]
    assert alerts._plan_revisions(rt, before) == []
    assert plan_review.shown(rt.engine) == [] and not _pending(rt).get("plan_review")


@pytest.mark.parametrize(
    "change",
    [
        lambda s: {"description": s["description"] + "\n- 5m Z1 HR"},
        lambda s: {"name": "Iets anders"},
        lambda s: {"date": str(date.fromisoformat(str(s["date"])) + timedelta(days=1))},
    ],
)
def test_a_change_of_the_training_waits_for_the_athlete(rt, season, change) -> None:  # noqa: F811
    session = season[0]
    _review(rt, "one", session)
    revision = plan_revision.latest(rt.engine, 1)
    _handle(rt, "replan-r", {"reason": "Korter.", "sessions": [_item(session, **change(session))]})
    assert plan_revision.latest(rt.engine, 1) == revision
    assert len(plan_proposals.pending(rt.engine)) == 1


def test_a_proposal_turned_down_is_not_made_again(rt, season) -> None:  # noqa: F811
    session = season[0]
    _review(rt, "one", session)
    drop = {"reason": "Eruit.", "sessions": [{"session_id": session["session_id"], "remove": True}]}
    _handle(rt, "replan-r", drop)
    # Found again while the proposal waits: the AI coach got this place already.
    _review(rt, "two", session)
    assert not _pending(rt).get("plan_review")
    (waiting,) = plan_proposals.pending(rt.engine)
    plan_proposals.reject(rt.engine, waiting["id"])
    assert plan_review.shown(rt.engine) == []
    _review(rt, "three", session)
    assert not _pending(rt).get("plan_review")


def test_a_finding_that_no_longer_holds_costs_no_run(rt, season) -> None:  # noqa: F811
    from vibesynergy.query import plan_model

    session = season[0]
    _review(rt, "one", session)
    plan_model.skip_session(
        rt.engine, session_id=session["session_id"], reason="ziek", author="athlete"
    )
    payload = {"changes": {"plan_review": _pending(rt)["plan_review"]}}
    model = FakeModel()
    out = runner.run(rt, "replan", "r", _today(rt), trigger="replan", payload=payload, client=model)
    assert out.status == "done" and out.stop == "no_change" and model.requests == []


def test_a_proposal_after_a_complaint_stays_beside_one_from_the_review(rt, season) -> None:  # noqa: F811
    from test_replan_task import _complaint_run, _drop

    _complaint_run(rt, "replan-injury", _drop(season[1]))
    _review(rt, "one", season[0])
    _handle(rt, "replan-r", _drop(season[0]))
    kinds = {p["arguments"]["cause"]["kind"] for p in plan_proposals.pending(rt.engine)}
    assert kinds == {"injury", "plan_review"}


def test_with_the_replan_task_off_nothing_is_handed_over(rt, season) -> None:  # noqa: F811
    runner_settings.save(rt, {"tasks": {"replan": {"on": False}}})
    _review(rt, "one", season[0])
    assert not _pending(rt).get("plan_review")
    assert len(plan_review.shown(rt.engine)) == 1


def test_with_a_complaint_in_the_same_run_a_text_fix_is_still_only_that(rt, season) -> None:  # noqa: F811
    from test_replan_task import COMPLAINT, _drop

    session, before = season[0], utc_now()
    _review(rt, "one", session)
    text = _with_text(session, "Rustig, met een nieuwe uitleg.")
    fix = {"reason": "De uitleg klopt weer.", "sessions": [_item(session, description=text)]}
    _handle(rt, "replan-r", fix, _drop(season[1]), also=COMPLAINT["changes"])
    assert plan_revision.latest(rt.engine, 1)[0]["cause"]["kind"] == "plan_review"
    assert alerts._plan_revisions(rt, before) == []
    assert len(plan_proposals.pending(rt.engine)) == 1
    assert season[1]["session_id"] in {s["session_id"] for s in _planned(rt)}
