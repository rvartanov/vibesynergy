"""One place for what waits on the athlete: decisions first, then notices.

Decisions are proposals only the athlete can take or leave: plan changes from an AI coach
(approved or rejected in the list itself, #118), a RunSynergy group training to adopt as the
workout of its "Training geven" session (with its day, #113), knowledge-base changes from
the coach (Coach → Change log) and new threshold values (Training → Zones & thresholds).
Notices need no decision but are worth a look: another app that keeps overwriting the plan
in a mirror (#110, confirmed here once it is stopped), a coach routine that did not run,
recent messages from the group coach in RunSynergy (#166, read only),
a plan horizon that is not on Garmin as it should be, what the independent plan review found
in the coming two weeks (#61, until that session or week changes), the knowledge-base texts
VibeSynergy fixed itself (#137), and a provider that failed, so that the fallback model answered
(#1062). What changed per version (#140) is listed with the notices.
Each item links to the
page where it is handled, so a proposal handled there leaves this list by itself. The number
next to the bell is what waits for a decision plus the notices that are still unread.

Each item that has a moment (``at``, or ``since``) shows it. A notice is unread until the
athlete follows it (:func:`mark_read`) or marks everything as read (:func:`mark_seen`): what
arrived after ``seen_at`` and is not among the keys in ``read``. Both are kept in the portal
preferences, so every device agrees. The warnings of ``alerts`` join the list in the portal
(``js/screen_alerts.js``), by the same rule.
"""

from __future__ import annotations

import contextlib
import hashlib
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import user_today, utc_now
from vibesynergy.store.schema import athlete_threshold, coach_run

FALLBACK_DAYS = 2  # how long a fallback stays among the notices
READ_KEPT = 300  # notices read one by one since the last "mark all as read"
COUNT_SECONDS = 60  # the bell is on every page: it looks through the notices this often
# What makes a notice the same one the next time the list is made.
IDENTITY = (
    *("kind", "id", "ref", "mirror", "held", "task", "title", "author_name"),
    *("date", "from", "to", "at", "since"),
)
# Per data folder: when the notices were last gathered, for which day, and which they were.
_gathered: dict[str, tuple[float, date, list[dict[str, Any]]]] = {}


def _kb(engine: Engine) -> list[dict[str, Any]]:
    from vibesynergy.query import knowledge

    out = []
    for p in knowledge.pending_proposals(engine):
        current = p.get("current") or {}
        changes = p.get("changes") or {}
        citation = changes.get("citation") or current.get("citation") or ""
        out.append(
            {
                "kind": "kb_proposal",
                "id": p.get("id"),
                "target": current.get("title")
                or citation[:80]
                or current.get("slug")
                or p.get("target"),
                "what": p.get("kind"),
                "why": p.get("rationale"),
                "at": p.get("created_at"),
                # What changes, not the whole article (#137).
                "diff": p.get("diff") or [],
                "link": "#/kb/changes",
            }
        )
    return out


def _editorial(engine: Engine) -> list[dict[str, Any]]:
    """One line for the texts VibeSynergy fixed without asking (#137): how many, and what
    kind of fix. The list with an undo per fix is on Coach → Methods & rules."""
    from vibesynergy.query import kb_fix, knowledge

    fixed = knowledge.editorial_changes(engine, days=knowledge.NOTICE_DAYS)
    if not fixed:
        return []
    checks = {fix["check"] for item in fixed for fix in item["fixes"]}
    return [
        {
            "kind": "kb_editorial",
            "count": len({(item["kind"], item["target"]) for item in fixed}),
            "checks": [check for check in kb_fix.FIXABLE if check in checks],
            "at": fixed[0]["at"],
            "link": "#/kb/changes",
        }
    ]


