"""The independent plan review (#61): one call without tools after the morning advice, whose
findings are checked against the plan it read. The model is a scripted fake; data is synthetic."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select
from test_coach_runner import KEY, FakeModel

from vibesynergy.coach_runner import plan_review, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.query import inbox, plan_model
from vibesynergy.query import plan_review as plan_review_q
from vibesynergy.store.schema import coach_run, plan_session

DAY = date(2026, 11, 3)  # a Tuesday
MODEL = {"provider": "anthropic", "model": "claude-haiku-4-5-20251001"}


@pytest.fixture
def rt(runtime):
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(runtime, {"enabled": True, "tasks": {"plan_review": MODEL}})
    return runtime


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(runner, "_client", lambda rt, client=None, provider="anthropic": fake)
    return fake


@pytest.fixture
def session(rt) -> str:
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=DAY - timedelta(days=1),
        end=DAY + timedelta(days=26),
        reason="new season",
        author="athlete",
    )
    plan_model.set_week(
        rt.engine, week=1, note="Rustige week", reason="new season", author="athlete"
    )
    return plan_model.set_session(
        rt.engine,
        session_id=None,
        day=DAY + timedelta(days=2),
        name="Duurrit Z2 60'",
        sport="Ride",
        description="Rustig, na de wedstrijd.\n\nMain set\n- 60m 65-75%",
        reason="de wedstrijd is woensdag",
        author="coach",
    )["session_id"]


def answer(*findings: dict, text: str | None = None) -> dict:
    return {
        "content": [{"type": "text", "text": text or json.dumps({"findings": list(findings)})}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 9000, "output_tokens": 120},
    }


def finding(**changes) -> dict:
    return {
        "level": "problem",
        "session_id": None,
        "monday": None,
        "rule": None,
        "found": "De tekst noemt een wedstrijd die er niet meer is.",
        "fix": "Schrijf de tekst opnieuw.",
        **changes,
    }


def review(rt, day: date = DAY):
    return runner.run(rt, "plan_review", day.isoformat(), day, trigger="event")


def shown(rt, day: date = DAY) -> list[str]:
    notices = inbox.inbox(rt, day)["notices"]
    return [f"{n['name']}: {n['found']}" for n in notices if n["kind"] == "plan_review"]


def at(rt, hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=runner.zone(rt))


def due(rt, now: datetime) -> bool:
    return plan_review.due(rt, runner_settings.load(rt), now) is not None


def test_the_review_reads_the_plan_and_its_finding_waits_for_the_athlete(rt, model, session):
    model.script.append(answer(finding(session_id=session)))
    result = review(rt)
    assert result.status == "done", result.error
    request = model.requests[0]
    assert "tools" not in request
    sent = request["messages"][0]["content"]
    assert session in sent and "de wedstrijd is woensdag" in sent
    assert "Je controleert een trainingsplan" in request["system"][0]["text"]
    (message,) = shown(rt)
    assert "Duurrit Z2 60'" in message and "een wedstrijd die er niet meer is" in message
    with rt.engine.connect() as conn:
        row = conn.execute(select(coach_run)).mappings().one()
    assert row["job"] == "plan_review" and row["cost_usd"] > 0 and row["entry_id"] is None


def test_a_finding_goes_once_the_session_changes_or_its_day_passes(rt, model, session):
    monday = (DAY - timedelta(days=1)).isoformat()
    model.script.append(answer(finding(session_id=session), finding(monday=monday, level="look")))
    review(rt)
    assert len(shown(rt)) == 2
    assert len(shown(rt, DAY + timedelta(days=3))) == 1  # the ride has passed, the week not
    assert shown(rt, DAY + timedelta(days=7)) == []
    plan_model.move_session(
        rt.engine,
        session_id=session,
        day=DAY + timedelta(days=4),
        reason="ander weer",
        author="athlete",
    )
    assert shown(rt) == []  # the week's finding goes too: its sessions changed


@pytest.mark.parametrize(
    "wrong",
    [
        {"session_id": "made-up"},
        {"monday": "2027-06-07"},
        {"monday": ["2026-11-02"]},
        {"session_id": {"a": 1}},
        {},  # no place at all
        {"rule": "NOPE-1"},
        {"level": "stop"},
        {"fix": ""},
        {"fix": 5},
        {"found": "Zie plan_session_move."},
        {"found": "x" * 401},
    ],
)
def test_a_finding_that_rests_on_nothing_is_dropped(rt, model, session, wrong):
    base = {} if wrong == {} else {"session_id": session}
    if "monday" in wrong:
        base = {}
    model.script.append(
        answer(finding(**{**base, **wrong}), finding(session_id=session, fix="Goed"))
    )
    assert review(rt).status == "done"
    assert [f["fix"] for f in plan_review_q.open_findings(rt.engine, DAY)] == ["Goed"]


@pytest.mark.parametrize("text", ["Alles prima!", '{"findings": 3}', "[]", '{"findings": [{}]}'])
def test_an_answer_in_another_form_is_a_failed_run(rt, model, session, text):
    model.script.append(answer(text=text))
    assert review(rt).status == "failed"
    assert shown(rt) == [] and not due(rt, at(rt, 12))


def test_a_plan_without_findings_is_a_good_answer(rt, model, session):
    model.script.append(answer(text='```json\n{"findings": []}\n```'))
    assert review(rt).status == "done" and shown(rt) == []


def test_it_runs_after_the_morning_advice_and_only_when_the_plan_changed(rt, model, session):
    assert not due(rt, at(rt, 7, 30)) and due(rt, at(rt, 8, 0))
    assert any(i["job"] == "plan_review" for i in schedule.due_runs(rt, at(rt, 8, 0)))
    model.script.append(answer())
    review(rt)
    with rt.engine.begin() as conn:  # the run's clock is the real one; put it on this day
        conn.execute(
            coach_run.update()
            .where(coach_run.c.job == "plan_review")
            .values(finished_at=at(rt, 8, 1))
        )
    tomorrow = DAY + timedelta(days=1)
    assert not due(rt, at(rt, 9, 0))  # once a day
    assert not due(rt, at(rt, 9, 0, tomorrow))  # nothing changed
    assert due(rt, at(rt, 9, 0, DAY + timedelta(days=8)))  # but look again after a week
    plan_model.skip_session(rt.engine, session_id=session, reason="ziek", author="athlete")
    assert due(rt, at(rt, 9, 0, tomorrow))


def test_without_a_model_a_plan_or_the_switch_nothing_runs(rt, model):
    assert not due(rt, at(rt, 9, 0))  # no plan
    plan_model.create_plan(
        rt.engine, name="S", start=DAY, end=DAY + timedelta(days=27), reason="r", author="athlete"
    )
    assert due(rt, at(rt, 9, 0))
    runner_settings.save(rt, {"tasks": {"plan_review": {"on": False}}})
    assert not due(rt, at(rt, 9, 0)) and review(rt).status == "skipped"
    assert model.requests == []


def test_an_upgrade_does_not_switch_it_on(runtime):
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(runtime, {"enabled": True})
    assert not plan_review.ready(runtime, runner_settings.load(runtime))


def test_the_review_changes_nothing_in_the_plan(rt, model, session):
    def rows():
        with rt.engine.connect() as conn:
            return conn.execute(select(plan_session)).all()

    before = rows()
    model.script.append(answer(finding(session_id=session)))
    review(rt)
    assert rows() == before


def test_a_changed_week_note_takes_its_findings_away(rt, model, session):
    model.script.append(answer(finding(session_id=session)))
    review(rt)
    assert len(shown(rt)) == 1
    plan_model.set_week(rt.engine, week=1, note="Zware week", reason="anders", author="athlete")
    assert shown(rt) == []


def test_a_crash_while_reading_the_answer_keeps_the_cost(rt, model, session, monkeypatch):
    def crash(*_args):
        raise TypeError("odd")

    monkeypatch.setattr(plan_review, "validate", crash)
    model.script.append(answer())
    assert review(rt).status == "failed"
    assert runner.get_run(rt, "plan_review", DAY.isoformat())["cost_usd"] > 0
