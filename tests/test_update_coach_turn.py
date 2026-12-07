"""An update waits for a running AI coach turn, a stop lets the turn end at a safe point,
and a restart closes or continues what it cut off (#422).

The model is a scripted fake, every date and clock is fixed or synthetic, nothing leaves the
test.
"""

from __future__ import annotations

import os
import socket
import threading
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import insert, select, update
from test_chat import DAY, NOW, TAILNET, FakeModel, enable, said, send
from test_chat import tool_use as chat_tool_use
from test_chat_functions import build_script, freeze, last_concept, send_form
from test_coach_runner import DAY as RUN_DAY
from test_coach_runner import done, morning_write
from test_coach_runner import tool_use as run_tool_use
from typer.testing import CliRunner

from vibesynergy.coach_runner import chat, restart, runner
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import about, plan_concepts
from vibesynergy.query import chat as chat_q
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import chat_message, coach_run

DEAD = f"{socket.gethostname()}:{os.getpid() + 999_999}"


@pytest.fixture(autouse=True)
def _fresh():
    restart._DRAIN.clear()
    yield
    restart._DRAIN.clear()
    chat._LANES.clear()


@pytest.fixture
def rt(runtime, monkeypatch):
    rt = Runtime.open(replace(runtime.settings, server={"public_url": f"https://{TAILNET}"}))
    freeze(monkeypatch)
    monkeypatch.setattr(restart, "utc_now", lambda: NOW)
    yield rt
    rt.close()


@pytest.fixture
def run_rt(runtime):
    """The scheduled runs' runtime, as in test_coach_runner (its own day, no frozen clock)."""
    rt = Runtime.open(replace(runtime.settings, server={"public_url": f"https://{TAILNET}"}))
    yield rt
    rt.close()


def running_row(rt, *, job="chat", owner: str | None = "self", updated=None, **harness):
    """A coach_run row marked running, owned by this process (``self``), another one, or
    nobody (None: an older version wrote it)."""
    now = utc_now()
    if owner == "self":
        harness = restart.stamp(harness)  # as every save of a live turn does
        owner = restart.owner()
    elif owner is not None:
        harness[restart.OWNER_KEY] = owner
    with rt.engine.begin() as conn:
        return conn.execute(
            insert(coach_run)
            .values(
                job=job,
                run_key=f"key-{len(harness)}-{owner}-{job}",
                for_date=DAY,
                trigger="chat",
                status="running",
                attempts=1,
                model="synthetic-model",
                started_at=now,
                updated_at=updated or now,
                turns=0,
                input_tokens=0,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
                cost_usd=0.0,
                harness=harness,
            )
            .returning(coach_run.c.id)
        ).scalar_one()


def after_restart(rt, client):
    """What serve does at the next start: close what was cut off, then go on (in this
    thread)."""
    return restart.go_on(rt, restart.close_cut_off(rt), client, background=False)


def finish_row(rt, run_id):
    with rt.engine.begin() as conn:
        conn.execute(update(coach_run).where(coach_run.c.id == run_id).values(status="done"))


# --- who is working ------------------------------------------------------------------------------


def test_a_live_turn_is_busy_and_an_orphan_is_not(runtime):
    rt = runtime
    live = running_row(rt, function="plan")
    running_row(rt, owner=DEAD)  # its process is gone
    running_row(rt, owner=None, updated=utc_now() - timedelta(hours=1))  # long silent
    found = restart.busy(rt.engine)
    assert [r["id"] for r in found] == [live]
    assert restart.describe(found[0], "UTC").startswith("a chat answer (making your plan), ")
    recent = running_row(rt, owner=None, job="morning")  # no owner, but saved just now
    assert recent in [r["id"] for r in restart.busy(rt.engine)]


def test_a_retry_in_a_new_process_is_live(runtime):
    """A retry keeps the first attempt's started_at, from before this process started;
    its owner stamp is what counts."""
    rt = runtime
    run_id = running_row(rt)
    with rt.engine.begin() as conn:
        conn.execute(
            update(coach_run)
            .where(coach_run.c.id == run_id)
            .values(started_at=utc_now() - timedelta(days=2))
        )
    assert [r["id"] for r in restart.busy(rt.engine)] == [run_id]


