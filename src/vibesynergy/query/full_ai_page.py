"""What the portal shows about full AI mode (#844): the switch, the cost and the list of
changes. Read only; ``coach_runner.full_ai`` holds the setting and its rules."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from vibesynergy.coach_runner import full_ai
from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import roles
from vibesynergy.store.schema import coach_run

COST_DAYS = 30
CHANGE_DAYS = 28  # "the last weeks" on the Coach page
MAX_REVISIONS = 50


def _coach(rt, client: str) -> dict[str, Any]:
    """Who an AI coach is: ``name`` is None for the one inside VibeSynergy."""
    from vibesynergy.query import chat_approval

    app = client != roles.RUNNER_CLIENT
    return {"app": app, "name": chat_approval.app_name(rt.engine, client) if app else None}


def _refusal(rt, cfg, client: str) -> str | None:
    """Why this AI coach cannot get the mode now, in the words the save would use."""
    from vibesynergy.coach_runner import settings as runner_settings

    if client == roles.RUNNER_CLIENT:
        ready = cfg.enabled and runner_settings.has_access(rt)
        return None if ready else full_ai.RUNNER_OFF
    return None if full_ai.connection(rt.engine, client)["usable"] else full_ai.NO_CONNECTION


def estimate(rt, messages_per_day: int, now: datetime | None = None) -> dict[str, Any]:
    """What the AI coach inside VibeSynergy would cost a month in the mode, from this
    install's own runs: the runs as they went in the last ``COST_DAYS``, plus one answer in
    the chat to every message it may start. ``monthly_usd`` is None without any run."""
    now = now or utc_now()
    since = now - timedelta(days=COST_DAYS)
    query = select(
        func.count(),
        func.coalesce(func.sum(coach_run.c.cost_usd), 0.0),
        func.min(coach_run.c.started_at),
    ).where(coach_run.c.started_at >= since, coach_run.c.started_at <= now, coach_run.c.turns > 0)
    with rt.engine.connect() as conn:
        runs, cost, first = conn.execute(query).one()
        chats, chat_cost, _ = conn.execute(query.where(coach_run.c.job == "chat")).one()
    if not runs:
        return {"days": COST_DAYS, "runs": 0, "monthly_usd": None}
    first = first if first.tzinfo else first.replace(tzinfo=UTC)
    # A young install has fewer days to go on; less than a day counts as one.
    days = min(max((now - first).total_seconds() / 86400, 1.0), COST_DAYS)
    answer = float(chat_cost) / chats if chats else float(cost) / runs
    monthly = float(cost) / days * COST_DAYS + answer * messages_per_day * COST_DAYS
    return {"days": round(days), "runs": int(runs), "monthly_usd": round(monthly, 2)}


def view(rt, cfg) -> dict[str, Any]:
    """The card in Settings: the state (``full_ai.status``), ``coach`` (who has the mode, or
    would get it), ``refusal`` (why it cannot be switched on now) and ``estimate``."""
    found = full_ai.status(rt, cfg)
    client = found["holder"] if found["on"] else full_ai.primary(rt.engine)
    return {
        **found,
        "coach": _coach(rt, client),
        "refusal": None if found["on"] else _refusal(rt, cfg, client),
        "estimate": None
        if client != roles.RUNNER_CLIENT
        else estimate(rt, found["messages_per_day"]),
    }


def changes(rt, today: date, days: int = CHANGE_DAYS) -> dict[str, Any]:
    """What the AI coach changed by itself in the last ``days``, newest first: single changes
    (``kind`` ``change``) and whole plan revisions (``revision``), each with its undo state."""
    from vibesynergy.coach_runner import settings as runner_settings
    from vibesynergy.query import chat_approval, full_ai_changes, plan_revision

    items: list[dict[str, Any]] = [
        {
            "kind": "change",
            "id": c["id"],
            "at": c["created_at"],
            "name": c["author_name"],
            "change": c["summary"],
            "why": c["reason"],
            "status": c["status"],
            "undo_available": c["undo_available"],
            "undo_why": c.get("undo_why"),
        }
        for c in chat_approval.recent(rt.engine, today, days)
        if c["kind"] == full_ai_changes.KIND
    ]
    since = datetime.combine(today - timedelta(days=days), datetime.min.time(), UTC).isoformat()
    for r in plan_revision.latest(rt.engine, MAX_REVISIONS, today=today):
        if not (r.get("cause") or {}).get(full_ai_changes.KIND) or (r["created_at"] or "") < since:
            continue
        items.append(
            {
                "kind": "revision",
                "id": r["id"],
                "at": r["created_at"],
                "name": None,
                "weeks": [w["monday"] for w in r["weeks"]],
                "why": r["reason"],
                "status": "applied" if r["status"] == plan_revision.APPLIED else "undone",
                "undo_available": bool(r["undo"].get("available")),
                "undo_why": r["undo"].get("why"),
                "link": plan_revision.revision_link(r["id"]),
            }
        )
    items.sort(key=lambda i: i["at"] or "", reverse=True)
    on = runner_settings.load(rt).full_ai["active"]
    return {"on": on, "days": days, "items": items}
