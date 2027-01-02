"""What the goals of a plan week hold: the one answer for every total of a week (#1239).

The week calculation shares the week's hours out over the endurance sports and takes strength
out of them: the running goal of such a week has the strength sessions in it. A plan from a
template, and a week whose goals were set by hand, name strength apart. So the time a sport
itself is planned at is its goal without the strength that is ``within`` it, and a total that
adds the strength sessions to that counts them once.

A goal can also be left over from an earlier plan: a builder wrote it, and the week has neither
hours nor a session of that sport any more. Such a goal counts nowhere, and neither does a strength
goal once the plan has no strength. Any other goal that somebody set counts, also without a session.

The strength within a goal is what was planned when the goal was written. A workout moved, skipped
or made shorter by hand afterwards changes the strength of a week, and not the time of its run.

Nothing is stored here: the hours, the goals, the sessions and the revision that wrote them say
it, so a plan that was stored before is read the same way.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, Text, select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import plan_week_hours
from vibesynergy.query.plan import family, plan_core_family
from vibesynergy.store.schema import plan_revision, plan_session, plan_version

STRENGTH = "strength"
WITHIN = "within_s"  # on a goal: the seconds of strength that are part of its time

Key = tuple[date, str]  # the Monday of the week and the sport as stored


def own_s(goal: dict[str, Any]) -> float | None:
    """The time a sport itself is planned at: its goal without the strength within it."""
    time_s = goal.get("time_s")
    return None if time_s is None else max(0.0, time_s - (goal.get(WITHIN) or 0.0))


def within(goal: dict[str, Any]) -> dict[str, float]:
    """The ``within_s`` of a goal to hand on with it; nothing when no strength is within it."""
    seconds = goal.get(WITHIN)
    return {WITHIN: round(seconds, 1)} if seconds else {}


def total_s(goals: list[dict[str, Any]]) -> float:
    """The time of a week's goals together, strength once: within the others, or as a goal of
    its own."""
    apart = any(g.get("family") == STRENGTH and g.get("time_s") for g in goals)
    return float(sum((own_s(g) if apart else g.get("time_s")) or 0 for g in goals))


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def by_hand(conn: Any, plan_id: str, versions: set[int]) -> set[int]:
    """The plan versions that set a goal as it is written there, by a person or an AI coach:
    no builder worked the strength into it."""
    if not versions:
        return set()
    found = conn.execute(
        select(plan_version.c.n, plan_version.c.summary).where(
            plan_version.c.plan_id == plan_id, plan_version.c.n.in_(versions)
        )
    ).all()
    out = {r.n for r in found if {"week", "target"} & set(r.summary or {})}
    causes = conn.execute(
        select(plan_revision.c.version, plan_revision.c.cause).where(
            plan_revision.c.plan_id == plan_id, plan_revision.c.version.in_(versions)
        )
    ).all()
    return out | {r.version for r in causes if (r.cause or {}).get("own")}


def _endurance_only(conn: Any, plan_id: str) -> dict[str, str]:
    """Per week (Monday) what its hours cover, when a revision of the plan ever had them cover
    the endurance sports only; empty when none did."""
    from vibesynergy.query import plan_revision as revisions

    said = select(plan_revision.c.id).where(
        plan_revision.c.plan_id == plan_id,
        plan_revision.c.changes.cast(Text).like(f'%"{plan_week_hours.COVERS_ENDURANCE}"%'),
    )
    if conn.execute(said.limit(1)).first() is None:
        return {}
    found = revisions._recorded_details(conn, plan_id)  # pyright: ignore[reportPrivateUsage]
    return {monday: detail.get("covers") or "" for monday, detail in found.items()}


def _sport(row: dict[str, Any]) -> str:
    """A core session has strength's type on the watch, and is no strength here."""
    return "core" if plan_core_family(row.get("slot")) else family(row["sport"]) or row["sport"]


def _built(row: dict[str, Any]) -> bool:
    """A strength session the week calculation took out of the week's hours: made by a builder,
    and no fixed moment that comes on top of them."""
    stamp = (row.get("workout") or {}).get("template") or {}
    return bool(stamp) and stamp.get("counts") is not False


HAND = ("session", "move", "skip", "put_back")  # a change of one session, in a version's summary


Edit = tuple[int, str, Any]  # the version, which of ``HAND``, and what it was set to


