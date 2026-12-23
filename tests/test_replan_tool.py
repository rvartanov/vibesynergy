"""#643 step 3: the plan builder's replan as MCP tools (preview and apply), the replan task in
the trigger inbox and the run it logs. All data is synthetic."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from test_coach_roles import ADVISOR, FULL, OWN_AGENT, _call, _data
from test_replan_task import _now, _season, _today
from test_replan_task import rt as replan_rt  # noqa: F401  (the fixture)

from vibesynergy.coach_runner import replan, trigger_inbox
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.mcp import roles
from vibesynergy.query import agent_events, plan_revision
from vibesynergy.store.schema import audit_log, coach_run


@pytest.fixture
def agents(replan_rt):  # noqa: F811
    roles.set_role(replan_rt.engine, OWN_AGENT, roles.OWN)
    roles.set_role(replan_rt.engine, ADVISOR, roles.ADVISORY)
    return replan_rt


def _more_hours(rt) -> None:
    """A builder setting the stored plan does not reflect yet: a replan has something to do."""
    from vibesynergy.portal import prefs

    stored = prefs.load(rt.settings.data_dir)["plan_builder"]
    prefs.save(rt.settings.data_dir, {"plan_builder": {**stored, "hours_min": 7, "hours_max": 11}})


def _revisions(rt) -> int:
    return len(plan_revision.latest(rt.engine, 50))


def test_the_preview_is_a_dry_run(agents) -> None:
    _season(agents)
    _more_hours(agents)
    before = _revisions(agents)
    found = _data(_call(agents, OWN_AGENT, FULL, "vibesynergy_plan_replan_preview"))
    assert found["error"] is None and found["plan"] is True
    monday = _today(agents) + timedelta(days=7 - _today(agents).weekday())
    assert found["from_day"] == monday.isoformat()
    assert found["counts"]["weeks"] > 0 and found["weeks"]
    assert _revisions(agents) == before


def test_the_preview_refuses_a_past_day(agents) -> None:
    _season(agents)
    past = (_today(agents) - timedelta(days=3)).isoformat()
    result = _call(agents, OWN_AGENT, FULL, "vibesynergy_plan_replan_preview", from_date=past)
    assert result.is_error


def test_the_athletes_own_agent_replans_at_once_with_undo(agents) -> None:
    _season(agents)
    _more_hours(agents)
    before = _revisions(agents)
    done = _data(
        _call(agents, OWN_AGENT, FULL, "vibesynergy_plan_replan_apply", reason="Hours changed")
    )
    assert done["written"] is True and done["revision"]
    assert _revisions(agents) == before + 1
    assert "findings" in done
    revision = plan_revision.get(agents.engine, done["revision"], full=False)
    assert revision["status"] == "applied" and revision["cause"]["text"] == "Hours changed"
    assert "no_clear_cause" not in {f["kind"] for f in revision["flags"]}


def test_an_advisory_coach_and_an_unapproved_primary_only_propose(agents) -> None:
    _season(agents)
    before = _revisions(agents)
    held = _data(
        _call(agents, ADVISOR, FULL, "vibesynergy_plan_replan_apply", reason="Try a rebuild")
    )
    assert held["written"] is False and held["proposal"]["summary"]["action"] == "replan"
    assert _revisions(agents) == before
    # Even with the athlete's chat agreement a whole-season rebuild stays a proposal.
    chat = _data(
        _call(
            agents,
            ADVISOR,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="Try a rebuild",
            athlete_confirmed=True,
            confirmation="yes, do it",
            idempotency_key="k1",
        )
    )
    assert chat["written"] is False
    assert _revisions(agents) == before


def test_an_approved_proposal_carries_the_replan_out(agents) -> None:
    from vibesynergy.query import plan_proposals

    _season(agents)
    _more_hours(agents)
    held = _data(
        _call(agents, ADVISOR, FULL, "vibesynergy_plan_replan_apply", reason="Try a rebuild")
    )
    before = _revisions(agents)
    plan_proposals.approve(agents, held["proposal"]["id"])
    assert _revisions(agents) == before + 1


def test_the_replan_is_in_the_inbox_and_answering_it_logs_a_run(agents) -> None:
    _season(agents)
    now = _now()
    cfg = runner_settings.load(agents)
    replan.due(agents, cfg, now)  # the first check stores the fingerprint
    _more_hours(agents)
    assert not [
        i for i in trigger_inbox.items(agents, now + timedelta(minutes=1)) if i["task"] == "replan"
    ]  # found now: waits for a quiet moment
    later = now + timedelta(minutes=10)
    [item] = [i for i in trigger_inbox.items(agents, later) if i["task"] == "replan"]
    assert item["reason"] == "plan_inputs_changed"
    assert "settings" in item["context"]["changes"] and item["context"]["cause"]
    agent_events.record_due(agents, [item], now=later)
    # Answering it: the builder runs, the run is logged and the pending changes are taken.
    done = _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="More hours",
            due_key=item["idempotency_key"],
        )
    )
    assert done["written"] is True
    with agents.engine.connect() as conn:
        [run] = conn.execute(select(coach_run).where(coach_run.c.job == "replan")).mappings().all()
    assert run["model"] == trigger_inbox.OWNER and run["cost_usd"] == 0
    assert run["run_key"] == item["run_key"]
    assert "pending" not in replan.state(agents)
    assert not [i for i in trigger_inbox.items(agents, later) if i["task"] == "replan"]
    assert replan.due(agents, cfg, later + timedelta(minutes=1)) is None


def test_nothing_changed_means_no_replan_item(agents) -> None:
    _season(agents)
    assert not [i for i in trigger_inbox.items(agents, _now()) if i["task"] == "replan"]


def _rows(rt) -> dict[str, int]:
    """Every table's row count: what a dry run must leave as it was."""
    from sqlalchemy import func

    from vibesynergy.store.schema import metadata

    with rt.engine.connect() as conn:
        return {
            table.name: conn.scalar(select(func.count()).select_from(table)) or 0
            for table in metadata.sorted_tables
        }


