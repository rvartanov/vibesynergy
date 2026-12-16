"""Which photo and video rights a connection has, and what it did with them (#624, media PR 4).

A connection is an approved app (its client id) or a personal token (``pat:<id>``). Its rights
are three scopes, each on its own: ``media.read`` (look), ``media.write`` (add, change caption
and visibility, show again) and ``media.delete`` (hide). None of them is in any default.
The audit rows are the ones the MCP server, the download and upload addresses and the scope
changes already write; this module only reads them.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, or_, select

from vibesynergy.store.schema import audit_log

MEDIA_SCOPES: tuple[str, ...] = ("media.read", "media.write", "media.delete")
SCOPE_CHANGES = ("oauth.pat.scopes", "oauth.client.scopes")


def media_of(scopes: list[str] | None) -> list[str]:
    """The photo and video rights among a connection's scopes, in catalogue order."""
    have = set(scopes or ())
    return [scope for scope in MEDIA_SCOPES if scope in have]


def _scope_change(detail: dict[str, Any]) -> dict[str, list[str]] | None:
    before = set(media_of(detail.get("before")))
    after = set(media_of(detail.get("after")))
    if before == after:
        return None
    return {
        "granted": [s for s in MEDIA_SCOPES if s in after - before],
        "withdrawn": [s for s in MEDIA_SCOPES if s in before - after],
    }


def activity(engine: Engine, client_id: str, *, limit: int = 40) -> list[dict[str, Any]]:
    """The newest photo and video events of one connection, newest first: its tool calls and
    transfers (scope ``media.*``) and each change of its media rights. No file names, no
    bytes: the media id, the action and the outcome."""
    capped = min(max(limit, 1), 200)
    query = (
        select(audit_log)
        .where(
            audit_log.c.client_id == client_id,
            or_(
                audit_log.c.scope.in_(MEDIA_SCOPES),
                audit_log.c.action.in_(SCOPE_CHANGES),
            ),
        )
        .order_by(audit_log.c.id.desc())
        .limit(capped * 3)
    )
    with engine.connect() as conn:
        rows = conn.execute(query).all()
    events: list[dict[str, Any]] = []
    for row in rows:
        event: dict[str, Any] = {
            "id": row.id,
            "at": row.at.isoformat() if row.at else None,
            "action": row.action,
            "scope": row.scope,
            "target": row.target,
            "outcome": row.outcome,
        }
        if row.action in SCOPE_CHANGES:
            change = _scope_change(row.detail or {})
            if change is None:
                continue
            event.update(change)
        events.append(event)
        if len(events) >= capped:
            break
    return events
