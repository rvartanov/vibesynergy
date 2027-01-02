"""What the AI coach changed in the plan with a reason, kept when the season is built again.

The AI coach fine-tunes a plan revision (``vibesynergy_revision_tune``). Each such call records
which sessions, weeks and targets it changed and what the builder had there (``record``, in the
revision's ``tuning``). A later rebuild (``plan_builder.merge``) asks ``keep``: a change whose
place in the season is still the same stays, with its reason. One whose place changed (another
phase or kind of week, a training the season no longer has there) follows the new season and
is named, so it never goes silently. What the athlete asked for himself is an agreement and
stays anyway (``plan_builder.agreements``).
"""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

HOURS_ROOM = 0.25  # hours a week may differ from what the coach saw and still be the same week
SEASON_FIELDS = ("phase", "kind", "hours")


def _session(state: dict[str, Any] | None) -> dict[str, Any] | None:
    """What identifies a session's content: its day, sport and template, or its own text."""
    if state is None or state.get("status") != "planned":
        return None
    from vibesynergy.query import strength_fill

    template = (state.get("workout") or {}).get("template")
    day = state["date"]
    out = {"date": day.isoformat() if isinstance(day, date) else day, "sport": state.get("sport")}
    if isinstance(template, dict):
        return {**out, "template": template.get("id"), "params": template.get("params") or {}}
    text = f"{state.get('name')}\n{strength_fill.unfilled(state)}"
    return {**out, "text": hashlib.sha256(text.encode()).hexdigest()[:16]}