def test_a_retry_claimed_by_the_runner_is_live(runtime):
    enable(runtime)
    row, _ = runner._claim(runtime, "morning", "retry-key", DAY, "schedule")
    with runtime.engine.begin() as conn:
        conn.execute(
            update(coach_run)
            .where(coach_run.c.id == row["id"])
            .values(status="failed", started_at=utc_now() - timedelta(days=2))
        )
    again, may_run = runner._claim(runtime, "morning", "retry-key", DAY, "schedule")
    assert may_run
    assert again["id"] in [r["id"] for r in restart.busy(runtime.engine)]


def test_a_live_owned_row_silent_too_long_does_not_block(runtime):
    rt = runtime
    running_row(rt, updated=utc_now() - timedelta(minutes=restart.HUNG_MINUTES + 1))
    assert restart.busy(rt.engine) == []


def test_a_pid_used_again_is_not_the_owner(runtime, monkeypatch):
    rt = runtime
    running_row(rt)
    # This process "started" after the row: the row's owner was an earlier process.
    monkeypatch.setattr(restart, "_process_started", lambda pid: utc_now() + timedelta(hours=1))
    assert restart.busy(rt.engine) == []


@pytest.fixture
def update_cli(runtime, monkeypatch):
    from vibesynergy import updater
    from vibesynergy.cli import main

    monkeypatch.setattr(
        updater,
        "check",
        lambda: {"behind": 1, "latest": "abcdef1234", "count_known": True, "titles": []},
    )
    monkeypatch.setattr(updater, "installed", lambda: {"kind": "tool"})
    monkeypatch.setattr(main, "_runtime", lambda _config: runtime)
    ran = []
    monkeypatch.setattr(updater, "run", lambda *a, **k: ran.append(1) or {"result": "ok"})
    monkeypatch.setattr("vibesynergy.cut_release.cut", lambda **_k: None)
    return main, ran


def test_update_waits_for_a_running_turn_and_then_proceeds(runtime, update_cli, monkeypatch):
    main, ran = update_cli
    run_id = running_row(runtime)
    waits = []

    def sleep(seconds):  # the turn finishes while the update waits
        waits.append(seconds)
        finish_row(runtime, run_id)

    monkeypatch.setattr(restart.time, "sleep", sleep)
    result = CliRunner().invoke(main.app, ["update", "--yes"])
    assert result.exit_code == 0, result.output
    said_ = " ".join(result.output.split())
    assert "The AI coach is working (a chat answer, running since " in said_
    assert f"waiting up to {main.UPDATE_WAIT_MINUTES} minutes for it to finish." in said_
    assert waits and ran


def test_update_gives_up_when_the_turn_runs_on(runtime, update_cli, monkeypatch):
    main, ran = update_cli
    running_row(runtime)
    monkeypatch.setattr(main, "UPDATE_WAIT_MINUTES", 0)
    result = CliRunner().invoke(main.app, ["update", "--yes"])
    assert result.exit_code == 1
    assert "The AI coach is still working; try again when it has finished" in " ".join(
        result.output.split()
    )
    assert not ran


def test_update_no_wait_refuses_and_force_goes_on(runtime, update_cli):
    main, ran = update_cli
    running_row(runtime, job="morning")
    result = CliRunner().invoke(main.app, ["update", "--yes", "--no-wait"])
    assert result.exit_code == 1
    said_ = " ".join(result.output.split())
    assert "The AI coach is working (Morning advice, running since " in said_
    assert "(or use --force)" in said_ and not ran
    forced = CliRunner().invoke(main.app, ["update", "--yes", "--force"])
    assert forced.exit_code == 0, forced.output
    assert ran


def test_update_goes_on_past_an_orphaned_turn(runtime, update_cli):
    main, ran = update_cli
    running_row(runtime, owner=DEAD)
    result = CliRunner().invoke(main.app, ["update", "--yes", "--no-wait"])
    assert result.exit_code == 0, result.output
    assert "AI coach" not in result.output and ran


def test_the_portal_update_is_refused_while_the_coach_works(runtime, monkeypatch):
    from vibesynergy import updater

    monkeypatch.setattr(updater, "installed", lambda: {"kind": "tool"})
    monkeypatch.setattr(about, "update_unit", lambda _dir=None: {"running": False})
    running_row(runtime)
    with pytest.raises(ValueError, match="The AI coach is working on an answer"):
        about.start_update(runtime)


