"""#267: a running plan revision is visible, and a change while it runs waits for it or
interrupts it.

- The progress follows the steps: the builder (queued), the AI coach's fine-tuning (the
  run's turns), the mirror to intervals.icu and Garmin, then "Schema herzien" with its
  revision for a few minutes.
- Doorvoeren while one runs saves nothing until the athlete chooses (409 with the running
  revision); "after" saves and carries it out when that one ends; "interrupt" stops the AI
  coach's fine-tuning between two steps: the builder's revision stands, its entry says it
  was interrupted, the new change runs next from the combined state, and every revision keeps
  its own one undo.
- The AI coach (MCP) sees the progress, and its direct plan changes wait behind a running
  revision.

The model is a scripted fake; nothing leaves the test. All names and data are synthetic."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from test_coach_runner import KEY, FakeModel, done, tool_use
from test_plan_preview import HEADERS, _client, _mcp, _now, _season, _today

from vibesynergy.coach_runner import replan, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.query import plan_changes, plan_model, plan_revision
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import coach_decision_log, plan_session
from vibesynergy.store.schema import job as job_table

REST = {"subject": "settings", "settings": {"rest_days": [2]}}
FEWER_HOURS = {"subject": "settings", "settings": {"hours_min": 3, "hours_max": 4}}


@pytest.fixture
def rt(runtime):
    """The runner on, and the replan task switched on in config.toml."""
    settings = replace(runtime.settings, coach_runner={"replan": True})
    opened = Runtime.open(settings)
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def _start(rt) -> None:
    """A season, and the replan trigger's first look (its baseline)."""
    _season(rt)
    replan.due(rt, runner_settings.load(rt), _now())


def _commit(rt, edit: dict[str, Any], when: str | None = None) -> dict[str, Any]:
    return plan_changes.commit(
        rt,
        [edit],
        author="portal",
        builder_author="athlete",
        today=_today(rt),
        reason="changed in the portal",
        when=when,
    )


def _replan_jobs(rt, status: str = "queued") -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(job_table).where(job_table.c.kind == schedule.JOB, job_table.c.status == status)
        ).mappings()
        return [dict(r) for r in rows if (r["payload"] or {}).get("job") == replan.TASK]


def _run_job(rt, model: FakeModel) -> runner.RunResult:
    """What the worker does: take the queued replan job, run it, mark it done."""
    taken = rt.jobs.claim("test", kinds=(schedule.JOB,))
    assert taken is not None and taken.payload["job"] == replan.TASK
    p = taken.payload
    result = runner.run(
        rt,
        p["job"],
        p["run_key"],
        date.fromisoformat(p["for_date"]),
        trigger=p.get("trigger", "replan"),
        payload=p.get("payload"),
        client=model,
    )
    rt.jobs.complete(taken.id)
    return result


def _finish_mirror(rt) -> None:
    taken = rt.jobs.claim("test", kinds=(plan_model.MIRROR_JOB,))
    assert taken is not None
    rt.jobs.complete(taken.id)


def _planned_session(rt, revision: int) -> dict[str, Any]:
    """A planned session after today in a week the revision changed."""
    found = plan_revision.get(rt.engine, revision)
    monday = date.fromisoformat(min(w["monday"] for w in found["weeks"]))
    start = max(monday, _today(rt) + timedelta(days=1))
    return next(
        s
        for s in plan_model.view(rt.engine, start, start + timedelta(days=13))["sessions"]
        if s.get("status") == "planned"
    )


def _tune(rt, revision: int, name: str):
    """A model step that renames one session of the revision (it becomes the tuning)."""

    def step(request):
        session = _planned_session(rt, revision)
        step.session = session["session_id"]
        return tool_use(
            "vibesynergy_revision_tune",
            {
                "reason": f"{name}.",
                "sessions": [
                    {
                        "session_id": session["session_id"],
                        "date": session["date"],
                        "template_id": "run_easy",
                        "name": name,
                    }
                ],
            },
        )

    return step


# --- the progress --------------------------------------------------------------------------------


