"""The trigger inbox (#643): what the built-in coach would start, as ``coach.due`` events.

The built-in coach decides in several places that a task is due (``schedule.fixed_runs`` for
the scheduled reports, ``triggers.check`` for new data, ``reply_answer`` for a reply,
``schedule.tests_done`` for a test, the ``activity.published`` (or ready) event for an
insight, ``insight_rewrite`` for its rewrite after a text change, for the chat
``query.chat.unanswered`` and ``summaries_due``, and ``replan.inbox_item`` for the replan).
``items`` asks the same rules, but reads only the settings and the data, never the API key or
the budget, so an AI agent over MCP that does not use the API coach gets the same triggers.
``query.agent_events.emit_due`` records them as ``coach.due`` events, once per idempotency
key; the agent polls ``vibesynergy_events(types=["coach.due"])``.

The idempotency key is the one the entry is written with (``runner.entry_key``, for an
insight ``runner.insight_key``). When an MCP client writes an entry with such a key,
``log_mcp_run`` adds a ``coach_run`` row (owner "mcp agent", cost 0), so Settings → AI coach
→ Tasks shows who did what, and the API coach does not run the same task again.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

from sqlalchemy import select

from vibesynergy.coach_runner import registry, report, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import agent_event, coach_decision_log, coach_run

log = logging.getLogger(__name__)

OWNER = "mcp agent"
TRIGGER = "mcp"  # triggers.MCP_TRIGGER: runs_today counts the new-data ones
REASON_SCHEDULED = "scheduled"
REASON_NEW_DATA = "new_data"  # triggers.MCP_NEW_DATA
REASON_REPLY = "reply"
REASON_TEST = "test_done"
REASON_PUBLISHED = "activity_published"
REASON_READY = "activity_ready"  # the insight timing is "Right away"
REASON_TEXT = "text_changed"  # the insight is written again after a change of the texts
REASON_CHAT = "chat_unanswered"
REASON_REPLAN = "plan_inputs_changed"
REASON_SUMMARY = "chat_summary"
CHAT_TASK = "chat"
SUMMARY_TASK = "chat_summary"


def _entry_exists(rt, key: str) -> bool:
    with rt.engine.connect() as conn:
        return (
            conn.scalar(
                select(coach_decision_log.c.id).where(coach_decision_log.c.idempotency_key == key)
            )
            is not None
        )


def _item(
    task: str,
    reason: str,
    run_key: str,
    for_date: str,
    *,
    due_at: str,
    deadline: str | None = None,
    context: dict[str, Any] | None = None,
    key: str | None = None,
) -> dict[str, Any]:
    return {
        "task": task,
        "reason": reason,
        "due_at": due_at,
        "deadline": deadline,
        "idempotency_key": key or runner.entry_key(task, date.fromisoformat(for_date), run_key),
        "run_key": run_key,
        "for_date": for_date,
        "context": context or {},
    }


def items(rt, now: datetime | None = None) -> list[dict[str, Any]]:
    """The tasks the built-in coach would start now, as ``coach.due`` items. A failure of one
    source never hides the others. Tasks whose entry exists already are left out."""
    from vibesynergy.coach_runner import reply_answer, schedule, triggers

    now = now or utc_now()
    cfg = runner_settings.load(rt)
    stamp = now.isoformat()
    out: list[dict[str, Any]] = []

    try:
        for run in schedule.fixed_runs(rt, cfg, now):
            start, end = run["window"]
            ctx = {"signals": run["run_key"]} if run["job"] == "thresholds" else {}
            out.append(
                _item(
                    run["job"],
                    REASON_SCHEDULED,
                    run["run_key"],
                    run["for_date"],
                    due_at=start,
                    deadline=end,
                    context=ctx,
                )
            )
    except Exception:
        log.exception("coach inbox: the scheduled reports could not be read")

    try:
        # The gate's model is asked only while the API coach itself runs: the inbox never
        # spends on a coach that is switched off.
        found = triggers.check(
            rt, cfg, now, remember=True, ask_gate=bool(cfg.enabled and cfg.api_key_set)
        )
        if found["due"]:
            run = found["item"]
            out.append(
                _item(
                    run["job"],
                    REASON_NEW_DATA,
                    run["run_key"],
                    run["for_date"],
                    due_at=stamp,
                    context={
                        "changes": run["payload"]["changes"],
                        "target": run["payload"]["target"],
                    },
                )
            )
    except Exception:
        log.exception("coach inbox: the advice inputs could not be read")

    try:
        out.extend(_replies(rt, cfg, now, reply_answer))
    except Exception:
        log.exception("coach inbox: the replies could not be read")

    try:
        day = now.astimezone(runner.zone(rt)).date()
        for session_id, ids in schedule.tests_done(rt, cfg, day):
            out.append(
                _item(
                    "test",
                    REASON_TEST,
                    session_id,
                    day.isoformat(),
                    due_at=stamp,
                    context={"session_id": session_id, "activity_ids": ids},
                )
            )
    except Exception:
        log.exception("coach inbox: the tests could not be read")

    try:
        from vibesynergy.coach_runner import replan

        found_replan = replan.inbox_item(rt, cfg, now)
        if found_replan is not None:
            out.append(
                _item(
                    replan.TASK,
                    REASON_REPLAN,
                    found_replan["run_key"],
                    found_replan["for_date"],
                    due_at=found_replan["due_at"],
                    context=found_replan["context"],
                )
            )
    except Exception:
        log.exception("coach inbox: the replan could not be read")

    try:
        out.extend(_rewrites(rt, cfg, now))
    except Exception:
        log.exception("coach inbox: the insight rewrites could not be read")

    try:
        out.extend(_chat(rt, cfg, now))
    except Exception:
        log.exception("coach inbox: the chat could not be read")

    return [i for i in out if not _entry_exists(rt, i["idempotency_key"])]


def _rewrites(rt, cfg, now: datetime) -> list[dict[str, Any]]:
    """The insight rewrite after a change of the workout's texts or the athlete's correction
    (``insight_rewrite``): task ``insight``, reason ``text_changed``, once per text version
    (the key is the redo key of the rewrite's run key, ``text-<group>-<version>``). The
    athlete's own action, so the insight timing setting does not delay it (as for the
    built-in path, ``schedule.due_runs``); the same rules hold: after the quiet minutes, not
    while an insight for the workout is on its way, within the per-day limit."""
    from vibesynergy.coach_runner import insight_rewrite

    if (cfg.tasks.get("insight") or {}).get("on") is False or insight_rewrite.per_day(rt) <= 0:
        return []
    out: list[dict[str, Any]] = []
    for found in insight_rewrite.check(rt, now):
        if found["seen"] or found["busy"] or found["limit"] or found["ready_at"] > now:
            continue
        queued = insight_rewrite._item(rt, found)
        if queued is None:
            continue
        group = found["group"]
        out.append(
            _item(
                "insight",
                REASON_TEXT,
                found["run_key"],
                queued["for_date"],
                due_at=now.isoformat(),
                key=runner.insight_key(group, found["run_key"], redo=True),
                context={
                    "activity_id": group,
                    "redo": True,
                    "replaces": found["replaces"],
                    "changed": found["fields"],
                    "trigger": found["trigger"],
                },
            )
        )
    return out


def _chat_run_exists(rt, key: str) -> bool:
    with rt.engine.connect() as conn:
        return (
            conn.scalar(
                select(coach_run.c.id).where(
                    coach_run.c.job == CHAT_TASK, coach_run.c.run_key == key
                )
            )
            is not None
        )


def _chat(rt, cfg, now: datetime) -> list[dict[str, Any]]:
    """The chat's two tasks, ids only (the text is read with ``vibesynergy_chat_history``):
    the athlete's message that has no answer (``chat``: its turn failed or hit the monthly
    limit; answered with ``vibesynergy_chat_reply``), and a session whose rolling summary has
    messages to fold (``chat_summary``; written with ``vibesynergy_chat_summary_write``). The
    summary's key is the built-in runner's own, so only one of them writes a fold."""
    from vibesynergy.query import chat as chat_q

    day = now.astimezone(runner.zone(rt)).date().isoformat()
    out: list[dict[str, Any]] = []
    if (cfg.tasks.get(CHAT_TASK) or {}).get("on") is not False:
        message = chat_q.unanswered(rt.engine)
        if message is not None:
            key = chat_q.reply_key(message["id"])
            if not _chat_run_exists(rt, key):
                out.append(
                    _item(
                        CHAT_TASK,
                        REASON_CHAT,
                        key,
                        day,
                        due_at=now.isoformat(),
                        key=key,
                        context=chat_q.due_context(message),
                    )
                )
    if (cfg.tasks.get(SUMMARY_TASK) or {}).get("on") is not False:
        from vibesynergy.coach_runner import chat as chat_runner

        for due in chat_q.summaries_due(rt.engine, cfg.chat_history, chat_runner.SUMMARY_SLACK):
            key = chat_q.summary_key(due["session_id"], due["through"])
            if _chat_run_exists(rt, key):
                continue
            out.append(
                _item(
                    SUMMARY_TASK,
                    REASON_SUMMARY,
                    key,
                    day,
                    due_at=now.isoformat(),
                    key=key,
                    context={
                        "session_id": due["session_id"],
                        "through": due["through"],
                        "messages": due["folded"],
                        "summary_through": due["summary_through"],
                    },
                )
            )
    return out


def _replies(rt, cfg, now: datetime, reply_answer) -> list[dict[str, Any]]:
    """The athlete's reply that has no answer yet: the reply task is due."""
    from vibesynergy.query import coach_replies

    if (cfg.tasks.get(reply_answer.TASK) or {}).get("on") is False:
        return []
    pending = coach_replies.pending_answer(rt.engine)
    if pending is None:
        return []
    day = now.astimezone(runner.zone(rt)).date()
    return [
        _item(
            reply_answer.TASK,
            REASON_REPLY,
            reply_answer.key_of(pending["id"]),
            day.isoformat(),
            due_at=now.isoformat(),
            context={"reply_id": pending["id"]},
        )
    ]