# --- the graceful stop ---------------------------------------------------------------------------


def half_plan(rt, *, stop_at_write=True):
    """The plan script up to a first week written; the service stops during that write's
    model response, so the turn ends after its tool round."""
    steps = build_script(rt)

    def write_first(request):
        step = steps[1](request)
        step["content"][-1]["input"]["weeks"] = step["content"][-1]["input"]["weeks"][:1]
        if stop_at_write:
            restart.request_stop()  # SIGTERM arrives while this response is written
        return step

    return steps, write_first


def test_a_stop_mid_turn_keeps_the_work_and_records_the_restart(rt):
    enable(rt)
    steps, write_first = half_plan(rt)
    model = FakeModel(steps[0], write_first, said("nooit"))
    _, answer = send_form(rt, model)
    assert len(model.requests) == 2  # no model call after the safe point
    assert answer["status"] == chat_q.LIMIT
    assert answer["note"] == f"{chat.NOTE_PLAN_PARTIAL}:1:2:{restart.NOTE}"
    concept = plan_concepts.get(rt.engine, last_concept(rt))
    assert concept["status"] == plan_concepts.OPEN  # the week it wrote is kept
    with rt.engine.connect() as conn:
        row = conn.execute(select(coach_run).where(coach_run.c.id == answer["run_id"])).one()
    assert row.stop_reason == answer["note"] and row.finished_at is not None
    kept = row.harness["restart"]
    assert (kept["rounds"], kept["tools"], kept["text"]) == (2, 2, False)
    # The calls with their answers, also the last round's write the model never saw.
    assert [c["tool"] for c in kept["calls"]] == [
        "vibesynergy_plan_concept_open",
        "vibesynergy_plan_concept_write",
    ]
    assert kept["calls"][-1]["result"] and not kept["calls"][-1].get("error")
    assert row.harness[restart.OWNER_KEY] == restart.owner()


def test_the_athletes_own_stop_during_the_drain_stays_his_stop(rt):
    """Stop pressed while the service drains is not relabelled as a restart, so it never
    goes on by itself against his choice."""
    enable(rt)
    steps, write_first = half_plan(rt, stop_at_write=False)

    def stop_now(request):
        step = write_first(request)
        restart.request_stop()
        (lane,) = chat._LANES.values()
        lane.stop.set()  # the athlete presses Stop
        return step

    _, answer = send_form(rt, FakeModel(steps[0], stop_now))
    assert answer["status"] == chat_q.STOPPED and answer["note"] == chat.NOTE_STOPPED
    restart._DRAIN.clear()
    assert after_restart(rt, FakeModel()) == 0


def test_the_hard_stop_at_the_end_of_the_drain_is_a_restart(rt):
    enable(rt)
    steps, write_first = half_plan(rt, stop_at_write=False)

    def hard_stop(request):
        step = write_first(request)
        restart.request_stop()
        (lane,) = chat._LANES.values()
        lane.by_restart = True  # as wait_for_turns does after DRAIN_SECONDS
        lane.stop.set()
        return step

    _, answer = send_form(rt, FakeModel(steps[0], hard_stop))
    assert answer["status"] == chat_q.LIMIT and answer["note"].endswith(f":{restart.NOTE}")


def test_wait_for_turns_stops_a_turn_at_once_after_the_drain(rt):
    lane = chat.Lane(session_id=1, message_id=1)
    chat._LANES[1] = lane

    def ended(_seconds=None):
        if lane.stop.is_set():
            chat._LANES.pop(1, None)

    watcher = threading.Thread(target=lambda: [lane.stop.wait(5), ended()])
    watcher.start()
    assert restart.wait_for_turns(drain=0.1, hard=2) is True
    watcher.join()
    assert restart.draining() and lane.stop.is_set() and lane.by_restart
    assert restart.wait_for_turns(drain=0, hard=0) is True  # nothing runs: at once


# --- after the restart ---------------------------------------------------------------------------


