"""The chat with the AI coach: sessions and messages (#382 step 3a, #124).

One **main** session, continuous and permanent: the same conversation whatever page the
athlete opens it from. It is made on first use; ``kind = extra`` sessions are for later
(#382 step 3c) and use the same tables. A message keeps its text, its order (``seq``), the
page it was sent from, and for an answer of the AI coach what it did in that turn (tools, in
plain labels), its cost and its status.

The text is the athlete's private data: it stays in the database and is sent only to the
configured AI provider. The audit log records that a message was sent (session, order,
length), never the text.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, func, select, update
from sqlalchemy.exc import IntegrityError

from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import audit_log, chat_message, chat_session, plan_chat_change

MAIN = "main"
USER = "user"
ASSISTANT = "assistant"
RUNNING, DONE, FAILED, STOPPED, LIMIT, BUDGET = (
    "running",
    "done",
    "failed",
    "stopped",
    "limit",
    "budget",
)
STATUSES = (RUNNING, DONE, FAILED, STOPPED, LIMIT, BUDGET)
MAX_CHARS = 4000  # one message of the athlete
PAGE_CHARS = 160  # the page context: its address and its heading
PAGE_SIZE = 20  # messages per page of history
MAX_PAGE_SIZE = 100


class ChatError(ValueError):
    """A message was not taken; plain English for the page to translate."""


class Busy(ChatError):
    """The AI coach is still answering the previous message in this session."""


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


def clean_text(text: Any) -> str:
    value = str(text or "").strip()
    if not value:
        raise ChatError("Write a message first.")
    if len(value) > MAX_CHARS:
        raise ChatError("Keep a message within 4,000 characters.")
    return value


def clean_page(page: Any) -> dict[str, str] | None:
    """The page a message was sent from: its address in the portal (``#/day/2026-12-07``)
    and its heading, each short. Anything else is dropped."""
    if not isinstance(page, dict):
        return None
    out: dict[str, str] = {}
    for key in ("hash", "title"):
        value = " ".join(str(page.get(key) or "").split())[:PAGE_CHARS]
        if value:
            out[key] = value
    if "hash" in out and not out["hash"].startswith("#/"):
        del out["hash"]
    return out or None


def session_view(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["title"],
        "created_at": _iso(row["created_at"]),
        "last_used_at": _iso(row["last_used_at"]),
        "summary_through": row["summary_through"],
    }


def message_view(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "seq": row["seq"],
        "role": row["role"],
        "text": row["text"] or "",
        "tools": row["tools"] or [],
        "cost_usd": round(float(row["cost_usd"]), 4) if row["cost_usd"] is not None else None,
        "status": row["status"],
        "note": row["note"],
        "page": row["page"],
        "at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }


def get_session(engine: Engine, session_id: int) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = (
            conn.execute(select(chat_session).where(chat_session.c.id == session_id))
            .mappings()
            .first()
        )
    return dict(row) if row else None


def main_session(engine: Engine, *, create: bool = True) -> dict[str, Any] | None:
    """The main session, made on first use (exactly one: a unique index on it)."""
    query = select(chat_session).where(chat_session.c.kind == MAIN)
    with engine.connect() as conn:
        row = conn.execute(query).mappings().first()
    if row is not None or not create:
        return dict(row) if row else None
    now = utc_now()
    try:
        with engine.begin() as conn:
            conn.execute(chat_session.insert().values(kind=MAIN, created_at=now, last_used_at=now))
    except IntegrityError:
        pass  # made at the same moment by another request
    with engine.connect() as conn:
        return dict(conn.execute(query).mappings().one())


def get_message(engine: Engine, message_id: int) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = (
            conn.execute(select(chat_message).where(chat_message.c.id == message_id))
            .mappings()
            .first()
        )
    return dict(row) if row else None


def running(engine: Engine, session_id: int) -> dict[str, Any] | None:
    """The answer the AI coach is writing in this session now, if any."""
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(chat_message)
                .where(
                    chat_message.c.session_id == session_id,
                    chat_message.c.role == ASSISTANT,
                    chat_message.c.status == RUNNING,
                )
                .order_by(chat_message.c.seq.desc())
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


def start_turn(
    engine: Engine, session_id: int, text: Any, page: Any = None, *, author: str = "user"
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Store the athlete's message and the AI coach's answer to come (status running), in
    one transaction. Refused with ``Busy`` while an answer in this session still runs."""
    value = clean_text(text)
    where = clean_page(page)
    now = utc_now()
    with engine.begin() as conn:
        busy = conn.execute(
            select(chat_message.c.id).where(
                chat_message.c.session_id == session_id,
                chat_message.c.status == RUNNING,
            )
        ).first()
        if busy is not None:
            raise Busy("The AI coach is still answering your previous message.")
        last = conn.execute(
            select(func.max(chat_message.c.seq)).where(chat_message.c.session_id == session_id)
        ).scalar()
        seq = int(last or 0) + 1
        ids = []
        for offset, role, body, status in (
            (0, USER, value, DONE),
            (1, ASSISTANT, "", RUNNING),
        ):
            ids.append(
                conn.execute(
                    chat_message.insert()
                    .values(
                        session_id=session_id,
                        seq=seq + offset,
                        role=role,
                        text=body,
                        status=status,
                        page=where,
                        created_at=now,
                        updated_at=now,
                    )
                    .returning(chat_message.c.id)
                ).scalar_one()
            )
        conn.execute(
            update(chat_session).where(chat_session.c.id == session_id).values(last_used_at=now)
        )
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor="portal",
                action="chat.message",
                author=author,
                target=f"chat_session:{session_id}",
                detail={"session_id": session_id, "seq": seq, "chars": len(value)},
            )
        )
        rows = conn.execute(select(chat_message).where(chat_message.c.id.in_(ids))).mappings()
        found = {r["role"]: dict(r) for r in rows}
    return found[USER], found[ASSISTANT]


