"""What the last plan review (#61, ``coach_runner.plan_review``) found and still holds.

A review is about the plan as it was. A finding is left out once its session or week changed
after the review, its session was skipped, or its day has passed."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.store.schema import coach_run, plan_session, plan_version, plan_week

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
    date and the session's name."""
    from vibesynergy.query import plan_model

    run = last_run(engine)
    found = (run["harness"].get("findings") if run else None) or []
    plan_id = plan_model.current_plan_id(engine) if found else None
    if run is None or plan_id is None:
        return []
    out = []
    with engine.connect() as conn:
        # The versions written after the review started: what they touched is no longer
        # what the review read.
        seen = conn.scalar(
            select(plan_version.c.n)
            .where(
                plan_version.c.plan_id == plan_id, plan_version.c.created_at <= run["started_at"]
            )
            .order_by(plan_version.c.n.desc())
            .limit(1)
        )
        for item in found:
            if item["session_id"]:
                row = conn.execute(
                    select(plan_session).where(
                        plan_session.c.id == item["session_id"],
                        plan_session.c.plan_id == plan_id,
                        plan_session.c.status == "planned",
                        plan_session.c.date >= today,
                    )
                ).first()
                name, day = (row.name, row.date) if row else (None, None)
            else:
                row = conn.execute(
                    select(plan_week).where(
                        plan_week.c.plan_id == plan_id,
                        plan_week.c.monday == date.fromisoformat(item["monday"]),
                        plan_week.c.monday > today - timedelta(days=7),
                    )
                ).first()
                name, day = None, row.monday if row else None
            if row is None or row.version > (seen or 0):
                continue
            out.append({**item, "date": day, "name": name})
    return out