def test_the_progress_follows_the_steps_and_ends_with_the_revision(rt) -> None:
    _start(rt)
    assert replan.progress(rt)["state"] == "idle"
    first = _commit(rt, REST)
    revision = first["revision"]
    assert revision and first["queued"]["queued"] is True
    queued = replan.progress(rt)
    assert queued["state"] == "running" and queued["step"] == 1 and queued["steps"] == 3
    assert queued["phase"] == "builder" and queued["revision"] == revision
    assert queued["started_at"] and queued["held"] == 0 and queued["stopping"] is False
    assert replan.running(rt) is not None
    assert "step 1 of 3" in replan.summary(queued)

    seen: list[dict[str, Any]] = []

    def look(request):
        seen.append(replan.progress(rt))
        return done("Klaar.")

    result = _run_job(rt, FakeModel(look))
    assert result.status == "done", result.error
    assert seen[0]["step"] == 2 and seen[0]["phase"] == "coach"
    assert seen[0]["revision"] == revision
    # The run ended and queued one mirror: step 3, and no reason for a new change to wait.
    mirror = replan.progress(rt)
    assert mirror["state"] == "running" and mirror["step"] == 3 and mirror["phase"] == "mirror"
    assert replan.running(rt) is None
    _finish_mirror(rt)
    shown = replan.progress(rt)
    assert shown["state"] == "done" and shown["outcome"] == "done"
    assert shown["revision"] == revision
    later = _now() + replan.DONE_SHOWN + timedelta(minutes=1)
    assert replan.progress(rt, later)["state"] == "idle"

    client = _client(rt)
    found = client.get("/api/plan/revision-status", headers=HEADERS)
    assert found.status_code == 200, found.text
    assert found.json()["data"]["progress"]["revision"] == revision


# --- a second Doorvoeren --------------------------------------------------------------------------


def test_doorvoeren_while_one_runs_asks_first_then_waits_for_it(rt) -> None:
    _start(rt)
    first = _commit(rt, REST)["revision"]
    client = _client(rt)
    asked = client.post("/api/plan/changes", json={"edits": [FEWER_HOURS]}, headers=HEADERS)
    assert asked.status_code == 409, asked.text
    body = asked.json()
    assert body["code"] == "revision_running"
    assert body["values"]["state"] == "running" and body["values"]["started_at"]
    # Nothing was saved: the athlete chooses first.
    assert prefs.load(rt.settings.data_dir)["plan_builder"]["hours_max"] == 8
    bad = client.post(
        "/api/plan/changes", json={"edits": [FEWER_HOURS], "when": "later"}, headers=HEADERS
    )
    assert bad.status_code == 422

    waits = client.post(
        "/api/plan/changes", json={"edits": [FEWER_HOURS], "when": "after"}, headers=HEADERS
    )
    assert waits.status_code == 200, waits.text
    data = waits.json()["data"]
    assert data["revision"] is None and data["queued"] == {"queued": False, "why": "behind"}
    assert data["behind"]["held"] == 1
    # Kept, not carried out yet: the running revision never takes it in halfway.
    assert prefs.load(rt.settings.data_dir)["plan_builder"]["hours_max"] == 8
    assert plan_revision.latest(rt.engine, 1)[0]["id"] == first
    assert replan.progress(rt)["held"] == 1

    # The running revision ends: the held change is carried out from the plan it left.
    result = _run_job(rt, FakeModel(done("Klaar.")))
    assert result.status == "done", result.error
    assert replan.held(rt) == []
    assert prefs.load(rt.settings.data_dir)["plan_builder"]["hours_max"] == 4
    latest = plan_revision.latest(rt.engine, 2)
    assert latest[1]["id"] == first and latest[0]["id"] > first
    assert latest[0]["cause"]["kind"] == "settings"
    nxt = _replan_jobs(rt)
    assert len(nxt) == 1 and nxt[0]["payload"]["payload"]["revisions"] == [latest[0]["id"]]


