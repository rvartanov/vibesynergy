"""The Garmin backup (#907): when the athlete's own key stands in for the normal connection.

The normal connection stays the source. Once it fails and has brought nothing in for
``TAKE_OVER_AFTER``, the ``garmin_personal`` source is switched on and fetches with the key;
as soon as the normal connection works again it is switched off. Once a day the key itself is
checked with Garmin, so a refused key shows before it is needed.

Nothing goes to Garmin over this route: it only reads (``sources/garmin/personal``).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.sources.garmin import personal
from vibesynergy.sources.garmin.backup import STATE, chosen, connected
from vibesynergy.sources.garmin.client import GarminAuthError
from vibesynergy.store.schema import activity, audit_log, dataset_state
from vibesynergy.sync.engine import LOGIN_ERRORS, STOPPING_ERRORS

log = logging.getLogger(__name__)

JOB = "garmin_backup"
TAKE_OVER_AFTER = timedelta(hours=24)
CHECK_EVERY = timedelta(hours=24)
CHECK_AGAIN = timedelta(hours=1)  # Garmin could not be reached: that says nothing about the key
# A reply for one of these means the normal connection works. Not "sync_timestamp" (it records
# a failed call as an answer) nor "activity_files" (no new activity: nothing to ask for).
KNOWN = 5  # activities to know the account by: one may be deleted at Garmin
WATCHED = ("activities", "user_summary", "sleep")


def normal_state(rt) -> tuple[datetime | None, datetime | None]:
    """When the normal connection last brought something in, and when it last failed to. A
    refused login or a rate limit ends the sync at its first dataset, so that error counts
    wherever it stands. "Not signed in" is no failure."""
    kinds = chosen(rt.settings)
    watched = [k for k in kinds if k in WATCHED] or [k for k in kinds if k != "activity_files"]
    if "weigh_ins" in watched:
        watched.append("body_composition")  # weight's other name there (``chosen``)
    with rt.engine.connect() as conn:
        rows = conn.execute(select(dataset_state).where(dataset_state.c.source == "garmin")).all()
    worked, failed = [], []
    for row in rows:
        error = (row.last_error or "").partition(":")[0]
        if row.dataset in watched and row.last_success_at:
            worked.append(row.last_success_at)
        if error in STOPPING_ERRORS or (
            row.dataset in watched and error and error != GarminAuthError.__name__
        ):
            failed.append(row.last_attempt_at)
    return max(worked, default=None), max((at for at in failed if at), default=None)


def _state(rt) -> dict[str, Any]:
    return personal.read(rt.settings.secrets_dir, STATE)


def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _expired(rt, found: dict[str, Any]) -> bool:
    return date.fromisoformat(found["expires"]) < today_in(rt.settings.timezone)


def _wanted(rt, found: dict[str, Any], state: dict[str, Any]) -> bool:
    """Whether the key should stand in: the normal connection still failed a day after it last
    worked. A long silence alone is no failure: this service may have been off itself."""
    if state.get("refused") or _expired(rt, found) or not connected(rt.settings):
        return False
    worked, failed = normal_state(rt)
    since = worked or _moment(found["saved_at"])
    return failed is not None and since is not None and failed - since >= TAKE_OVER_AFTER


def _check_due(rt, found: dict[str, Any], state: dict[str, Any], now: datetime) -> bool:
    """Once a day, and at once after a sync in which Garmin refused the key. Never while Garmin
    is not connected here."""
    if _expired(rt, found) or not connected(rt.settings):
        return False
    at = _moment(state.get("check_after"))
    return at is None or now >= at or (bool(state.get("active")) and _refused_since(rt, state))


def _refused_since(rt, state: dict[str, Any]) -> bool:
    """Whether Garmin refused the key in a sync after its last check."""
    checked = _moment(state.get("checked_at"))
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(dataset_state.c.last_error, dataset_state.c.last_attempt_at).where(
                dataset_state.c.source == personal.SOURCE_ID
            )
        ).all()
    return any(
        (error or "").partition(":")[0] in LOGIN_ERRORS
        and at is not None
        and (checked is None or at > checked)
        for error, at in rows
    )


def due(rt, now: datetime | None = None) -> bool:
    """Asked on every scheduler tick; never fails it."""
    try:
        found = personal.read(rt.settings.secrets_dir, personal.KEY)
        if not found:
            return False
        now, state = now or utc_now(), _state(rt)
        if _wanted(rt, found, state) != bool(state.get("active")):
            return True
        return _check_due(rt, found, state, now)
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
    found = personal.read(rt.settings.secrets_dir, personal.KEY)
    if not found:
        return {"active": False}
    state = _state(rt)
    changes: dict[str, Any] = {}
    if _check_due(rt, found, state, now):  # a refused key as well
        wait = CHECK_EVERY
        try:
            personal.token_for(found["api_key"])
            changes["refused"] = False
        except personal.GarminKeyError as exc:
            if exc.reason == "refused":
                changes["refused"] = True
            else:
                wait = CHECK_AGAIN
        changes["check_after"] = (now + wait).isoformat()
        changes["checked_at"] = now.isoformat()
    was = bool(state.get("active"))
    with secrets.lock(personal.KEY):
        if secrets.get(personal.KEY) != found:
            return {"active": was}  # replaced or removed meanwhile: the next tick looks again
        state = {**_state(rt), **changes}
        state["active"] = _wanted(rt, found, state)
        secrets.set(STATE, state)
    if state["active"] != was:
        _audit(rt, "started" if state["active"] else "stopped")
        log.info("Garmin backup %s", "started" if state["active"] else "stopped")
        if state["active"]:
            source = personal.SOURCE_ID
            payload = {"source": source, "dataset": None, "window": None}
            rt.jobs.enqueue("sync", payload, dedupe_key=f"sync:{source}:None:None")
    return {"active": state["active"]}


def _known(rt) -> dict[str, date]:
    """The latest activities of the normal connection: the key's account has them too."""
    query = (
        select(activity.c.source_id, activity.c.local_date)
        .where(activity.c.source == "garmin")
        .order_by(activity.c.start_utc.desc())
        .limit(KNOWN)
    )
    with rt.engine.connect() as conn:
        return {row.source_id: row.local_date for row in conn.execute(query)}


def save(rt, key: str, expires: date | None) -> dict[str, Any]:
    """Store a key Garmin accepts; it starts clean, and stands in at once when needed."""
    day = today_in(rt.settings.timezone)
    personal.save(rt.settings.secrets_dir, key, expires, day, _known(rt))
    secrets = personal.store(rt.settings.secrets_dir)
    with secrets.lock(personal.KEY):
        state = {"active": _state(rt).get("active", False), "checked_at": utc_now().isoformat()}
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
    ``active`` (it stands in now), ``refused``, ``expired`` or ``off`` (Garmin
    is switched off or not connected here)."""
    found = personal.read(rt.settings.secrets_dir, personal.KEY)
    if not found:
        return {"state": "none", "expires": None, "days_left": None}
    state = _state(rt)
    days = (date.fromisoformat(found["expires"]) - today_in(rt.settings.timezone)).days
    if days < 0:
        name = "expired"
    elif state.get("refused"):
        name = "refused"
    elif not connected(rt.settings):
        name = "off"
    else:
        name = "active" if state.get("active") else "ready"
    return {"state": name, "expires": found["expires"], "days_left": days}