def record(changes: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """The compact record of the coach's own ``changes`` (``plan_revision._diff``)."""
    weeks = []
    for item in changes.get("weeks") or []:
        was, now = (
            {k: (item[side] or {}).get(k) for k in SEASON_FIELDS} for side in ("before", "after")
        )
        if was != now:  # a note alone is never rebuilt
            weeks.append({"monday": item["monday"], "was": was, "now": now})
    return {
        "sessions": [
            {"id": i["id"], "was": _session(i["before"]), "now": _session(i["after"])}
            for i in changes.get("sessions") or []
        ],
        "weeks": weeks,
        "targets": [
            {
                "monday": i["monday"],
                "sport": i["sport"],
                "was": i["before"],
                "now": i["after"],
            }
            for i in changes.get("targets") or []
        ],
    }


def _latest(engine: Engine, plan_id: str) -> dict[tuple[str, ...], dict[str, Any]]:
    """Per session, week and target the coach's newest change, with what the builder had
    there before the coach's first of an unbroken row of changes."""
    from vibesynergy.query.plan_revision import APPLIED
    from vibesynergy.store.schema import plan_revision

    with engine.connect() as conn:
        rows = conn.execute(
            select(
                plan_revision.c.tuning,
                plan_revision.c.cause,
                plan_revision.c.version,
                plan_revision.c.reason,
            ).where(plan_revision.c.plan_id == plan_id, plan_revision.c.status == APPLIED)
        ).all()
        entries = [t for r in rows for t in r.tuning or [] if t.get("own")]
        entries += [  # the revision itself was the coach's
            {"version": r.version, "reason": r.reason, "own": r.cause["own"]}
            for r in rows
            if (r.cause or {}).get("own")
        ]
        entries.sort(key=lambda t: t["version"])
    out: dict[tuple[str, ...], dict[str, Any]] = {}
    for entry in entries:
        for kind, items in entry["own"].items():
            for item in items:
                key = (kind, item.get("id") or item["monday"], item.get("sport") or "")
                before = out.get(key)
                was = before["was"] if before and before["now"] == item["was"] else item["was"]
                more = {"reason": entry["reason"], "version": entry["version"]}
                out[key] = {**item, "was": was, **more}
    return out


def strength_goals(engine: Engine, plan_id: str) -> set[int]:
    """The plan versions in which the coach's fine-tuning of a revision set a strength goal."""
    return {
        found["version"]
        for (kind, _, sport), found in _latest(engine, plan_id).items()
        if kind == "targets" and sport == "strength" and found["now"]
    }


def strength_notes(lost: dict[date, str]) -> list[dict[str, Any]]:
    """The preview's lines about the coach's strength goals that go, by Monday: strength is
    switched off (``off``), or the week would be longer than the athlete's hours (``hours``)."""
    from vibesynergy.query import plan_texts

    return [
        plan_texts.with_text(
            {
                "kind": "coach_strength",
                "why": why,
                "days": [d.isoformat() for d, found in sorted(lost.items()) if found == why],
            }
        )
        for why in sorted({*lost.values()})
    ]


def _same_place(was: dict[str, Any] | None, built: dict[str, Any] | None) -> bool:
    """Whether the season still has the same kind of session (or still none) there."""
    if was is None or built is None:
        return was is built
    return (was["date"], was["sport"]) == (built["date"], built["sport"]) and (
        was.get("template") == built.get("template") or "text" in was
    )


def _hours(value: Any) -> float:
    return sum(float(v or 0) for v in (value or {}).values())


def keep(
    engine: Engine,
    plan_id: str,
    out: dict[str, list[dict[str, Any]]],
    current: list[dict[str, Any]],
    weeks: dict[date, dict[str, Any]],
    *,
    held: set[str],
    lost: set[date] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]], list[dict[str, Any]]]:
    """``out`` (the revision's weeks, targets and sessions of a rebuild) without what would
    undo the coach's changes that still apply; those, for the revision's ``kept``; and the
    ones that go because the season changed there. ``current`` and ``weeks``: the stored
    sessions and weeks; ``held``: the sessions that stay for another reason; ``lost``: the
    weeks whose strength goal no longer fits, so that goal does not stay."""
    from vibesynergy.store.schema import plan_target

    lost = lost or set()
    mine = _latest(engine, plan_id)
    if not mine:
        return out, [], []
    new_weeks = {w["monday"]: w for w in out["weeks"]}
    kept: list[dict[str, Any]] = []
    gone: list[dict[str, Any]] = []

    still: set[date] = set()
    for monday, week in new_weeks.items():
        found = mine.get(("weeks", monday.isoformat(), ""))
        old = weeks.get(monday)
        if found is None or old is None or {k: old[k] for k in SEASON_FIELDS} != found["now"]:
            continue
        was = found["was"]
        # The coach's hours of this week have the strength in them that no longer fits.
        unfit = monday in lost and "strength" in (found["now"]["hours"] or {})
        entry = {"week": old["n"], "monday": monday.isoformat(), "why": "coach"}
        entry["reason"] = found["reason"]
        if (
            not unfit
            and was["phase"] == week["phase"]
            and was["kind"] == week["kind"]
            and abs(_hours(was["hours"]) - _hours(week["hours"])) <= HOURS_ROOM
        ):
            still.add(monday)
            kept.append(entry)
        else:
            gone.append(entry)

    def settled(monday: date) -> bool:
        """The week keeps its phase and kind (the coach's own, when the coach's week stays), so
        the coach's reason still fits it."""
        if monday in still:
            return True
        new, old = new_weeks.get(monday), weeks.get(monday)
        return new is None or old is None or all(new[k] == old[k] for k in ("phase", "kind"))

    rows = {r["id"]: r for r in current}
    stay: set[str] = set()
    for item in out["sessions"]:
        ident = item["id"]
        found = mine.get(("sessions", ident, ""))
        if found is None or ident in held or item.get("left_out"):
            continue
        row = rows.get(ident)
        if _session(row) != found["now"]:
            continue  # changed again since
        built = None
        if not item.get("remove"):
            stamp = item.get("template") or {}
            built = {
                "date": item["date"].isoformat(),
                "sport": item["sport"],
                "template": stamp.get("id"),
                "params": stamp.get("params") or {},
            }
        if built is not None and built == found["now"]:
            continue  # the season has it that way itself now
        day = row["date"] if row is not None else item["date"]
        entry = {"session": ident, "date": day.isoformat(), "why": "coach"}
        entry["reason"] = found["reason"]
        if _same_place(found["was"], built) and settled(day - timedelta(days=day.weekday())):
            stay.add(ident)
            kept.append(entry)
        else:
            gone.append(entry)
    with engine.connect() as conn:
        stored = {
            (r.week, r.sport): r
            for r in conn.execute(select(plan_target).where(plan_target.c.plan_id == plan_id))
        }
    targets = []
    for goal in out["targets"]:
        monday = goal["monday"]
        if goal["sport"] == "strength" and monday in lost:
            targets.append(goal)
            continue
        found = mine.get(("targets", monday.isoformat(), goal["sport"]))
        if monday in still:
            continue  # the coach's week keeps its goals
        if found is not None and monday in weeks:
            row = stored.get((weeks[monday]["n"], goal["sport"]))
            now = {k: getattr(row, k) for k in found["now"] or {}} if row is not None else None
            close = (
                abs(((found["was"] or {}).get("time_s") or 0) - (goal["time_s"] or 0))
                <= HOURS_ROOM * 3600
            )
            if now == found["now"] and close and settled(monday):
                continue
        targets.append(goal)
    return (
        {
            "weeks": [w for w in out["weeks"] if w["monday"] not in still],
            "targets": targets,
            "sessions": [s for s in out["sessions"] if s["id"] not in stay],
        },
        kept,
        gone,
    )


def gone_note(gone: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The revision's line about the coach's changes that no longer fit the season."""
    if not gone:
        return None
    from vibesynergy.query import plan_texts

    days = sorted({g.get("date") or g["monday"] for g in gone})
    reasons = list(dict.fromkeys(g["reason"] for g in gone))
    return plan_texts.with_text(
        {"kind": "coach_gone", "n": len(gone), "days": days, "reasons": reasons[:3]}
    )