def test_after_a_restart_the_plan_turn_says_so_and_goes_on_once(rt):
    enable(rt)
    steps, write_first = half_plan(rt)
    stopped = FakeModel(steps[0], write_first)
    _, first = send_form(rt, stopped)
    restart._DRAIN.clear()  # the new process
    go_on = FakeModel(said("Ik ga verder met week 2."))
    assert after_restart(rt, go_on) == 1
    found = chat_q.get_message(rt.engine, first["id"])
    assert found["note"] == f"{chat.NOTE_PLAN_PARTIAL}:1:2:{restart.RESUMED}"
    # It runs on the plan's own model, as the turn it goes on with (#421).
    assert go_on.requests[0]["model"] == stopped.requests[0]["model"]
    sent = str(go_on.requests[0]["messages"][-1]["content"])
    assert restart.GO_ON in sent
    # It reads what the stopped turn did, with the last round's answers: no write again.
    assert "vibesynergy_plan_concept_write(" in sent and "doe het niet opnieuw" in sent
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(chat_message).where(chat_message.c.seq > found["seq"])
        ).mappings()
        asked, answer = list(rows)
    assert asked["form"] == {"resume_of": first["id"]}
    assert answer["status"] == chat_q.DONE
    # The concept stays open and the function active: the athlete goes on with it.
    state = chat_q.active_function(chat_q.main_session(rt.engine))
    assert state and state["concept_id"] == last_concept(rt)
    # A second restart starts nothing again.
    assert after_restart(rt, FakeModel()) == 0


def test_a_continuation_cut_off_again_is_not_continued_twice(rt):
    enable(rt)
    steps, write_first = half_plan(rt)
    send_form(rt, FakeModel(steps[0], write_first))
    restart._DRAIN.clear()

    def stop_again(request):
        restart.request_stop()
        return chat_tool_use("vibesynergy_chat_history", {})

    after_restart(rt, FakeModel(stop_again))
    restart._DRAIN.clear()
    assert after_restart(rt, FakeModel()) == 0
    with rt.engine.connect() as conn:
        last = conn.execute(select(chat_message).order_by(chat_message.c.seq.desc()).limit(1)).one()
    assert last.note.endswith(restart.KEPT)


def test_a_turn_killed_outright_is_closed_with_its_note(rt):
    """The old process died without its graceful stop: the answer is still running."""
    enable(rt)
    session = chat_q.main_session(rt.engine)
    _, answer = chat_q.start_turn(rt.engine, session["id"], "Hoe gaat het?")
    run = chat._new_run(rt, f"msg-{answer['id']}", DAY, "synthetic-model")
    chat_q.finish(rt.engine, answer["id"], run_id=run["id"])
    # Plain chat, no function: closed, not continued.
    assert after_restart(rt, FakeModel()) == 0
    found = chat_q.get_message(rt.engine, answer["id"])
    assert found["status"] == chat_q.LIMIT and found["note"] == restart.KEPT
    with rt.engine.connect() as conn:
        row = conn.execute(select(coach_run).where(coach_run.c.id == run["id"])).one()
    assert row.status == "failed" and row.stop_reason == restart.NOTE


def test_no_continuation_over_the_monthly_limit(rt):
    enable(rt, monthly_cap_usd=1.0)
    steps, write_first = half_plan(rt)
    _, first = send_form(rt, FakeModel(steps[0], write_first))
    restart._DRAIN.clear()
    with rt.engine.begin() as conn:  # another run spent the month's limit meanwhile
        conn.execute(
            update(coach_run).where(coach_run.c.id == first["run_id"]).values(cost_usd=5.0)
        )
    assert after_restart(rt, FakeModel()) == 0
    found = chat_q.get_message(rt.engine, first["id"])
    assert found["note"] == f"{chat.NOTE_PLAN_PARTIAL}:1:2:{restart.KEPT}"


def test_an_ordinary_chat_turn_is_kept_not_continued(rt):
    enable(rt)

    def stop(request):
        restart.request_stop()
        return chat_tool_use("vibesynergy_chat_history", {})

    _, answer = send(rt, FakeModel(stop))
    assert answer["note"] == restart.NOTE
    restart._DRAIN.clear()
    assert after_restart(rt, FakeModel()) == 0
    assert chat_q.get_message(rt.engine, answer["id"])["note"] == restart.KEPT


# --- scheduled runs ------------------------------------------------------------------------------