def test_the_preview_writes_no_row_and_queues_nothing(agents) -> None:
    _season(agents)
    _more_hours(agents)
    before, state = _rows(agents), replan.state(agents)
    for client in (OWN_AGENT, ADVISOR):
        found = _data(_call(agents, client, FULL, "vibesynergy_plan_replan_preview"))
        assert found["error"] is None
    after = _rows(agents)
    # Only the audit trail grows: one line per tool call, as for every MCP read.
    assert after.pop("audit_log") == before.pop("audit_log") + 2
    assert after == before and replan.state(agents) == state
    with agents.engine.connect() as conn:
        last = conn.execute(
            select(audit_log.c.action).order_by(audit_log.c.id.desc()).limit(2)
        ).scalars()
        assert set(last) == {"vibesynergy_plan_replan_preview"}


def test_the_primary_ai_coach_needs_an_approval_reference(agents) -> None:
    from vibesynergy.query import chat_approval, plan_proposals

    primary = "oa-primary"
    roles.set_role(agents.engine, primary, roles.PRIMARY)
    _season(agents)
    _more_hours(agents)
    before = _revisions(agents)
    held = _data(_call(agents, primary, FULL, "vibesynergy_plan_replan_apply", reason="Rebuild"))
    assert held["written"] is False and held["proposal"]["role"] == "primary"
    # A chat agreement never applies a whole-season rebuild, also with the app's setting on.
    chat_approval.set_enabled(agents.engine, primary, True)
    chat = _data(
        _call(
            agents,
            primary,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="Rebuild",
            athlete_confirmed=True,
            confirmation="ja, doe maar",
            idempotency_key="k2",
        )
    )
    assert chat["written"] is False and chat["held_because"] == ["tool"]
    # A reference that does not hold is refused, not written.
    reference = f"proposal:{held['proposal']['id']}"
    for bad in ("akkoord", reference):  # no reference; a proposal not approved yet
        result = _call(
            agents, primary, FULL, "vibesynergy_plan_replan_apply", reason="Go", approval_id=bad
        )
        assert result.is_error
    assert _revisions(agents) == before
    plan_proposals.approve(agents, held["proposal"]["id"])
    assert _revisions(agents) == before + 1
    done = _data(
        _call(
            agents,
            primary,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="Rebuild",
            approval_id=reference,
        )
    )
    # Approved: it goes through; the builder finds nothing left to change, so no second revision.
    assert done["written"] is True and done["revision"] is None
    assert _revisions(agents) == before + 1


