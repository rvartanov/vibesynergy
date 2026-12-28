"""What the last plan review (#61, ``coach_runner.plan_review``) found and still holds.

A review is about the plan as it was. A finding is left out once its session or week changed
after the review read it, its session was skipped, or its day has passed. For a finding about a
week that includes its targets and which sessions stand in it (``week_mark``).

A finding is work for the AI coach, not for the athlete: the review hands it to the replan task
once (``handed``), which corrects a text that is out of date and proposes the rest. A proposal the
athlete turns down marks its findings ``ignored``: the next review leaves them alone and the AI
coach reads it (``for_coach``)."""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Connection, Engine, func, select, update

from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import audit_log, coach_run, plan_session, plan_target, plan_week

TASK = "plan_review"
PROBLEM, LOOK = "problem", "look"
LEVELS = (PROBLEM, LOOK)
COACH_FINDINGS = 4  # what the AI coach gets with the plan: the first ones weigh most
COACH_COMMENT_CHARS = 300
FORM = ("level", "session_id", "monday", "rule", "found", "fix")


def last_run(engine: Engine, task: str = TASK) -> dict[str, Any] | None:
    """The newest review that finished (``task``: this one, or the internal review of the
    whole season, ``query.plan_panel``, which keeps its points in the same form)."""
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(coach_run)
                .where(coach_run.c.job == task, coach_run.c.status == "done")
                .order_by(coach_run.c.id.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
    return {**row, "harness": row["harness"] or {}} if row else None


def _week_mark(conn: Connection, plan_id: str, monday: date) -> str:
    sessions = conn.scalars(
        select(plan_session.c.id)
        .where(
            plan_session.c.plan_id == plan_id,
            plan_session.c.date.between(monday, monday + timedelta(days=6)),
        )
        .order_by(plan_session.c.id)
    ).all()
    t = plan_target.c
    targets = conn.execute(
        select(t.sport, t.time_s, t.distance_m, t.load)
        .join(plan_week, (plan_week.c.plan_id == t.plan_id) & (plan_week.c.n == t.week))
        .where(t.plan_id == plan_id, plan_week.c.monday == monday)
        .order_by(t.sport)
    ).all()
    told = json.dumps([list(sessions), [list(x) for x in targets]], default=str)
    return hashlib.sha256(told.encode()).hexdigest()[:16]


def week_marks(engine: Engine, plan_id: str, mondays: list[str]) -> dict[str, str]:
    """Per week which sessions stand in it and its targets, as one short mark. A session that
    left the week or a target that went leaves no version behind; the mark changes."""
    with engine.connect() as conn:
        return {m: _week_mark(conn, plan_id, date.fromisoformat(m)) for m in mondays}


def open_findings(engine: Engine, today: date, task: str = TASK) -> list[dict[str, Any]]:
    """The findings of the last review that still hold, each with the session's or week's
    date, the session's name, when it was found (``at``) and its ``ref``, which stays the same
    when a later review finds it again. One the athlete turned down has the day of that in
    ``ignored``; one the AI coach got has the day of that in ``handed``."""
    from vibesynergy.query import plan_model

    run = last_run(engine, task)
    found = (run["harness"].get("findings") if run else None) or []
    plan_id = plan_model.current_plan_id(engine) if found else None
    if run is None or plan_id is None or run["harness"].get("plan_id") != plan_id:
        return []
    read = run["harness"]["plan_version"]  # what was written after it, the review did not read
    out = []
    with engine.connect() as conn:
        for index, item in enumerate(found):
            session = None
            if item["session_id"]:
                session = conn.execute(
                    select(plan_session).where(
                        plan_session.c.id == item["session_id"],
                        plan_session.c.plan_id == plan_id,
                        plan_session.c.status == "planned",
                        plan_session.c.date >= today,
                    )
                ).first()
                if session is None or session.version > read:
                    continue
                monday = session.date - timedelta(days=session.date.weekday())
            else:
                monday = date.fromisoformat(item["monday"])
                if monday <= today - timedelta(days=7):
                    continue
            changed = [
                conn.scalar(
                    select(plan_week.c.version).where(
                        plan_week.c.plan_id == plan_id, plan_week.c.monday == monday
                    )
                )
            ]
            if session is None:  # a finding about the week is about its sessions too
                changed.append(
                    conn.scalar(
                        select(func.max(plan_session.c.version)).where(
                            plan_session.c.plan_id == plan_id,
                            plan_session.c.date.between(monday, monday + timedelta(days=6)),
                        )
                    )
                )
                if item.get("week_mark") not in (None, _week_mark(conn, plan_id, monday)):
                    continue
            if max(v or 0 for v in changed) > read:
                continue
            out.append(
                {
                    **item,
                    "date": session.date if session else monday,
                    "name": session.name if session else None,
                    "at": item.get("at") or run["finished_at"].isoformat(),
                    "ref": item.get("ref") or f"{run['id']}-{index}",
                }
            )
    return out


def shown(engine: Engine) -> list[dict[str, Any]]:
    """The findings to read back on the task's card, without what the athlete turned down."""
    from vibesynergy.core.timeutil import user_today

    return [
        {**{k: f[k] for k in ("name", "found", "fix")}, "date": f["date"].isoformat()}
        for f in open_findings(engine, user_today())
        if not f.get("ignored")
    ]


def ignored(engine: Engine, today: date, task: str = TASK) -> list[dict[str, Any]]:
    """What the athlete ignored and still holds, as the next run keeps it."""
    keep = (*FORM, "week_mark", "ignored", "comment", "ref", "at", "handed")
    return [
        {k: f[k] for k in keep if k in f}
        for f in open_findings(engine, today, task)
        if f.get("ignored")
    ]


def same(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether two findings say the same: one place and one rule. Without a rule the words
    are all there is."""
    if any(one[k] != other[k] for k in ("session_id", "monday", "rule")):
        return False
    return bool(one["rule"]) or one["found"] == other["found"]


def for_coach(engine: Engine, today: date) -> list[dict[str, Any]]:
    """The findings as input for the AI coach's next run: what is open first, then what the
    athlete ignored, with his words."""
    found = sorted(open_findings(engine, today), key=lambda f: bool(f.get("ignored")))
    out = []
    for item in found[:COACH_FINDINGS]:
        seen = {k: item[k] for k in ("level", "name", "session_id", "rule", "found", "fix")}
        seen["date"] = item["date"].isoformat()
        if item.get("ignored"):
            seen["ignored_by_athlete"] = True
            seen["athlete_says"] = (item.get("comment") or "")[:COACH_COMMENT_CHARS] or None
        out.append(seen)
    return out


def ignore(engine: Engine, today: date, ref: str, task: str = TASK) -> None:
    """The athlete leaves a finding for what it is. LookupError once it no longer holds."""
    run = last_run(engine, task)
    if run is None or ref not in {f["ref"] for f in open_findings(engine, today, task)}:
        raise LookupError(ref)
    run_id = run["id"]
    with engine.begin() as conn:
        harness = conn.execute(
            select(coach_run.c.harness).where(coach_run.c.id == run_id)
        ).scalar_one()
        findings = [
            {**f, "ignored": today.isoformat()} if (f.get("ref") or f"{run_id}-{n}") == ref else f
            for n, f in enumerate(harness["findings"])
        ]
        conn.execute(
            update(coach_run)
            .where(coach_run.c.id == run_id)
            .values(harness={**harness, "findings": findings})
        )
        conn.execute(
            audit_log.insert().values(
                at=utc_now(), actor="portal", action="plan_review.ignore", target=ref, detail={}
            )
        )