def test_interrupting_stops_the_tuning_and_keeps_one_undo_per_revision(rt) -> None:
    _start(rt)
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    first = _commit(rt, REST)["revision"]
    tune = _tune(rt, first, "Rustige duurloop A")
    late = _tune(rt, first, "Nooit geschreven")
    asked: dict[str, Any] = {}

    def interrupt(request):
        # The athlete presses Doorvoeren again and chooses Onderbreken en nu uitvoeren.
        asked.update(_commit(rt, FEWER_HOURS, when="interrupt"))
        return late(request)

    result = _run_job(rt, FakeModel(tune, interrupt))
    assert asked["interrupting"]["stopping"] is True and asked["behind"]["held"] == 1
    assert result.status == "done" and result.stop == replan.INTERRUPTED
    stopped = plan_revision.get(rt.engine, first)
    # The builder's revision and the tuning it made before the interruption stand; the
    # tool call after it was never made.
    assert [t["reason"] for t in stopped["tuning"]] == ["Rustige duurloop A."]
    assert any(f["kind"] == "interrupted" for f in stopped["flags"])
    with rt.engine.connect() as conn:
        feed = conn.execute(
            select(coach_decision_log.c.text).where(
                coach_decision_log.c.entry_type == "plan_change",
                coach_decision_log.c.plan_version_id == str(stopped["version"]),
            )
        ).scalar_one()
        names = set(conn.execute(select(plan_session.c.name)).scalars())
    assert plan_revision.INTERRUPTED_TEXT in feed
    assert "Nooit geschreven" not in names
    # The new change ran from the combined state as its own revision, queued for tuning
    # with the interrupted one named: the status line is at step 1 again.
    second = plan_revision.latest(rt.engine, 1)[0]
    assert second["id"] > first and second["cause"]["kind"] == "settings"
    shown = replan.progress(rt)
    assert shown["state"] == "running" and shown["step"] == 1
    assert shown["revision"] == second["id"]
    _finish_mirror(rt)
    nxt = _replan_jobs(rt)[0]["payload"]["payload"]
    assert nxt["interrupted"]["revision"] == first
    model = FakeModel(done("Klaar."))
    _run_job(rt, model)
    told = model.requests[0]["messages"][0]["content"]
    assert f"onderbrak herziening #{first}" in told
    # One undo per revision: the newest first, then the interrupted one with its tuning.
    today = _today(rt)
    plan_revision.revert(rt.engine, second["id"], author="portal", today=today)
    plan_revision.revert(rt.engine, first, author="portal", today=today)
    with rt.engine.connect() as conn:
        name = conn.execute(
            select(plan_session.c.name).where(plan_session.c.id == tune.session)
        ).scalar()
    item = next(i for i in stopped["changes"]["sessions"] if i["id"] == tune.session)
    assert name == (item["before"] or {}).get("name")


# --- the AI coach ---------------------------------------------------------------------------------


def test_the_ai_coach_sees_the_progress_and_its_changes_wait(rt) -> None:
    from vibesynergy.mcp import roles

    _start(rt)
    first = _commit(rt, REST)["revision"]
    roles.set_role(rt.engine, "oa-own", roles.OWN)
    seen = _mcp(rt, "oa-own", "vibesynergy_plan_revisions", limit=1)["data"]
    assert seen["progress"]["state"] == "running"
    assert seen["progress"]["summary"].startswith("A plan revision is running")
    session = _planned_session(rt, first)
    out = _mcp(
        rt,
        "oa-own",
        "vibesynergy_plan_session_skip",
        reason="Rustdag",
        session_id=session["session_id"],
    )["data"]
    assert out["written"] is False and out["queued_behind_revision"] is True
    assert out["revision_progress"]["held"] == 1
    with rt.engine.connect() as conn:
        status = conn.execute(
            select(plan_session.c.status).where(plan_session.c.id == session["session_id"])
        ).scalar()
    assert status == "planned"  # not yet
    _run_job(rt, FakeModel(done("Klaar.")))
    with rt.engine.connect() as conn:
        status = conn.execute(
            select(plan_session.c.status).where(plan_session.c.id == session["session_id"])
        ).scalar()
    assert status != "planned"  # carried out when the revision ended
    assert replan.held(rt) == []


def test_held_changes_without_a_revision_to_wait_for_are_released(rt) -> None:
    """A restart while a revision ran: the scheduler carries the held change out."""
    _start(rt)
    _commit(rt, REST)
    _commit(rt, FEWER_HOURS, when="after")
    with rt.engine.begin() as conn:  # the job is gone (a restart cleaned it up)
        conn.execute(job_table.delete())
    later = _now() + replan.HELD_STALE + timedelta(minutes=1)
    replan.release_stale(rt, _now())
    assert len(replan.held(rt)) == 1  # too fresh: the ending run releases it itself
    replan.release_stale(rt, later)
    assert replan.held(rt) == []
    assert plan_revision.latest(rt.engine, 1)[0]["cause"]["kind"] == "settings"