def test_the_replan_is_undone_as_one_revision(agents) -> None:
    _season(agents)
    _more_hours(agents)
    done = _data(
        _call(agents, OWN_AGENT, FULL, "vibesynergy_plan_replan_apply", reason="Hours changed")
    )
    back = _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_revision_revert",
            revision_id=done["revision"],
            reason="Not after all",
        )
    )
    assert back.get("written") is not False
    assert plan_revision.get(agents.engine, done["revision"], full=False)["status"] != "applied"


def _due_item(rt) -> dict:
    """A recorded coach.due of the task replan (a setting changed, the quiet time is over)."""
    now = _now()
    replan.due(rt, runner_settings.load(rt), now)  # the first check stores the fingerprint
    _more_hours(rt)
    trigger_inbox.items(rt, now + timedelta(minutes=1))  # found: the quiet time starts
    later = now + timedelta(minutes=10)
    [item] = [i for i in trigger_inbox.items(rt, later) if i["task"] == "replan"]
    agent_events.record_due(rt, [item], now=later)
    return item


def _replan_runs(rt) -> list:
    with rt.engine.connect() as conn:
        return list(conn.execute(select(coach_run).where(coach_run.c.job == "replan")).mappings())


def test_the_same_due_key_never_builds_twice(agents) -> None:
    _season(agents)
    item = _due_item(agents)
    first = _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="More hours",
            due_key=item["idempotency_key"],
        )
    )
    assert first["written"] is True and first["revision"]
    after = _revisions(agents)
    # Something new to build is waiting, and the call comes again (a retry): nothing happens.
    from vibesynergy.portal import prefs

    stored = prefs.load(agents.settings.data_dir)["plan_builder"]
    prefs.save(agents.settings.data_dir, {"plan_builder": {**stored, "hours_max": 13}})
    again = _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="More hours",
            due_key=item["idempotency_key"],
        )
    )
    assert again["written"] is False and again["replay"] is True
    assert again["revision"] == first["revision"]
    assert _revisions(agents) == after and len(_replan_runs(agents)) == 1


def test_an_approved_proposal_for_a_due_replan_logs_the_run(agents) -> None:
    from vibesynergy.query import plan_proposals

    _season(agents)
    item = _due_item(agents)
    held = _data(
        _call(
            agents,
            ADVISOR,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="More hours",
            due_key=item["idempotency_key"],
        )
    )
    assert held["written"] is False and not _replan_runs(agents)
    assert "pending" in replan.state(agents)  # a proposal takes nothing
    plan_proposals.approve(agents, held["proposal"]["id"])
    [run] = _replan_runs(agents)
    assert run["run_key"] == item["run_key"] and run["cost_usd"] == 0
    assert "pending" not in replan.state(agents)


# --- who handles the replan (#643): the built-in coach, the athlete's own agent or both --------


def _handled_by(rt, value: str) -> None:
    from test_task_handler import connect

    connect(rt)
    runner_settings.save(rt, {"tasks": {"replan": {"handler": value}}})


def _replan_jobs(rt) -> list:
    from vibesynergy.store.schema import job

    with rt.engine.connect() as conn:
        rows = conn.execute(select(job.c.payload).where(job.c.kind == "coach_run")).all()
    return [p for (p,) in rows if (p or {}).get("job") == "replan"]