def _touched(
    conn: Any, plan_id: str, since: int
) -> tuple[dict[str, list[Edit]], dict[str, dict[str, Any]]]:
    """Per strength session changed by hand after version ``since`` all its changes by hand, in
    order; and those sessions as they are stored now, whatever their status."""
    rows = conn.execute(
        select(plan_version.c.n, plan_version.c.summary)
        .where(plan_version.c.plan_id == plan_id)
        .order_by(plan_version.c.n)
    ).all()
    edits: dict[str, list[Edit]] = defaultdict(list)
    for r in rows:
        for key in HAND:
            found = (r.summary or {}).get(key)
            if found:
                ident, made = found if isinstance(found, list) else (found, r.summary.get("as"))
                edits[str(ident)].append((r.n, key, made))
    edits = {ident: found for ident, found in edits.items() if found[-1][0] > since}
    if not edits:
        return {}, {}
    known = conn.execute(
        select(
            plan_session.c.id,
            plan_session.c.sport,
            plan_session.c.slot,
            plan_session.c.date,
            plan_session.c.duration_s,
            plan_session.c.workout,
        ).where(plan_session.c.plan_id == plan_id, plan_session.c.id.in_(edits))
    ).mappings()
    now = {r["id"]: dict(r) for r in known if _sport(dict(r)) == STRENGTH}
    return {ident: found for ident, found in edits.items() if ident in now}, now


def _replayed(
    state: dict[str, Any], edits: list[Edit], after: list[Edit], now: dict[str, Any]
) -> dict[str, Any]:
    """``state`` of a session with ``edits`` by hand over it; ``after``: the changes by hand that
    followed. An older version does not say what a session was set to: then it is as it is
    now, unless it was changed again."""
    out = dict(state)
    for n, (_, key, made) in enumerate(edits):
        if key == "move":
            out["date"] = made
        elif key == "session" and made:
            out |= {k: made[k] for k in ("date", "duration_s")}
            out |= {"status": "planned", "workout": {"template": made.get("template")}}
        elif key == "session":
            rest = {k for _, k, _ in (*edits[n + 1 :], *after)}
            out["status"] = "planned"
            if "session" not in rest:
                out |= {k: now[k] for k in ("duration_s", "workout")}
                if "move" not in rest:
                    out["date"] = now["date"].isoformat()
        else:
            out["status"] = "skipped" if key == "skip" else "planned"
    return out


# The revision's version, the version that last changed the session in it, and the session.
Planned = tuple[int, int, dict[str, Any] | None]


def _as_planned(
    conn: Any, plan_id: str, touched: dict[str, list[Edit]]
) -> dict[str, list[Planned]]:
    """Per session what the applied revisions made of it, the newest first. The AI coach's
    fine-tuning goes into the revision itself, in a version of its own."""
    from vibesynergy.query.plan_revision import APPLIED

    out: dict[str, list[Planned]] = defaultdict(list)
    if not touched:
        return out
    rows = conn.execute(
        select(plan_revision.c.version, plan_revision.c.changes, plan_revision.c.tuning)
        .where(plan_revision.c.plan_id == plan_id, plan_revision.c.status == APPLIED)
        .order_by(plan_revision.c.version.desc())
    ).all()
    for r in rows:
        tuned: dict[str, int] = {}
        for entry in r.tuning or []:
            for item in (entry.get("own") or entry.get("wrote") or {}).get("sessions") or []:
                tuned[item["id"]] = max(tuned.get(item["id"], 0), entry["version"])
        for item in (r.changes or {}).get("sessions") or []:
            if item["id"] in touched and r.version is not None:
                last = max(r.version, tuned.get(item["id"], 0))
                out[item["id"]].append((r.version, last, item["after"]))
    return out


def _inside(
    conn: Any, plan_id: str | None, sessions: list[dict[str, Any]], written: dict[date, int | None]
) -> dict[date, float]:
    """The seconds of strength in the hours of each week of ``written``, as they were planned
    when its goals were written (that version; None: they are new, so as it is now)."""
    now = [s for s in sessions if _sport(s) == STRENGTH and _built(s)]
    since = [n for n in written.values() if n is not None]
    touched, stored = _touched(conn, plan_id, min(since)) if plan_id and since else ({}, {})
    planned = _as_planned(conn, plan_id, touched) if plan_id else {}
    out: dict[date, float] = defaultdict(float)
    for monday, version in written.items():
        rows = {str(s.get("id") or n): s for n, s in enumerate(now)}
        for ident, edits in touched.items():
            later = [e for e in edits if version is not None and e[0] > version]
            until = later[0][0] if later else 0
            found = (p[1:] for p in planned.get(ident, ()) if p[0] < until)
            last, was = next(found, (0, None))
            if was is not None and _built(was):
                between = [e for e in edits if last < e[0] < until]
                made = _replayed(was, between, later, stored[ident])
                rows.pop(ident, None)
                if _built(made):
                    rows[ident] = {**made, "date": date.fromisoformat(made["date"])}
        for s in rows.values():
            if _monday(s["date"]) == monday and s.get("status", "planned") == "planned":
                out[monday] += s["duration_s"] or 0
    return {monday: seconds for monday, seconds in out.items() if seconds}


