"""Retracting an entry from the coach feed (#80): append-only.

The decision log is never changed. A retraction is a new ``coach_decision_log`` row with
``entry_type = "retraction"`` and ``meta = {"retracts": <id>, "reason": ...}``. Undoing it
is another appended row with ``meta = {"restores": <id>}`` (the id of the entry it brings
back). An entry is retracted while the newest of its retraction and restore rows is a
retraction. Readers leave retracted entries out with ``not_retracted()``; the history asks
for them with ``include_retracted`` and gets ``retracted`` (who, when and why) on each.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Engine, exists, func, select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import coach_decision_log

ENTRY_TYPE = "retraction"
REASON_MAX = 500


def not_retracted(id_col=None):
    """A ``where`` clause: the entry is not retracted right now (for any select on
    ``coach_decision_log``). Retraction and restore rows themselves are never retracted.

    The retracted ids are one list the database makes once per query. Looked up per entry,
    it would read the whole log again for each one, which takes seconds on a grown log."""
    id_col = coach_decision_log.c.id if id_col is None else id_col
    r = coach_decision_log.alias("retraction")
    s = coach_decision_log.alias("restore")
    target = func.json_extract(r.c.meta, "$.retracts")
    restored_later = (
        exists()
        .where(
            s.c.entry_type == ENTRY_TYPE,
            func.json_extract(s.c.meta, "$.restores") == target,
            s.c.id > r.c.id,
        )
        .correlate(r)
    )
    # Without the null check one retraction row without a target would hide every entry.
    retracted = select(target).where(
        r.c.entry_type == ENTRY_TYPE, target.is_not(None), ~restored_later
    )
    return id_col.not_in(retracted)


def retracted_by(conn, ids: list[int] | None = None) -> dict[int, dict[str, Any]]:
    """The entries retracted right now: ``{entry id: {id, by, at, reason}}`` (``id`` is the
    retraction row). The earliest retraction since the last restore counts."""
    rows = (
        conn.execute(
            select(coach_decision_log)
            .where(coach_decision_log.c.entry_type == ENTRY_TYPE)
            .order_by(coach_decision_log.c.id)
        )
        .mappings()
        .all()
    )
    state: dict[int, dict[str, Any]] = {}
    for row in rows:
        meta = row["meta"] or {}
        if (target := meta.get("retracts")) is not None:
            state.setdefault(
                int(target),
                {
                    "id": row["id"],
                    "by": row["author"],
                    "at": row["at"],
                    "reason": meta.get("reason") or row["text"],
                },
            )
        elif (target := meta.get("restores")) is not None:
            state.pop(int(target), None)
    if ids is not None:
        wanted = set(ids)
        state = {k: v for k, v in state.items() if k in wanted}
    return state


def attach(conn, rows: list[dict[str, Any]]) -> None:
    """Set ``retracted`` on each entry dict that is retracted (who, when, why), else None."""
    from vibesynergy.mcp.identity import read_author

    found = retracted_by(conn, [r["id"] for r in rows if r.get("id") is not None])
    for row in rows:
        info = found.get(row["id"]) if row.get("id") is not None else None
        if info is None:
            row["retracted"] = None
            continue
        at = info["at"]
        row["retracted"] = {
            "by": read_author(info["by"]),
            "at": at.isoformat() if isinstance(at, datetime) else at,
            "reason": info["reason"],
        }


def _reason(reason: str | None) -> str:
    text = (reason or "").strip()
    if not text:
        raise ValueError("reason is required")
    if len(text) > REASON_MAX:
        raise ValueError(f"reason is at most {REASON_MAX} characters")
    return text


def _entry(conn, entry_id: int, subject_id: int):
    row = (
        conn.execute(
            select(coach_decision_log).where(
                coach_decision_log.c.id == entry_id,
                coach_decision_log.c.subject_id == subject_id,
            )
        )
        .mappings()
        .first()
    )
    if row is None or row["entry_type"] == ENTRY_TYPE:
        raise LookupError("entry not found")
    return row


def retract(
    engine: Engine,
    entry_id: int,
    reason: str,
    *,
    author: str,
    only_author: str | None = None,
    subject_id: int = 1,
) -> dict[str, Any]:
    """Retract an entry by appending a row. ``only_author`` limits it to entries that author
    wrote (an MCP client's own). A second retraction of the same entry returns the first.
    Raises LookupError (no such entry), PermissionError (not the author's), ValueError."""
    text = _reason(reason)
    with engine.begin() as conn:
        row = _entry(conn, entry_id, subject_id)
        if only_author is not None and row["author"] != only_author:
            raise PermissionError("You can only retract entries you wrote yourself.")
        existing = retracted_by(conn, [entry_id]).get(entry_id)
        if existing is None:
            ident = _append(
                conn,
                subject_id=subject_id,
                at=utc_now(),
                kind="note",
                author=author,
                entry_type=ENTRY_TYPE,
                for_date=row["for_date"],
                text=text,
                meta={"retracts": entry_id, "reason": text},
            )
        else:
            ident = existing["id"]
        return _public(conn, ident, entry_id)


def restore(engine: Engine, entry_id: int, *, author: str, subject_id: int = 1) -> dict[str, Any]:
    """Undo a retraction by appending a ``restores`` row. Nothing to undo: ValueError."""
    with engine.begin() as conn:
        row = _entry(conn, entry_id, subject_id)
        if retracted_by(conn, [entry_id]).get(entry_id) is None:
            raise ValueError("this entry is not retracted")
        ident = _append(
            conn,
            subject_id=subject_id,
            at=utc_now(),
            kind="note",
            author=author,
            entry_type=ENTRY_TYPE,
            for_date=row["for_date"],
            text="restored",
            meta={"restores": entry_id},
        )
        return _public(conn, ident, entry_id)


def _append(conn, **values: Any) -> int:
    key = conn.execute(coach_decision_log.insert().values(**values)).inserted_primary_key
    if not key:
        raise RuntimeError("the retraction row was not stored")
    return int(key[0])


def _public(conn, ident: int, entry_id: int) -> dict[str, Any]:
    from vibesynergy.mcp.identity import read_author

    row = (
        conn.execute(select(coach_decision_log).where(coach_decision_log.c.id == ident))
        .mappings()
        .one()
    )
    at = row["at"]
    return {
        "id": row["id"],
        "entry_id": entry_id,
        "retracted": (row["meta"] or {}).get("retracts") is not None,
        "reason": (row["meta"] or {}).get("reason"),
        "by": read_author(row["author"]),
        "at": at.isoformat() if isinstance(at, datetime) else at,
    }


__all__ = ["attach", "not_retracted", "restore", "retract", "retracted_by"]
