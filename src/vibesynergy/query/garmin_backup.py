"""The Garmin backup (#907): when the athlete's own key stands in for the normal connection.

The normal connection stays the source. Once it has brought nothing in for
``TAKE_OVER_AFTER``, the ``garmin_personal`` source is switched on and fetches with the key;
as soon as the normal connection works again it is switched off. Once a day the key itself is
checked with Garmin, so a refused key shows before it is needed.

Nothing goes to Garmin over this route: it only reads (``sources/garmin/personal``).
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, func, select

from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.sources.garmin import personal
from vibesynergy.sources.garmin.backup import STATE
from vibesynergy.store.schema import audit_log, dataset_state

log = logging.getLogger(__name__)

JOB = "garmin_backup"
TAKE_OVER_AFTER = timedelta(hours=24)
CHECK_EVERY = timedelta(hours=24)
CHECK_AGAIN = timedelta(hours=1)  # Garmin could not be reached: that says nothing about the key
# A reply for one of these means the normal connection works. Not "sync_timestamp": that one
# records a failed call as an answer.
WATCHED = ("activities", "user_summary", "sleep")


def last_normal(engine: Engine) -> datetime | None:
    """When the normal connection last brought something in."""
    with engine.connect() as conn:
        at = conn.execute(
            select(func.max(dataset_state.c.last_success_at)).where(
                dataset_state.c.source == "garmin", dataset_state.c.dataset.in_(WATCHED)
            )
        ).scalar()
    if at is None:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _state(rt) -> dict[str, Any]:
    return personal.store(rt.settings.secrets_dir).get(STATE) or {}


def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _usable(found: dict[str, Any], state: dict[str, Any], today: date) -> bool:
    return date.fromisoformat(found["expires"]) >= today and not state.get("refused")


def _wanted(rt, found: dict[str, Any], state: dict[str, Any], now: datetime) -> bool:
    """Whether the key should stand in now. Not while Garmin is switched off here: that is
    the athlete's choice, not a failure."""
    if not _usable(found, state, today_in(rt.settings.timezone)):
        return False
    if not rt.registry.source_enabled("garmin"):
        return False
    since = last_normal(rt.engine) or _moment(found["saved_at"])
    return since is not None and now - since >= TAKE_OVER_AFTER


def _check_due(state: dict[str, Any], now: datetime) -> bool:
    at = _moment(state.get("check_after"))
    return at is None or now >= at


def due(rt, now: datetime | None = None) -> bool:
    """Asked on every scheduler tick; never fails it."""
    try:
        found = personal.store(rt.settings.secrets_dir).get(personal.KEY)
        if not found:
            return False
        now, state = now or utc_now(), _state(rt)
        if _wanted(rt, found, state, now) != bool(state.get("active")):
            return True
        return _usable(found, state, today_in(rt.settings.timezone)) and _check_due(state, now)
    except Exception:
        log.exception("checking the Garmin backup failed")
        return False


def _audit(rt, action: str) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=utc_now(), actor="system", action=f"garmin.backup.{action}", detail={}
            )
        )


def run(rt, now: datetime | None = None) -> dict[str, bool]:
    """Check the key when that is due, and switch the backup on or off."""
    now = now or utc_now()
    secrets = personal.store(rt.settings.secrets_dir)
    found = secrets.get(personal.KEY)
    if not found:
        return {"active": False}
    state = _state(rt)
    changes: dict[str, Any] = {}
    if _usable(found, state, today_in(rt.settings.timezone)) and _check_due(state, now):
        wait = CHECK_EVERY
        try:
            personal.token_for(found["api_key"])
        except personal.GarminKeyError as exc:
            if exc.reason == "refused":
                changes["refused"] = True
            else:
                wait = CHECK_AGAIN
        changes["check_after"] = (now + wait).isoformat()
    was = bool(state.get("active"))
    with secrets.lock(personal.KEY):
        if secrets.get(personal.KEY) != found:
            return {"active": was}  # replaced or removed meanwhile: the next tick looks again
        state = {**_state(rt), **changes}
        state["active"] = _wanted(rt, found, state, now)
        secrets.set(STATE, state)
    if state["active"] != was:
        _audit(rt, "started" if state["active"] else "stopped")
        log.info("Garmin backup %s", "started" if state["active"] else "stopped")
        if state["active"]:
            source = personal.SOURCE_ID
            payload = {"source": source, "dataset": None, "window": None}
            rt.jobs.enqueue("sync", payload, dedupe_key=f"sync:{source}:None:None")
    return {"active": state["active"]}


def save(rt, key: str, expires: date | None) -> dict[str, Any]:
    """Store a key Garmin accepts; it starts clean, and stands in at once when needed."""
    personal.save(rt.settings.secrets_dir, key, expires, today_in(rt.settings.timezone))
    secrets = personal.store(rt.settings.secrets_dir)
    with secrets.lock(personal.KEY):
        state = {"active": _state(rt).get("active", False)}
        secrets.set(STATE, {**state, "check_after": (utc_now() + CHECK_EVERY).isoformat()})
    run(rt)
    return card(rt)


def remove(rt) -> dict[str, Any]:
    """Forget the key. What it brought in stays."""
    secrets = personal.store(rt.settings.secrets_dir)
    with secrets.lock(personal.KEY):
        secrets.delete(personal.KEY)
        secrets.delete(STATE)
    return card(rt)


def card(rt) -> dict[str, Any]:
    """What the Garmin card may know; never the key. ``state``: ``none``, ``ready``,
    ``active`` (it stands in now), ``refused``, ``expired`` or ``off`` (Garmin is off here)."""
    found = personal.store(rt.settings.secrets_dir).get(personal.KEY)
    if not found:
        return {"state": "none", "expires": None, "days_left": None}
    state = _state(rt)
    days = (date.fromisoformat(found["expires"]) - today_in(rt.settings.timezone)).days
    if days < 0:
        name = "expired"
    elif state.get("refused"):
        name = "refused"
    elif not rt.registry.source_enabled("garmin"):
        name = "off"
    else:
        name = "active" if state.get("active") else "ready"
    return {"state": name, "expires": found["expires"], "days_left": days}
