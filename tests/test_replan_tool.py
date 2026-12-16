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
