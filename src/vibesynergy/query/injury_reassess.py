"""Plan skips to reconsider after a pain entry changed (#328).

A new or changed pain entry already re-runs today's advice: the injury trigger
(``coach_runner.triggers``, kind ``injury``) starts the injury task at once, and the rules'
advice is computed on every read. What it did not do: tell the AI coach that sessions it
skipped on an older reading may no longer need to be skipped.

``skips_to_reconsider`` lists them, read-only: a session from today on that is skipped,
skipped by an AI coach (not by the athlete in the portal) after the complaint started and
before its latest pain entry, whose sport today's assessment no longer rests. The AI coach
gets the list in its safety context and decides; nothing is put back on its own.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

# How far ahead skipped sessions are looked at.
DAYS_AHEAD = 13
# Skips by the athlete himself: never questioned.
OWN_AUTHORS = frozenset({"portal"})


def skips_to_reconsider(engine: Engine, day: date, floor: dict[str, Any]) -> list[dict]:
    """Skipped sessions (today to ``DAYS_AHEAD`` days on) that the latest reading may no
    longer call for. ``floor`` is today's safety outcome (level and ``sports``)."""
    from vibesynergy.query import plan_model, safety_floor
    from vibesynergy.store.schema import injury, injury_log, plan_session, plan_version

    if (floor or {}).get("level") not in safety_floor.LEVELS:
        return []
    plan_id = plan_model.current_plan_id(engine)
    if not plan_id:
        return []
    with engine.connect() as conn:
        open_rows = conn.execute(
            select(injury.c.id, injury.c.onset).where(injury.c.status != "resolved")
        ).all()
        if not open_rows:
            return []
        onset = min(r.onset for r in open_rows)
        latest = conn.execute(
            select(injury_log.c.updated_at)
            .where(injury_log.c.injury_id.in_([r.id for r in open_rows]))
            .order_by(injury_log.c.updated_at.desc())
            .limit(1)
        ).scalar()
        if latest is None:
            return []
        skipped = conn.execute(
            select(
                plan_session.c.id,
                plan_session.c.date,
                plan_session.c.name,
                plan_session.c.sport,
            ).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == plan_model.SKIPPED,
                plan_session.c.date.between(day, day + timedelta(days=DAYS_AHEAD)),
            )
        ).all()
        if not skipped:
            return []
        versions = conn.execute(
            select(
                plan_version.c.created_at,
                plan_version.c.author,
                plan_version.c.reason,
                plan_version.c.summary,
            )
            .where(plan_version.c.plan_id == plan_id)
            .order_by(plan_version.c.n)
        ).all()
    since = datetime.combine(onset, datetime.min.time(), tzinfo=UTC)
    latest = _aware(latest)
    by_session: dict[str, Any] = {}
    for v in versions:
        summary = v.summary if isinstance(v.summary, dict) else {}
        if summary.get("skip"):
            by_session[str(summary["skip"])] = v  # the newest skip wins (versions grow)
    out = []
    for row in sorted(skipped, key=lambda r: (r.date, r.id)):
        found = by_session.get(row.id)
        if found is None or found.author in OWN_AUTHORS:
            continue
        at = _aware(found.created_at)
        if not since <= at < latest:
            continue  # not skipped on an older reading of this complaint
        if safety_floor.sport_level(floor, row.sport) == "refuse":
            continue  # today's reading still rests this sport
        out.append(
            {
                "session_id": row.id,
                "date": row.date.isoformat(),
                "title": row.name,
                "sport": row.sport,
                "skipped_at": at.isoformat(),
                "skipped_by": found.author,
                "skip_reason": found.reason,
                "reconsider": True,
            }
        )
    return out


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)