def _thresholds(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                athlete_threshold.c.id,
                athlete_threshold.c.sport,
                athlete_threshold.c.metric,
                athlete_threshold.c.value,
                athlete_threshold.c.unit,
                athlete_threshold.c.created_at,
            ).where(athlete_threshold.c.status == "proposed")
        ).all()
    return [
        {
            "kind": "threshold_proposal",
            "id": r.id,
            "sport": r.sport,
            "metric": r.metric,
            "value": r.value,
            "unit": r.unit,
            "at": r.created_at.isoformat() if r.created_at else None,
            "link": "#/zones",
        }
        for r in rows
    ]


def _plan_proposals(engine: Engine) -> list[dict[str, Any]]:
    """Plan changes an AI coach may not make by itself (#118): approved or rejected here."""
    from vibesynergy.query import plan_proposals

    return [
        {
            "kind": "plan_proposal",
            "id": p["id"],
            "role": p["role"],
            "author": p["author"],
            "author_name": p["author_name"],
            "change": p["summary"],
            "why": p["reason"],
            "at": p["created_at"],
            "link": "#/inbox",
        }
        for p in plan_proposals.pending(engine)
    ]


def _group_trainings(engine: Engine, today: date, now: Any = None) -> list[dict[str, Any]]:
    """RunSynergy workouts to adopt for a "Training geven" session (#113): which day, whether
    it has passed and what else the plan has that day. Adopted in the list itself."""
    from vibesynergy.query import group_training

    return [
        {
            "kind": "group_training",
            "session_id": p["session_id"],
            "date": p["date"],
            "start": p["start"],
            "club": p["club"],
            "title": p["title"],
            "minutes": p["minutes"],
            "past": p["past"],
            "same_day": p["same_day"],
            "link": "#/schedule?view=week",
        }
        for p in group_training.waiting(engine, today, now)
        if p["state"] == "proposed"
    ]


def _disagreements(rt: Any, today: date) -> list[dict[str, Any]]:
    """A second opinion that differs from the primary AI coach's advice for today or
    tomorrow in safety level or a session decision (#118)."""
    from datetime import timedelta

    from vibesynergy.query import daily_advice

    out = []
    for day in (today, today + timedelta(days=1)):
        for opinion in daily_advice.thread_opinions(rt, day):
            if opinion["disagrees"]:
                out.append(
                    {
                        "kind": "coach_disagreement",
                        "date": day.isoformat(),
                        "author_name": opinion["author_name"],
                        "differences": opinion["differences"],
                        "link": "#/coach",
                    }
                )
    return out


def _plan_conflicts(rt: Any) -> list[dict[str, Any]]:
    """Another app keeps overwriting the plan in a mirror (#110): which one, which
    sessions, since when and by whom where known. A held mirror waits for the athlete's
    confirmation here (``plan_conflict.resume``)."""
    from vibesynergy.query import plan_conflict

    return [
        {"kind": "plan_conflict", **item, "link": "#/schedule?view=week"}
        for item in plan_conflict.status(rt.engine, plan_conflict.limits(rt.settings))
    ]


def _chat_changes(engine: Engine, today: date) -> list[dict[str, Any]]:
    """Plan changes an AI app applied because the athlete agreed in the chat (#319): what,
    which app, his words, and Undo while it can be undone."""
    from vibesynergy.query import chat_approval

    return [
        {
            "kind": "plan_chat_change",
            "id": c["id"],
            "by": c["kind"],  # chat: agreed in a chat; full_ai: by the AI coach itself (#844)
            "author_name": c["author_name"],
            "change": c["summary"],
            "confirmation": c["confirmation"],
            "why": c["reason"],
            "at": c["created_at"],
            "status": c["status"],
            "undo_available": c["undo_available"],
            "undo_why": c.get("undo_why"),
            "link": c["link"],
        }
        for c in chat_approval.recent(engine, today)
    ]