def _share(goals: dict[str, float], own: dict[str, float], inside: float) -> dict[str, float]:
    """``inside`` seconds of strength over the sports of the week: first the room each goal has
    beside the sport's own sessions, then in proportion to what is left of the goals."""
    out = dict.fromkeys(goals, 0.0)
    for room in (
        {k: max(0.0, v - own.get(k, 0.0)) for k, v in goals.items()},
        goals,
    ):
        free = {k: max(0.0, min(room[k], goals[k] - out[k])) for k in goals}
        left, space = inside - sum(out.values()), sum(free.values())
        if left <= 0 or space <= 0:
            continue
        part = min(1.0, left / space)
        for k in goals:
            out[k] += free[k] * part
    return out


def read(
    engine: Engine,
    plan_id: str | None,
    weeks: list[dict[str, Any]],
    goals: dict[Key, dict[str, Any]],
    *,
    sessions: list[dict[str, Any]] | None = None,
    covers: dict[str, str] | None = None,
) -> dict[Key, dict[str, Any]]:
    """``goals`` (the stored targets by Monday and sport) without those left over, each with the
    strength ``within`` it. ``weeks``: the stored weeks (``monday``, ``hours``). For a plan that
    is not stored yet ``sessions`` are all its planned sessions from this week on, and
    ``covers`` per Monday what its new hours cover."""
    hours = {w["monday"]: w.get("hours") or {} for w in weeks}
    bare = {m for m, found in hours.items() if found and STRENGTH not in found}
    asked = [k for k in goals if k[0] in hours and hours[k[0]] and k[1] not in hours[k[0]]]
    if (not plan_id and sessions is None) or not (bare or asked):
        return goals
    this = _monday(utc_now().date())
    with engine.connect() as conn:
        if sessions is None:
            sessions = [
                dict(r)
                for r in conn.execute(
                    select(
                        plan_session.c.id,
                        plan_session.c.date,
                        plan_session.c.sport,
                        plan_session.c.slot,
                        plan_session.c.duration_s,
                        plan_session.c.workout,
                    ).where(
                        plan_session.c.plan_id == plan_id,
                        plan_session.c.status == "planned",
                        plan_session.c.date >= min(this, *hours),
                    )
                ).mappings()
            ]
        took: dict[date, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        going_on = False  # whether the plan still has strength from this week on
        for s in sessions:
            sport, monday = _sport(s), _monday(s["date"])
            took[monday][sport] += s["duration_s"] or 0
            going_on = going_on or (sport == STRENGTH and monday >= this)
        concerned = {k for k in goals if k in asked or k[0] in bare}
        versions = {v for k in concerned if (v := goals[k].get("version")) is not None}
        hand = by_hand(conn, plan_id, versions) if plan_id else set()
        written: dict[date, int | None] = dict.fromkeys(bare)
        for monday, sport in concerned:
            version = goals[monday, sport].get("version")
            if monday in bare and version is not None and version not in hand:
                written[monday] = max(version, written[monday] or 0)
        inside = _inside(conn, plan_id, sessions, written)
        only = {**(_endurance_only(conn, plan_id) if plan_id and inside else {}), **(covers or {})}
    out = dict(goals)
    for monday, sport in asked:
        name = family(sport) or sport
        if took[monday].get(name):
            continue
        # One that somebody set stays; for strength only while the plan has it (it has a switch).
        on = name != STRENGTH or going_on
        if not on or goals[monday, sport].get("version") not in hand:
            del out[monday, sport]
    for monday, seconds in inside.items():
        if only.get(monday.isoformat()) == plan_week_hours.COVERS_ENDURANCE:
            continue
        mine = {
            k[1]: float(g["time_s"])
            for k, g in out.items()
            if k[0] == monday
            and g.get("time_s")
            and family(k[1]) in plan_week_hours.ENDURANCE
            and g.get("version") not in hand
        }
        own = {sport: took[monday].get(family(sport) or sport, 0.0) for sport in mine}
        for sport, part in _share(mine, own, seconds).items():
            if part:
                out[monday, sport] = {**out[monday, sport], WITHIN: part}
    return out
