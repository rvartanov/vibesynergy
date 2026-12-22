"""What the last plan review (#61, ``coach_runner.plan_review``) found and still holds.

A review is about the plan as it was. A finding is left out once its session or week changed
after the review read it, its session was skipped, or its day has passed."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, func, select

from vibesynergy.store.schema import coach_run, plan_session, plan_week

TASK = "plan_review"
PROBLEM, LOOK = "problem", "look"
LEVELS = (PROBLEM, LOOK)


def last_run(engine: Engine) -> dict[str, Any] | None:
    """The newest review that finished."""
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(coach_run)
                .where(coach_run.c.job == TASK, coach_run.c.status == "done")
                .order_by(coach_run.c.id.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
    return {**row, "harness": row["harness"] or {}} if row else None


def open_findings(engine: Engine, today: date) -> list[dict[str, Any]]:
    """The findings of the last review that still hold, each with the session's or week's
    date, the session's name and when it was found (``at``)."""
    from vibesynergy.query import plan_model

    run = last_run(engine)
    found = (run["harness"].get("findings") if run else None) or []
    plan_id = plan_model.current_plan_id(engine) if found else None
    if run is None or plan_id is None or run["harness"].get("plan_id") != plan_id:
        return []
    read = run["harness"]["plan_version"]  # what was written after it, the review did not read
    out = []
    with engine.connect() as conn:
        for item in found:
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
            if max(v or 0 for v in changed) > read:
                continue
            out.append(
                {
                    **item,
                    "date": session.date if session else monday,
                    "name": session.name if session else None,
                    "at": run["finished_at"].isoformat(),
                }
            )
    return out