def plan_review_item(item: dict[str, Any]) -> dict[str, Any]:
    """A finding of the plan review (#61) as the page shows it."""
    return {
        "kind": "plan_review",
        **{k: item[k] for k in ("ref", "level", "name", "found", "fix", "at")},
        "date": item["date"].isoformat(),
        "ignored": bool(item.get("ignored")),
        "comment": item.get("comment"),
        "link": f"#/schedule?view=week&date={item['date'].isoformat()}",
    }


def _plan_review(engine: Engine, today: date) -> list[dict[str, Any]]:
    from vibesynergy.query import plan_review

    # What the athlete ignored stays for the rest of that day, with its undo.
    return [
        plan_review_item(item)
        for item in plan_review.open_findings(engine, today)
        if item.get("ignored") in (None, today.isoformat())
    ]


def _fallbacks(engine: Engine) -> list[dict[str, Any]]:
    """The fallback model took over from a provider that failed (#1062): one line per pair of
    models over the last two days, with how often and why the last time."""
    since = utc_now() - timedelta(days=FALLBACK_DAYS)
    with engine.connect() as conn:
        rows = conn.execute(
            select(coach_run.c.harness, coach_run.c.started_at)
            .where(coach_run.c.started_at >= since)
            .order_by(coach_run.c.started_at.desc(), coach_run.c.id.desc())
        ).all()
    found: dict[tuple[str, ...], dict[str, Any]] = {}
    for harness, at in rows:
        over = harness.get("fallback") if isinstance(harness, dict) else None
        if not isinstance(over, dict):
            continue
        key = tuple(str(over[side][x]) for side in ("from", "to") for x in ("provider", "model"))
        item = found.setdefault(
            key,
            {
                "kind": "model_fallback",
                "from": over["from"],
                "to": over["to"],
                "why": over.get("why"),
                **{k: over[k] for k in ("code", "resets_at", "retried", "paid") if k in over},
                "count": 0,
                "at": at.isoformat(),
                "link": "#/coach/tasks",
            },
        )
        item["count"] += 1
    return list(found.values())


def _notices(rt: Any, today: date) -> list[dict[str, Any]]:
    from vibesynergy.query import coach_tasks, horizon

    out: list[dict[str, Any]] = []
    with contextlib.suppress(Exception):  # a notice must never break the list
        out.extend(_chat_changes(rt.engine, today))
    with contextlib.suppress(Exception):  # a notice must never break the list
        out.extend(_plan_conflicts(rt))
    with contextlib.suppress(Exception):
        out.extend(_plan_review(rt.engine, today))
    with contextlib.suppress(Exception):
        out.extend(_disagreements(rt, today))
    with contextlib.suppress(Exception):
        out.extend(_editorial(rt.engine))
    with contextlib.suppress(Exception):
        out.extend(_fallbacks(rt.engine))
    with contextlib.suppress(Exception):  # read-only messages from RunSynergy (#166)
        from vibesynergy.query import runsynergy

        out.extend(runsynergy.message_notices(rt.engine, today))
    try:
        for task in coach_tasks.status_for(rt):
            for day in task["missing"]:
                out.append(
                    {
                        "kind": "coach_missed",
                        "task": task["title"],
                        "date": day,
                        "link": "#/coach/tasks",
                    }
                )
    except Exception:  # a notice must never break the list
        pass
    try:
        from vibesynergy.portal import prefs
        from vibesynergy.query import garmin_strength, plan_model

        stored = prefs.load(rt.settings.data_dir)
        guard = horizon.status(
            rt.engine,
            today,
            prefs.horizon_days(rt.settings.data_dir),
            tuple(stored.get("garmin_delivery") or ()),
            mark=garmin_strength.marks_from(stored),
            copy_on=plan_model.copy_enabled(rt.settings.data_dir),
            pool_m=garmin_strength.pool_of(rt.settings.data_dir),
        )
        for key in ("missing", "duplicates", "outdated"):
            for item in guard.get(key) or []:
                out.append(
                    {
                        "kind": f"horizon_{key}",
                        "title": item["title"],
                        "date": item["date"],
                        "cause": item.get("cause"),
                        "link": "#/schedule?view=week",
                    }
                )
        if (guard.get("fill") or {}).get("behind"):
            out.append(
                {
                    "kind": "horizon_behind",
                    "date": guard["fill"].get("planned_through") or guard["from"],
                    "end": guard["through"],
                    "link": "#/schedule?view=week",
                }
            )
    except Exception:
        pass
    return out