def test_a_scheduled_run_stopped_before_it_wrote_is_tried_again(run_rt):
    enable(run_rt)

    def read_then_stop(request):
        restart.request_stop()
        return run_tool_use("vibesynergy_today", {})

    with pytest.raises(runner.RunnerError, match="restart"):
        runner.run(
            run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, client=FakeModel(read_then_stop)
        )
    row = runner.get_run(run_rt, "morning", RUN_DAY.isoformat())
    assert row["status"] == "failed" and row["stop_reason"] == restart.NOTE
    restart._DRAIN.clear()
    good = FakeModel(run_tool_use("vibesynergy_coach_write", morning_write()), done())
    assert runner.run(run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, client=good).status == "done"
    assert runner.get_run(run_rt, "morning", RUN_DAY.isoformat())["attempts"] == 1  # free retry


def test_a_scheduled_run_that_wrote_is_left_as_done(run_rt):
    enable(run_rt)
    row, _ = runner._claim(run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, "schedule")
    with run_rt.engine.begin() as conn:
        conn.execute(
            update(coach_run)
            .where(coach_run.c.id == row["id"])
            .values(harness={restart.OWNER_KEY: DEAD, "wrote": True})
        )
    never = FakeModel()
    assert (
        runner.run(run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, client=never).status
        == "skipped"
    )
    assert never.requests == []
    found = runner.get_run(run_rt, "morning", RUN_DAY.isoformat())
    assert found["status"] == "done" and found["stop_reason"] == restart.NOTE


def test_a_retry_drops_the_earlier_attempts_write(run_rt):
    """A retry killed before it wrote is retried again, not marked done for what an
    earlier attempt wrote."""
    enable(run_rt)
    row, _ = runner._claim(run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, "schedule")
    with run_rt.engine.begin() as conn:
        conn.execute(
            update(coach_run)
            .where(coach_run.c.id == row["id"])
            .values(
                status="failed",
                entry_id=12345,
                harness={"wrote": True},
                stop_reason=restart.NOTE,  # a free retry: the attempts stay at 1
            )
        )
    _, may_run = runner._claim(run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, "schedule")
    assert may_run
    found = runner.get_run(run_rt, "morning", RUN_DAY.isoformat())
    assert found["entry_id"] is None and "wrote" not in found["harness"]
    with run_rt.engine.begin() as conn:  # this attempt's process dies before any write
        conn.execute(
            update(coach_run)
            .where(coach_run.c.id == row["id"])
            .values(harness={restart.OWNER_KEY: DEAD})
        )
    good = FakeModel(run_tool_use("vibesynergy_coach_write", morning_write()), done())
    assert runner.run(run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, client=good).status == (
        "done"
    )
    assert len(good.requests) == 2


def test_a_scheduled_run_stopped_after_its_write_records_its_result(run_rt):
    enable(run_rt)

    def write_then_stop(request):
        restart.request_stop()
        return run_tool_use("vibesynergy_coach_write", morning_write())

    model = FakeModel(write_then_stop, done())
    result = runner.run(run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, client=model)
    assert result.status == "done" and result.stop == restart.NOTE
    assert len(model.requests) == 1
    assert runner.get_run(run_rt, "morning", RUN_DAY.isoformat())["harness"]["wrote"] is True


def test_a_run_that_waited_for_a_model_runs_fresh(run_rt):
    """A run skipped for want of a model (#421) runs once one is chosen: a free attempt,
    without any earlier write marker, owned by this process."""
    enable(run_rt)
    row, _ = runner._claim(run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, "schedule")
    with run_rt.engine.begin() as conn:
        conn.execute(
            update(coach_run)
            .where(coach_run.c.id == row["id"])
            .values(
                status="skipped", stop_reason="no_model", entry_id=None, harness={"wrote": True}
            )
        )
    _, may_run = runner._claim(run_rt, "morning", RUN_DAY.isoformat(), RUN_DAY, "schedule")
    assert may_run
    found = runner.get_run(run_rt, "morning", RUN_DAY.isoformat())
    assert found["status"] == "running" and found["attempts"] == row["attempts"]
    assert "wrote" not in found["harness"] and found["stop_reason"] is None
    assert found["id"] in [r["id"] for r in restart.busy(run_rt.engine)]