def insight_items(
    event_id: str,
    activities: list[dict[str, Any]],
    now: datetime,
    reason: str = REASON_PUBLISHED,
) -> list[dict]:
    """The insight task for each published (or, with the timing "Right away", ready) activity
    still without a public insight; the key is the one the insight is written with
    (``insight-<id>``), so an activity that was ready and is published later is one item."""
    out = []
    for activity in activities:
        if not activity.get("public_insight_missing", True):
            continue
        out.append(
            {
                "task": "insight",
                "reason": reason,
                "due_at": now.isoformat(),
                "deadline": None,
                "idempotency_key": runner.insight_key(str(activity["id"])),
                "run_key": event_id,
                "for_date": activity.get("local_date"),
                "context": {
                    "activity_id": activity["id"],
                    "sources": activity.get("sources") or [],
                },
            }
        )
    return out


def due_for_key(rt, key: str, now: datetime | None = None) -> dict[str, Any] | None:
    """The ``coach.due`` data recorded for an idempotency key, or None."""
    from vibesynergy.query.agent_events import COACH_DUE

    with rt.engine.connect() as conn:
        for (data,) in conn.execute(
            select(agent_event.c.data)
            .where(agent_event.c.type == COACH_DUE)
            .order_by(agent_event.c.occurred_at.desc())
        ):
            if (data or {}).get("idempotency_key") == key:
                return dict(data)
    return None