def _moment(item: dict[str, Any]) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(item.get("at") or item.get("since")))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def marks(data_dir: Any) -> dict[str, Any]:
    """What was read: everything up to ``seen_at``, and the notices in ``read``."""
    from vibesynergy.portal import prefs

    stored = prefs.load(data_dir)
    return {"seen_at": stored.get("inbox_seen_at"), "read": stored.get("inbox_read") or []}


def _unread(item: dict[str, Any], read: dict[str, Any]) -> bool:
    if item.get("ignored") or item["key"] in read["read"]:
        return False
    at = _moment(item)
    return not (at and read["seen_at"] and at <= datetime.fromisoformat(read["seen_at"]))


def _gather(rt: Any, today: date) -> list[dict[str, Any]]:
    """The notices, each with its key; kept for a moment for :func:`unread`."""
    found = _notices(rt, today)
    for item in found:
        same = "|".join(f"{field}={item[field]}" for field in IDENTITY if field in item)
        item["key"] = hashlib.sha256(same.encode()).hexdigest()[:16]
    _gathered[str(rt.settings.data_dir)] = (time.monotonic(), today, found)
    return found


def forget(rt: Any) -> None:
    """A notice was handled: the bell looks again."""
    _gathered.pop(str(rt.settings.data_dir), None)


def unread(rt: Any, today: date) -> int:
    """How many notices are unread, for the bell."""
    kept = _gathered.get(str(rt.settings.data_dir))
    fresh = kept and kept[1] == today and time.monotonic() - kept[0] < COUNT_SECONDS
    read = marks(rt.settings.data_dir)
    return sum(_unread(item, read) for item in (kept[2] if kept and fresh else _gather(rt, today)))


def inbox(rt: Any, today: date) -> dict[str, Any]:
    from vibesynergy.core.timeutil import local_now

    groups = _group_trainings(rt.engine, today, local_now(rt.settings.timezone))
    decisions = _plan_proposals(rt.engine) + groups + _kb(rt.engine) + _thresholds(rt.engine)
    from vibesynergy.query import release_news

    now = utc_now().isoformat()  # "mark all as read" goes up to here, not to what came later
    read = marks(rt.settings.data_dir)
    return {
        "decisions": decisions,
        **read,
        "now": now,
        "notices": [{**item, "unread": _unread(item, read)} for item in _gather(rt, today)],
        "count": len(decisions),
        # What changed per version (#140): after the card, it stays readable here.
        "releases": release_news.history(),
    }


def count(engine: Engine, today: date | None = None) -> int:
    """How many proposals wait for a decision, cheap enough for every page."""
    groups = _group_trainings(engine, today or user_today())
    return len(_plan_proposals(engine)) + len(groups) + len(_kb(engine)) + len(_thresholds(engine))


def mark_seen(data_dir: Any, now: datetime | None = None, keys: list[str] | None = None) -> str:
    """Everything up to ``now`` counts as read, and so do the notices in ``keys`` (the ones
    without a moment). Returns that moment."""
    from vibesynergy.portal import prefs

    moment = min(now or utc_now(), utc_now()).isoformat()
    prefs.save(data_dir, {"inbox_seen_at": moment, "inbox_read": keys or []})
    return moment


def mark_read(data_dir: Any, key: str) -> None:
    """The athlete followed one notice."""
    from vibesynergy.portal import prefs

    read = marks(data_dir)["read"]
    if key not in read:
        prefs.save(data_dir, {"inbox_read": [*read, key][-READ_KEPT:]})