def test_the_own_agent_replans_and_the_built_in_revision_is_skipped(agents) -> None:
    from vibesynergy.coach_runner import runner, schedule

    _season(agents)
    _handled_by(agents, "mcp")
    item = _due_item(agents)  # the coach.due is recorded whoever handles the task
    later = _now() + timedelta(minutes=11)
    cfg = runner_settings.load(agents)
    # The built-in coach queues and runs nothing: not on the tick, not at once, not as a run.
    assert replan.due(agents, cfg, later) is None
    assert "replan" not in [r["job"] for r in schedule.due_runs(agents, later)]
    assert replan.queue_now(agents, now=later) == {"queued": False, "why": "waits"}
    assert _replan_jobs(agents) == [] and not replan.busy(agents)
    skipped = runner.run(agents, "replan", item["run_key"], _today(agents), trigger="replan")
    assert skipped.status == "skipped" and skipped.run_id is None
    assert _replan_runs(agents) == []
    # The changes stay pending for the agent, and its replan takes them.
    assert replan.state(agents)["pending"]["changes"]
    assert [i for i in trigger_inbox.items(agents, later) if i["task"] == "replan"]
    done = _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="More hours",
            due_key=item["idempotency_key"],
        )
    )
    assert done["written"] is True
    [run] = _replan_runs(agents)
    assert run["model"] == trigger_inbox.OWNER and run["run_key"] == item["run_key"]
    assert "pending" not in replan.state(agents)


def test_with_both_the_first_replan_for_the_key_wins(agents) -> None:
    from vibesynergy.coach_runner import runner

    _season(agents)
    _handled_by(agents, "both")
    item = _due_item(agents)
    later = _now() + timedelta(minutes=11)
    cfg = runner_settings.load(agents)
    # Both may do it: the built-in coach would queue the same batch the agent was told about.
    queued = replan.due(agents, cfg, later)
    assert queued is not None and queued["run_key"] == item["run_key"]
    # The agent is first: its replan is the run of that key.
    first = _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="More hours",
            due_key=item["idempotency_key"],
        )
    )
    assert first["written"] is True
    after = _revisions(agents)
    # The built-in coach's turn for the same batch then does nothing: no new run, no revision.
    assert replan.due(agents, cfg, later) is None
    late = runner.run(
        agents, "replan", item["run_key"], _today(agents), trigger="replan", payload={}
    )
    assert late.status == "skipped"
    [run] = _replan_runs(agents)
    assert run["model"] == trigger_inbox.OWNER and late.run_id == run["id"]
    assert _revisions(agents) == after
    # And the agent asking again for that key gets the first replan back.
    again = _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="More hours",
            due_key=item["idempotency_key"],
        )
    )
    assert again["written"] is False and again["revision"] == first["revision"]


def test_the_built_in_replan_first_leaves_nothing_for_the_agent(agents) -> None:
    _season(agents)
    _handled_by(agents, "both")
    item = _due_item(agents)
    now = _now()
    # The built-in coach ran this batch first (its run row carries the revision it made).
    with agents.engine.begin() as conn:
        conn.execute(
            coach_run.insert().values(
                job="replan",
                run_key=item["run_key"],
                for_date=_today(agents),
                status="done",
                trigger="replan",
                model="model-x",
                attempts=1,
                started_at=now,
                finished_at=now,
                updated_at=now,
                turns=1,
                input_tokens=0,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
                cost_usd=0.0,
                harness={"replan": {"revision": 41}},
            )
        )
    before = _revisions(agents)
    late = _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="More hours",
            due_key=item["idempotency_key"],
        )
    )
    assert late["written"] is False and late["replay"] is True
    assert _revisions(agents) == before and len(_replan_runs(agents)) == 1


# --- release_agreed: the athlete says yes to adapting the weeks he agreed to ------------------


