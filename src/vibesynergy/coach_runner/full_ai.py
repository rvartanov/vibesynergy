"""Full AI mode (#844, docs/design/full-ai-mode.md): one AI coach follows the athlete all day.

One switch over what exists, off by default. Saved in the runner settings as ``full_ai``
(``{"on", "holder", "level", "messages_per_day", "since"}``); only the portal writes it, no
MCP tool can. The **holder** is the one AI coach that has the mode: the AI coach inside
VibeSynergy (``coach-runner``) or one connected AI app. It must have the role *Primary AI
coach*. "My own agent" cannot hold it: that role counts every write as approved because the
athlete is present in the session, and an agent that wakes up by itself has no athlete there.

While the mode is **active** (on, and the holder still has that role) the holder handles
every task (``handler.of``). The handler saved per task is not touched, so it applies again
as soon as the mode is off or the holder lost the role.

**Away.** A connected holder that made no call for ``AWAY_AFTER`` counts as away: the athlete
gets one alert, the fixed rules give the advice (``daily_advice``), and VibeSynergy never
starts paid API runs in its place.

``messages_per_day`` limits the chat messages the holder starts itself (``chat_start``).
``level`` says what the holder may change by itself: nothing (``ask``), the sessions inside the
plan horizon (``days``) or the whole plan (``plan``). ``query/full_ai_changes`` and
``query/full_ai_season`` enforce it, with what always stays the athlete's.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import roles
from vibesynergy.mcp.scopes import LEGACY_SCOPE, expand_scopes
from vibesynergy.store.schema import mcp_pat, oauth_client, oauth_grant

ASK, DAYS, PLAN = "ask", "days", "plan"
LEVELS = (ASK, DAYS, PLAN)
DEFAULT: dict[str, Any] = {
    "on": False,
    "holder": None,
    "level": ASK,
    "level_chosen": False,  # his own choice, not the default that a save wrote along
    "messages_per_day": 2,
    "since": None,
}
MAX_MESSAGES = 10
AWAY_AFTER = timedelta(hours=3)  # the grace a missed run has (``coach_tasks``)
WRITE_SCOPE = "coach.write"  # without it an app cannot do a coach's task

NOT_PRIMARY = "Make this app your primary AI coach first, under Settings → Sharing."
NO_CONNECTION = "This app is not connected, or may not write messages to you."
RUNNER_OFF = "Set up and switch on the AI coach first."


def normalise(saved: Any) -> dict[str, Any]:
    """The stored setting, with the defaults for anything missing or malformed."""
    saved = saved if isinstance(saved, dict) else {}
    out = dict(DEFAULT)
    if isinstance(saved.get("holder"), str) and saved["holder"]:
        out["holder"] = saved["holder"]
    out["level_chosen"] = saved.get("level_chosen") is True
    if saved.get("level") in LEVELS and (out["level_chosen"] or saved.get("on") is True):
        # Off, and never chosen: asking first applies when he switches it on.
        out["level"] = saved["level"]
    if _count(saved.get("messages_per_day")):
        out["messages_per_day"] = saved["messages_per_day"]
    if isinstance(saved.get("since"), str):
        out["since"] = saved["since"]
    # Without a holder nobody has the mode, whatever the switch says.
    out["on"] = saved.get("on") is True and out["holder"] is not None
    return out


def _count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_MESSAGES


def primary(engine) -> str:
    """The connection that has the role Primary AI coach now."""
    found = roles.stored(engine)
    apps = [c for c, role in found.items() if role == roles.PRIMARY and c != roles.RUNNER_CLIENT]
    return apps[0] if apps else roles.RUNNER_CLIENT


def _moment(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def connection(engine, client: str, now: datetime | None = None) -> dict[str, Any]:
    """A connected app now: whether it can still do a coach's work, and its last call (kept
    to the minute by the MCP sign-in)."""
    now = now or utc_now()
    with engine.connect() as conn:
        if client.startswith("pat:"):
            row = conn.execute(
                select(mcp_pat).where(mcp_pat.c.id == client.removeprefix("pat:"))
            ).first()
            expires = _moment(row.expires_at) if row else None
            live = row is not None and row.revoked_at is None and (not expires or expires > now)
            scopes = row.scopes if row else None
        else:
            row = conn.execute(
                select(oauth_client).where(oauth_client.c.client_id == client)
            ).first()
            # An app keeps its approval when its access ends; a live grant says it is in.
            grants = conn.execute(
                select(oauth_grant.c.expires_at).where(
                    oauth_grant.c.client_id == client,
                    oauth_grant.c.kind.in_(("access", "refresh")),
                    oauth_grant.c.used_at.is_(None),
                )
            ).scalars()
            live = (
                row is not None
                and row.approved_at is not None
                and row.revoked_at is None
                and any(end is None or (_moment(end) or now) > now for end in grants)
            )
            scopes = row.granted_scopes if row else None
    may_write = live and WRITE_SCOPE in expand_scopes(scopes or [LEGACY_SCOPE])
    return {"usable": may_write, "last_used": _moment(row.last_used_at) if row else None}


def check(rt, value: Any, current: dict[str, Any], *, runner_on: bool) -> dict[str, Any]:
    """A change from the settings page; a ``ValueError`` in plain English otherwise.
    ``runner_on``: the AI coach inside VibeSynergy is set up and switched on."""
    if not isinstance(value, dict) or set(value) - {"on", "holder", "level", "messages_per_day"}:
        raise ValueError("Unknown setting.")
    out = {**current, **value}
    if "level" in value:
        out["level_chosen"] = True
    if not isinstance(out["on"], bool):
        raise ValueError("Choose on or off.")
    if out["level"] not in LEVELS:
        raise ValueError("Choose what your AI coach may change by itself.")
    if not _count(out["messages_per_day"]):
        raise ValueError("Choose from 0 to 10 messages a day.")
    holder = out["holder"]
    if holder is not None and (not isinstance(holder, str) or not holder.strip()):
        raise ValueError("Choose which AI coach has full AI mode.")
    if not out["on"]:
        return {**out, "since": None}
    starting = not current["on"] or holder != current["holder"]
    if not starting:
        return out
    if holder is None or ("holder" not in value and not current["on"]):
        # Switched on without a choice: the primary AI coach of this moment.
        holder = out["holder"] = primary(rt.engine)
    if roles.role_of(rt.engine, holder) != roles.PRIMARY:
        raise ValueError(NOT_PRIMARY)
    if holder == roles.RUNNER_CLIENT:
        if not runner_on:
            raise ValueError(RUNNER_OFF)
    elif not connection(rt.engine, holder)["usable"]:
        raise ValueError(NO_CONNECTION)
    return {**out, "since": utc_now().isoformat()}


def resolve(rt, saved: Any) -> dict[str, Any]:
    """The setting plus ``active``: on, and the holder has the primary role right now."""
    spec = normalise(saved)
    active = spec["on"] and roles.role_of(rt.engine, spec["holder"]) == roles.PRIMARY
    return {**spec, "active": active}


def held_by_app(spec: dict[str, Any]) -> bool:
    return bool(spec.get("active")) and spec.get("holder") != roles.RUNNER_CLIENT


def held_by_runner(spec: dict[str, Any]) -> bool:
    return bool(spec.get("active")) and spec.get("holder") == roles.RUNNER_CLIENT


def status(rt, cfg, now: datetime | None = None) -> dict[str, Any]:
    """What the page and the alert say: ``state`` is ``off``, ``active`` or ``away`` with the
    ``reason`` (``role``, ``off``, ``budget``, ``disconnected`` or ``silent``)."""
    now = now or utc_now()
    spec = cfg.full_ai
    out: dict[str, Any] = {**spec, "state": "off", "reason": None, "last_active": None}
    if not spec["on"]:
        return out
    if spec["holder"] == roles.RUNNER_CLIENT:
        from vibesynergy.coach_runner import chat

        reason = "role" if not spec["active"] else chat.unavailable(rt)
    else:
        found = connection(rt.engine, spec["holder"], now)
        seen = found["last_used"]
        out["last_active"] = seen.isoformat() if seen else None
        # The clock starts when the mode was switched on, not at a call long before it.
        started = _moment(datetime.fromisoformat(spec["since"])) if spec["since"] else None
        newest = max((m for m in (seen, started) if m), default=None)
        if not spec["active"]:
            reason = "role"
        elif not found["usable"]:
            reason = "disconnected"
        elif newest is None or now - newest >= AWAY_AFTER:
            reason = "silent"
        else:
            reason = None
    return {**out, "state": "away" if reason else "active", "reason": reason}
