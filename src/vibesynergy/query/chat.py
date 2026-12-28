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

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.exc import IntegrityError

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import chat_changes, chat_files, manual_entries, publication_insight
from vibesynergy.store.schema import (
    audit_log,
    chat_message,
    chat_session,
    coach_run,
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


def clean_text(text: Any, *, files: Any = None) -> str:
    """The athlete's words; none is fine when ``files`` go with the message (#1014)."""
    value = str(text or "").strip()
    if not value and not files:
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
    if page.get("spoken") == "live":  # said in a live conversation, never read back (#1048)
        out["spoken"] = "live"
    # The last answer the page showed: a yes is one to that answer (``chat_publish``).
    seen = page.get("seen")
    if isinstance(seen, int | str) and str(seen).isdecimal() and len(str(seen)) < 20:
        out["seen"] = str(seen)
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


def delete_session(engine: Engine, session_id: int, *, author: str = "user") -> set[str]:
    """Delete an extra session for good (#464): its messages and the session. Refused with
    ``Busy`` while the AI coach answers in it, and ``Main`` for the main session; raises
    LookupError for no such session. Plan changes made in it keep their log and undo (they
    do not refer to the session); a concept still open on one of its messages is discarded.
    The photos and files that stand nowhere else go too: their rows here, their bytes by the
    caller (``chat_files.drop``), who gets their ids. The audit log keeps one line without any
    text."""
    found = get_session(engine, session_id)
    if found is None:
        raise LookupError(session_id)
    if found["kind"] == MAIN:
        raise Main("The main chat cannot be deleted.")
    if running(engine, found["id"]) is not None:
        raise Busy("The AI coach is still answering in this conversation.")
    labs = chat_files.lab_marks_of(engine, found["id"])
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
        gone = chat_files.leave_session(conn, found["id"])
        conn.execute(delete(chat_message).where(chat_message.c.session_id == found["id"]))
        chat_files.carry_labs(conn, labs)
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
    return gone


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


# The tool that reads the lab results. An answer that used it can quote them, so only the
# athlete reads it, on the page: ``history``, a later turn and the rolling summary leave it out.
LAB_RESULTS = "vibesynergy_lab_results"
LAB_HIDDEN = "(An answer about lab results, not shown here; vibesynergy_lab_results has them.)"


# The tool that reads a photo or file of the chat (#1014). It stands under an answer with
# ``labs`` when what was read, or the answer itself, is about lab results.
CHAT_FILE = "vibesynergy_chat_file"


def labs_item(file_ids: Iterable[str]) -> dict[str, Any]:
    """The mark on an answer about lab results that came from a photo or file. The files it
    may have come from count as lab results from then on (``chat_files.about_labs``)."""
    return {"tool": CHAT_FILE, "ok": True, "labs": sorted(file_ids)}


def _agent_labs(
    engine: Engine, message_id: int | None, text: str, made: Iterable[str] = ()
) -> list[dict[str, Any]]:
    """The mark on what an AI agent wrote in the main session, when it is about lab results and
    photos or files were sent there: what the agent looked at is not known here. ``message_id``:
    the message it answers, whose files then count as lab results, as do those it ``made``."""
    made = list(made)
    if not (made or chat_files.sent_rows(engine)):
        return []
    files = chat_files.of_messages(engine, [message_id] if message_id else [])
    asked = [f for rows in files.values() for f in rows]
    # A neutral answer to a message with a lab report is about that report too.
    known = any(chat_files.about_labs(engine, f) for f in asked)
    if not known and not publication_insight.about_labs(text, engine):
        return []
    return [labs_item([*made, *(f["id"] for f in asked)])]


def read_labs(row: Any) -> bool:
    """Whether an answer's turn read lab results: the stored ones, or in a photo or file."""
    return any(
        t.get("ok") and (t.get("tool") == LAB_RESULTS or "labs" in t) for t in row["tools"] or []
    )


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
        "files": [],
        "at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }


def views(engine: Engine, rows: list[Any]) -> list[dict[str, Any]]:
    """Messages as the page shows them, each with its photos and files."""
    found = chat_files.of_messages(engine, [r["id"] for r in rows])
    return [
        {**message_view(r), "files": [chat_files.view(f) for f in found.get(r["id"], [])]}
        for r in rows
    ]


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


def _send_files(conn: Any, session_id: int, message_id: int, files: list[str] | None) -> None:
    """The files that go with a message just stored; the whole message is refused when one of
    them is gone."""
    if not files:
        return
    try:
        chat_files.send(conn, session_id, message_id, files)
    except LookupError as exc:
        raise ChatError("A file of this message is no longer there.", "gone") from exc


def start_turn(
    engine: Engine,
    session_id: int,
    text: Any,
    page: Any = None,
    *,
    author: str = "user",
    form: dict[str, Any] | None = None,
    files: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Store the athlete's message and the AI coach's answer to come (status running), in
    one transaction. Refused with ``Busy`` while an answer in this session still runs.
    ``form``: the preset choices the message was sent with (``{"function", "answers"}``,
    already checked by ``coach_runner.functions``); it also makes that function the active
    one in the session. ``files``: the photos and files in the message field that go with it."""
    value = clean_text(text, files=files)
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
        _send_files(conn, session_id, ids[0], files)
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
            if form["function"] in ("activity", "texts") and selected.get("activity_id"):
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


def start_message(
    engine: Engine,
    session_id: int,
    text: Any,
    page: Any = None,
    *,
    author: str = "user",
    form: dict[str, Any] | None = None,
    files: list[str] | None = None,
) -> dict[str, Any]:
    """Store the athlete's message alone, for a conversation the athlete's own AI agent
    answers (#643: ``vibesynergy_chat_reply``): no answer is made ready, so the message reads
    as one that is not answered yet (``unanswered``). Refused with ``Busy`` while an answer in
    this session still runs. ``form``: the function's checked preset choices (``{"function",
    "answers", "words"}``) the message was sent with; the agent reads them with the message
    (``vibesynergy_chat_function``). ``files``: as for ``start_turn``."""
    value = clean_text(text, files=files)
    where = clean_page(page)
    now = utc_now()
    with engine.begin() as conn:
        if conn.execute(
            select(chat_message.c.id).where(
                chat_message.c.session_id == session_id, chat_message.c.status == RUNNING
            )
        ).first():
            raise Busy("The AI coach is still answering your previous message.")
        last = conn.execute(
            select(func.max(chat_message.c.seq)).where(chat_message.c.session_id == session_id)
        ).scalar()
        message_id = conn.execute(
            chat_message.insert()
            .values(
                session_id=session_id,
                seq=int(last or 0) + 1,
                role=USER,
                text=value,
                status=DONE,
                page=where,
                form=form,
                created_at=now,
                updated_at=now,
            )
            .returning(chat_message.c.id)
        ).scalar_one()
        _send_files(conn, session_id, message_id, files)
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
                detail={"session_id": session_id, "seq": int(last or 0) + 1, "chars": len(value)},
            )
        )
        row = conn.execute(select(chat_message).where(chat_message.c.id == message_id)).mappings()
        return dict(row.one())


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


def equipment_saved(engine: Engine, message_id: int, index: int, period: dict[str, str]) -> None:
    """The athlete saved the form "What you can use" under an answer (#256): the period he
    saved, which can be another than the AI coach filled in. Nothing for any other item."""
    with engine.begin() as conn:
        tools = conn.execute(
            select(chat_message.c.tools).where(chat_message.c.id == message_id)
        ).scalar()
        items = [dict(t) for t in tools or []]
        result = items[index].get("result") if index < len(items) else None
        if not isinstance(result, dict) or result.get("kind") != "equipment":
            return
        items[index]["result"] = {**result, "saved": period}
        conn.execute(
            update(chat_message).where(chat_message.c.id == message_id).values(tools=items)
        )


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
    shown = views(engine, list(reversed(rows)))
    return {"messages": _with_undone(engine, shown), "has_more": more}


SEEN = "chat.seen"  # the audit action: an AI agent has picked up this message (#844)


def _message_target(message_id: int) -> str:
    return f"chat_message:{int(message_id)}"


def _is_seen(conn: Any, message_id: int) -> bool:
    query = select(audit_log.c.id).where(
        audit_log.c.action == SEEN, audit_log.c.target == _message_target(message_id)
    )
    return conn.execute(query.limit(1)).first() is not None


def mark_seen(engine: Engine, message_ids: list[int], client: str) -> None:
    """An AI agent that may answer has received these messages; kept once per message."""
    if not message_ids:
        return
    with engine.begin() as conn:
        for message_id in message_ids:
            if not _is_seen(conn, message_id):
                conn.execute(
                    audit_log.insert().values(
                        at=utc_now(),
                        actor="mcp",
                        action=SEEN,
                        client_id=client,
                        target=_message_target(message_id),
                        detail={},
                    )
                )


def waiting_seen(engine: Engine, session_id: int) -> bool:
    """The last message is the athlete's and an AI agent has picked it up."""
    with engine.connect() as conn:
        last = conn.execute(
            select(chat_message.c.id, chat_message.c.role)
            .where(chat_message.c.session_id == session_id)
            .order_by(chat_message.c.seq.desc())
            .limit(1)
        ).first()
        return last is not None and last.role == USER and _is_seen(conn, last.id)


def newer(engine: Engine, session_id: int, seq: int) -> list[dict[str, Any]]:
    """The messages after ``seq``, as the page shows them, oldest first."""
    rows = after(engine, session_id, seq, until=2**31)
    return _with_undone(engine, views(engine, rows[-MAX_PAGE_SIZE:]))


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


# --- an AI agent over MCP answers in the chat (#643) -------------------------------------------

AGENT = "mcp agent"  # the owner of a run an AI agent over MCP logged (coach_run.model)
# An answer that did not come: a turn that failed or hit the monthly limit. A turn the athlete
# stopped, or one still running, is not waiting for an agent.
UNANSWERED = (FAILED, BUDGET)
NOTE_INTERRUPTED = "interrupted"  # the server stopped during the turn; a restart goes on with it
NOTE_STARTED = "started"  # the AI coach wrote this by itself (#844): no answer to a message


def reply_key(message_id: int) -> str:
    """The idempotency key of the answer to the athlete's message ``message_id``."""
    return f"chat-{int(message_id)}"


def due_context(message: Any) -> dict[str, Any]:
    """The ids a ``coach.due`` for task ``chat`` carries (never the athlete's words): the
    session, the message and, when it was sent with a function's form (#382), that function's
    id, so the agent reads its brief with ``vibesynergy_chat_function``."""
    out: dict[str, Any] = {
        "session_id": message["session_id"],
        "message_id": message["id"],
        "seq": message["seq"],
    }
    form = message.get("form") if hasattr(message, "get") else message["form"]
    if isinstance(form, dict) and form.get("function"):
        out["function"] = str(form["function"])
    return out


def summary_key(session_id: int, through: int) -> str:
    """The key of the rolling summary of a session up to ``seq`` ``through``; the built-in
    runner's run row has the same key, so one of them writes it."""
    return f"summary-{int(session_id)}-{int(through)}"


def _replies_to(conn: Any, message: Any) -> list[Any]:
    """The assistant messages after the athlete's message, up to his next one. A message the
    AI coach started by itself is no reply: his message still waits for its answer."""
    later = conn.execute(
        select(func.min(chat_message.c.seq)).where(
            chat_message.c.session_id == message["session_id"],
            chat_message.c.role == USER,
            chat_message.c.seq > message["seq"],
        )
    ).scalar()
    query = select(chat_message).where(
        chat_message.c.session_id == message["session_id"],
        chat_message.c.role == ASSISTANT,
        chat_message.c.seq > message["seq"],
        func.coalesce(chat_message.c.note, "") != NOTE_STARTED,
    )
    if later is not None:
        query = query.where(chat_message.c.seq < later)
    return list(conn.execute(query.order_by(chat_message.c.seq)).mappings())


def _is_unanswered(replies: list[Any]) -> bool:
    """No answer is there, none is being written and none was stopped by the athlete."""
    return all(
        r["status"] in UNANSWERED and r["note"] != NOTE_INTERRUPTED for r in replies
    ) and not any(r["text"] for r in replies)


def unanswered(engine: Engine) -> dict[str, Any] | None:
    """The athlete's newest message in the main session when no answer came for it (the
    turn failed or the monthly limit was reached) and none is being written; else None."""
    with engine.connect() as conn:
        session = conn.execute(select(chat_session.c.id).where(chat_session.c.kind == MAIN)).first()
        if session is None:
            return None
        message = (
            conn.execute(
                select(chat_message)
                .where(chat_message.c.session_id == session[0], chat_message.c.role == USER)
                .order_by(chat_message.c.seq.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
        if message is None or not _is_unanswered(_replies_to(conn, message)):
            return None
        return dict(message)


def fold_point(engine: Engine, session_id: int, keep: int, slack: int) -> dict[str, Any] | None:
    """What the rolling summary of a session may fold now: the messages older than the newest
    ``keep``, once more than ``keep + slack`` lie after the summary. ``{through, folded,
    summary_through}`` (``through`` is the last folded message's ``seq``), or None."""
    session = get_session(engine, session_id)
    if session is None or session["set_aside_at"] is not None:
        return None
    rows = [
        r
        for r in after(engine, session_id, session["summary_through"], until=2**31)
        if r["status"] != RUNNING
    ]
    if len(rows) <= keep + slack:
        return None
    folded = rows[: len(rows) - keep]
    return {
        "through": int(folded[-1]["seq"]),
        "folded": len(folded),
        "summary_through": session["summary_through"],
    }


def summaries_due(engine: Engine, keep: int, slack: int) -> list[dict[str, Any]]:
    """Every session in use whose rolling summary has messages to fold (``fold_point``)."""
    with engine.connect() as conn:
        ids = [
            r[0]
            for r in conn.execute(
                select(chat_session.c.id)
                .where(chat_session.c.set_aside_at.is_(None))
                .order_by(chat_session.c.id)
            )
        ]
    out = []
    for session_id in ids:
        found = fold_point(engine, session_id, keep, slack)
        if found is not None:
            out.append({"session_id": session_id, **found})
    return out


def _agent_run(key: str, day: Any, now: Any, harness: dict[str, Any]) -> dict[str, Any]:
    """The run row of something an AI agent did in the chat: owner "mcp agent", no cost."""
    return {
        "job": "chat",
        "run_key": key,
        "for_date": day,
        "trigger": "mcp",
        "status": "done",
        "attempts": 1,
        "model": AGENT,
        "started_at": now,
        "updated_at": now,
        "finished_at": now,
        "turns": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_write_tokens": 0,
        "cache_read_tokens": 0,
        "cost_usd": 0.0,
        "harness": {"owner": AGENT, "via": "mcp", "idempotency_key": key, **harness},
    }


def _logged_run(conn: Any, key: str) -> int | None:
    return conn.execute(
        select(coach_run.c.id).where(coach_run.c.job == "chat", coach_run.c.run_key == key)
    ).scalar()


def agent_reply(
    engine: Engine,
    message_id: int,
    text: Any,
    *,
    key: str,
    author: str,
    day: Any,
    shown: list[dict[str, Any]] | None = None,
    made: list[dict[str, Any]] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """An AI agent answers the athlete's message ``message_id`` in the main session, as the
    AI coach. The answer is stored as the AI coach's own message (role assistant, in the
    place of a turn that failed, else after the last message), with a ``coach_run`` row
    (owner "mcp agent", cost 0) under ``key``: the same key returns that answer again
    (``replayed``). Refused (``ChatError``) for a message that is not the athlete's, not
    in the main session, or answered already, and for a ``key`` that is not this message's
    (``reply_key``); ``Busy`` while an answer is being written. ``made``: files that go under
    it (``chat_files.compose``), kept in ``root``."""
    value = str(text or "").strip()
    if not value:
        raise ChatError("Write an answer first.")
    key = (key or "").strip()
    if not key:
        raise ChatError("An idempotency key is required.", "key")
    # One key per message, the ``coach.due`` event's: the unique run row then holds a second
    # answer to the same message off wherever the first one landed, and a reply can never
    # take the key of a built-in turn or summary.
    if key != reply_key(message_id):
        raise ChatError(
            f'The idempotency key of the answer to this message is "{reply_key(message_id)}".',
            "key",
        )
    files = made or [] if root is not None else []
    try:
        row, replayed = _agent_reply(
            engine, int(message_id), value, key, author, day, shown or [], files, root
        )
    except BaseException as exc:
        if root is not None:
            chat_files.drop(root, [f["id"] for f in files])
        if not isinstance(exc, IntegrityError):
            raise
        with engine.connect() as conn:
            row, replayed = _replayed(conn, key), True
        if row is None:
            raise
    # Outside the guard above: what is stored by now keeps its files.
    message = views(engine, [row])[0]
    _for_agent(engine, message, chat_files.of_messages(engine, [row["id"]]).get(row["id"], []))
    return {"message": message, "replayed": replayed}


def _replayed(conn: Any, key: str) -> Any:
    """The message stored under this key, or None."""
    run_id = _logged_run(conn, key)
    if run_id is None:
        return None
    row = (
        conn.execute(select(chat_message).where(chat_message.c.run_id == run_id)).mappings().first()
    )
    if row is None:
        raise ChatError("This idempotency key was used for something else.", "key")
    return row


def answered(engine: Engine, key: str) -> bool:
    """Whether an answer is stored under this key: sent again it comes back as it was, also
    when the proposal it shows is decided by now."""
    with engine.connect() as conn:
        return _logged_run(conn, (key or "").strip()) is not None


def _agent_reply(
    engine: Engine,
    message_id: int,
    value: str,
    key: str,
    author: str,
    day: Any,
    shown: list[dict[str, Any]],
    made: list[dict[str, Any]],
    root: Path | None,
) -> tuple[Any, bool]:
    """The stored message, and whether it was there already."""
    now = utc_now()
    shown = [*shown, *_agent_labs(engine, message_id, value, [f["id"] for f in made])]
    with engine.begin() as conn:
        found = _replayed(conn, key)
        if found is not None:
            return found, True
        message = (
            conn.execute(select(chat_message).where(chat_message.c.id == message_id))
            .mappings()
            .first()
        )
        session = (
            conn.execute(select(chat_session).where(chat_session.c.id == message["session_id"]))
            .mappings()
            .first()
            if message is not None
            else None
        )
        if message is None or message["role"] != USER or session is None:
            raise ChatError("There is no such message of the athlete.", "no_message")
        if session["kind"] != MAIN:
            raise ChatError("Only the main conversation is answered over MCP.", "not_main")
        if conn.execute(
            select(chat_message.c.id).where(
                chat_message.c.session_id == session["id"], chat_message.c.status == RUNNING
            )
        ).first():
            raise Busy("The AI coach is still answering a message in this conversation.")
        replies = _replies_to(conn, message)
        if any(r["status"] in (DONE, LIMIT, STOPPED) for r in replies):
            raise ChatError("This message is answered already.", "answered")
        run_id = conn.execute(
            coach_run.insert().values(
                **_agent_run(key, day, now, {"author": author, "in_reply_to": message_id})
            )
        ).inserted_primary_key
        run_id = run_id[0] if run_id else None
        # A turn that failed left an empty answer in its place: the reply fills it, so the
        # conversation reads user, answer. Without one the reply is the next message.
        placeholder = next(
            (r for r in replies if r["status"] in UNANSWERED and not r["text"]), None
        )
        values = {
            "text": value,
            "tools": shown,
            "cost_usd": 0.0,
            "status": DONE,
            "note": None,
            "run_id": run_id,
            "updated_at": now,
        }
        if placeholder is not None:
            # A file the failed turn made stays; so does that it holds lab results.
            kept = [{**t, "ok": False} for t in placeholder["tools"] or [] if t.get("labs")]
            values["tools"] = [*shown, *kept]
            conn.execute(
                update(chat_message).where(chat_message.c.id == placeholder["id"]).values(**values)
            )
            answer_id = placeholder["id"]
        else:
            last = conn.execute(
                select(func.max(chat_message.c.seq)).where(
                    chat_message.c.session_id == session["id"]
                )
            ).scalar()
            answer_id = conn.execute(
                chat_message.insert()
                .values(
                    session_id=session["id"],
                    seq=int(last or 0) + 1,
                    role=ASSISTANT,
                    created_at=now,
                    **values,
                )
                .returning(chat_message.c.id)
            ).scalar_one()
        for file in made:
            if root is not None:
                chat_files.keep_made(conn, root, session["id"], answer_id, file, actor="mcp")
        conn.execute(
            update(chat_session).where(chat_session.c.id == session["id"]).values(last_used_at=now)
        )
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor="mcp",
                action="chat.reply",
                author=author,
                target=f"chat_session:{session['id']}",
                detail={
                    "session_id": session["id"],
                    "in_reply_to": message_id,
                    "chars": len(value),
                },
            )
        )
        row = (
            conn.execute(select(chat_message).where(chat_message.c.id == answer_id))
            .mappings()
            .one()
        )
    return row, False


def started_key(key: str) -> str:
    """The run key of a message the AI coach started; never the key of an answer or summary."""
    return f"start-{key}"


def coach_started(
    engine: Engine,
    text: Any,
    *,
    key: str,
    about: str,
    author: str,
    day: Any,
    limit: int,
    urgent: bool = False,
    tools: list[dict[str, Any]] | None = None,
    shown: list[dict[str, Any]] | None = None,
    now: Any = None,
) -> dict[str, Any]:
    """A message the AI coach starts by itself in the main session (#844), with a run row at
    no cost. ``day`` is the athlete's local date; at most ``limit`` a day. ``urgent`` (already
    checked by the caller) lets one message a day past the limit. The same ``key`` returns the
    stored message (``replayed``). Refused (``ChatError``) over the limit, and while an earlier
    message ``about`` the same thing has no reaction yet; with ``tools`` (its own plan changes,
    which the athlete must see) it is stored all the same, ``quiet``; ``shown`` (the proposal it
    asks about) is kept with it and gives no such room; ``Busy``
    while an answer is being written. The caller holds a lock, so the count and the
    insert belong together."""
    value = str(text or "").strip()
    if not value:
        raise ChatError("Write a message first.")
    if len(value) > MAX_CHARS:
        raise ChatError("Keep a message within 4,000 characters.")
    key = (key or "").strip()
    if not key:
        raise ChatError("An idempotency key is required.", "key")
    session = main_session(engine)
    assert session is not None
    now = now or utc_now()
    shown = [*(shown or []), *_agent_labs(engine, None, value)]
    started = chat_message.c.note == NOTE_STARTED
    with engine.begin() as conn:
        found = _replayed(conn, started_key(key))
        if found is not None:
            return {
                "message": message_view(found),
                "replayed": True,
                "urgent": False,
                "quiet": True,
            }
        here = chat_message.c.session_id == session["id"]
        if conn.execute(
            select(chat_message.c.id).where(here, chat_message.c.status == RUNNING)
        ).first():
            raise Busy("The AI coach is still answering a message in this conversation.")
        mine = conn.execute(
            select(chat_message.c.seq, coach_run.c.for_date, coach_run.c.harness)
            .join(coach_run, coach_run.c.id == chat_message.c.run_id)
            .where(here, started)
        ).all()
        last_user = conn.execute(
            select(func.max(chat_message.c.seq)).where(here, chat_message.c.role == USER)
        ).scalar()
        repeated = any(r.harness.get("about") == about and r.seq > (last_user or 0) for r in mine)
        if repeated and not tools:
            raise ChatError(
                "You already wrote about this and the athlete has not reacted yet. Do not "
                "repeat it; go on with the easier option.",
                "waiting",
            )
        today = [r for r in mine if r.for_date == day]
        urgent = urgent and not any(r.harness.get("urgent") for r in today)
        over = not urgent and sum(not r.harness.get("urgent") for r in today) >= limit
        if over and not tools:
            raise ChatError(
                f"The maximum of {limit} messages you start yourself is reached for today. "
                "Keep it for the next regular moment.",
                "limit",
            )
        run = _agent_run(
            started_key(key), day, now, {"author": author, "about": about, "urgent": urgent}
        )
        inserted = conn.execute(coach_run.insert().values(**run)).inserted_primary_key
        last = conn.execute(select(func.max(chat_message.c.seq)).where(here)).scalar()
        row = (
            conn.execute(
                chat_message.insert()
                .values(
                    session_id=session["id"],
                    seq=int(last or 0) + 1,
                    role=ASSISTANT,
                    text=value,
                    tools=[*(tools or []), *shown],
                    cost_usd=0.0,
                    status=DONE,
                    note=NOTE_STARTED,
                    run_id=inserted[0] if inserted else None,
                    created_at=now,
                    updated_at=now,
                )
                .returning(chat_message)
            )
            .mappings()
            .one()
        )
        conn.execute(
            update(chat_session).where(chat_session.c.id == session["id"]).values(last_used_at=now)
        )
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor="mcp",
                action="chat.start",
                author=author,
                target=f"chat_session:{session['id']}",
                detail={"session_id": session["id"], "chars": len(value), "urgent": urgent},
            )
        )
    return {
        "message": message_view(row),
        "replayed": False,
        "urgent": urgent,
        "quiet": repeated or over,
    }


def started(engine: Engine, key: str) -> bool:
    """Whether a message the AI coach started has this idempotency key already."""
    with engine.connect() as conn:
        return _replayed(conn, started_key((key or "").strip())) is not None


def told_links(engine: Engine) -> set[str]:
    """The pages with an Undo that a message the AI coach started pointed at."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(chat_message.c.tools).where(chat_message.c.note == NOTE_STARTED)
        ).scalars()
        return {
            str(item["undo"]["link"])
            for tools in rows
            for item in tools or []
            if (item.get("undo") or {}).get("link")
        }


def told_changes(engine: Engine) -> set[int]:
    """The plan changes that a message the AI coach started told about."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(chat_message.c.tools).where(chat_message.c.note == NOTE_STARTED)
        ).scalars()
        return {
            int(item["undo"]["plan_chat_change"])
            for tools in rows
            for item in tools or []
            if (item.get("undo") or {}).get("plan_chat_change")
        }


def agent_summary(
    engine: Engine,
    session_id: int,
    summary: Any,
    through: int,
    *,
    keep: int,
    slack: int,
    author: str,
    day: Any,
) -> dict[str, Any]:
    """An AI agent writes the rolling summary of a session up to ``seq`` ``through`` (the
    ``through`` of its ``coach.due``, ``fold_point``): never beyond the messages that may be
    folded, never over a newer summary. A run row (owner "mcp agent", cost 0) under the
    key ``summary-<session>-<through>``, the built-in runner's own, so only one writes it;
    the same call again returns ``replayed``. Raises ``ChatError`` or ``LookupError``."""
    text = str(summary or "").strip()
    if not text:
        raise ChatError("Write the summary first.")
    through = int(through)
    key = summary_key(session_id, through)
    try:
        return _agent_summary(engine, int(session_id), text, through, key, keep, slack, author, day)
    except IntegrityError:  # the built-in runner, or another agent, has this fold
        raise ChatError(
            "This part of the conversation is being summarized already.", "key"
        ) from None


def _agent_summary(engine, session_id, text, through, key, keep, slack, author, day):
    now = utc_now()
    with engine.begin() as conn:
        if _logged_run(conn, key) is not None:
            return {"session_id": session_id, "through": through, "stored": False, "replayed": True}
    if get_session(engine, session_id) is None:
        raise LookupError(session_id)
    point = fold_point(engine, session_id, keep, slack)
    if point is None:
        raise ChatError("There is nothing to summarize in this conversation yet.", "nothing")
    if through > point["through"] or (
        point["summary_through"] is not None and through <= point["summary_through"]
    ):
        raise ChatError(
            f"through must be above {point['summary_through'] or 0} and at most "
            f"{point['through']} (the newest {keep} messages stay in full).",
            "through",
        )
    with engine.begin() as conn:
        exists = conn.execute(
            select(chat_message.c.id).where(
                chat_message.c.session_id == session_id, chat_message.c.seq == through
            )
        ).first()
        if exists is None:
            raise ChatError("There is no message with that seq in this conversation.", "through")
        conn.execute(
            coach_run.insert().values(
                **_agent_run(
                    key,
                    day,
                    now,
                    {"author": author, "session_id": session_id, "through": through},
                )
            )
        )
        stored = conn.execute(
            update(chat_session)
            .where(
                chat_session.c.id == session_id,
                (chat_session.c.summary_through.is_(None))
                | (chat_session.c.summary_through < through),
            )
            .values(summary=text, summary_through=through, summary_at=now)
        ).rowcount
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor="mcp",
                action="chat.summary",
                author=author,
                target=f"chat_session:{session_id}",
                detail={"session_id": session_id, "through": through, "chars": len(text)},
            )
        )
    return {"session_id": session_id, "through": through, "stored": bool(stored), "replayed": False}


