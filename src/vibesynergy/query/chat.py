"""The chat with the AI coach: sessions and messages (#382 step 3a, #124).

One **main** session, continuous and permanent: the same conversation whatever page the
athlete opens it from. It is made on first use. **Extra** sessions (``kind = extra``, #382
step 3c) are started on their own page, with a title (given, or the start of the first
message); they use the same tables, can be archived (hidden, restorable; stored as
``set_aside_at``) or deleted for good (#464, ``delete_session``; plan changes made in them
keep their own log and undo). A message keeps its text, its order (``seq``), the page it
was sent from, and for an answer of the AI coach what it did in that turn (tools, in plain
labels), its cost and its status.

The text is the athlete's private data: it stays in the database and is sent only to the
configured AI provider. The audit log records that a message was sent (session, order,
length), never the text.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.exc import IntegrityError

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import chat_changes
from vibesynergy.store.schema import (
    audit_log,
    chat_message,
    chat_session,
    plan_chat_change,
    plan_concept,
)

MAIN = "main"
EXTRA = "extra"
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
TITLE_CHARS = 80  # an extra session's title
INDEX_SIZE = 8  # extra sessions in the main session's index
INDEX_SUMMARY_CHARS = 400  # of each session's rolling summary in an index


class ChatError(ValueError):
    """A message was not taken; plain English for the page to translate, and a ``code``
    where the page has its own text for it."""

    def __init__(
        self, message: str, code: str | None = None, values: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        # Details for the page's own text, e.g. the choices that did not fit (#417).
        self.values = values or {}


class Busy(ChatError):
    """The AI coach is still answering the previous message in this session."""


class Main(ChatError):
    """The main session is permanent: it is never archived or deleted (#464)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, "main")


ELSEWHERE = "This concept is open in another conversation: go on with it there."


class Elsewhere(ChatError):
    """A function would work on a concept that is open in another session (#382 step 3c)."""

    def __init__(self) -> None:
        super().__init__(ELSEWHERE, "elsewhere")


def _claim_concept(conn: Any, session_id: int, state: dict[str, Any] | None, now: Any) -> None:
    """Inside the transaction that just wrote ``state`` for this session: refuse (rolling it
    back) when its concept is open in another session. The write comes first, so two
    sessions cannot both pass: the second waits for the first and then sees it."""
    concept = (state or {}).get("concept_id")
    if not concept:
        return
    rows = conn.execute(
        select(chat_session).where(
            chat_session.c.function.is_not(None), chat_session.c.id != session_id
        )
    ).mappings()
    for row in rows:
        other = active_function(row, now)
        if other and other.get("concept_id") == int(concept):
            raise Elsewhere()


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
        "function": active_function(row),
        "set_aside_at": _iso(row.get("set_aside_at")),
    }


def clean_title(title: Any) -> str | None:
    """An extra session's title: one line, at most ``TITLE_CHARS``; empty is none."""
    value = " ".join(str(title or "").split())
    if len(value) > TITLE_CHARS:
        cut = value[: TITLE_CHARS - 1].rsplit(" ", 1)[0] or value[: TITLE_CHARS - 1]
        value = cut.rstrip(" ,.;:") + "…"
    return value or None


def new_session(engine: Engine, title: Any = None, *, author: str = "user") -> dict[str, Any]:
    """Start an extra session (its title, or none until the first message gives one)."""
    now = utc_now()
    with engine.begin() as conn:
        session_id = conn.execute(
            chat_session.insert()
            .values(kind=EXTRA, title=clean_title(title), created_at=now, last_used_at=now)
            .returning(chat_session.c.id)
        ).scalar_one()
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor="portal",
                action="chat.session.new",
                author=author,
                target=f"chat_session:{session_id}",
                detail={"session_id": session_id},
            )
        )
    return get_session(engine, session_id) or {}


def extra_session(engine: Engine, session_id: Any) -> dict[str, Any] | None:
    """An extra session by its id (archived or not), or None."""
    try:
        number = int(session_id)
    except (TypeError, ValueError):
        return None
    found = get_session(engine, number)
    return found if found is not None and found["kind"] == EXTRA else None


def set_aside(engine: Engine, session_id: int, aside: bool, *, author: str = "user") -> dict:
    """Archive an extra session (hidden from the list and from the main session's index)
    or bring it back. Refused with ``Busy`` while the AI coach answers in it; raises
    LookupError for no such extra session."""
    found = extra_session(engine, session_id)
    if found is None:
        raise LookupError(session_id)
    if aside and running(engine, found["id"]) is not None:
        raise Busy("The AI coach is still answering in this conversation.")
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(
            update(chat_session)
            .where(chat_session.c.id == found["id"])
            .values(set_aside_at=now if aside else None)
        )
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor="portal",
                action="chat.session.aside" if aside else "chat.session.restore",
                author=author,
                target=f"chat_session:{found['id']}",
                detail={"session_id": found["id"]},
            )
        )
    return get_session(engine, found["id"]) or {}


