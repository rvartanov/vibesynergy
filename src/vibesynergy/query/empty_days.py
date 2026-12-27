"""Why a day of the plan has no session (#964).

Asked "why do I have no training today", an AI coach needs the recorded reason, not a likely
one. ``explain`` gives, for each day of a window without a planned session: what the plan's
last change took off that day (taken out, or moved to another day) with when, by whom and the
reason stored with that plan version; whether the weekday is one the athlete chose as a rest
day; and the kind of the week. Read only, from what the plan already stores.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import (
    coach_decision_log,
    plan,
    plan_revision,
    plan_session,
    plan_version,
    plan_week,
)

log = logging.getLogger(__name__)

MAX_DAYS = 31  # a longer window lists no reasons: it is no question about one day
_REVISIONS = 20
_REASON = 800
_LOOK_BACK = timedelta(days=60)
_TUNED = re.compile(r"\s*\(revision \d+, fine-tuned by the AI coach\)$")
NOTE = (
    "Why the plan has no session on these days, as recorded. Answer from taken_out[].why. With "
    "nothing in taken_out and no chosen_rest_day no change is recorded for that day: the week's "
    "sessions are on the other days. Say that, not a likely reason. Readiness, a "
    "complaint or a holiday is the reason only when why says so; today's advice is something "
    "else, so keep the two apart."
)


def _off(name: Any, sport: Any, version: Any, ident: Any = None) -> dict[str, Any]:
    return {"id": ident, "name": name, "sport": sport, "version": version}


Off = dict[date, list[dict[str, Any]]]


def _skipped(conn: Any, plan_id: str, days: list[date]) -> Off:
    out: Off = {}
    for r in conn.execute(
        select(plan_session).where(
            plan_session.c.plan_id == plan_id,
            plan_session.c.date.in_(days),
            plan_session.c.status != "planned",
        )
    ).mappings():
        out.setdefault(r["date"], []).append(_off(r["name"], r["sport"], r["version"]))
    return out


def _on(state: Any, wanted: dict[str, date]) -> date | None:
    """The day of ``wanted`` a stored session state is planned on."""
    if not isinstance(state, dict) or state.get("status") != "planned":
        return None
    return wanted.get(str(state.get("date")))


def _kept(conn: Any) -> set[tuple[Any, Any]]:
    """The sessions an undo left alone because they had changed since, by (plan version of the
    undo, session id), as the undo itself recorded them."""
    out: set[tuple[Any, Any]] = set()
    for meta in conn.execute(
        select(coach_decision_log.c.meta).where(
            coach_decision_log.c.entry_type == "plan_change",
            coach_decision_log.c.at >= utc_now() - _LOOK_BACK,
            coach_decision_log.c.session_id.is_(None),
        )
    ).scalars():
        change = (meta or {}).get("plan") or {}
        if change.get("action") == "revision_revert":
            for item in change.get("kept") or []:
                if item.get("kind") == "sessions":
                    out.add((meta.get("version"), item.get("id")))
    return out


def _revised(conn: Any, plan_id: str, days: list[date], now: dict[str, Any]) -> Off:
    """The sessions a revision moved off a day or removed without a trace in the plan, and the
    ones it had put there before it was undone."""
    wanted = {d.isoformat(): d for d in days}
    kept = _kept(conn)
    out: Off = {}
    for r in conn.execute(
        select(
            plan_revision.c.changes,
            plan_revision.c.tuning,
            plan_revision.c.version,
            plan_revision.c.status,
            plan_revision.c.reverted_version,
        )
        .where(plan_revision.c.plan_id == plan_id)
        .order_by(plan_revision.c.id.desc())
        .limit(_REVISIONS)
    ):
        tuned = {t.get("version") for t in r.tuning or [] if isinstance(t, dict)}
        for item in (r.changes or {}).get("sessions") or []:
            before, after = item.get("before"), item.get("after")
            was, put = _on(before, wanted), _on(after, wanted)
            row = now.get(item.get("id"))
            if r.status != "applied":
                # What the undo left alone had already changed, and that has its own reason.
                left = (r.reverted_version, item.get("id")) in kept
                if put and put != was and not left:
                    out.setdefault(put, []).append(
                        _off(after.get("name"), after.get("sport"), r.reverted_version)
                    )
                # Moved by this revision, by hand after it, and left there by the undo: what took
                # it off its first day is still this revision.
                if left and was and put != was:
                    out.setdefault(was, []).append(
                        _off(before.get("name"), before.get("sport"), r.version, item.get("id"))
                    )
                continue
            # Taken out on its own day: the stored session says by which version.
            if not was or put == was or (after and after.get("status") != "planned"):
                continue
            # Fine-tuned later: the record does not say which of the two moved it, so both speak.
            latest = row.version if row is not None and row.version in tuned else None
            entry = _off(
                before.get("name"), before.get("sport"), latest or r.version,
                item.get("id"),
            )  # fmt: skip
            out.setdefault(was, []).append({**entry, "first": r.version} if latest else entry)
    return out


def _moved(conn: Any, days: list[date], now: dict[str, Any]) -> Off:
    """The sessions of this plan moved off a day one at a time."""
    wanted = {d.isoformat(): d for d in days}
    out: Off = {}
    for r in conn.execute(
        select(coach_decision_log.c.meta, coach_decision_log.c.session_id).where(
            coach_decision_log.c.entry_type == "plan_change",
            coach_decision_log.c.at >= utc_now() - _LOOK_BACK,
            coach_decision_log.c.session_id.is_not(None),
        )
    ):
        change = (r.meta or {}).get("plan") or {}
        day = wanted.get(str(change.get("from_date")))
        if day and r.session_id in now and change.get("date") != change.get("from_date"):
            out.setdefault(day, []).append(
                _off(change.get("name"), change.get("sport"), r.meta.get("version"), r.session_id)
            )
    return out


def explain(engine: Engine, start: date, end: date, data_dir: Any = None) -> dict[str, Any] | None:
    """``_explain``; a failure leaves it out, never the plan read it is part of."""
    try:
        return _explain(engine, start, end, data_dir)
    except Exception:
        log.warning("why a day is empty could not be read", exc_info=True)
        return None


def _explain(engine: Engine, start: date, end: date, data_dir: Any = None) -> dict[str, Any] | None:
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
        now = {
            r.id: r
            for r in conn.execute(
                select(
                    plan_session.c.id,
                    plan_session.c.date,
                    plan_session.c.status,
                    plan_session.c.version,
                ).where(plan_session.c.plan_id == plan_id)
            )
        }
        found = [
            _skipped(conn, plan_id, days),
            _revised(conn, plan_id, days, now),
            _moved(conn, days, now),
        ]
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
                    plan_version.c.n.in_(
                        {
                            x[key]
                            for items in off.values()
                            for x in items
                            for key in ("version", "first")
                            if x.get(key) is not None
                        }
                    ),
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
                "taken_out": _last(off[day], versions, now),
            }
            for day in days
        ],
        "note": NOTE,
    }


def _last(
    items: list[dict[str, Any]], versions: dict[int, Any], now: dict[str, Any]
) -> list[dict[str, Any]]:
    """What the last change of the day took off it: an older change is no reason any more."""
    known = [x for x in items if x["version"] in versions]
    if not known:
        return []
    last = max(x["version"] for x in known)
    row = versions[last]
    out: dict[tuple, dict[str, Any]] = {}
    for x in known:
        if x["version"] != last:
            continue
        reasons = [versions[n].reason for n in (x.get("first"), last) if n in versions]
        why = " / ".join(_TUNED.sub("", reason.strip()) for reason in reasons)
        there = now.get(x["id"])  # where the session is now, also after another move
        moved = there.date.isoformat() if there is not None and there.status == "planned" else None
        out[(x["name"], x["sport"], moved)] = {
            "name": x["name"],
            "sport": x["sport"],
            **({"moved_to": moved} if moved else {}),
            "at": row.created_at.isoformat(),
            "by": row.author,
            "why": why if len(why) <= _REASON else why[: _REASON - 1] + "…",
        }
    return list(out.values())
