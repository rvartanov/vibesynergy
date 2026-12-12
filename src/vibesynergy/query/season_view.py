"""The season overview (#229 phase 4): every week of the season plan up to the A race, and
up to the last race when that is later, with its phase, kind and hours per sport, the
races and events on it, and the latest plan revisions with their per-week before and after.

Read-only. The weeks come from the season layer (``plan_week``: phase, kind, hours per
sport, note); the planned time per sport is summed from the sessions, so a week the season
layer did not fill still shows what is planned. Each week says where it is against the plan
horizon (``horizon``: within, partly, beyond): beyond it the sessions are planned but can
still change. The revisions are in the shared entry shape (``change_entry``), so the
portal shows them with the same "Herstellen" and "Commentaar geven" as the coach feed.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.query import plan_model, plan_revision, races
from vibesynergy.query.plan import family
from vibesynergy.store.schema import plan, plan_session, plan_target, plan_week

REVISIONS = 3  # the latest revisions shown under the weeks
MAX_WEEKS = 80  # a season longer than this is cut (a safety bound, not a coaching value)


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _race(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["race_id"],
        "name": row["title"],
        "date": row["date"].isoformat(),
        "priority": row.get("priority"),
        "sport": row.get("sport"),
        "primary": bool(row.get("primary")),
    }


def _event(row: dict[str, Any]) -> dict[str, Any]:
    end = date.fromisoformat(row["extra"]["end"]) - timedelta(days=1)
    return {
        "id": row["source_id"],
        "name": row["title"],
        "date": row["date"].isoformat(),
        "end_date": end.isoformat(),
        "kind": row.get("event_kind"),
    }


def _builder_goal(data_dir: Any, upcoming: list[dict[str, Any]], start: date) -> Any:
    """Without an A race: the goal chosen in the plan builder (a race not added yet)."""
    if data_dir is None:
        return None
    from vibesynergy.portal import prefs

    goal = (prefs.load(data_dir).get("plan_builder") or {}).get("goal") or {}
    new = goal.get("new") or {}
    if new.get("date"):
        try:
            day = date.fromisoformat(str(new["date"])[:10])
        except ValueError:
            return None
        if day < start:
            return None
        return {
            "id": None,
            "name": new.get("name") or "",
            "date": day.isoformat(),
            "priority": "A",
            "sport": None,
            "primary": True,
        }
    found = next((r for r in upcoming if r["race_id"] == goal.get("race")), None)
    return _race(found) if found else None


def overview(
    engine: Engine,
    today: date,
    horizon_end: date,
    *,
    revisions: int = REVISIONS,
    include: int | None = None,
    data_dir: Any = None,
    year: int | None = None,
) -> dict[str, Any]:
    """The season from this week on: ``weeks`` (one per Monday up to the season's end),
    ``goal`` (the next A race), ``last_race``, ``horizon_end`` and ``revisions`` (the
    latest plan revisions, newest first, in the shared entry shape; ``include`` adds an
    older one, the one a notice links to). With ``year`` the weeks are those of that
    calendar year instead (Calendar → Overview, #247): every Monday whose week touches it,
    past weeks included."""
    plan_id = plan_model.current_plan_id(engine)
    this_week = _monday(today)
    start = _monday(date(year, 1, 1)) if year else this_week
    out: dict[str, Any] = {
        "today": today.isoformat(),
        "horizon_end": horizon_end.isoformat(),
        "plan": None,
        "goal": None,
        "last_race": None,
        "weeks": [],
        "revisions": [],
    }
    upcoming = [r for r in races.rows(engine, today) if r["date"] >= this_week]
    goal = next((r for r in upcoming if r.get("primary")), None)
    out["goal"] = _race(goal) if goal else _builder_goal(data_dir, upcoming, this_week)
    out["last_race"] = _race(upcoming[-1]) if upcoming else None
    if not plan_id:
        return out
    with engine.connect() as conn:
        head = conn.execute(select(plan).where(plan.c.id == plan_id)).mappings().first()
        weeks = {
            r["monday"]: dict(r)
            for r in conn.execute(
                select(plan_week).where(plan_week.c.plan_id == plan_id, plan_week.c.monday >= start)
            ).mappings()
        }
        targets: dict[int, list[dict[str, Any]]] = {}
        for r in conn.execute(
            select(plan_target).where(plan_target.c.plan_id == plan_id)
        ).mappings():
            targets.setdefault(r["week"], []).append(
                {k: r[k] for k in ("sport", "time_s", "distance_m", "load")}
            )
        sessions = conn.execute(
            select(
                plan_session.c.date,
                plan_session.c.sport,
                plan_session.c.duration_s,
            ).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == "planned",
                plan_session.c.date >= start,
            )
        ).all()
    out["plan"] = {
        "id": plan_id,
        "name": (head or {}).get("name"),
        "end": head["end"].isoformat() if head and head.get("end") else None,
    }
    planned: dict[date, dict[str, dict[str, float]]] = {}
    for day, sport, seconds in sessions:
        fam = family(sport) or "other"
        week = planned.setdefault(_monday(day), {})
        slot = week.setdefault(fam, {"seconds": 0.0, "sessions": 0})
        slot["seconds"] += float(seconds or 0)
        slot["sessions"] += 1
    ends = [*weeks, *planned]
    if out["last_race"]:
        ends.append(_monday(date.fromisoformat(out["last_race"]["date"])))
    if year:
        ends = [_monday(date(year, 12, 31))]
    if not ends:
        # No weeks left (a revision took out the last session, #557): its revisions still show.
        out["revisions"] = _revisions(engine, plan_id, revisions, include, today)
        return out
    last = min(max(ends), start + timedelta(weeks=MAX_WEEKS - 1))
    race_rows = races.rows(engine, today, since=start, until=last + timedelta(days=6))
    event_rows = races.event_rows(engine, start, last + timedelta(days=6))
    monday = start
    while monday <= last:
        sunday = monday + timedelta(days=6)
        row = weeks.get(monday) or {}
        n = row.get("n")
        out["weeks"].append(
            {
                "monday": monday.isoformat(),
                "n": n,
                "phase": row.get("phase"),
                "kind": row.get("kind"),
                "hours": row.get("hours") or {},
                "hours_label": row.get("hours_label"),
                "note": row.get("note"),
                "targets": targets.get(n, []) if n is not None else [],
                "planned": {
                    fam: {"seconds": round(v["seconds"]), "sessions": int(v["sessions"])}
                    for fam, v in sorted(planned.get(monday, {}).items())
                },
                "races": [_race(r) for r in race_rows if monday <= r["date"] <= sunday],
                "events": [
                    _event(e)
                    for e in event_rows
                    if e["date"] <= sunday and date.fromisoformat(e["extra"]["end"]) > monday
                ],
                "current": monday == this_week,
                # Within the horizon the AI coach adapts the sessions daily; beyond it they
                # are planned but can still change ("gepland, kan nog wijzigen").
                "horizon": "beyond"
                if monday > horizon_end
                else "partly"
                if sunday > horizon_end
                else "within",
            }
        )
        monday += timedelta(weeks=1)
    out["revisions"] = _revisions(engine, plan_id, revisions, include, today)
    return out


def _revisions(
    engine: Engine, plan_id: str, revisions: int, include: int | None, today: date
) -> list[dict[str, Any]]:
    """The latest revisions in the shared entry shape, plus ``include`` (the revision a
    notice or link names) when it is an older one."""
    latest = plan_revision.latest(engine, max(1, int(revisions)), plan_id, today=today)
    if include is not None and all(r["id"] != include for r in latest):
        try:
            found = plan_revision.get(engine, include, full=False, today=today)
        except LookupError:
            found = None
        if found is not None and found["plan_id"] == plan_id:
            latest.append(found)
    return [plan_revision.entry(r) for r in latest]