def _agreed_then_fewer_hours(rt) -> None:
    """Weeks agreed through a revision from the portal, then a lower hours setting that a
    settings change would not reach in them."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import horizon, plan_builder

    today = _today(rt)
    _more_hours(rt)
    plan_builder.apply(
        rt.engine,
        rt.settings.data_dir,
        today,
        reason="Changed in the portal",
        author="portal",
        horizon_end=horizon.window(rt.settings.data_dir, today)[1],
    )
    stored = prefs.load(rt.settings.data_dir)["plan_builder"]
    prefs.save(rt.settings.data_dir, {"plan_builder": {**stored, "hours_min": 3, "hours_max": 5}})


def _preview(rt, **kwargs) -> dict:
    return _data(_call(rt, OWN_AGENT, FULL, "vibesynergy_plan_replan_preview", **kwargs))


def test_a_replan_keeps_agreed_weeks_unless_released(agents) -> None:
    _season(agents)
    _agreed_then_fewer_hours(agents)
    kept = _preview(agents)
    assert kept["release_agreed"] is False and kept["released"] == []
    assert kept["counts"]["weeks"] == 0  # every week is agreed: nothing is rebuilt
    freed = _preview(agents, release_agreed=True)
    assert freed["release_agreed"] is True
    assert freed["counts"]["weeks"] > 0
    assert freed["released"], "the preview names the agreed weeks that would change"
    assert {w["monday"] for w in freed["released"]} <= {w["monday"] for w in freed["weeks"]}
    assert _revisions(agents) == 1 + 1  # the preview wrote nothing


def test_the_own_agent_releases_agreed_weeks_at_once_with_undo(agents) -> None:
    _season(agents)
    _agreed_then_fewer_hours(agents)
    before = _revisions(agents)
    done = _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="Adapt the agreed weeks to my hours",
            release_agreed=True,
        )
    )
    assert done["written"] is True and done["revision"] and done["released"]
    assert _revisions(agents) == before + 1
    plan_revision.revert(agents.engine, done["revision"], author="portal", today=_today(agents))
    assert plan_revision.get(agents.engine, done["revision"], full=False)["status"] != "applied"


def test_a_hand_edit_by_the_athlete_stays_when_agreed_weeks_are_released(agents) -> None:
    from vibesynergy.query import plan_model

    _season(agents)
    _agreed_then_fewer_hours(agents)
    day = _today(agents) + timedelta(days=9)
    made = plan_model.set_session(
        agents.engine,
        session_id=None,
        day=day,
        name="My own long walk",
        sport="Walk",
        description="- 60m Z2 HR",
        reason="Added by hand",
        author="portal",
    )
    _data(
        _call(
            agents,
            OWN_AGENT,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="Adapt",
            release_agreed=True,
        )
    )
    from vibesynergy.store.schema import plan_session

    with agents.engine.connect() as conn:
        row = conn.execute(
            select(plan_session.c.name, plan_session.c.status).where(
                plan_session.c.id == made["session_id"]
            )
        ).first()
    assert row is not None and row.name == "My own long walk" and row.status == "planned"


def test_the_primary_coach_releases_at_once_only_on_the_athletes_request(agents) -> None:
    primary = "oa-primary"
    roles.set_role(agents.engine, primary, roles.PRIMARY)
    _season(agents)
    _agreed_then_fewer_hours(agents)
    before = _revisions(agents)
    args = {"reason": "Adapt", "release_agreed": True}
    # No request: a proposal. The request without release_agreed does not make a plain replan
    # write either.
    held = _data(_call(agents, primary, FULL, "vibesynergy_plan_replan_apply", **args))
    assert held["written"] is False and held["proposal"]["summary"]["release_agreed"] is True
    plain = _data(
        _call(
            agents,
            primary,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="Adapt",
            requested_by_athlete=True,
            request_ref="please rebuild",
        )
    )
    assert plain["written"] is False
    # request_ref is needed with requested_by_athlete.
    assert _call(
        agents, primary, FULL, "vibesynergy_plan_replan_apply", requested_by_athlete=True, **args
    ).is_error
    # A chat agreement never applies it.
    from vibesynergy.query import chat_approval

    chat_approval.set_enabled(agents.engine, primary, True)
    chat = _data(
        _call(
            agents,
            primary,
            FULL,
            "vibesynergy_plan_replan_apply",
            athlete_confirmed=True,
            confirmation="ja, doe maar",
            idempotency_key="k3",
            **args,
        )
    )
    assert chat["written"] is False and chat["held_because"] == ["tool"]
    assert _revisions(agents) == before
    done = _data(
        _call(
            agents,
            primary,
            FULL,
            "vibesynergy_plan_replan_apply",
            requested_by_athlete=True,
            request_ref="Pas die weken aan mijn uren aan",
            **args,
        )
    )
    assert done["written"] is True and done["revision"]
    revision = plan_revision.get(agents.engine, done["revision"], full=False)
    assert revision["cause"]["request"] == "Pas die weken aan mijn uren aan"
    assert _revisions(agents) == before + 1


def test_an_advisory_coach_proposes_the_release_and_the_athlete_accepts(agents) -> None:
    from vibesynergy.query import plan_proposals

    _season(agents)
    _agreed_then_fewer_hours(agents)
    held = _data(
        _call(
            agents,
            ADVISOR,
            FULL,
            "vibesynergy_plan_replan_apply",
            reason="Adapt",
            release_agreed=True,
            requested_by_athlete=True,
            request_ref="adapt them",
        )
    )
    assert held["written"] is False
    before = _revisions(agents)
    plan_proposals.approve(agents, held["proposal"]["id"])
    assert _revisions(agents) == before + 1


def test_the_hours_cap_flag_points_to_the_release_route() -> None:
    from datetime import date

    from vibesynergy.query import plan_builder

    note = plan_builder.hours_cap_note(
        [(date(2030, 1, 7), 12.0, 6.0)], {"max": 8.0, "covers": "all"}
    )
    assert note is not None and note["release_agreed"] is True
    assert "release_agreed" in note["text"]


def test_a_release_that_was_undone_can_be_applied_again(agents) -> None:
    _season(agents)
    _agreed_then_fewer_hours(agents)
    say = {"reason": "Adapt the agreed weeks", "release_agreed": True}
    first = _data(_call(agents, OWN_AGENT, FULL, "vibesynergy_plan_replan_apply", **say))
    plan_revision.revert(agents.engine, first["revision"], author="portal", today=_today(agents))
    kept = _preview(agents)
    assert kept["counts"]["weeks"] == 0  # without the release the undone weeks stay agreed
    again = _data(_call(agents, OWN_AGENT, FULL, "vibesynergy_plan_replan_apply", **say))
    assert again["counts"] == first["counts"]


def test_a_hand_move_that_an_undo_put_back_stays_when_agreed_weeks_are_released(agents) -> None:
    from vibesynergy.query import horizon, plan_builder, plan_model
    from vibesynergy.store.schema import plan_session

    _season(agents)
    today = _today(agents)
    with agents.engine.connect() as conn:
        rows = conn.execute(
            select(plan_session)
            .where(plan_session.c.date > today + timedelta(days=21))
            .order_by(plan_session.c.date)
        ).mappings()
        rows = [dict(r) for r in rows if r["status"] == "planned"]
    days = {r["date"] for r in rows}
    day = timedelta(days=1)
    row = next(r for r in rows if r["workout"].get("template") and r["date"] + day not in days)
    moved = row["date"] + day
    plan_model.move_session(
        agents.engine, session_id=row["id"], day=moved, reason="own move", author="portal"
    )
    done = plan_revision.apply(
        agents.engine,
        reason="shorter",
        author="coach",
        cause={"kind": "build"},
        today=today,
        horizon_end=horizon.window(agents.settings.data_dir, today)[1],
        sessions=[
            {
                "id": row["id"],
                "date": moved,
                "name": row["name"],
                "sport": row["sport"],
                "description": "- 20m Z1 HR",
                "slot": row["slot"],
            }
        ],
    )
    plan_revision.revert(agents.engine, done["revision"], author="portal", today=today)
    out = plan_builder.apply(
        agents.engine,
        agents.settings.data_dir,
        today,
        reason="release",
        author="coach",
        release_agreed=True,
        dry_run=True,
    )
    assert any(k.get("session") == row["id"] for k in out["kept"])