def finish(engine: Engine, message_id: int, **values: Any) -> None:
    """Save an answer's text, tools, cost, status and note."""
    values["updated_at"] = utc_now()
    with engine.begin() as conn:
        conn.execute(update(chat_message).where(chat_message.c.id == message_id).values(**values))


def page(
    engine: Engine, session_id: int, *, before: int | None = None, limit: int = PAGE_SIZE
) -> dict[str, Any]:
    """Messages oldest first: the newest ``limit``, or those before ``seq`` ``before``.
    ``has_more`` says whether older ones exist."""
    limit = min(max(int(limit), 1), MAX_PAGE_SIZE)
    query = select(chat_message).where(chat_message.c.session_id == session_id)
    if before is not None:
        query = query.where(chat_message.c.seq < int(before))
    with engine.connect() as conn:
        rows = list(
            conn.execute(query.order_by(chat_message.c.seq.desc()).limit(limit + 1)).mappings()
        )
    more = len(rows) > limit
    rows = rows[:limit]
    views = [message_view(r) for r in reversed(rows)]
    return {"messages": _with_undone(engine, views), "has_more": more}


def after(engine: Engine, session_id: int, seq: int | None, *, until: int) -> list[dict]:
    """Messages after ``seq`` (the rolling summary's end) and before ``until``, oldest first."""
    query = select(chat_message).where(
        chat_message.c.session_id == session_id, chat_message.c.seq < until
    )
    if seq is not None:
        query = query.where(chat_message.c.seq > seq)
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(query.order_by(chat_message.c.seq)).mappings()]


def set_summary(engine: Engine, session_id: int, summary: str, through: int) -> bool:
    """Store the rolling summary up to ``seq`` ``through``; never an older one over a newer
    (two summaries can be written at the same time). True when stored."""
    with engine.begin() as conn:
        done = conn.execute(
            update(chat_session)
            .where(
                chat_session.c.id == session_id,
                (chat_session.c.summary_through.is_(None))
                | (chat_session.c.summary_through < through),
            )
            .values(summary=summary, summary_through=through, summary_at=utc_now())
        )
    return bool(done.rowcount)


def _with_undone(engine: Engine, views: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mark a plan change of an answer that was undone since (in the chat or under Waiting
    for you), so its Undo shows as done after a reload too."""
    ids = {
        int(item["undo"]["plan_chat_change"])
        for view in views
        for item in view["tools"]
        if isinstance(item.get("undo"), dict) and item["undo"].get("plan_chat_change")
    }
    if not ids:
        return views
    with engine.connect() as conn:
        undone = {
            r.id
            for r in conn.execute(
                select(plan_chat_change.c.id).where(
                    plan_chat_change.c.id.in_(ids), plan_chat_change.c.status == "undone"
                )
            )
        }
    for view in views:
        for item in view["tools"]:
            change = (item.get("undo") or {}).get("plan_chat_change")
            if change in undone:
                item["undone"] = True
    return views


def history(engine: Engine, *, before: int | None = None, limit: int = PAGE_SIZE) -> dict:
    """The main session for MCP (``vibesynergy_chat_history``): the session, its rolling
    summary and a page of messages."""
    session = main_session(engine, create=False)
    if session is None:
        return {"session": None, "summary": None, "messages": [], "has_more": False}
    found = page(engine, session["id"], before=before, limit=limit)
    return {"session": session_view(session), "summary": session["summary"], **found}
