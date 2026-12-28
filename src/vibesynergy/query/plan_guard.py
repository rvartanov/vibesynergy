"""The check before a plan is stored (docs/design/plan-templates.md, "Check and store").

Every revision passes here (``plan_revision.apply`` and ``amend``), whoever made it: the
builder, a ready-made plan, a proposal, a concept or the AI coach. It looks for what a change
breaks without anyone meaning to:

- **a half group**: a part of a combined workout gone while the other parts stay as they were;
- **a lost stimulus**: a session whose name and template promise blocks its steps do not have.

It guards the work of the app, not the athlete: only what this change breaks counts, never
what was there before. A limit applies at once, so its changes pass. A smaller group on
purpose is possible: then the change holds the parts that stay as well.
Whether the plan still holds what the goal asks is ``plan_goal``.
"""

from __future__ import annotations

from typing import Any

from vibesynergy.query import multisport

GROUP = "group"
STIMULUS = "stimulus"
PLANNED = "planned"


class Broken(ValueError):
    """The change would leave a part of the plan broken: nothing is stored."""

    code = "plan_broken"

    def __init__(self, found: list[dict[str, Any]]) -> None:
        self.faults = found
        said = "; ".join(f["text"] for f in found[:3])
        super().__init__(f"nothing stored, the plan stays as it was: {said}")


def _leaves(steps: list[dict[str, Any]], times: int = 1) -> list[tuple[dict[str, Any], int]]:
    out: list[tuple[dict[str, Any], int]] = []
    for step in steps:
        if step.get("kind") == "repeat":
            out += _leaves(step.get("steps") or [], times * int(step.get("times") or 1))
        else:
            out.append((step, times))
    return out


def _count(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) and value > 0 else 0.0


def promised(params: dict[str, Any]) -> tuple[int, str, float] | None:
    """The blocks a template's parameters name: how many, and the length of one as the step
    field and its value. None when they name none."""
    reps = int(_count(params.get("reps")))
    if reps and (minutes := _count(params.get("work_min"))):
        return reps, "duration_s", minutes * 60
    if reps and (metres := _count(params.get("metres"))):
        return reps, "distance_m", metres
    if block := _count(params.get("block_minutes")):
        return 1, "duration_s", block * 60
    return None


def lost_stimulus(session: dict[str, Any]) -> str | None:
    """What a stored session promises and its steps lack, in words, or None. A swim fitted to
    a pool of another length has its own metres and is not compared."""
    workout = session.get("workout") or {}
    stamp = workout.get("template")
    steps = workout.get("steps") or []
    if not isinstance(stamp, dict) or not steps or stamp.get("pool_m"):
        return None
    asked = promised(stamp.get("params") or {})
    if asked is None:
        return None
    reps, field, size = asked
    made = sum(
        times
        for step, times in _leaves(steps)
        if step.get("kind") == "work" and abs(_count(step.get(field)) - size) < 1
    )
    if made >= reps:
        return None
    unit = f"{size / 60:g} min" if field == "duration_s" else f"{size:g} m"
    return f"{made} of {reps} blocks of {unit}"


def _groups(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[int, str]]:
    """Per day and group of a combined workout its parts: order and session id."""
    out: dict[tuple[str, str], dict[int, str]] = {}
    for row in rows:
        part = multisport.slot_part(row.get("slot"))
        if part is not None and row.get("status", PLANNED) == PLANNED:
            out.setdefault((str(row["date"])[:10], part[0]), {})[part[1]] = str(row["id"])
    return out


def half_groups(
    before: list[dict[str, Any]], after: list[dict[str, Any]], touched: set[str]
) -> list[dict[str, Any]]:
    """The combined workouts that lose a part while every part left is untouched, and new
    ones with a hole in their order. ``touched``: the ids of the sessions that change."""
    old, new = _groups(before), _groups(after)
    out = []
    for (day, group), parts in sorted(new.items()):
        had = old.get((day, group), {})
        lost = sorted(set(had) - set(parts))
        whole = sorted(parts) == list(range(1, len(parts) + 1))
        halved = bool(lost) and len(had) > 1 and not touched & set(parts.values())
        hole = not whole and bool(touched & set(parts.values()))
        if halved or hole:
            out.append(
                {
                    "kind": GROUP,
                    "date": day,
                    "sessions": sorted(parts.values()),
                    "text": f"the combined workout on {day} would lose a part"
                    + ("; to make it smaller, change the parts that stay too" if halved else ""),
                }
            )
    return out


def _after(rows: list[dict[str, Any]], changes: dict[str, Any]) -> list[dict[str, Any]]:
    by_id = {str(r["id"]): r for r in rows}
    for item in changes.get("sessions") or []:
        ident = str(item["id"])
        if item["after"] is None:
            by_id.pop(ident, None)
        else:
            by_id[ident] = {**item["after"], "id": ident}
    return list(by_id.values())


def _by_limit(cause: dict[str, Any] | None) -> bool:
    cause = cause or {}
    return "limit" in (cause.get("kinds") or [cause.get("kind")])


def faults(
    rows: list[dict[str, Any]], changes: dict[str, Any], cause: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """What ``changes`` break in the plan whose sessions are ``rows``."""
    if _by_limit(cause):
        return []
    items = changes.get("sessions") or []
    touched = {str(item["id"]) for item in items}
    # Parts left out for want of equipment are the athlete's own choice.
    from vibesynergy.query import plan_revision

    left_out = {
        str(item["id"])
        for item in items
        if ((item["after"] or {}).get("workout") or {}).get(plan_revision.LEFT_OUT)
    }
    before = [r for r in rows if str(r["id"]) not in left_out]
    out = half_groups(before, _after(before, changes), touched)
    for item in items:
        after, was = item["after"], item["before"]
        if after is None or after.get("status", PLANNED) != PLANNED:
            continue
        lacks = lost_stimulus(after)
        if lacks and not (was and lost_stimulus(was)):
            out.append(
                {
                    "kind": STIMULUS,
                    "date": str(after["date"])[:10],
                    "sessions": [str(item["id"])],
                    "text": f"{after['name']} on {str(after['date'])[:10]} has {lacks}",
                }
            )
    return out


def refuse(
    conn: Any, plan_id: str, changes: dict[str, Any], cause: dict[str, Any] | None = None
) -> None:
    """Raise ``Broken`` when ``changes`` would break the stored plan."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_session

    s = plan_session.c
    days = {
        str(state["date"])[:10]
        for item in changes.get("sessions") or []
        for state in (item["before"], item["after"])
        if state
    }
    if not days:
        return
    rows = [
        dict(r)
        for r in conn.execute(
            select(s.id, s.date, s.slot, s.status).where(s.plan_id == plan_id)
        ).mappings()
        if r["date"].isoformat() in days
    ]
    found = faults(rows, changes, cause)
    if found:
        raise Broken(found)