def log_mcp_run(
    rt,
    idempotency_key: str,
    *,
    entry_id: int | None,
    entry_type: str | None = None,
    author: str | None = None,
    now: datetime | None = None,
) -> int | None:
    """An MCP client wrote an entry with the key of a ``coach.due``: log it as a run (owner
    "mcp agent", cost 0) in the table the Tasks page reads. One row per (task, run key); the
    API coach then does not run it again. The entry must be of the type the task writes
    (``registry`` contract: a morning key counts for a morning entry only); another type
    logs nothing. A report that is mailed (every report task but the daily advice, which has
    its notice) is mailed now, as the built-in runner does, once per key. Returns the run
    id, or None when the key matches no ``coach.due``, the entry is of another type or the run
    is logged already. Never raises."""
    try:
        key = (idempotency_key or "").strip()
        found = due_for_key(rt, key)
        if found is None or not found.get("run_key") or not found.get("for_date"):
            return None
        job, run_key = found["task"], found["run_key"]
        if entry_type is None or entry_type != task_entry_type(job):
            return None
        now = now or utc_now()
        for_date = date.fromisoformat(found["for_date"])
        harness: dict[str, Any] = {
            "owner": OWNER,
            "via": "mcp",
            "idempotency_key": key,
            "due": {"reason": found.get("reason"), "due_at": found.get("due_at")},
        }
        if author:
            harness["author"] = author
        from vibesynergy.query import daily_advice

        if job in daily_advice.ADVICE_JOBS:
            from vibesynergy.coach_runner import triggers

            # The inputs this advice was made from: the next change of the data is measured
            # against them, as for the API coach's runs.
            harness["inputs"] = triggers.fingerprint(rt, daily_advice.target_day(job, for_date))
        run_id = _insert_run(rt, job, run_key, for_date, entry_id, harness, now)
        if run_id is None:
            return None
        _mail(rt, run_id, job, for_date, entry_id)
        return run_id
    except Exception:
        log.exception("coach inbox: logging the MCP run failed")
        return None


