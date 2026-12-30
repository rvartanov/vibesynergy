"""One entry model for an applied change: a plan revision or a knowledge-base change (#236).

Both apply at once, without an approval step, and both give the athlete the same handles
afterwards: what changed (a short diff), why (the reason and its cause or basis), who made
it, "Herstellen" (undo) and "Commentaar geven" (a comment the AI coach reads at its next
run). This module gives them **one shape**, so the coach feed, the notifications, the MCP
and the future chat (#124) treat them alike:

``{"subject", "id", "title", "at", "author", "status", "reason", "cause", "diff",
"undo": {"available", "why"}, "comments", "link"}``

- ``subject``: ``plan_revision`` (``plan_revision``) or ``kb_change`` (``knowledge``);
- ``cause``: a revision's cause, or a KB change's grounds (the athlete's request or the
  basis: a source, a pattern in his own data, a setting);
- ``diff``: ``{"kind": "weeks", "weeks": [...]}`` (a revision's per-week before and after)
  or ``{"kind": "lines", "fields": [{"field", "lines"}]}`` (a KB text's changed lines).

The comments of both live in one table (``change_comment``, keyed by subject and id): the
functions here add, list, mark read and answer them for either.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, insert, select, update

from vibesynergy.core.timeutil import utc_now
from vibesynergy.i18n import Refusal
from vibesynergy.store.schema import change_comment, kb_change, plan_revision

PLAN_REVISION = "plan_revision"
KB_CHANGE = "kb_change"
SUBJECTS = (PLAN_REVISION, KB_CHANGE)
COMMENT_LIMIT = 2000
_TABLES = {PLAN_REVISION: plan_revision, KB_CHANGE: kb_change}
_NAMES = {PLAN_REVISION: "plan revision", KB_CHANGE: "knowledge-base change"}


def _subject(value: str) -> str:
    if value not in SUBJECTS:
        raise ValueError(f"subject must be one of {', '.join(SUBJECTS)}")
    return value


def shape(
    subject: str,
    *,
    ident: int,
    title: str,
    at: str | None,
    author: str,
    status: str,
    reason: str,
    cause: dict[str, Any] | None,
    diff: dict[str, Any],
    undo: dict[str, Any],
    comments: list[dict[str, Any]],
    link: str,
) -> dict[str, Any]:
    """The one entry shape (see the module doc)."""
    return {
        "subject": _subject(subject),
        "id": int(ident),
        "title": title,
        "at": at,
        "author": author,
        "status": status,
        "reason": reason,
        "cause": cause or {},
        "diff": diff,
        "undo": undo,
        "comments": comments,
        "link": link,
    }


# --- comments ----------------------------------------------------------------------------------


def comment_view(row: Any) -> dict[str, Any]:
    out = dict(row)
    for key in ("at", "read_at", "answered_at"):
        out[key] = out[key].isoformat() if out.get(key) else None
    return out


def comments_of(conn: Any, subject: str, ident: int) -> list[dict[str, Any]]:
    return [
        comment_view(c)
        for c in conn.execute(
            select(change_comment)
            .where(change_comment.c.subject == subject, change_comment.c.subject_id == int(ident))
            .order_by(change_comment.c.id)
        ).mappings()
    ]


def exists(conn: Any, subject: str, ident: int) -> bool:
    table = _TABLES[_subject(subject)]
    return conn.execute(select(table.c.id).where(table.c.id == int(ident))).first() is not None


def add_comment(
    engine: Engine, subject: str, ident: int, text: str, *, author: str
) -> dict[str, Any]:
    """A comment on an applied change ("Commentaar geven"); the AI coach reads it."""
    subject = _subject(subject)
    body = (text or "").strip()
    if not body:
        raise ValueError("a comment needs text")
    if len(body) > COMMENT_LIMIT:
        raise Refusal("a comment is at most {n} characters", n=COMMENT_LIMIT)
    now = utc_now()
    with engine.begin() as conn:
        if not exists(conn, subject, ident):
            raise LookupError(f"no {_NAMES[subject]} {ident}")
        comment_id = conn.execute(
            insert(change_comment)
            .values(
                subject=subject,
                subject_id=int(ident),
                at=now,
                author=author or "user",
                text=body,
            )
            .returning(change_comment.c.id)
        ).scalar_one()
    return {
        "id": comment_id,
        "subject": subject,
        "subject_id": int(ident),
        "at": now.isoformat(),
        "text": body,
    }


def get_comment(engine: Engine, comment_id: int) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = (
            conn.execute(select(change_comment).where(change_comment.c.id == int(comment_id)))
            .mappings()
            .first()
        )
    return comment_view(row) if row is not None else None


def _about(conn: Any, subject: str, ident: int) -> dict[str, Any]:
    """What a comment is about, in one line: the change's title, status and time."""
    if subject == PLAN_REVISION:
        row = conn.execute(
            select(
                plan_revision.c.reason, plan_revision.c.status, plan_revision.c.created_at
            ).where(plan_revision.c.id == ident)
        ).first()
        title = str(row.reason or "").split("\n")[0][:300] if row else ""
    else:
        row = conn.execute(
            select(kb_change.c.title, kb_change.c.status, kb_change.c.created_at).where(
                kb_change.c.id == ident
            )
        ).first()
        title = str(row.title or "") if row else ""
    if row is None:
        return {"title": "", "status": None, "created_at": None}
    return {
        "title": title,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def open_comments(
    engine: Engine,
    *,
    subject: str | None = None,
    exclude_author: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Comments no AI coach run has read yet, oldest first, each with what it is about.
    ``exclude_author``: the AI coach's own (it never answers itself)."""
    with engine.connect() as conn:
        query = (
            select(change_comment)
            .where(change_comment.c.read_at.is_(None))
            .order_by(change_comment.c.id)
            .limit(max(1, int(limit)))
        )
        if subject:
            query = query.where(change_comment.c.subject == _subject(subject))
        if exclude_author:
            query = query.where(change_comment.c.author != exclude_author)
        out = []
        for row in conn.execute(query).mappings().all():
            item = comment_view(row)
            item["about"] = _about(conn, row["subject"], row["subject_id"])
            out.append(item)
    return out


def mark_read(engine: Engine, comment_ids: list[int], run_id: int | None) -> int:
    """An AI coach's run read these comments: they no longer show as open."""
    ids = [int(i) for i in comment_ids]
    if not ids:
        return 0
    with engine.begin() as conn:
        return conn.execute(
            update(change_comment)
            .where(change_comment.c.id.in_(ids), change_comment.c.read_at.is_(None))
            .values(read_at=utc_now(), read_run_id=run_id)
        ).rowcount


def answer_comment(
    engine: Engine,
    comment_id: int,
    text: str,
    *,
    run_id: int | None = None,
    subject: str | None = None,
) -> dict[str, Any]:
    """The AI coach's answer to one comment: stored with it, and the comment is read.
    ``subject``: the answer is refused for a comment on another kind of change."""
    body = (text or "").strip()
    if not body:
        raise ValueError("an answer needs text")
    if len(body) > COMMENT_LIMIT:
        raise Refusal("an answer is at most {n} characters", n=COMMENT_LIMIT)
    now = utc_now()
    with engine.begin() as conn:
        row = (
            conn.execute(select(change_comment).where(change_comment.c.id == int(comment_id)))
            .mappings()
            .first()
        )
        if row is None or (subject and row["subject"] != subject):
            raise LookupError(f"no comment {comment_id}")
        conn.execute(
            update(change_comment)
            .where(change_comment.c.id == int(comment_id))
            .values(
                answer=body,
                answered_at=now,
                read_at=row["read_at"] or now,
                read_run_id=row["read_run_id"] or run_id,
            )
        )
    return {
        "id": int(comment_id),
        "subject": row["subject"],
        "subject_id": row["subject_id"],
        "answer": body,
    }


# --- entries -----------------------------------------------------------------------------------


def get(engine: Engine, subject: str, ident: int) -> dict[str, Any]:
    """One applied change in the shared shape."""
    subject = _subject(subject)
    if subject == PLAN_REVISION:
        from vibesynergy.query import plan_revision as revisions

        return revisions.entry(revisions.get(engine, ident, full=False))
    from vibesynergy.query import knowledge

    return knowledge.kb_change_entry(engine, ident)


def latest(engine: Engine, *, subject: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
    """The newest applied changes of both kinds (or one ``subject``), newest first."""
    from vibesynergy.query import knowledge
    from vibesynergy.query import plan_revision as revisions

    limit = max(1, min(int(limit), 50))
    out: list[dict[str, Any]] = []
    if subject in (None, PLAN_REVISION):
        out += [revisions.entry(r) for r in revisions.latest(engine, limit)]
    if subject in (None, KB_CHANGE):
        out += knowledge.kb_change_entries(engine, limit=limit)
    out.sort(key=lambda e: e["at"] or "", reverse=True)
    return out[:limit]


def ref_of(entry: dict[str, Any]) -> tuple[str, int] | None:
    """The applied change a coach feed entry is about, if any: a KB change's entry names it
    (``meta.change``), a plan revision's entry its revision (``meta.plan``)."""
    meta = entry.get("meta") or {}
    found = meta.get("change") or {}
    if found.get("subject") in SUBJECTS and found.get("id"):
        return found["subject"], int(found["id"])
    plan_meta = meta.get("plan") or {}
    if plan_meta.get("action") == "revision" and plan_meta.get("revision"):
        return PLAN_REVISION, int(plan_meta["revision"])
    return None


def attach(engine: Engine, entries: list[dict[str, Any]]) -> None:
    """Give every coach feed entry about an applied change that change as it is now
    (``entry["change"]``: status, whether undo is still possible, the comments), so the
    portal shows the same actions for a plan revision and a KB change."""
    cache: dict[tuple[str, int], dict[str, Any] | None] = {}
    for entry in entries:
        ref = ref_of(entry)
        if ref is None:
            continue
        if ref not in cache:
            try:
                cache[ref] = get(engine, *ref)
            except LookupError:
                cache[ref] = None
        if cache[ref] is not None:
            entry["change"] = cache[ref]
