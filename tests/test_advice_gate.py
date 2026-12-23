"""The AI cost proposal, PR A: fewer new versions of the day's advice. The new defaults (2
updates a day, 30 quiet minutes) with their one-time upgrade, and the advice check
(``coach_runner.gate``) before a new version. The model is a scripted fake; data is synthetic."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_coach_runner import KEY, FakeModel
from test_continuous_advice import DAY, at, base_run, hrv, updates

from vibesynergy.coach_runner import gate, runner, triggers
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import SHORT_OUTPUT
from vibesynergy.query import coach_runner as runner_q
from vibesynergy.query import journal
from vibesynergy.store.schema import coach_run

HAIKU = {"provider": "anthropic", "model": "claude-haiku-4-5-20251001"}


def _answer(text: str) -> dict:
    return {
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 900, "output_tokens": 12},
    }


@pytest.fixture
def rt(runtime, monkeypatch):
    # The wait these steps are timed for (5 quiet minutes), as in test_continuous_advice.
    monkeypatch.setattr(triggers, "DEFAULT_COLLAPSE_MINUTES", 5)
    monkeypatch.setattr(triggers, "DEFAULT_MAX_RUNS", 10)
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(runtime, {"enabled": True})
    return runtime


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(runner, "_client", lambda rt, client=None, provider="anthropic": fake)
    return fake


def _gate_on(rt) -> None:
    runner_settings.save(rt, {"tasks": {gate.TASK: HAIKU}})


def _gate_rows(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(select(coach_run).where(coach_run.c.job == gate.TASK)).mappings()
        ]


# --- the new defaults ---------------------------------------------------------------------------


def test_the_new_defaults_are_two_updates_and_thirty_quiet_minutes(runtime):
    assert triggers.DEFAULT_MAX_RUNS == 2 and triggers.DEFAULT_COLLAPSE_MINUTES == 30
    cfg = runner_settings.load(runtime)
    assert cfg.advice == {"limited": True, "max_runs": 2, "collapse_minutes": 30}
    assert triggers.max_wait(cfg).total_seconds() == 90 * 60


def test_settings_still_at_the_old_defaults_move_once_and_a_choice_stays(runtime):
    store = runner_settings.store(runtime)
    store.set(
        runner_settings.SETTINGS_DOC,
        {"enabled": True, "advice": {"limited": True, "max_runs": 10, "collapse_minutes": 5}},
    )
    assert runner_settings.load(runtime).advice["max_runs"] == 2
    assert runner_settings.load(runtime).advice["collapse_minutes"] == 30
    runner_settings.save(runtime, {"monthly_cap_usd": 50})  # any save writes the new form
    saved = store.get(runner_settings.SETTINGS_DOC)
    assert saved["advice"]["max_runs"] == 2 and saved["advice_version"] == 2
    # A value chosen otherwise before stays.
    store.set(
        runner_settings.SETTINGS_DOC,
        {"enabled": True, "advice": {"limited": True, "max_runs": 4, "collapse_minutes": 12}},
    )
    assert runner_settings.load(runtime).advice == {
        "limited": True,
        "max_runs": 4,
        "collapse_minutes": 12,
    }
    # 10 chosen now holds: the upgrade never moves a new choice.
    runner_settings.save(runtime, {"advice": {"max_runs": 10, "collapse_minutes": 5}})
    assert runner_settings.load(runtime).advice["max_runs"] == 10
    assert runner_settings.load(runtime).advice["collapse_minutes"] == 5


# --- the advice check ---------------------------------------------------------------------------


def test_without_a_model_for_the_check_every_change_runs_as_before(rt, model):
    base_run(rt)
    hrv(rt, 48.0)
    assert updates(rt, at(9, 0)) == []
    (item,) = updates(rt, at(9, 6))
    assert item["job"] == "morning" and model.requests == [] and _gate_rows(rt) == []


def test_skip_keeps_the_advice_and_is_never_asked_twice(rt, model):
    _gate_on(rt)
    model.script.append(_answer("SKIP: HRV within the normal range"))
    base_run(rt)
    hrv(rt, 48.0)
    assert updates(rt, at(9, 6)) == []
    assert updates(rt, at(9, 20)) == []  # the same data: not asked again
    assert len(model.requests) == 1
    request = model.requests[0]
    assert request["model"] == HAIKU["model"] and request["max_tokens"] == SHORT_OUTPUT
    # A model that always thinks does so within this number: a line's worth leaves no line.
    assert SHORT_OUTPUT >= 2_000
    assert "hrv" in request["messages"][0]["content"]
    (row,) = _gate_rows(rt)
    assert row["status"] == "done" and row["cost_usd"] > 0 and row["trigger"] == "event"
    assert row["harness"]["decision"] == "skip"
    # The run log shows why a short call stopped, and after how many tokens.
    (logged,) = runner_q.harness_runs(rt, gate.TASK)
    assert (logged["output_tokens"], logged["stop_reason"]) == (row["output_tokens"], "end_turn")
    found = triggers.check(rt, runner_settings.load(rt), at(9, 30))
    assert found["gated"] == "HRV within the normal range" and found["due"] is False
    assert triggers.pending(rt, DAY, at(9, 30)) is None
    # New data asks again; the answer RUN lets the advice run.
    model.script.append(_answer("RUN: HRV dropped sharply"))
    hrv(rt, 30.0)
    (item,) = updates(rt, at(9, 40))
    assert item["job"] == "morning" and len(model.requests) == 2
    assert triggers.runs_today(rt, at(9, 40)) == 0  # the check is no advice update


def test_a_note_an_injury_the_checkin_and_a_reply_are_never_held(rt, model):
    _gate_on(rt)
    base_run(rt)
    journal.add_note(rt.engine, text="Kuit voelt stijf.", start=DAY)
    (item,) = updates(rt, at(9, 1))
    assert "note" in item["payload"]["changes"] and model.requests == []
    for kinds in (["checkin"], ["reply"], ["injury", "hrv"]):
        assert gate.applies(kinds) is False
    assert gate.applies(["hrv", "activity"]) is True


def test_a_sleep_check_alone_makes_no_new_version_without_asking(rt, model):
    found = gate.decide(rt, runner_settings.load(rt), DAY, DAY, ["sleep_check"], "gate-x")
    assert found == {"decision": "skip", "reason": "sleep check only", "by": "rule"}
    assert model.requests == []
    assert gate.free_skip(["sleep_check", "hrv"]) is False


def test_a_failure_or_an_unclear_answer_lets_the_advice_run(rt, model):
    _gate_on(rt)
    model.script.extend([RuntimeError("down"), _answer("Maybe, hard to say")])
    base_run(rt)
    hrv(rt, 48.0)
    assert updates(rt, at(9, 0)) == []
    (item,) = updates(rt, at(9, 6))
    assert item["job"] == "morning"
    hrv(rt, 30.0)
    assert updates(rt, at(9, 10)) == []
    assert len(updates(rt, at(9, 20))) == 1
    rows = _gate_rows(rt)
    assert [r["status"] for r in rows] == ["failed", "failed"]


def test_the_check_switched_off_or_over_budget_asks_nothing(rt, model, monkeypatch):
    _gate_on(rt)
    runner_settings.save(rt, {"tasks": {gate.TASK: {"on": False}}})
    assert gate.ready(rt, runner_settings.load(rt)) is False
    runner_settings.save(rt, {"tasks": {gate.TASK: {"on": True}}})
    assert gate.ready(rt, runner_settings.load(rt)) is True
    monkeypatch.setattr(runner, "over_budget", lambda rt, cfg, now=None: True)
    assert gate.ready(rt, runner_settings.load(rt)) is False


def test_parse():
    assert gate.parse("SKIP: same as planned") == ("skip", "same as planned")
    assert gate.parse("**RUN**: worse night\nmore") == ("run", "worse night")
    assert gate.parse("run") == ("run", "")
    assert gate.parse("I think so") is None and gate.parse("") is None


# --- the task on Settings → AI coach → Tasks -----------------------------------------------------


def test_the_check_is_a_task_that_starts_without_a_model_and_follows_the_morning(runtime):
    cfg = runner_settings.load(runtime)
    assert runner_settings.choice(cfg, gate.TASK)["model"] == ""
    assert runner_settings.RECOMMENDED[gate.TASK] == ("light", "off")
    # Settings from before a model had to be chosen ran every task on one model: the new
    # task does not join it.
    runner_settings.store(runtime).set(runner_settings.SETTINGS_DOC, {"enabled": True})
    cfg = runner_settings.load(runtime)
    assert runner_settings.choice(cfg, "morning")["model"] == runner_settings.LEGACY_MODEL
    assert runner_settings.choice(cfg, gate.TASK)["model"] == ""
    state = runner_q.overview(runtime)
    assert gate.TASK in state["chat_tasks"] and state["line_tasks"][gate.TASK] == "morning"
    assert gate.TASK in state["unchosen"]
