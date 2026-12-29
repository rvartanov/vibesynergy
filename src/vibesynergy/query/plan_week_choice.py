"""The week's "target vs. feasible" line and its choices (#679 P04).

When a week's hours target is not what its sessions can hold (``plan_week_hours``: ``reason``
is ``minima_above_target`` or ``maxima_below_target``), the plan page says so once, with a
small choice. This module gives the week view the fields it needs (``annotate``) and carries
out the two choices that change data here:

- ``target``: the target moves to the nearest limit of the feasible range (the week's hours
  per sport scale together), as one plan revision the athlete can undo and comment on;
- ``keep``: "leave it", remembered for that week as long as target and range stay as they
  are, so the line does not nag (``plan_hours_kept`` in the portal preferences).

The third choice, the change that fits (a day added, shorter sessions), goes to the AI coach
in the chat; the code only reports and applies what the athlete picked.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select

from vibesynergy.query import plan_model, plan_revision, plan_week_hours
from vibesynergy.store.schema import plan_target, plan_week

CHOICES = ("target", "keep")
# Weeks of these kinds stay as the plan has them: a race week holds its race.
SKIPPED_KINDS = ("race",)


def signature(detail: dict[str, Any]) -> str:
    """What "leave it" was said about: the target and the feasible range."""
    parts = (detail.get("target_min"), detail.get("feasible_min"), detail.get("feasible_max"))
    return "|".join("" if p is None else f"{p:g}" for p in parts)


def goal(detail: dict[str, Any]) -> float | None:
    """The target (minutes) a "change the target" choice sets: the nearest limit of the
    feasible range; None when the week has no reason to move it."""
    reason = detail.get("reason")
    if reason == plan_week_hours.MINIMA_ABOVE_TARGET:
        return detail.get("feasible_min")
    if reason == plan_week_hours.MAXIMA_BELOW_TARGET:
        return detail.get("feasible_max")
    return None


def scaled(hours: dict[str, float], minutes: float) -> dict[str, float]:
    """The hours per sport scaled so that together they are ``minutes``."""
    total = sum(hours.values())
    if total <= 0:
        raise ValueError("the week has no hours per sport to change")
    factor = minutes / 60 / total
    return {sport: round(value * factor, 2) for sport, value in hours.items()}


def _hours_by_monday(engine: Any, plan_id: str) -> dict[str, dict[str, float]]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_week.c.monday, plan_week.c.hours).where(plan_week.c.plan_id == plan_id)
        ).all()
    return {m.isoformat(): dict(h) for m, h in rows if isinstance(h, dict) and h}


def _scaled_targets(engine: Any, plan_id: str, monday: date, factor: float) -> list[dict[str, Any]]:
    """The week's time targets per sport, scaled with its hours: the goals the calendar
    shows. A target without a time stays as it is."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_target)
            .join(
                plan_week,
                (plan_week.c.plan_id == plan_target.c.plan_id)
                & (plan_week.c.n == plan_target.c.week),
            )
            .where(plan_target.c.plan_id == plan_id, plan_week.c.monday == monday)
        ).mappings()
        return [
            {
                **{k: r[k] for k in plan_model.TARGET_FIELDS},
                "monday": monday,
                "sport": r["sport"],
                "time_s": round(r["time_s"] * factor) or None,
            }
            for r in rows
            if r["time_s"]
        ]


def annotate(
    engine: Any, data_dir: Any, weeks: list[dict[str, Any]], kept: dict[str, str] | None = None
) -> None:
    """Add ``hours_detail`` to each plan week (the overview's rows, by ``start``) whose target
    and feasible range differ and that is not past or a race week: the five fields, the
    reason, ``kept`` (the athlete said leave it) and ``target_to`` (minutes the target would
    move to, None when the week has no hours per sport to scale)."""
    plan_id = plan_model.current_plan_id(engine)
    if not plan_id:
        return
    details = plan_model.hours_details(engine, data_dir, plan_id)
    by_monday = _hours_by_monday(engine, plan_id)
    kept = kept or {}
    for week in weeks:
        start = str(week.get("start"))
        detail = details.get(start)
        if not detail or not detail.get("reason"):
            continue
        if week.get("when") == "past" or week.get("kind") in SKIPPED_KINDS:
            continue
        move = goal(detail)
        week["hours_detail"] = {
            **detail,
            "kept": kept.get(start) == signature(detail),
            "target_to": move if by_monday.get(start) else None,
        }


def choose(
    engine: Any,
    data_dir: Any,
    *,
    monday: date,
    choice: str,
    today: date,
    horizon_end: date,
    language: str = "nl",
) -> dict[str, Any]:
    """Carry out ``choice`` for the week starting ``monday``. ``keep`` returns the signature
    to remember; ``target`` applies one revision and returns its id (``revision``)."""
    if choice not in CHOICES:
        raise ValueError(f"choice is one of {', '.join(CHOICES)}")
    plan_id = plan_model.current_plan_id(engine)
    if not plan_id:
        raise ValueError("There is no plan yet.")
    read_at = plan_model.version_now(engine, plan_id)
    detail = plan_model.hours_details(engine, data_dir, plan_id).get(monday.isoformat())
    if not detail or not detail.get("reason"):
        raise ValueError("the target and the feasible hours of this week agree")
    if choice == "keep":
        return {"monday": monday.isoformat(), "kept": signature(detail)}
    move = goal(detail)
    hours = _hours_by_monday(engine, plan_id).get(monday.isoformat())
    if move is None or not hours:
        raise ValueError("the week has no hours per sport to change")
    new = scaled(hours, move)
    lower = move < (detail.get("target_min") or 0)
    hours_text = f"{move / 60:.1f}"
    if language == "en":
        reason = (
            f"Hours target of the week lowered to {hours_text} h, what the week can hold."
            if lower
            else f"Hours target of the week raised to {hours_text} h, the least its sessions take."
        )
    else:
        reason = (
            f"Urendoel van de week omlaag naar {hours_text} u, wat de week kan houden."
            if lower
            else f"Urendoel van de week omhoog naar {hours_text} u, wat de sessies minstens vragen."
        )
    done = plan_revision.apply(
        engine,
        reason=reason,
        author="athlete",
        cause={"kind": "week_hours", "text": "hours target and feasible hours differ"},
        today=today,
        horizon_end=horizon_end,
        weeks=[{"monday": monday, "hours": new}],
        targets=_scaled_targets(engine, plan_id, monday, move / 60 / sum(hours.values())),
        language=language,
        read_at=read_at,
    )
    return {"monday": monday.isoformat(), "revision": done["revision"], "target_min": move}