def _with_undone(engine: Engine, views: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mark a plan change of an answer that was undone since (in the chat or under Waiting
    for you), so its Undo shows as done after a reload too."""
    ids = {
        int(item["undo"]["plan_chat_change"])
        for view in views
        for item in view["tools"]
        if isinstance(item.get("undo"), dict) and item["undo"].get("plan_chat_change")
    }
    typed = {
        str(item["undo"]["manual"])
        for view in views
        for item in view["tools"]
        if isinstance(item.get("undo"), dict) and item["undo"].get("manual")
    }
    if not ids and not typed:
        return views
    gone = manual_entries.gone(engine, typed)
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
            if change in undone or (item.get("undo") or {}).get("manual") in gone:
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
    and a page of messages; the main session without ``session_id``. An answer
    that read lab results comes without its text; ``files`` names the photos and
    files. Raises LookupError for no such session."""
    if session_id is None:
        session = main_session(engine, create=False)
    else:
        session = get_session(engine, int(session_id))
        if session is None:
            raise LookupError(session_id)
    if session is None:
        return {"session": None, "summary": None, "messages": [], "has_more": False}
    found = page(engine, session["id"], before=before, limit=limit)
    files = chat_files.of_messages(engine, [m["id"] for m in found["messages"]])
    for message in found["messages"]:  # copies, not the stored rows
        _for_agent(engine, message, files.get(message["id"], []))
    return {"session": session_view(session), "summary": session["summary"], **found}


def _for_agent(engine: Engine, message: dict[str, Any], files: list[dict[str, Any]]) -> None:
    """In place: a message as an AI app reads it. An answer about lab results keeps neither its
    text nor what the AI coach wrote in its questions and cards."""
    message["files"] = [chat_files.brief(engine, f) for f in files]
    if read_labs(message):
        message["text"] = LAB_HIDDEN
        message["tools"] = [
            {k: t[k] for k in ("tool", "ok", "labs", "write") if k in t}
            for t in message.get("tools") or []
        ]
        message["changes"] = chat_changes.group(message["tools"])
        return
    message["tools"] = [
        _known_activity(engine, _without_before(t)) for t in message.get("tools") or []
    ]


def _without_before(item: dict[str, Any]) -> dict[str, Any]:
    """A text card without the text it undoes to: that can be Strava's (``ai_view``)."""
    result = item.get("result")
    if not isinstance(result, dict) or "texts" not in result:
        return item
    return {**item, "result": {k: v for k, v in result.items() if k != "before"}}


def _known_activity(engine: Engine, item: dict[str, Any]) -> dict[str, Any]:
    """A shown activity without its id when ``engine`` does not have it: the app shows the
    athlete's own activities by itself (``chat_known``), also those an AI may not see."""
    from vibesynergy.query import views

    result = item.get("result")
    if not isinstance(result, dict) or result.get("part") != "activity":
        return item
    try:
        views.resolve_activity(engine, str(result.get("id")))
    except (LookupError, ValueError):
        return {**item, "result": {k: v for k, v in result.items() if k != "id"}}
    return item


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