def delete_session(engine: Engine, session_id: int, *, author: str = "user") -> None:
    """Delete an extra session for good (#464): its messages and the session. Refused with
    ``Busy`` while the AI coach answers in it, and ``Main`` for the main session; raises
    LookupError for no such session. Plan changes made in it keep their log and undo (they
    do not refer to the session); a concept still open on one of its messages is discarded.
    The audit log keeps one line without any text."""
    found = get_session(engine, session_id)
    if found is None:
        raise LookupError(session_id)
    if found["kind"] == MAIN:
        raise Main("The main chat cannot be deleted.")
    if running(engine, found["id"]) is not None:
        raise Busy("The AI coach is still answering in this conversation.")
    with engine.begin() as conn:
        # Message ids can be reused once the rows are gone (no AUTOINCREMENT), so a concept
        # still open on one of these messages is set aside in the same transaction; it would
        # otherwise point at an unrelated later message.
        refs = [
            f"chat:{row}"
            for row in conn.execute(
                select(chat_message.c.id).where(chat_message.c.session_id == found["id"])
            ).scalars()
        ]
        for start in range(0, len(refs), 500):
            conn.execute(
                update(plan_concept)
                .where(
                    plan_concept.c.status == "open",
                    plan_concept.c.request_ref.in_(refs[start : start + 500]),
                )
                .values(status="discarded", updated_at=utc_now())
            )
        conn.execute(delete(chat_message).where(chat_message.c.session_id == found["id"]))
        conn.execute(delete(chat_session).where(chat_session.c.id == found["id"]))
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="portal",
                action="chat.session.delete",
                author=author,
                target=f"chat_session:{found['id']}",
                detail={"session_id": found["id"]},
            )
        )


def main_entry(engine: Engine) -> dict[str, Any]:
    """The main session as one row of the Conversations list: the session and its number of
    messages. It is always there, cannot be archived and is never deleted."""
    found = main_session(engine) or {}
    with engine.connect() as conn:
        count = conn.execute(
            select(func.count()).where(chat_message.c.session_id == found["id"])
        ).scalar_one()
    return {**session_view(found), "messages": int(count or 0)}


def sessions(engine: Engine, *, aside: bool | None = False, limit: int = 100) -> list[dict]:
    """The extra sessions, last used first, each with its number of messages: those in use
    (``aside`` False), those archived (True) or all (None)."""
    count = (
        select(func.count())
        .where(chat_message.c.session_id == chat_session.c.id)
        .scalar_subquery()
        .label("messages")
    )
    query = select(chat_session, count).where(chat_session.c.kind == EXTRA)
    if aside is True:
        query = query.where(chat_session.c.set_aside_at.is_not(None))
    elif aside is False:
        query = query.where(chat_session.c.set_aside_at.is_(None))
    query = query.order_by(chat_session.c.last_used_at.desc(), chat_session.c.id.desc())
    with engine.connect() as conn:
        rows = list(conn.execute(query.limit(min(max(int(limit), 1), 500))).mappings())
    return [{**session_view(r), "messages": int(r["messages"] or 0)} for r in rows]


def _snippet(text: Any, size: int) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= size else value[: size - 1].rstrip() + "…"


def index(engine: Engine, session: dict[str, Any]) -> list[dict[str, Any]]:
    """What a session knows of the other sessions (#382 step 3c), short: the main session
    sees the newest extra sessions in use; an extra session sees the main session. Each with
    its title, when it was last used, its number of messages and the start of its rolling
    summary; the read tool (``history``) gives more."""
    if session.get("kind") == MAIN:
        found = sessions(engine, aside=False, limit=INDEX_SIZE)
        ids = [s["id"] for s in found]
    else:
        main = main_session(engine, create=False)
        if main is None:
            return []
        found = [{**session_view(main), "messages": None}]
        ids = [main["id"]]
    if not ids:
        return []
    with engine.connect() as conn:
        summaries = dict(
            conn.execute(
                select(chat_session.c.id, chat_session.c.summary).where(chat_session.c.id.in_(ids))
            ).all()
        )
    return [
        {
            "id": s["id"],
            "kind": s["kind"],
            "title": s["title"],
            "last_used_at": s["last_used_at"],
            "messages": s["messages"],
            "summary": _snippet(summaries.get(s["id"]), INDEX_SUMMARY_CHARS) or None,
        }
        for s in found
    ]