def _insert_run(
    rt,
    job: str,
    run_key: str,
    for_date: date,
    entry_id: int | None,
    harness: dict[str, Any],
    now: datetime,
) -> int | None:
    """One ``coach_run`` row per (task, run key), owner "mcp agent", cost 0; None when the
    run is logged already."""
    with rt.engine.begin() as conn:
        if conn.scalar(
            select(coach_run.c.id).where(coach_run.c.job == job, coach_run.c.run_key == run_key)
        ):
            return None
        return conn.execute(
            coach_run.insert().values(
                job=job,
                run_key=run_key,
                for_date=for_date,
                trigger=TRIGGER,
                status="done",
                attempts=1,
                model=OWNER,
                started_at=now,
                updated_at=now,
                finished_at=now,
                turns=0,
                input_tokens=0,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
                cost_usd=0.0,
                entry_id=entry_id,
                harness=harness,
            )
        ).inserted_primary_key[0]


def log_mcp_replan(
    rt,
    due_key: str,
    *,
    revision: int | None,
    author: str | None = None,
    now: datetime | None = None,
) -> int | None:
    """An MCP agent replanned (``vibesynergy_plan_replan_apply``) for the key of a
    ``coach.due`` of the task ``replan``: log it as a run (it counts toward the day's replans
    and the built-in coach does not run that batch again) and take the pending changes it
    answered. None when the key matches no such ``coach.due`` or the run is logged already.
    Never raises."""
    try:
        from vibesynergy.coach_runner import replan

        found = due_for_key(rt, (due_key or "").strip())
        if found is None or found.get("task") != replan.TASK or not found.get("run_key"):
            return None
        now = now or utc_now()
        harness: dict[str, Any] = {
            "owner": OWNER,
            "via": "mcp",
            "idempotency_key": found.get("idempotency_key"),
            "due": {"reason": found.get("reason"), "due_at": found.get("due_at")},
            "replan": {"revision": revision},
        }
        if author:
            harness["author"] = author
        run_id = _insert_run(
            rt,
            replan.TASK,
            found["run_key"],
            date.fromisoformat(found["for_date"]),
            None,
            harness,
            now,
        )
        replan.clear_pending(rt, {"changes": (found.get("context") or {}).get("changes")})
        return run_id
    except Exception:
        log.exception("coach inbox: logging the MCP replan failed")
        return None


def mcp_replan_done(rt, due_key: str) -> dict[str, Any] | None:
    """The replan already logged for the key of a ``coach.due`` of the task ``replan``
    (``log_mcp_replan``, or the built-in coach's own run of that batch): its run id, owner and
    revision, so a repeated ``vibesynergy_plan_replan_apply`` with the same ``due_key`` does
    not build a second revision. None when the key matches no such ``coach.due`` or no run
    is logged for it. Never raises."""
    try:
        from vibesynergy.coach_runner import replan

        found = due_for_key(rt, (due_key or "").strip())
        if found is None or found.get("task") != replan.TASK or not found.get("run_key"):
            return None
        with rt.engine.connect() as conn:
            row = (
                conn.execute(
                    select(coach_run.c.id, coach_run.c.model, coach_run.c.harness).where(
                        coach_run.c.job == replan.TASK, coach_run.c.run_key == found["run_key"]
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        earlier = (row["harness"] or {}).get("replan")
        revision = earlier.get("revision") if isinstance(earlier, dict) else None
        return {"run_id": row["id"], "owner": row["model"], "revision": revision}
    except Exception:
        log.exception("coach inbox: reading the MCP replan failed")
        return None


def task_entry_type(task: str) -> str | None:
    """The coach entry type a task writes (its output contract), or None for a task that
    writes none (the chat, a reply, a replan)."""
    spec = registry.BY_ID.get(task)
    return spec.contract.entry_type if spec is not None else None


def _mail(rt, run_id: int, job: str, for_date: date, entry_id: int | None) -> None:
    """Send the report of a logged run the way the built-in runner does (``runner._mail``:
    ``report.send``, the contact window, ``mailed_at`` on the run row). A daily advice goes
    to its notice and push (``daily_advice.announce``), not to the mail."""
    from vibesynergy.query import daily_advice

    if entry_id is None or job not in registry.reports() or job in daily_advice.ADVICE_JOBS:
        return
    try:
        entry = report.stored(rt, entry_id)
        with rt.engine.connect() as conn:
            row = conn.execute(select(coach_run).where(coach_run.c.id == run_id)).mappings().one()
        if entry is not None:
            runner._mail(rt, dict(row), job, for_date, entry, runner.RunResult(status="done"))
    except Exception:  # the entry is stored and the run logged; the mail can be sent by hand
        log.exception("coach inbox: mailing the report of an MCP run failed")
