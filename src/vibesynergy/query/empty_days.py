"""Why a day of the plan has no session (#964).

Asked "why do I have no training today", an AI coach needs the recorded reason, not a likely
one. ``explain`` gives, for each day of a window without a planned session: what the plan's
last change took off that day (taken out, or moved to another day) with when, by whom and the
reason stored with that plan version; whether the weekday is one the athlete chose as a rest
day; and the kind of the week. Read only, from what the plan already stores.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.store.schema import (
    coach_decision_log,
    plan,
    plan_revision,
    plan_session,
    plan_version,
    plan_week,
)

MAX_DAYS = 31  # a longer window lists no reasons: it is no question about one day
_REVISIONS = 20
_REASON = 800
_LOOK_BACK = timedelta(days=60)
_TUNED = re.compile(r"\s*\(revision \d+, fine-tuned by the AI coach\)$")
NOTE = (
    "Why the plan has no session on these days, as recorded. Answer from taken_out[].why. With "
    "nothing in taken_out and no chosen_rest_day the plan builder simply placed the week's "
    "sessions on the other days: say that. Readiness, a complaint or a holiday is the reason "
    "only when why says so; today's advice is something else, so keep the two apart."
)


def _off(name: Any, sport: Any, version: int, moved_to: str | None = None) -> dict[str, Any]:
    return {"name": name, "sport": sport, "version": version, "moved_to": moved_to}


def _skipped(conn: Any, plan_id: str, days: list[date]) -> dict[date, list[dict[str, Any]]]:
    out: dict[date, list[dict[str, Any]]] = {}
    for r in conn.execute(
        select(plan_session).where(
            plan_session.c.plan_id == plan_id,
            plan_session.c.date.in_(days),
            plan_session.c.status != "planned",
        )
    ).mappings():
        out.setdefault(r["date"], []).append(_off(r["name"], r["sport"], r["version"]))
    return out


def _revised(conn: Any, plan_id: str, days: list[date]) -> dict[date, list[dict[str, Any]]]:
    """The sessions a revision moved off a day or removed without a trace in the plan."""
    wanted = {d.isoformat(): d for d in days}
    out: dict[date, list[dict[str, Any]]] = {}
    for r in conn.execute(
        select(plan_revision)
        .where(plan_revision.c.plan_id == plan_id, plan_revision.c.status == "applied")
        .order_by(plan_revision.c.id.desc())
        .limit(_REVISIONS)
    ).mappings():
        tuned = [t for t in r["tuning"] or [] if (t.get("counts") or {}).get("sessions")]
        for item in (r["changes"] or {}).get("sessions") or []:
            before, after = item.get("before"), item.get("after")
            if not before or before.get("status") != "planned" or before["date"] not in wanted:
                continue
            if after and (after.get("status") != "planned" or after["date"] == before["date"]):
                continue  # taken out: the stored session says by which version
            version = tuned[-1]["version"] if tuned else r["version"]
            out.setdefault(wanted[before["date"]], []).append(
                _off(before["name"], before["sport"], version, after["date"] if after else None)
            )
    return out


def _moved(conn: Any, days: list[date]) -> dict[date, list[dict[str, Any]]]:
    """The sessions moved off a day one at a time."""
    wanted = {d.isoformat(): d for d in days}
    out: dict[date, list[dict[str, Any]]] = {}
    for r in conn.execute(
        select(coach_decision_log.c.meta).where(
            coach_decision_log.c.entry_type == "plan_change",
            coach_decision_log.c.for_date >= days[0] - _LOOK_BACK,
        )
    ):
        change = (r.meta or {}).get("plan") or {}
        if change.get("action") in ("session_move", "session_change") and (
            change.get("from_date") in wanted
        ):
            out.setdefault(wanted[change["from_date"]], []).append(
                _off(change["name"], change["sport"], r.meta["version"], change["date"])
            )
    return out


def explain(engine: Engine, start: date, end: date, data_dir: Any = None) -> dict[str, Any] | None:
    """``{"days": [...], "note"}`` for the days without a planned session from ``start`` to
    ``end``; None without a plan, for a long window, or when every day has one."""
    from vibesynergy.query import plan_builder, plan_model

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None or not 0 <= (end - start).days < MAX_DAYS:
        return None
    with engine.connect() as conn:
        span = conn.execute(select(plan.c.start, plan.c.end).where(plan.c.id == plan_id)).one()
        planned = set(
            conn.execute(
                select(plan_session.c.date).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.date.between(start, end),
                    plan_session.c.status == "planned",
                )
            ).scalars()
        )
        days = [
            day
            for day in (start + timedelta(days=n) for n in range((end - start).days + 1))
            if day not in planned
            and (span.start is None or day >= span.start)
            and (span.end is None or day <= span.end)
        ]
        if not days:
            return None
        found = [_skipped(conn, plan_id, days), _revised(conn, plan_id, days), _moved(conn, days)]
        kinds = {
            r.monday: r.kind
            for r in conn.execute(
                select(plan_week.c.monday, plan_week.c.kind).where(plan_week.c.plan_id == plan_id)
            )
        }
        off = {day: [x for part in found for x in part.get(day, [])] for day in days}
        versions = {
            r.n: r
            for r in conn.execute(
                select(plan_version).where(
                    plan_version.c.plan_id == plan_id,
                    plan_version.c.n.in_({x["version"] for items in off.values() for x in items}),
                )
            )
        }
    chosen = plan_builder.rest_days(plan_builder.chosen_settings(data_dir)) if data_dir else []
    return {
        "days": [
            {
                "date": day.isoformat(),
                "week_kind": kinds.get(day - timedelta(days=day.weekday())),
                "chosen_rest_day": day.weekday() in chosen,
                "taken_out": _last(off[day], versions),
            }
            for day in days
        ],
        "note": NOTE,
    }


def _last(items: list[dict[str, Any]], versions: dict[int, Any]) -> list[dict[str, Any]]:
    """What the last change of the day took off it: an older change is no reason any more."""
    known = [x for x in items if x["version"] in versions]
    if not known:
        return []
    last = max(x["version"] for x in known)
    row = versions[last]
    why = _TUNED.sub("", row.reason.strip())
    out: dict[tuple, dict[str, Any]] = {}
    for x in known:
        if x["version"] == last:
            out[(x["name"], x["sport"], x["moved_to"])] = {
                "name": x["name"],
                "sport": x["sport"],
                **({"moved_to": x["moved_to"]} if x["moved_to"] else {}),
                "at": row.created_at.isoformat(),
                "by": row.author,
                "why": why if len(why) <= _REASON else why[: _REASON - 1] + "…",
            }
    return list(out.values())
