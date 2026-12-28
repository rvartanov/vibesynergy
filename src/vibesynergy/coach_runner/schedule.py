"""When coach runs are due, and how they reach the job queue.

The scheduler asks ``due`` on every tick (a cheap read); when a job is due it queues the
``coach_schedule`` job, which queues one ``coach_run`` job per due run. ``coach_run`` jobs run
in their own worker lane (``coach``), so a run of several minutes never holds up syncs or
webhooks. Times are local (``Europe/Amsterdam``) and set in Coach → Settings (default morning
07:00, evening 21:45, weekly review Sunday 19:44; ``settings.DEFAULT_SCHEDULE``). A run is still
started up to ``GRACE`` later (after a restart, say), never on the next day. Each job runs once
per local day (``coach_run`` keeps (job, date) unique). ``enqueue_test`` queues one run now for
the test button; its run key is its own, so the scheduled run of that day still follows.

Catch-up (task 16): when ``coach.run_missed`` says today's report is missing, the
window plus ``GRACE`` has passed and no run of that day exists at all (the service was down,
say), the report is queued once, late. A run that failed is not retried here; its failure
notice already went out.

Continuous advice (#90): between the fixed runs, new data makes a new version of the
current advice (``triggers.due``: the change, the wait, the daily limit). That is also how
the injury check and the check-in reaction start.

Replan (#229): on the same tick ``replan.due`` compares the season plan's inputs (races and
events, the plan builder settings, a new injury, a missed week, a comment on a revision) with
the stored fingerprint, and queues the replan task once the changes have been quiet for a few
minutes, one at a time. Off by default (``[coach_runner] replan``): then it only logs a
change (``replan.would_run``), as in phase 1.

The insight run is not scheduled: ``on_agent_event`` is an internal subscriber of the agent
events (``query/agent_events.py``) and queues a ``coach_run`` for every ``activity.published``
event with an activity still missing its public insight, in the same transaction as the event.
VibeSynergy's own texts start it too (#114, phase 4, ``insight_rewrite``): the Publish tick
queues the first insight, and a text changed after the insight (or the athlete's correction)
queues a rewrite of that one insight from ``due_runs``. An activity with an insight run
already queued or running gets no second one (``insight_busy``).

Keep warm (#260): on the same tick ``caching.due`` queues a ``keep_warm`` call when the shared
cached prefix is about to expire, a next call is expected within the hour and a cache read
is cheaper than writing the prefix again.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy import ai_view
from vibesynergy.coach_runner import batching, caching, handler, insight_rewrite, runner, triggers
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import multisport
from vibesynergy.store.schema import activity_link, activity_unified
from vibesynergy.store.schema import job as job_table

log = logging.getLogger(__name__)

JOB = "coach_run"
SCHEDULE_JOB = "coach_schedule"
LANE_KINDS = (JOB,)
GRACE = timedelta(hours=3)
MAX_ATTEMPTS = runner.MAX_ATTEMPTS


def _active(rt) -> runner_settings.RunnerSettings | None:
    cfg = runner_settings.load(rt)
    return cfg if cfg.enabled and cfg.api_key_set else None


def fixed_runs(rt, cfg, now: datetime) -> list[dict[str, Any]]:
    """The scheduled reports due now: inside their window and not run yet today. Reads the
    schedule only, so it is the same whether or not the API coach runs (``trigger_inbox``)."""
    tz = runner.zone(rt)
    local = now.astimezone(tz)
    day = local.date()
    out = []
    for name, spec in cfg.schedule.items():
        if not spec["on"] or day.weekday() not in spec["days"]:
            continue
        if "monthday" in spec and day.day != spec["monthday"]:
            continue
        if name == "race" and not races_ahead(rt, day):
            continue
        if name == "block" and block_ending(rt, day) is None:
            continue
        at = time.fromisoformat(spec["time"])
        start = datetime.combine(day, at, tzinfo=tz)
        if not start <= local < start + GRACE:
            continue
        run_key = day.isoformat()
        if name == "thresholds":
            key = signal_key(rt, day)
            if key is None:
                continue
            run_key = key  # one run per set of signals, not one a week
        existing = runner.get_run(rt, name, run_key)
        if existing is not None and not runner.may_retry(rt, existing):
            continue
        out.append(
            {
                "job": name,
                "run_key": run_key,
                "for_date": day.isoformat(),
                "window": (start.isoformat(), (start + GRACE).isoformat()),
            }
        )
    return out


def due_runs(rt, now: datetime | None = None) -> list[dict[str, Any]]:
    """The scheduled runs due now: inside their window and not run yet today."""
    now = now or utc_now()
    cfg = _active(rt)
    if cfg is None or runner.over_budget(rt, cfg, now):
        return []
    tz = runner.zone(rt)
    day = now.astimezone(tz).date()
    out = [{k: v for k, v in item.items() if k != "window"} for item in fixed_runs(rt, cfg, now)]
    # New data since the current advice (#90): sleep, HRV, check-in, a note, pain or an
    # injury, a workout, the plan, a reply. The injury and check-in tasks run from here.
    if (update := triggers.due(rt, cfg, now)) is not None:
        out.append(update)
    # A reply the AI coach has not answered yet (#606): its own short answer in the thread.
    if (answer := _reply_due(rt, cfg, now)) is not None:
        out.append(answer)
    # An independent look at the plan after the morning advice, when it changed (#61).
    if (review := _plan_review_due(rt, cfg, now)) is not None:
        out.append(review)
    # Several models judge a season plan that was built or rebuilt, once per revision.
    if (panel := _plan_panel_due(rt, cfg, now)) is not None:
        out.append(panel)
    # A race, event, plan setting, large disruption or a comment on a revision changed
    # (#229): the replan task, after a quiet wait, one at a time ([coach_runner] replan;
    # off by default, then it only logs).
    if (revise := _replan_due(rt, cfg, now)) is not None:
        out.append(revise)
    # The insight follows VibeSynergy's texts (#114): a text changed after it, or the
    # athlete's correction, rewrites that one insight.
    out.extend(insight_rewrite.due(rt, cfg, now))
    # An insight the monthly limit held back is made up for once there is room.
    out.extend(insight_rewrite.held(rt, cfg, now))
    # Keep the shared cached prefix warm when a next call is expected and that is cheaper
    # than writing it again (#260, Anthropic only).
    out.extend(caching.due(rt, cfg, now))
    for session_id, ids in tests_done(rt, cfg, day):
        out.append(
            {
                "job": "test",
                "run_key": session_id,
                "for_date": day.isoformat(),
                "payload": {"activity_ids": ids, "session_id": session_id},
            }
        )
    # A task the athlete's own AI agent handles is not queued for the API coach (#643).
    return [item for item in out if handler.builtin_runs(cfg, item["job"])]


def _reply_due(rt, cfg, now: datetime) -> dict[str, Any] | None:
    from vibesynergy.coach_runner import reply_answer

    try:
        return reply_answer.due(rt, cfg, now)
    except Exception:  # a failure here never stops the other runs
        log.exception("checking for a reply to answer failed")
        return None


def _plan_review_due(rt, cfg, now: datetime) -> dict[str, Any] | None:
    from vibesynergy.coach_runner import plan_review

    try:
        return plan_review.due(rt, cfg, now)
    except Exception:  # a failure here never stops the other runs
        log.exception("checking the plan review failed")
        return None


def _plan_panel_due(rt, cfg, now: datetime) -> dict[str, Any] | None:
    from vibesynergy.coach_runner import plan_panel

    try:
        return plan_panel.due(rt, cfg, now)
    except Exception:  # a failure here never stops the other runs
        log.exception("checking the internal review failed")
        return None


def _replan_due(rt, cfg, now: datetime) -> dict[str, Any] | None:
    from vibesynergy.coach_runner import replan

    try:
        return replan.due(rt, cfg, now)
    except Exception:  # a failure here never stops the other runs
        log.exception("checking the replan trigger failed")
        return None


def tests_done(rt, cfg, day: date) -> list[tuple[str, list[str]]]:
    """Task 10: today's planned test sessions (named test, FTP or CSS, not skipped) that have
    an activity of the same sport today, and no evaluation yet. One run per test session.
    Only the workouts an AI may read count. The same rule marks the activity as a test
    (``race_test_marks``, #84)."""
    from vibesynergy.query import race_test_marks

    if cfg.tasks.get("test", {}).get("on") is False:
        return []
    try:
        found = race_test_marks.tests_done(ai_view.engine(rt.engine), day)
    except Exception:
        log.exception("reading today's plan failed")
        return []
    out = []
    for session, ids in found:
        existing = runner.get_run(rt, "test", session["session_id"])
        if existing is None or runner.may_retry(rt, existing):
            out.append((session["session_id"], ids))
    return out


def due(rt, now: datetime | None = None) -> bool:
    """Asked on every scheduler tick; a failure here never stops the other syncs."""
    try:
        return bool(due_runs(rt, now))
    except Exception:
        log.exception("checking for due coach runs failed")
        return False


def dedupe_key(job: str, run_key: str) -> str:
    return f"{JOB}:{job}:{run_key}"


def enqueue_due(rt, now: datetime | None = None) -> list[int]:
    queued = []
    started: list[str] = []
    for item in due_runs(rt, now):
        job_id = rt.jobs.enqueue(
            JOB,
            {"trigger": "schedule", **item},
            dedupe_key=dedupe_key(item["job"], item["run_key"]),
            max_attempts=MAX_ATTEMPTS,
            priority=5,
        )
        if job_id:
            queued.append(job_id)
            started.append(item["job"])
            if item["job"] == "replan":
                from vibesynergy.coach_runner import replan

                replan.queued(rt, item, job_id, now)
    if (
        any(item_job not in ("insight", caching.KEEP_WARM_JOB) for item_job in started)
        and batching.insight_timing(runner_settings.load(rt)) == "next_run"
    ):
        release_waiting_insights(rt, now)
    return queued


def release_waiting_insights(rt, now: datetime | None = None) -> int:
    """ "With the next coach run": a coach run that starts now (a scheduled report or a
    triggered update of the advice) takes the insights that wait for the next run along;
    they run now, still in one run. Returns how many runs were released."""
    now = now or utc_now()
    released = 0
    with rt.engine.begin() as conn:
        rows = conn.execute(
            select(job_table.c.id, job_table.c.payload, job_table.c.run_after).where(
                job_table.c.kind == JOB, job_table.c.status == "queued"
            )
        ).all()
        for ident, payload, at in rows:
            if not isinstance(payload, dict) or payload.get("job") != "insight" or at is None:
                continue
            if "bundle" in (payload.get("payload") or {}) and _aware(at) > now:
                conn.execute(
                    job_table.update().where(job_table.c.id == ident).values(run_after=now)
                )
                released += 1
    return released


class TestRunError(ValueError):
    """The test run was not queued; plain English for the page to translate."""


def enqueue_test(rt, job: str, now: datetime | None = None) -> int:
    """Queue one report run now (Coach → Settings → Test now). It costs like any run."""
    from vibesynergy.coach_runner import REPORT_JOBS

    if job not in REPORT_JOBS:
        raise TestRunError("Unknown report.")
    if _active(rt) is None:
        raise TestRunError("Switch Coach via API on first.")
    now = now or utc_now()
    day = now.astimezone(runner.zone(rt)).date()
    run_key = f"test-{now.strftime('%Y%m%dT%H%M%S')}"
    job_id = rt.jobs.enqueue(
        JOB,
        {"job": job, "run_key": run_key, "for_date": day.isoformat(), "trigger": "test"},
        dedupe_key=dedupe_key(job, run_key),
        max_attempts=1,
        priority=5,
    )
    if not job_id:
        raise TestRunError("A test of this report is already running.")
    return job_id


REDO_EVENT = "insight.redo"


def _groups_now(conn, ids: list[Any]) -> list[str]:
    """The groups these activity ids belong to now, in order, each once. A workout queued
    under its Strava id is merged into the Garmin group when that copy comes in, so a waiting
    run names it by an id that is a member by then. An id nobody knows stays as it is."""
    out: list[str] = []
    for ident in ids:
        ident = str(ident)
        source, _, source_id = ident.partition(":")
        group = conn.scalar(
            select(activity_link.c.group_id).where(
                activity_link.c.source == source, activity_link.c.source_id == source_id
            )
        )
        group = str(group) if group else ident
        if group not in out:
            out.append(group)
    return out


def current_groups(engine, ids: list[Any]) -> list[str]:
    """The workouts of a queued insight run under the group ids they have now, without the
    ones that are gone (unknown everywhere)."""
    with engine.connect() as conn:
        groups = _groups_now(conn, ids)
        known = set(
            conn.scalars(
                select(activity_unified.c.group_id).where(activity_unified.c.group_id.in_(groups))
            )
        )
    return [g for g in groups if g in known]


def insight_busy(conn, groups: list[str]) -> bool:
    """True when an insight run for one of ``groups`` is queued or running (any trigger),
    also when it was queued under the id the workout had before a merge."""
    wanted = set(_groups_now(conn, groups))
    rows = conn.execute(
        select(job_table.c.payload).where(
            job_table.c.kind == JOB, job_table.c.status.in_(("queued", "running"))
        )
    ).scalars()
    for payload in rows:
        if not isinstance(payload, dict) or payload.get("job") != "insight":
            continue
        ids = (payload.get("payload") or {}).get("activity_ids") or []
        if wanted & set(_groups_now(conn, ids)):
            return True
    return False


def insight_waits(conn, group: str, now: datetime) -> datetime | None:
    """When the day's bundled insight run for ``group`` starts, if it waits (AI cost B)."""
    rows = conn.execute(
        select(job_table.c.payload, job_table.c.run_after).where(
            job_table.c.kind == JOB, job_table.c.status == "queued"
        )
    ).all()
    wanted = set(_groups_now(conn, [group]))
    for payload, at in rows:
        if not isinstance(payload, dict) or payload.get("job") != "insight" or at is None:
            continue
        inner = payload.get("payload") or {}
        if "bundle" in inner and wanted & set(_groups_now(conn, inner.get("activity_ids") or [])):
            at = _aware(at)
            if at > now:
                return at
    return None


def insight_item(
    rt,
    group: str,
    run_key: str,
    *,
    trigger: str,
    event_type: str,
    redo: bool,
    replaces: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The queue item of an insight run for one workout; None for an unknown workout, or one
    of which an AI may read nothing (only on Strava)."""
    with ai_view.engine(rt.engine).connect() as conn:
        day = conn.scalar(
            select(activity_unified.c.local_date).where(activity_unified.c.group_id == group)
        )
    if day is None:
        return None
    inner: dict[str, Any] = {
        "event_type": event_type,
        "event_id": run_key,
        "activity_ids": [group] if redo else multisport.relatives(rt.engine, [group]),
    }
    if redo:
        inner |= {"redo": True, "replaces": replaces}
    return {
        "job": "insight",
        "run_key": run_key,
        "for_date": day.isoformat() if isinstance(day, date) else str(day),
        "trigger": trigger,
        "payload": inner | (extra or {}),
    }


def enqueue_item(rt, item: dict[str, Any]) -> int | None:
    """Queue one run item now; None when that run is queued already."""
    return rt.jobs.enqueue(
        JOB,
        item,
        dedupe_key=dedupe_key(item["job"], item["run_key"]),
        max_attempts=MAX_ATTEMPTS,
        priority=5,
    )


def waiting(rt, job: str) -> bool:
    """Whether a run of this task is queued or at work in the job queue."""
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(job_table.c.payload).where(
                job_table.c.kind == JOB, job_table.c.status.in_(("queued", "running"))
            )
        ).scalars()
        return any(isinstance(p, dict) and p.get("job") == job for p in rows)


def enqueue_insight_redo(rt, activity_id: str, now: datetime | None = None) -> dict[str, Any]:
    """Queue a new insight for one activity that already has one (#158). The run gets its
    own run key, so the entry gets its own idempotency key: the newest entry for the
    activity wins, and the earlier one stays in the coach log as it was. Automatic
    publication then puts the new line in the block on Strava and Garmin.
    It costs like any run."""
    from vibesynergy.query import publication_insight, views

    cfg = _active(rt)
    if cfg is None:
        raise TestRunError("Switch Coach via API on first.")
    if cfg.tasks.get("insight", {}).get("on") is False:
        raise TestRunError("The insight task is switched off.")
    try:
        group = views.resolve_activity(rt.engine, str(activity_id))
    except (LookupError, ValueError, IndexError) as exc:
        raise TestRunError("Unknown activity.") from exc
    try:
        current = publication_insight.for_activity(rt.engine, group)
    except (LookupError, ValueError):
        current = None
    now = now or utc_now()
    run_key = f"redo-{group}-{now.strftime('%Y%m%dT%H%M%S')}"
    payload = insight_item(
        rt,
        group,
        run_key,
        trigger="redo",
        event_type=REDO_EVENT,
        redo=True,
        replaces=current["entry_id"] if current else None,
    )
    if payload is None:
        raise TestRunError(
            "This workout is only on Strava, and Strava does not allow its data in an AI."
        )
    job_id = enqueue_item(rt, payload)
    if not job_id:
        raise TestRunError("A redo of this insight is already queued.")
    return {
        "job_id": job_id,
        "activity_id": group,
        "run_key": run_key,
        "idempotency_key": runner.insight_key(group, run_key, redo=True),
        "replaces": payload["payload"]["replaces"],
    }


def enqueue_advice(
    rt,
    day: date,
    run_key: str,
    *,
    trigger: str,
    wait_for: list[int] | None = None,
    now: datetime | None = None,
) -> int | None:
    """Queue one daily advice run now (#89): the manual refresh on the dashboard, or a hard
    signal that came in after the day's advice. ``wait_for`` are sync jobs it waits for
    (at most ``SYNC_WAIT``), so the advice reads the fresh data. ``None`` when that run is
    already queued. The caller checks that the runner is on; a run while it is off ends
    as ``off`` and queues nothing else."""
    from vibesynergy.query import daily_advice

    now = now or utc_now()
    payload: dict[str, Any] = {
        "job": daily_advice.RERUN_JOB,
        "run_key": run_key,
        "for_date": day.isoformat(),
        "trigger": trigger,
    }
    if wait_for:
        payload["wait_for"] = [int(i) for i in wait_for]
        payload["requested_at"] = now.isoformat()
    return rt.jobs.enqueue(
        JOB,
        payload,
        dedupe_key=dedupe_key(daily_advice.RERUN_JOB, run_key),
        max_attempts=MAX_ATTEMPTS,
        priority=6,
    )


SYNC_WAIT = timedelta(minutes=10)  # a refresh waits this long at most for its syncs
SYNC_POLL = timedelta(seconds=10)


def _syncs_busy(rt, ids: list[int]) -> bool:
    if not ids:
        return False
    with rt.engine.connect() as conn:
        found = conn.execute(
            select(job_table.c.id).where(
                job_table.c.id.in_(ids), job_table.c.status.in_(("queued", "running"))
            )
        ).first()
    return found is not None


@ai_view.only
def handle(rt, job, *, client=None) -> runner.RunResult:
    """The ``coach_run`` job. A retryable failure raises, so the queue tries once more.
    A run that waits for syncs (the manual refresh) is deferred while they still run."""
    p = job.payload
    if p.get("wait_for"):
        requested = datetime.fromisoformat(p.get("requested_at") or utc_now().isoformat())
        if utc_now() - requested < SYNC_WAIT and _syncs_busy(rt, p["wait_for"]):
            from vibesynergy.sync.worker import JobError

            raise JobError("waiting for the sync", retry_at=utc_now() + SYNC_POLL)
    if p["job"] == caching.KEEP_WARM_JOB:
        return caching.keep_warm(
            rt,
            p["run_key"],
            date.fromisoformat(p["for_date"]),
            p.get("payload") or {},
            client=client,
        )
    return runner.run(
        rt,
        p["job"],
        p["run_key"],
        date.fromisoformat(p["for_date"]),
        trigger=p.get("trigger", "schedule"),
        payload=_insight_payload(rt, p) if p["job"] == "insight" else p.get("payload"),
        client=client,
    )


def _insight_payload(rt, p: dict[str, Any]) -> dict[str, Any] | None:
    """A first insight that waited (the day's bundle) names its workouts by the group ids
    they have when it runs: a Strava-first workout merged with its Garmin copy since then is
    read, keyed and matched to the plan under its current id, once. A redo keeps its id: its
    idempotency key was given out with it."""
    inner = p.get("payload")
    if not isinstance(inner, dict) or inner.get("redo") or not inner.get("activity_ids"):
        return inner
    try:
        groups = current_groups(rt.engine, inner["activity_ids"])
    except Exception:  # the run still goes, with the ids it was queued with
        log.exception("reading the current groups of an insight run failed")
        return inner
    return {**inner, "activity_ids": groups} if groups else inner


def on_agent_event(rt, conn, event: dict[str, Any]) -> int | None:
    """Internal subscriber for agent events: queue the insight run for activity.published.

    Runs inside the transaction that stores the event, so the run is queued exactly when
    the event exists. Nothing here leaves the process.
    """
    from vibesynergy.query.agent_events import ACTIVITY_PUBLISHED, ACTIVITY_READY, COACH_RUN_MISSED

    cfg = _active(rt)
    if cfg is None:
        return None
    if event.get("type") == COACH_RUN_MISSED:
        return _catch_up(rt, conn, cfg, event)
    if event.get("type") == ACTIVITY_READY:
        # "Right away" (default): the insight starts when the activity is ready, after the
        # quiet minutes in which a second source copy merges. The other choices wait for
        # activity.published, as before.
        if batching.insight_timing(cfg) != "direct":
            return None
    elif event.get("type") != ACTIVITY_PUBLISHED:
        return None
    if cfg.tasks.get("insight", {}).get("on") is False:
        return None
    activities = [
        a
        for a in (event.get("data") or {}).get("activities") or []
        if a.get("public_insight_missing", True)
    ]
    if event.get("type") == ACTIVITY_PUBLISHED and batching.insight_timing(cfg) == "direct":
        # A run at activity.ready already had its turn (done, or ended without writing): the
        # publish event does not start a second model call for the same activity.
        activities = [a for a in activities if not _ran_at_ready(conn, a)]
    if not activities:
        return None
    # The Publish tick, a rewrite or the run at ``activity.ready`` may have queued the insight
    # already (#114); an activity gets one first insight (``public_insight_missing`` above
    # is False once it has one).
    if insight_busy(conn, [str(a["id"]) for a in activities]):
        return None
    key = dedupe_key("insight", event["id"])
    if conn.scalar(
        select(job_table.c.id).where(
            job_table.c.dedupe_key == key, job_table.c.status.in_(("queued", "running"))
        )
    ):
        return None
    now = utc_now()
    days = sorted(a.get("local_date") or "" for a in activities)
    ids = multisport.relatives(rt.engine, [a["id"] for a in activities])
    # Bundled with the evening report (AI cost part B): the workouts of the day get their
    # insights in one run at that moment, so the fixed context is paid once.
    run_after = batching.insight_run_after(rt, cfg, now)
    if run_after > now and _join_bundle(conn, run_after, ids, days[-1], event["id"]):
        return None
    payload = {
        "job": "insight",
        "run_key": event["id"],
        "for_date": days[-1] or now.astimezone(runner.zone(rt)).date().isoformat(),
        "trigger": "event",
        "payload": {
            "event_type": event["type"],
            "event_id": event["id"],
            # A multisport part brings its holder and the other parts.
            "activity_ids": ids,
        },
    }
    if run_after > now:
        payload["payload"]["bundle"] = [event["id"]]
    return conn.execute(
        job_table.insert()
        .values(
            kind=JOB,
            payload=payload,
            status="queued",
            priority=6,
            run_after=run_after,
            attempts=0,
            max_attempts=MAX_ATTEMPTS,
            dedupe_key=key,
            created_at=now,
        )
        .returning(job_table.c.id)
    ).scalar_one()


def _ran_at_ready(conn, item: dict[str, Any]) -> bool:
    """True when an insight run started by an ``activity.ready`` event named this activity
    (by its id or any source copy) and finished (a ``done`` ``coach_run`` row). A run that
    failed or hit the monthly limit is not counted: the publish event may try again."""
    from vibesynergy.query.agent_events import ACTIVITY_READY
    from vibesynergy.store.schema import agent_event, coach_run

    mine = {str(item.get("id"))} | {str(r) for r in item.get("sources") or []}
    finished = (
        select(coach_run.c.run_key)
        .where(coach_run.c.job == "insight", coach_run.c.status == "done")
        .order_by(coach_run.c.id.desc())
        .limit(500)
    )
    rows = conn.execute(
        select(agent_event.c.data).where(
            agent_event.c.type == ACTIVITY_READY, agent_event.c.id.in_(finished)
        )
    ).all()
    for (data,) in rows:
        for a in (data or {}).get("activities") or []:
            if mine & ({str(a.get("id"))} | {str(r) for r in a.get("sources") or []}):
                return True
    return False


def _join_bundle(conn, run_after: datetime, ids: list[str], day: str, event_id: str) -> bool:
    """Add the workouts to the insight run already waiting for ``run_after`` (the day's
    bundle), while it has room (``context.MAX_ACTIVITIES``). False: no such run."""
    from vibesynergy.coach_runner.context import MAX_ACTIVITIES

    rows = conn.execute(
        select(job_table.c.id, job_table.c.payload, job_table.c.run_after).where(
            job_table.c.kind == JOB, job_table.c.status == "queued"
        )
    ).all()
    for ident, payload, at in rows:
        if not isinstance(payload, dict) or payload.get("job") != "insight":
            continue
        inner = payload.get("payload") or {}
        if "bundle" not in inner or at is None or _aware(at) != run_after:
            continue
        have = [str(i) for i in inner.get("activity_ids") or []]
        joined = have + [i for i in ids if i not in have]
        if len(joined) > MAX_ACTIVITIES:
            continue
        inner = {
            **inner,
            "activity_ids": joined,
            "bundle": [*inner["bundle"], event_id],
        }
        new = {**payload, "payload": inner, "for_date": max(str(payload.get("for_date")), day)}
        conn.execute(job_table.update().where(job_table.c.id == ident).values(payload=new))
        return True
    return False


def _aware(moment: datetime) -> datetime:
    from datetime import UTC

    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _catch_up(rt, conn, cfg, event: dict[str, Any], now: datetime | None = None) -> int | None:
    """Queue today's missed report once (task 16), only when its window has passed and no
    run of that day exists. Never a report for an earlier day."""
    data = event.get("data") or {}
    name = data.get("task")
    spec = cfg.schedule.get(name)
    if spec is None or not spec["on"] or cfg.tasks.get("catch_up", {}).get("on") is False:
        return None
    now = now or utc_now()
    tz = runner.zone(rt)
    today = now.astimezone(tz).date()
    if data.get("date") != today.isoformat():
        return None
    start = datetime.combine(today, time.fromisoformat(spec["time"]), tzinfo=tz)
    if now.astimezone(tz) < start + GRACE or runner.get_run(rt, name, today.isoformat()):
        return None
    key = dedupe_key(name, today.isoformat())
    if conn.scalar(select(job_table.c.id).where(job_table.c.dedupe_key == key)):
        return None
    return conn.execute(
        job_table.insert()
        .values(
            kind=JOB,
            payload={
                "job": name,
                "run_key": today.isoformat(),
                "for_date": today.isoformat(),
                "trigger": "catch_up",
            },
            status="queued",
            priority=5,
            run_after=now,
            attempts=0,
            max_attempts=MAX_ATTEMPTS,
            dedupe_key=key,
            created_at=now,
        )
        .returning(job_table.c.id)
    ).scalar_one()


def races_ahead(rt, day: date) -> list[dict[str, Any]]:
    """Races exactly ``RACE_DAYS_BEFORE`` days after ``day`` (task 13): what a brief is for."""
    from vibesynergy.query import plan

    try:
        races = plan.calendar_races(rt.engine, day)
    except Exception:
        log.exception("reading the race calendar failed")
        return []
    return [r for r in races if r.get("days_away") in runner_settings.RACE_DAYS_BEFORE]


def block_ending(rt, day: date) -> dict[str, Any] | None:
    """The plan phase whose last week ends on ``day`` (task 12): the week with ``day`` has
    another phase than the week after it, or is the plan's last week. A phase of one week
    gets no review of its own (Cross and Herstel are one week each; one review
    is enough). None otherwise."""
    from vibesynergy.query import plan_model

    try:
        found = plan_model.view(rt.engine, day - timedelta(days=7), day + timedelta(days=7))
    except Exception:
        log.exception("reading the plan weeks failed")
        return None
    weeks = sorted(found.get("weeks") or [], key=lambda w: w["monday"])
    this = next((w for w in reversed(weeks) if w["monday"] <= day.isoformat()), None)
    if this is None or date.fromisoformat(this["monday"]) + timedelta(days=6) != day:
        return None
    after = next((w for w in weeks if w["monday"] > day.isoformat()), None)
    if after is not None and after.get("phase") == this.get("phase"):
        return None
    before = [w for w in weeks if w["monday"] < this["monday"]]
    if not before or before[-1].get("phase") != this.get("phase"):
        return None  # a one-week phase
    return {"phase": this.get("phase"), "next_phase": after.get("phase") if after else None}


def signal_key(rt, day: date) -> str | None:
    """Task 11: a key for today's threshold signals (None without any), so the same signals
    give one run and a new or changed one gives the next."""
    import hashlib
    import json

    from vibesynergy.query import thresholds

    try:
        found = thresholds.signals(rt.engine, day, rt.parquet)
    except Exception:
        log.exception("reading the threshold signals failed")
        return None
    if not found:
        return None
    stable = [{k: s[k] for k in ("sport", "metric", "measured")} for s in found]
    digest = hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()[:12]
    return f"signals-{digest}"
