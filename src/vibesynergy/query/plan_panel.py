"""The internal review of a season plan (``coach_runner.plan_panel``): what the last one said.

Several models judge the same plan apart from each other, each with its own question, and one
brings their findings together. Its outcome is kept on the run (``coach_run.harness``): the
points in the form of the plan review's findings (``plan_review.FORM``), so a point is left out
once its session or week changed, exactly like a finding of that review.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.query import plan_review
from vibesynergy.store.schema import coach_run

TASK = "plan_panel"
JUDGES = ("panel_goal", "panel_safety", "panel_method")
GOOD, LOOK, ADJUST = "good", "look", "adjust"


def verdict(points: list[dict[str, Any]]) -> str:
    """What the points add up to. No vote: one well-founded problem is enough."""
    if any(p["level"] == plan_review.PROBLEM for p in points):
        return ADJUST
    return LOOK if points else GOOD


def newest(engine: Engine) -> dict[str, Any] | None:
    """The newest review, whatever became of it."""
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(coach_run)
                .where(coach_run.c.job == TASK)
                .order_by(coach_run.c.id.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
    return {**row, "harness": row["harness"] or {}} if row else None


def last_started(engine: Engine, plan_id: str) -> datetime | None:
    """When the newest finished review of this plan started."""
    run = plan_review.last_run(engine, TASK)
    if run is None or run["harness"].get("plan_id") != plan_id:
        return None
    return run["started_at"]


def outcome(engine: Engine, today: date) -> dict[str, Any] | None:
    """The last finished review for the page: when, on which plan, the summary, every point
    with whether it still holds, what the judges kept disagreeing on and who did not answer.
    ``changed``: the plan is another one or got a newer version since."""
    from vibesynergy.query import plan_model

    run = plan_review.last_run(engine, TASK)
    if run is None:
        return None
    harness = run["harness"]
    plan_id = plan_model.current_plan_id(engine)
    now = (plan_model.summary(engine, plan_id, counts=False) or {}) if plan_id else {}
    open_ = {f["ref"]: f for f in plan_review.open_findings(engine, today, TASK)}
    points = []
    findings = [f for f in harness.get("findings") or [] if f.get("by")]
    for n, item in enumerate(findings):
        ref = item.get("ref") or f"{run['id']}-{n}"
        held = open_.get(ref)
        points.append(
            {
                **{k: item.get(k) for k in ("level", "session_id", "monday", "found", "fix")},
                "ref": ref,
                "by": item.get("by") or [],
                "name": item.get("name"),
                "date": item.get("date"),
                "open": held is not None and not held.get("ignored"),
            }
        )
    return {
        "at": run["finished_at"].isoformat(),
        "verdict": verdict(findings),
        "summary": harness.get("summary") or "",
        "points": points,
        "differ": harness.get("differ") or [],
        "dropped": harness.get("dropped") or [],
        "judges": harness.get("judges") or [],
        "missing": harness.get("missing") or [],
        "changed": harness.get("plan_id") != plan_id
        or (now.get("current_version") or 0) != harness.get("plan_version"),
    }
