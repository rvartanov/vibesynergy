"""The writes of the plan's copy on intervals.icu.

Only the mirror (``plan_model.run_mirror`` and ``race_mirror``) writes here; no MCP tool or page
does (#207). A write goes to one event id, checked against the version that was read, and
nothing bulk-upserts. Every write stores a before and after snapshot on ``audit_log``, with the
mirror run it belongs to. A copy is no plan change, so it is not on the coach feed (#141).

intervals.icu is never the plan (#111): the plan is VibeSynergy's own model, and these
events are its copy, which intervals.icu passes on to other services.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp.identity import current_connection
from vibesynergy.model import IcuEvent
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient, IntervalsIcuError
from vibesynergy.sources.intervals_icu.mappers import TARGET_KEYS, _updated, map_events
from vibesynergy.store.raw import RawRecord
from vibesynergy.store.schema import audit_log, icu_event, raw_item

# Actor on the before/after snapshot rows.
PLAN_ACTOR = "plan"


class IcuWriteError(ValueError):
    """The plan was not changed."""


def version_token(updated: datetime | None, raw: dict | None = None) -> str:
    """The cached version the coach must send back before a write."""
    if updated is not None:
        return updated.astimezone(UTC).isoformat(timespec="seconds")
    digest = json.dumps(raw or {}, sort_keys=True, default=str).encode()
    return "raw:" + hashlib.sha256(digest).hexdigest()[:16]


def versions_match(expected: str, actual: str) -> bool:
    text = (expected or "").strip()
    if text == actual:
        return True
    parsed = _updated(text)
    return parsed is not None and version_token(parsed, None) == actual


# The plan, its week notes, targets and races are read from VibeSynergy only (#111): the
# readers that took them from this cache (``plan_layer``, ``races``, ``season``) are gone.
# What is left here writes intervals.icu's copy and lists the cache for checking it.


def create_event(
    engine: Engine,
    client: IntervalsIcuClient,
    *,
    reason: str,
    category: str,
    start_date: date,
    name: str,
    sport: str | None = None,
    description: str | None = None,
    external_id: str | None = None,
    end_date: date | None = None,
    for_week: bool = False,
    tags: list[str] | None = None,
    targets: dict[str, float] | None = None,
    author: str,
    mirror_run: str,
) -> dict[str, Any]:
    _reason(reason)
    if not category.strip() or not name.strip():
        raise IcuWriteError("A plan session needs a name and a kind.")
    _check_block(description)
    external = (external_id or "").strip() or None
    with engine.connect() as conn:
        if external and _by_external(conn, external) is not None:
            raise IcuWriteError(
                "That session key is already on the plan. Change it by its event id."
            )
        raw_id = _calendar_raw_id(conn)
    body: dict[str, Any] = {
        "category": category.strip(),
        "name": name.strip(),
        "start_date_local": f"{start_date.isoformat()}T00:00:00",
        "for_week": bool(for_week),
    }
    if sport:
        body["type"] = sport
    if description:
        body["description"] = description
    if external:
        body["external_id"] = external
    if end_date:
        body["end_date_local"] = f"{end_date.isoformat()}T00:00:00"
    if tags:
        body["tags"] = tags
    for key, value in (targets or {}).items():
        if key not in TARGET_KEYS:
            raise IcuWriteError(f"Unknown target {key!r}; use {', '.join(TARGET_KEYS)}.")
        if not isinstance(value, int | float) or value <= 0:
            raise IcuWriteError(f"Target {key} must be a positive number.")
        body[key] = value
    created = _object(client.create_event(body))
    stored = {**body, **created}
    return _finish(
        engine,
        action="icu.create",
        reason=reason,
        before=None,
        after=stored,
        event_id=str(stored["id"]),
        raw_id=raw_id,
        author=author,
        mirror_run=mirror_run,
    )


def update_event(
    engine: Engine,
    client: IntervalsIcuClient,
    *,
    reason: str,
    expected_version: str,
    changes: dict[str, Any],
    event_id: str,
    author: str,
    mirror_run: str,
) -> dict[str, Any]:
    _reason(reason)
    _check_block(changes.get("description"))
    with engine.connect() as conn:
        row = _resolve(conn, event_id)
        raw_id = _calendar_raw_id(conn)
    _require_current(client, row, expected_version)
    body = dict(row["raw"] or {})
    body.pop("id", None)
    for key, value in changes.items():
        if value is not None:
            body[key] = value
    updated = _merged(client.update_event(row["id"], body), row["id"], body)
    stored = updated
    return _finish(
        engine,
        action="icu.update",
        reason=reason,
        before=row["raw"],
        after=stored,
        event_id=str(stored["id"]),
        raw_id=raw_id,
        author=author,
        mirror_run=mirror_run,
    )


def delete_event(
    engine: Engine,
    client: IntervalsIcuClient,
    *,
    reason: str,
    expected_version: str,
    event_id: str,
    author: str,
    mirror_run: str,
) -> dict[str, Any]:
    _reason(reason)
    with engine.connect() as conn:
        row = _resolve(conn, event_id)
        raw_id = _calendar_raw_id(conn)
    _require_current(client, row, expected_version)
    client.delete_event(row["id"])
    return _finish(
        engine,
        action="icu.delete",
        reason=reason,
        before=row["raw"],
        after=None,
        event_id=row["id"],
        raw_id=raw_id,
        author=author,
        mirror_run=mirror_run,
        remove=True,
    )


def gone(client: IntervalsIcuClient, event_id: str) -> bool:
    """intervals.icu confirms the event no longer exists (HTTP 404)."""
    return bool(event_id) and not _still_there(client, event_id)


def _require_current(client: IntervalsIcuClient, row: dict, expected: str) -> None:
    if not (expected or "").strip():
        raise IcuWriteError("Send the version from the last read.")
    actual = version_token(row.get("updated"), row.get("raw") or {})
    if not versions_match(expected, actual):
        raise IcuWriteError(
            "This session changed since you last read it. Read it again before changing it."
        )
    live = _object(client.get_event(row["id"]))
    live_version = version_token(_updated(live.get("updated")), live)
    if live_version != actual:
        raise IcuWriteError("intervals.icu has a newer copy; it is read again at the next sync.")


def _still_there(client: IntervalsIcuClient, event_id: str) -> bool:
    if not event_id:
        return False
    try:
        client.get_event(event_id)
    except IntervalsIcuError as exc:
        if "HTTP 404" in str(exc):
            return False
        raise
    return True


def _finish(
    engine: Engine,
    *,
    action: str,
    reason: str,
    before: dict | None,
    after: dict | None,
    event_id: str,
    raw_id: str,
    author: str,
    remove: bool = False,
    mirror_run: str,
) -> dict[str, Any]:
    with engine.begin() as conn:
        if remove:
            conn.execute(icu_event.delete().where(icu_event.c.id == str(event_id)))
        elif after is not None:
            _cache(conn, after, raw_id)
        audit_id = _audit(
            conn,
            action=action,
            reason=reason,
            before=before,
            after=after,
            event_id=str(event_id),
            author=author,
            mirror_run=mirror_run,
        )
    version = None
    if isinstance(after, dict):
        version = version_token(_updated(after.get("updated")), after)
    return {
        "event_id": str(event_id),
        "external_id": _external(after, before),
        "version": version,
        "audit_id": audit_id,
        "action": action,
    }


def _cache(conn, event: dict, raw_id: str) -> None:
    fetched = utc_now()
    payload = json.dumps([event]).encode()
    raw = RawRecord(
        id=raw_id,
        source="intervals_icu",
        dataset="events",
        item_key="calendar",
        sha256="",
        content_type="application/json",
        request={},
        window_start=None,
        window_end=None,
        fetched_at=fetched,
        supersedes=None,
        payload=payload,
    )
    records = [record for record in map_events(raw) if isinstance(record, IcuEvent)]
    if len(records) != 1:
        raise IcuWriteError("The saved session could not be cached.")
    write_records(conn, records, source="intervals_icu", raw_item_id=raw_id)


def _audit(
    conn,
    *,
    action: str,
    reason: str,
    before: dict | None,
    after: dict | None,
    event_id: str,
    author: str,
    mirror_run: str,
) -> int:
    detail = {
        "reason": reason,
        "before": before,
        "after": after,
        "event_id": event_id,
        "action": action,
        "mirror_run": mirror_run,
    }
    return conn.execute(
        audit_log.insert()
        .values(
            at=utc_now(),
            actor=PLAN_ACTOR,
            action=action,
            detail=detail,
            client_id=current_connection().client,
            author=author,
            scope="plan.write",
            target=event_id[:200],
            outcome="ok",
        )
        .returning(audit_log.c.id)
    ).scalar_one()


def list_events(
    engine: Engine, start: date, end: date, category: str | None = None
) -> list[dict[str, Any]]:
    """Cached intervals.icu plan events in the inclusive date window, with write handles.

    ``version`` is the token a write expects as ``expected_version``.
    """
    query = select(icu_event).where(icu_event.c.date >= start, icu_event.c.date <= end)
    if category:
        query = query.where(icu_event.c.category == category.strip().upper())
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(query.order_by(icu_event.c.date)).mappings()]
    out = []
    for row in rows:
        raw = row.get("raw") or {}
        out.append(
            {
                "event_id": str(row["id"]),
                "external_id": row.get("external_id"),
                "version": version_token(row.get("updated"), raw),
                "date": row["date"].isoformat(),
                "end_date": (raw.get("end_date_local") or "")[:10] or None,
                "category": row.get("category"),
                "sport": row.get("type"),
                "name": row.get("name"),
                "description": row.get("description"),
                "tags": row.get("tags") or [],
                "for_week": bool(row.get("for_week")),
                "targets": row.get("targets") or {},
                "moving_time_s": raw.get("moving_time"),
                "load": raw.get("icu_training_load"),
                "fetched_at": row["fetched_at"].isoformat() if row.get("fetched_at") else None,
            }
        )
    return out


def _resolve(conn, event_id: str) -> dict:
    row = conn.execute(select(icu_event).where(icu_event.c.id == str(event_id))).mappings().first()
    if row is None:
        raise IcuWriteError("That event is not in the cache; the next sync reads it again.")
    return dict(row)


def _by_external(conn, external_id: str) -> dict | None:
    rows = [
        dict(row)
        for row in conn.execute(
            select(icu_event).where(icu_event.c.external_id == external_id)
        ).mappings()
    ]
    if len(rows) > 1:
        raise IcuWriteError("That session key matches more than one event. Use the event id.")
    return rows[0] if rows else None


def _calendar_raw_id(conn) -> str:
    found = conn.execute(
        select(raw_item.c.id).where(
            raw_item.c.source == "intervals_icu",
            raw_item.c.dataset == "events",
            raw_item.c.item_key == "calendar",
            raw_item.c.is_current.is_(True),
        )
    ).scalar_one_or_none()
    if not found:
        raise IcuWriteError("Sync intervals.icu before changing the plan.")
    return found


def _external(after: dict | None, before: dict | None) -> str | None:
    snapshot = after if isinstance(after, dict) else before if isinstance(before, dict) else {}
    return snapshot.get("external_id")


def _object(payload: Any) -> dict:
    if not isinstance(payload, dict) or payload.get("id") is None:
        raise IcuWriteError("intervals.icu did not return the session.")
    return payload


def _merged(payload: Any, event_id: str, body: dict) -> dict:
    if isinstance(payload, dict) and payload.get("id") is not None:
        return {**body, **payload}
    stored = dict(body)
    stored["id"] = event_id
    return stored


def _check_block(description: str | None) -> None:
    """Refuse a ``[garmin]`` exercise block that would not reach Garmin."""
    from vibesynergy.query import garmin_strength

    try:
        garmin_strength.check_description(description)
    except garmin_strength.BlockError as exc:
        raise IcuWriteError(f"The [garmin] block cannot go to Garmin: {exc}") from exc


def _reason(reason: str) -> None:
    if not (reason or "").strip():
        raise IcuWriteError("A reason is required.")


def _name_key(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def _day(value: Any, fallback: date) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return fallback
    return fallback