def message_view(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "seq": row["seq"],
        "role": row["role"],
        "text": row["text"] or "",
        "tools": row["tools"] or [],
        "changes": chat_changes.group(row["tools"]),
        "cost_usd": round(float(row["cost_usd"]), 4) if row["cost_usd"] is not None else None,
        "status": row["status"],
        "note": row["note"],
        "page": row["page"],
        "form": row.get("form"),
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


def last_answer(engine: Engine, session_id: int, before_id: int) -> dict[str, Any] | None:
    """The AI coach's newest answer in the session before message ``before_id``, or None."""
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(chat_message)
                .where(
                    chat_message.c.session_id == session_id,
                    chat_message.c.role == ASSISTANT,
                    chat_message.c.id < before_id,
                )
                .order_by(chat_message.c.seq.desc())
                .limit(1)
            )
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
    engine: Engine,
    session_id: int,
    text: Any,
    page: Any = None,
    *,
    author: str = "user",
    form: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Store the athlete's message and the AI coach's answer to come (status running), in
    one transaction. Refused with ``Busy`` while an answer in this session still runs.
    ``form``: the preset choices the message was sent with (``{"function", "answers"}``,
    already checked by ``coach_runner.functions``); it also makes that function the active
    one in the session."""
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
                        form=form if role == USER else None,
                        created_at=now,
                        updated_at=now,
                    )
                    .returning(chat_message.c.id)
                ).scalar_one()
            )
        values: dict[str, Any] = {"last_used_at": now}
        session_row = (
            conn.execute(select(chat_session).where(chat_session.c.id == session_id))
            .mappings()
            .first()
        )
        if session_row is not None and session_row["kind"] == EXTRA and not session_row["title"]:
            values["title"] = clean_title(value)  # an extra session is named by its start
        if form and form.get("function"):
            current = active_function(session_row, now)
            if current is not None and current["id"] == form["function"]:
                # Answers to the same function (its question form): the function goes on
                # with its request, concept, check and starter; his answers are on this
                # message and count with the earlier ones.
                current["used"] = now.isoformat()
                if form.get("concept_id") and not current.get("concept_id"):
                    current["concept_id"] = int(form["concept_id"])
                values["function"] = current
            else:
                values["function"] = _function_state(
                    form["function"], now, ids[0], form.get("concept_id"), BY_ATHLETE
                )
            selected = form.get("answers") or {}
            if form["function"] == "activity" and selected.get("activity_id"):
                values["function"]["activity_id"] = selected["activity_id"]
            if form["function"] == "diary" and selected.get("note_id"):
                values["function"]["note_id"] = selected["note_id"]
            if form["function"] == "race" and selected.get("race_id"):
                values["function"]["race_id"] = selected["race_id"]
            if form["function"] == "week" and selected.get("week"):
                values["function"]["week"] = selected["week"]
        conn.execute(update(chat_session).where(chat_session.c.id == session_id).values(**values))
        _claim_concept(conn, session_id, values.get("function"), now)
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


# --- the function active in a session (#382 step 3b) -------------------------------------------

# A function not used for this long is over: the next message is ordinary chat again.
FUNCTION_HOURS = 2
# Who started it: the athlete (his form, or a button) or the AI coach (in a turn).
BY_ATHLETE = "athlete"
BY_COACH = "coach"


def _function_state(
    function_id: str,
    now: Any,
    message_id: int | None,
    concept_id: Any = None,
    by: str = BY_COACH,
) -> dict[str, Any]:
    return {
        "id": str(function_id),
        "since": now.isoformat(),
        "used": now.isoformat(),
        "message_id": message_id,
        "concept_id": int(concept_id) if concept_id else None,
        "by": by,
        # The concept and its version at the last check, and whether a result was shown.
        "checked": None,
        "shown": None,
    }


def active_function(session: Any, now: Any = None) -> dict[str, Any] | None:
    """The function active in a session, or None (none, or not used for ``FUNCTION_HOURS``)."""
    from datetime import datetime, timedelta

    state = session["function"] if session is not None else None
    if not isinstance(state, dict) or not state.get("id"):
        return None
    try:
        used = datetime.fromisoformat(str(state.get("used") or state.get("since")))
    except ValueError:
        return None
    if used < (now or utc_now()) - timedelta(hours=FUNCTION_HOURS):
        return None
    return dict(state)


def mark_started(engine: Engine, message_id: int, function_id: str) -> None:
    """Note on the athlete's message that the AI coach started a function on it (his form,
    when he sent one, already says so)."""
    with engine.begin() as conn:
        conn.execute(
            update(chat_message)
            .where(chat_message.c.id == int(message_id), chat_message.c.form.is_(None))
            .values(form={"started": str(function_id)})
        )


def function_request(engine: Engine, ref: Any) -> bool:
    """Whether ``ref`` (``chat:<id>``) is a message of the athlete that started a function
    in the chat: a concept resting on it only the athlete applies (#382)."""
    kind, _, number = str(ref or "").partition(":")
    if kind != "chat" or not number.isdigit():
        return False
    with engine.connect() as conn:
        form = conn.execute(
            select(chat_message.c.form).where(chat_message.c.id == int(number))
        ).scalar()
    return isinstance(form, dict) and bool(form.get("function") or form.get("started"))


def set_function(
    engine: Engine,
    session_id: int,
    function_id: str | None,
    *,
    message_id: int | None = None,
    concept_id: Any = None,
    by: str = BY_COACH,
) -> dict[str, Any] | None:
    """Make ``function_id`` the active function of the session (None: none is). The
    concept it works on, when known, is kept with it; ``by``: who started it. Raises
    ``Elsewhere`` when that concept is open in another session."""
    now = utc_now()
    state = _function_state(function_id, now, message_id, concept_id, by) if function_id else None
    with engine.begin() as conn:
        conn.execute(
            update(chat_session).where(chat_session.c.id == session_id).values(function=state)
        )
        _claim_concept(conn, session_id, state, now)
    return state


def touch_function(engine: Engine, session_id: int, **values: Any) -> dict[str, Any] | None:
    """Mark the active function used now, with ``values`` (``concept_id``) on top. None
    when no function is active."""
    session = get_session(engine, session_id)
    state = active_function(session)
    if state is None:
        return None
    state.update({k: v for k, v in values.items() if v is not None})
    state["used"] = utc_now().isoformat()
    with engine.begin() as conn:
        conn.execute(
            update(chat_session).where(chat_session.c.id == session_id).values(function=state)
        )
    return state


def end_function(engine: Engine, session_id: int, concept_id: int | None = None) -> bool:
    """End the active function (when ``concept_id`` is given: only while it works on that
    concept). True when one ended."""
    session = get_session(engine, session_id)
    state = active_function(session)
    if state is None:
        return False
    if concept_id is not None and state.get("concept_id") not in (None, int(concept_id)):
        return False
    set_function(engine, session_id, None)
    return True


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
        view["changes"] = chat_changes.group(view["tools"])
    return views


def history(
    engine: Engine,
    *,
    session_id: int | None = None,
    before: int | None = None,
    limit: int = PAGE_SIZE,
) -> dict:
    """A session for MCP (``vibesynergy_chat_history``): the session, its rolling summary
    and a page of messages; the main session without ``session_id``. Raises LookupError
    for no such session."""
    if session_id is None:
        session = main_session(engine, create=False)
    else:
        session = get_session(engine, int(session_id))
        if session is None:
            raise LookupError(session_id)
    if session is None:
        return {"session": None, "summary": None, "messages": [], "has_more": False}
    found = page(engine, session["id"], before=before, limit=limit)
    return {"session": session_view(session), "summary": session["summary"], **found}


def session_list(engine: Engine) -> dict[str, Any]:
    """Every session for MCP: the main one and the extra ones (also those archived), each
    with its title, dates, number of messages and the start of its rolling summary."""
    main = main_session(engine, create=False)
    extra = sessions(engine, aside=None, limit=500)
    ids = [s["id"] for s in extra] + ([main["id"]] if main else [])
    with engine.connect() as conn:
        summaries = (
            dict(
                conn.execute(
                    select(chat_session.c.id, chat_session.c.summary).where(
                        chat_session.c.id.in_(ids)
                    )
                ).all()
            )
            if ids
            else {}
        )
    out = [{**session_view(main), "messages": None}] if main else []
    out += extra
    for item in out:
        item["summary"] = _snippet(summaries.get(item["id"]), INDEX_SUMMARY_CHARS) or None
    return {"sessions": out}


def _concepts_at_work(engine: Engine) -> dict[int, list[int]]:
    """Per concept an active function works on now: the sessions it is active in."""
    with engine.connect() as conn:
        rows = list(
            conn.execute(
                select(chat_session).where(chat_session.c.function.is_not(None))
            ).mappings()
        )
    out: dict[int, list[int]] = {}
    for row in rows:
        state = active_function(row)
        if state and state.get("concept_id"):
            out.setdefault(int(state["concept_id"]), []).append(int(row["id"]))
    return out


def active_concepts(engine: Engine) -> set[int]:
    """The concepts an active function works on now, in any session."""
    return set(_concepts_at_work(engine))


def concept_sessions(engine: Engine, concept_id: int) -> list[int]:
    """The sessions where a function works on this concept now."""
    return sorted(_concepts_at_work(engine).get(int(concept_id), []))
