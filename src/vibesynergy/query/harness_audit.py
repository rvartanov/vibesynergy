"""The weekly harness audit (#61, layer 3; the former #62): how the AI coach's tasks did last
week. Deterministic, read only, no model, so it costs nothing and works without one.

It looks back at the last whole week (Monday to Sunday, the athlete's time zone) and reports
each thing that needs attention as a finding in the shape of the other layers
(``{level, where, rule, evidence, fix}``) plus the numbers a page needs to say it:

* ``task_missed``: a scheduled report that did not come (``coach.run_missed``) and was not
  caught up.
  Only a task that is on, and a day without any run of it: a run that failed is its own line.
* ``task_failed``: runs that ended in an error. ``contract_broken``: runs whose report was
  outside the output contract. ``budget_stopped``: runs the monthly limit stopped.
* ``cost_up``: a run of a task costs at least twice what it did in the four weeks before.
* ``proposal_waiting``: proposals that wait for the athlete's answer for more than three days.
* ``rule_not_in_use``: entries lean on knowledge rules that do not exist or were already out of
  use when the entry was written.
* ``prediction_drift``: the predictions of a metric, equally far ahead, are much further off than
  before.

Only the tasks whose runs are alike count (``audited``): a chat turn is short or builds a whole
plan, and the advice check and the cache's keep-warm call may fail without harm.

``weekly`` runs it once a week from the alerts check and keeps the outcome in the audit log
(action ``coach.harness_audit``); ``latest`` reads it back for Settings → AI coach and
``vibesynergy_harness_tasks``. What to do with a finding: docs/AI_HARNESS.md.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, insert, select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import catalog, coach_tasks, kb_lint, knowledge
from vibesynergy.query.agent_events import COACH_RUN_MISSED
from vibesynergy.query.coach_retract import not_retracted
from vibesynergy.store.schema import (
    agent_event,
    athlete_threshold,
    audit_log,
    coach_decision_log,
    coach_prediction,
    coach_run,
    kb_article,
    kb_proposal,
    kb_rule,
    plan_proposal,
)

ACTION = "coach.harness_audit"
WARNING = "warning"
INFO = "info"

READY_AT = time(6)  # on Monday: Sunday's late runs and their catch-up have ended by then
WAITING_DAYS = 3
MOSTLY = 1 / 3  # from this share of its runs on, a task's failures are a warning
# Cost: compared per run with the weeks before. Below these it is noise, not news.
COST_WEEKS = 4
COST_RATIO = 2.0
COST_RUNS_BEFORE = 3
COST_EXTRA_USD = 0.25  # what the week cost more in total
# Predictions: the root mean square error of the last weeks against the weeks before.
DRIFT_WEEKS = 4
DRIFT_WEEKS_BEFORE = 8
DRIFT_RATIO = 1.5
DRIFT_SCORED = 15  # scored predictions needed on each side; with fewer, chance looks like drift

FIXES = {
    "task_missed": "Check that the task is on and that who handles it (the AI coach or your "
    "own AI app) is connected.",
    "task_failed": "Read the error in the run log; choose another model when it returns.",
    "contract_broken": "Make the prompt or the contract of the task clearer; add the case to "
    "the outcome tests.",
    "budget_stopped": "Raise the monthly limit or choose a smaller model for a light task.",
    "cost_up": "Look at the turns and the cache in the run log, and at the chosen model.",
    "proposal_waiting": "Approve or reject it under Waiting for you.",
    "rule_not_in_use": "Name a rule that is in use, or propose the missing rule.",
    "prediction_drift": "Look at the inputs of these predictions; use a wider interval until "
    "they fit again.",
}


def audited() -> frozenset[str]:
    """The jobs whose runs say how a task does: the reports and the other tasks with one kind
    of run each."""
    from vibesynergy.coach_runner import REPORT_JOBS

    return frozenset(REPORT_JOBS) | {"insight", "replan", "reply", "plan_review"}


def _zone(rt) -> ZoneInfo:
    from vibesynergy.coach_runner import runner

    return runner.zone(rt)  # a run's day is written in this one


def _finding(level: str, where: str, rule: str, evidence: str, **numbers: Any) -> dict[str, Any]:
    return {
        "level": level,
        "where": where,
        "rule": rule,
        "evidence": evidence,
        "fix": FIXES[rule],
        **numbers,
    }


def _last_week(rt, now: datetime) -> tuple[date, date]:
    today = now.astimezone(_zone(rt)).date()
    start = today - timedelta(days=today.weekday() + 7)
    return start, start + timedelta(days=6)


def _priced(row: Any) -> bool:
    """Whether a run has a price to compare: it ended well, called a model, was paid per use
    and its cost is known."""
    harness = row.harness or {}
    return (
        row.status == "done"
        and row.turns > 0
        and harness.get("billing") != "plan"
        and not harness.get("cost_unknown")
    )


def _tasks(
    conn: Connection, start: date, end: date
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    before_start = start - timedelta(weeks=COST_WEEKS)
    now: dict[str, list[Any]] = defaultdict(list)
    before: dict[str, list[float]] = defaultdict(list)
    for row in conn.execute(
        select(
            coach_run.c.job,
            coach_run.c.for_date,
            coach_run.c.status,
            coach_run.c.error,
            coach_run.c.cost_usd,
            coach_run.c.turns,
            coach_run.c.harness,
        )
        .where(
            coach_run.c.for_date.between(before_start, end),
            coach_run.c.status != "skipped",
            coach_run.c.job.in_(audited()),
        )
        .order_by(coach_run.c.for_date, coach_run.c.id)
    ):
        if row.for_date >= start:
            now[row.job].append(row)
        elif _priced(row):
            before[row.job].append(float(row.cost_usd))
    tasks, findings = [], []
    for job, rows in sorted(now.items()):
        contract = [r for r in rows if (r.harness or {}).get("contract")]
        failed = [r for r in rows if r.status == "failed" and r not in contract]
        budget = [r for r in rows if r.status == "budget"]
        tasks.append(
            {
                "task": job,
                "runs": len(rows),
                "failed": len(failed),
                "contract": len(contract),
                "budget": len(budget),
                "cost_usd": round(sum(float(r.cost_usd) for r in rows), 4),
            }
        )
        for rule, hit in (
            ("task_failed", failed),
            ("contract_broken", contract),
            ("budget_stopped", budget),
        ):
            if not hit:
                continue
            last = hit[-1]
            said = "; ".join(last.harness["contract"]) if rule == "contract_broken" else last.error
            findings.append(
                _finding(
                    WARNING if len(hit) / len(rows) >= MOSTLY else INFO,
                    job,
                    rule,
                    f"{last.for_date}: {said or last.status}"[:300],
                    task=job,
                    n=len(hit),
                    total=len(rows),
                )
            )
        findings += _cost(job, [float(r.cost_usd) for r in rows if _priced(r)], before[job])
    return tasks, findings


def _cost(job: str, now: list[float], before: list[float]) -> list[dict[str, Any]]:
    if not now or len(before) < COST_RUNS_BEFORE:
        return []
    each, was = sum(now) / len(now), sum(before) / len(before)
    if was <= 0 or each < COST_RATIO * was or (each - was) * len(now) < COST_EXTRA_USD:
        return []
    evidence = f"${each:.4f} a run against ${was:.4f} in the {COST_WEEKS} weeks before"
    return [
        _finding(
            INFO, job, "cost_up", evidence, task=job, cost=round(each, 4), before=round(was, 4)
        )
    ]


def _missed(rt, start: date, end: date) -> list[dict[str, Any]]:
    days: dict[str, set[str]] = defaultdict(set)
    since = datetime.combine(start, time(), _zone(rt))
    on = {task["id"] for task in coach_tasks.status_for(rt) if task["on"]}
    with rt.engine.connect() as conn:
        for (data,) in conn.execute(
            select(agent_event.c.data).where(
                agent_event.c.type == COACH_RUN_MISSED, agent_event.c.occurred_at >= since
            )
        ):
            if start.isoformat() <= str(data.get("date")) <= end.isoformat():
                days[str(data.get("task"))].add(str(data["date"]))
        tried = {
            (row.job, row.for_date.isoformat())
            for row in conn.execute(
                select(coach_run.c.job, coach_run.c.for_date).where(
                    coach_run.c.for_date.between(start, end), coach_run.c.status != "skipped"
                )
            )
        }
    out = []
    for task, missed in sorted(days.items()):
        if task not in on:
            continue
        ran = {day.isoformat() for day in coach_tasks.days_ran(rt.engine, task, start)}
        left = sorted(d for d in missed - ran if (task, d) not in tried)
        if left:
            out.append(
                _finding(WARNING, task, "task_missed", ", ".join(left), task=task, n=len(left))
            )
    return out


def _waiting(conn: Connection, now: datetime) -> list[dict[str, Any]]:
    long_ago = now - timedelta(days=WAITING_DAYS)
    counts = {}
    for name, table, open_status in (
        ("plan", plan_proposal, "open"),
        ("knowledge", kb_proposal, "pending"),
        ("threshold", athlete_threshold, "proposed"),
    ):
        rows = conn.execute(
            select(table.c.id).where(table.c.status == open_status, table.c.created_at < long_ago)
        ).all()
        if rows:
            counts[name] = len(rows)
    if not counts:
        return []
    evidence = ", ".join(f"{name}: {n}" for name, n in counts.items())
    n = sum(counts.values())
    return [_finding(INFO, "inbox", "proposal_waiting", evidence, n=n, days=WAITING_DAYS)]


def _rules(rt, conn: Connection, start: date, end: date) -> list[dict[str, Any]]:
    zone = _zone(rt)
    stored = conn.execute(
        select(
            kb_rule.c.id,
            kb_rule.c.active,
            kb_rule.c.updated_at,
            kb_article.c.status,
            kb_article.c.updated_at.label("article_updated_at"),
        ).join(kb_article, kb_article.c.id == kb_rule.c.article_id)
    ).all()
    in_use = kb_lint.rule_families(
        r.id for r in stored if r.active and r.status == knowledge.ACTIVE
    )
    held = kb_lint.rule_families(r.id for r in stored)
    changed = {r.id: max(r.updated_at, r.article_updated_at) for r in stored}
    gone: set[str] = set()
    for at, meta in conn.execute(
        select(coach_decision_log.c.at, coach_decision_log.c.meta).where(
            coach_decision_log.c.at >= datetime.combine(start, time(), zone),
            coach_decision_log.c.at < datetime.combine(end + timedelta(days=1), time(), zone),
            not_retracted(),
        )
    ):
        named = " ".join(str(rule).upper() for rule in (meta or {}).get("kb_rules") or [])
        for rule in kb_lint.unknown_rules(named, in_use, held):
            # Switched off after the entry was written: the entry was right.
            if rule not in changed or changed[rule] <= at:
                gone.add(rule)
    if not gone:
        return []
    return [_finding(INFO, "entries", "rule_not_in_use", ", ".join(sorted(gone)), n=len(gone))]


def _drift(conn: Connection, end: date) -> list[dict[str, Any]]:
    recent = end - timedelta(weeks=DRIFT_WEEKS)  # the last day of the weeks before
    first = recent - timedelta(weeks=DRIFT_WEEKS_BEFORE)
    now: dict[tuple[str, int], list[float]] = defaultdict(list)
    before: dict[tuple[str, int], list[float]] = defaultdict(list)
    for row in conn.execute(
        select(
            coach_prediction.c.metric,
            coach_prediction.c.horizon_days,
            coach_prediction.c.for_date,
            coach_prediction.c.error,
        )
        .join(coach_decision_log, coach_decision_log.c.id == coach_prediction.c.entry_id)
        .where(
            coach_prediction.c.for_date > first,
            coach_prediction.c.for_date <= end,
            coach_prediction.c.error.is_not(None),
            not_retracted(),
        )
    ):
        side = now if row.for_date > recent else before
        side[row.metric, row.horizon_days].append(float(row.error))
    out = []
    for (metric, days), errors in sorted(now.items()):
        old = before[metric, days]
        if len(errors) < DRIFT_SCORED or len(old) < DRIFT_SCORED:
            continue
        off, was = _rmse(errors), _rmse(old)
        if was <= 0 or off < DRIFT_RATIO * was:
            continue
        bias = sum(errors) / len(errors)
        evidence = (
            f"off by {off:.4g} (bias {bias:+.4g}, {len(errors)} predictions) against {was:.4g} "
            f"in the {DRIFT_WEEKS_BEFORE} weeks before"
        )
        out.append(
            _finding(
                INFO,
                metric,
                "prediction_drift",
                evidence,
                metric=metric,
                label=catalog.KNOWN[metric].label if metric in catalog.KNOWN else None,
                days=days,
                now=round(off, 4),
                before=round(was, 4),
            )
        )
    return out


def _rmse(errors: list[float]) -> float:
    return math.sqrt(sum(e * e for e in errors) / len(errors))


def check(rt, now: datetime | None = None) -> dict[str, Any]:
    """The last whole week: what each task did, and the findings, warnings first."""
    now = now or utc_now()
    start, end = _last_week(rt, now)
    findings = _missed(rt, start, end)
    with rt.engine.connect() as conn:
        tasks, about_tasks = _tasks(conn, start, end)
        findings += about_tasks
        findings += _rules(rt, conn, start, end)
        findings += _waiting(conn, now)
        findings += _drift(conn, end)
    iso = start.isocalendar()
    return {
        "week": f"{iso.year}-W{iso.week:02d}",
        "from": start.isoformat(),
        "to": end.isoformat(),
        "tasks": tasks,
        "findings": sorted(findings, key=lambda f: f["level"] != WARNING),
    }


def weekly(rt, now: datetime | None = None) -> dict[str, Any] | None:
    """Run the audit once per week, from Monday morning on, and keep its outcome in the audit
    log. Returns the outcome when it ran, else ``None``."""
    now = now or utc_now()
    local = now.astimezone(_zone(rt))
    if local.weekday() == 0 and local.time() < READY_AT:
        return None
    target = f"{ACTION}:{_last_week(rt, now)[0].isoformat()}"
    with rt.engine.connect() as conn:
        seen = conn.scalar(
            select(audit_log.c.id)
            .where(audit_log.c.action == ACTION, audit_log.c.target == target)
            .limit(1)
        )
    if seen is not None:
        return None
    found = check(rt, now)
    with rt.engine.begin() as conn:
        keep(conn, target, found, now)
    return found


def keep(conn: Connection, target: str, found: dict[str, Any], now: datetime | None = None) -> None:
    """Keep an outcome in the audit log."""
    conn.execute(
        insert(audit_log).values(
            at=now or utc_now(),
            actor="harness_audit",
            action=ACTION,
            target=target,
            outcome="findings" if found["findings"] else "ok",
            detail=found,
        )
    )


def latest(rt) -> dict[str, Any] | None:
    """The newest outcome kept, or ``None`` before the first one."""
    with rt.engine.connect() as conn:
        return conn.scalar(
            select(audit_log.c.detail)
            .where(audit_log.c.action == ACTION)
            .order_by(audit_log.c.id.desc())
            .limit(1)
        )
