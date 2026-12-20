"""Notes on knowledge-base articles (#331, wiki step 1).

A shipped article is read-only. The athlete, or the athlete's coach, steers how it applies to
this athlete with a note: free text with an author and a date, changed or removed later. A
note supplements an article; it never overrides a method or a safety rule. The AI coach reads
an article together with its notes (``context_lines``).

Every note change is applied at once and logged like the other knowledge-base changes: a
``kb_change`` row (kind ``note``) with a feed entry, a notice, an undo ("Herstellen") and
comments. Undo restores the previous state only while the logged version is current.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine

from vibesynergy.core.ids import new_id
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import knowledge, text_diff
from vibesynergy.store.schema import kb_article, kb_change, kb_note, kb_rule

NOTE_MAX = 4000
KIND = "note"
LABEL = (
    "Notes supplement this article for this athlete. They do not override a method or a "
    "safety rule: where a note departs from one, follow the method or the rule and say so."
)
REASONS = {
    "add": "Note added.",
    "edit": "Note changed.",
    "remove": "Note removed.",
}


def _text(value: str | None) -> str:
    out = (value or "").strip()
    if not out:
        raise ValueError("a note needs text")
    if len(out) > NOTE_MAX:
        raise ValueError(f"a note is at most {NOTE_MAX} characters")
    return out


def _departs(conn: Connection, value: list[str] | None) -> list[str] | None:
    """The rule ids the AI coach says a note departs from, as stored (their own spelling).

    Code only checks that each id is a rule that exists; whether a note really departs from
    it is the coach's judgement. No ids gives None."""
    if value is None:
        return None
    if isinstance(value, str) or not isinstance(value, list | tuple):
        raise ValueError("departs_from is a list of rule ids")
    out: list[str] = []
    for raw in value:
        wanted = knowledge._rule_id(raw if isinstance(raw, str) else None)
        found = conn.execute(
            select(kb_rule.c.id).where(func.upper(kb_rule.c.id) == wanted.upper())
        ).scalar()
        if found is None:
            raise ValueError(f"no rule {wanted}")
        if found not in out:
            out.append(found)
    return out or None


def _view(row: Mapping[Any, Any], slug: str | None = None) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "text": row["text"],
        "author": row["author"],
        "created_at": knowledge._iso(row["created_at"]),
        "updated_at": knowledge._iso(row["updated_at"]),
        "departs_from": list(row["departs_from"] or []),
    }
    if slug is not None:
        out["article"] = slug
    return out


def notes_of(conn: Connection, article_id: str) -> list[dict[str, Any]]:
    """The live notes of one article, oldest first."""
    rows = (
        conn.execute(
            select(kb_note)
            .where(kb_note.c.article_id == article_id, kb_note.c.deleted_at.is_(None))
            .order_by(kb_note.c.created_at, kb_note.c.id)
        )
        .mappings()
        .all()
    )
    return [_view(row) for row in rows]


def list_notes(engine: Engine, slug: str | None = None) -> dict[str, Any]:
    """The live notes of one article, or of every article in use that has any."""
    with engine.connect() as conn:
        if slug is not None:
            article = knowledge._article_by_slug(conn, knowledge._slug(slug))
            return {"article": article["slug"], "notes": notes_of(conn, article["id"])}
        rows = (
            conn.execute(
                select(kb_note, kb_article.c.slug)
                .join(kb_article, kb_article.c.id == kb_note.c.article_id)
                .where(kb_note.c.deleted_at.is_(None), kb_article.c.status == knowledge.ACTIVE)
                .order_by(kb_article.c.slug, kb_note.c.created_at, kb_note.c.id)
            )
            .mappings()
            .all()
        )
        return {"notes": [_view(row, row["slug"]) for row in rows]}


def context_lines(conn: Connection, article_id: str) -> list[str]:
    """One line per live note for the AI coach: author, date and text."""
    return [
        f"- {note['author']}, {str(note['created_at'])[:10]}: {' '.join(note['text'].split())}"
        + (
            f" (marked as departing from {', '.join(note['departs_from'])})"
            if note["departs_from"]
            else ""
        )
        for note in notes_of(conn, article_id)
    ]


def context_block(engine: Engine, slug: str) -> str:
    """The notes of an article in use as a block to put after its text, labelled as
    supplements; empty when there are none."""
    try:
        with engine.connect() as conn:
            article = knowledge._article_by_slug(conn, slug)
            if not knowledge.in_use(article["status"]):
                return ""
            lines = context_lines(conn, article["id"])
    except LookupError:
        return ""
    if not lines:
        return ""
    return "Notes on this article (" + LABEL + ")\n" + "\n".join(lines)


def _note(conn: Connection, note_id: str):
    row = (
        conn.execute(select(kb_note).where(kb_note.c.id == str(note_id).strip())).mappings().first()
    )
    if row is None:
        raise LookupError(f"no note {note_id}")
    return row


def _log(
    conn: Connection,
    *,
    op: str,
    note: Mapping[Any, Any],
    article: Mapping[Any, Any],
    author: str,
    before: str | None,
    after: str | None,
    reason: str | None,
    version: int,
    departs_before: list[str] | None = None,
    departs_after: list[str] | None = None,
) -> int:
    """The change-log row and the feed entry of one note change."""
    now = utc_now()
    title = f"Note: {article['title']}"[:200]
    diff = [
        {
            "field": "text",
            "type": "text",
            "lines": text_diff.lines(before or "", after or "", context=0),
        }
    ]
    if departs_before != departs_after:
        diff.append(
            {
                "field": "departs_from",
                "type": "text",
                "lines": text_diff.lines(
                    "\n".join(departs_before or []), "\n".join(departs_after or []), context=0
                ),
            }
        )
    change_id = conn.execute(
        kb_change.insert()
        .values(
            proposal_id=new_id("kbnote"),
            kind=KIND,
            target=note["id"],
            title=title,
            article=article["slug"],
            created_at=now,
            author=author,
            reason=(reason or REASONS[op]).strip()[:2000],
            grounds={
                "note": {
                    "op": op,
                    "before": before,
                    "after": after,
                    "departs_before": departs_before,
                    "departs_after": departs_after,
                }
            },
            base_version=version - 1,
            version=version,
            diff=diff,
            status="applied",
        )
        .returning(kb_change.c.id)
    ).scalar_one()
    knowledge._feed_kb(
        conn,
        author=author,
        text_value=f"Kennisbank aangepast: {title}\n{reason or REASONS[op]}",
        meta={
            "action": "kb.change",
            "change": {"subject": "kb_change", "id": change_id},
            "kb": {"kind": KIND, "target": note["id"], "title": title, "version": version},
        },
    )
    return int(change_id)


def _update(conn: Connection, note_id: str, version: int, **values: Any) -> int:
    result = conn.execute(
        kb_note.update()
        .where(kb_note.c.id == note_id, kb_note.c.version == version)
        .values(**values, version=version + 1, updated_at=utc_now())
    )
    if result.rowcount != 1:
        raise knowledge.KnowledgeError(
            "the note changed again since this change", code="changed_since"
        )
    return version + 1


def add_note(
    engine: Engine,
    slug: str,
    text: str,
    *,
    author: str,
    reason: str | None = None,
    departs_from: list[str] | None = None,
) -> dict[str, Any]:
    """Add a note to an article (any article in use or not, shipped or the athlete's own).
    ``departs_from``: the rule ids the AI coach says the note departs from (shown on the note)."""
    author = knowledge._author(author)
    body = _text(text)
    with engine.begin() as conn:
        article = knowledge._article_by_slug(conn, knowledge._slug(slug))
        departs = _departs(conn, departs_from)
        now = utc_now()
        note_id = new_id("kbnote")
        conn.execute(
            kb_note.insert().values(
                id=note_id,
                article_id=article["id"],
                text=body,
                author=author,
                created_at=now,
                updated_at=now,
                departs_from=departs,
            )
        )
        row = _note(conn, note_id)
        change = _log(
            conn,
            op="add",
            version=row["version"],
            note=row,
            article=article,
            author=author,
            before=None,
            after=body,
            reason=reason,
            departs_after=departs,
        )
    return {**_view(row, article["slug"]), "change": change}


def edit_note(
    engine: Engine,
    note_id: str,
    text: str | None = None,
    *,
    author: str,
    reason: str | None = None,
    departs_from: list[str] | None = None,
) -> dict[str, Any]:
    """Change the text of a live note and/or the rules it departs from; the author of the
    change is logged, the note keeps its first author. ``text`` None keeps the text;
    ``departs_from`` None keeps the marker and an empty list clears it."""
    author = knowledge._author(author)
    if text is None and departs_from is None:
        raise ValueError("give the new text or departs_from")
    with engine.begin() as conn:
        row = _note(conn, note_id)
        if row["deleted_at"] is not None:
            raise LookupError(f"no note {note_id}")
        body = row["text"] if text is None else _text(text)
        old_departs = list(row["departs_from"] or []) or None
        departs = old_departs if departs_from is None else _departs(conn, departs_from)
        if row["text"] == body and old_departs == departs:
            raise ValueError("this changes nothing: the note already says this")
        article = (
            conn.execute(select(kb_article).where(kb_article.c.id == row["article_id"]))
            .mappings()
            .one()
        )
        version = _update(conn, row["id"], row["version"], text=body, departs_from=departs)
        change = _log(
            conn,
            op="edit",
            version=version,
            note=row,
            article=article,
            author=author,
            before=row["text"],
            after=body,
            reason=reason,
            departs_before=old_departs,
            departs_after=departs,
        )
        updated = _note(conn, row["id"])
    return {**_view(updated, article["slug"]), "change": change}


def remove_note(
    engine: Engine, note_id: str, *, author: str, reason: str | None = None
) -> dict[str, Any]:
    """Remove a note (kept out of sight; the undo brings it back)."""
    author = knowledge._author(author)
    with engine.begin() as conn:
        row = _note(conn, note_id)
        if row["deleted_at"] is not None:
            raise LookupError(f"no note {note_id}")
        article = (
            conn.execute(select(kb_article).where(kb_article.c.id == row["article_id"]))
            .mappings()
            .one()
        )
        version = _update(conn, row["id"], row["version"], deleted_at=utc_now())
        change = _log(
            conn,
            op="remove",
            version=version,
            note=row,
            article=article,
            author=author,
            before=row["text"],
            after=None,
            reason=reason,
        )
    return {"removed": row["id"], "article": article["slug"], "change": change}


def undo_state(conn: Connection, change: Mapping[Any, Any]) -> dict[str, Any]:
    """Can "Herstellen" undo this note change now: only while the note is as the change left
    it."""
    version = conn.execute(
        select(kb_note.c.version).where(kb_note.c.id == change["target"])
    ).scalar()
    ok = version == change["version"] and change["status"] == "applied"
    return {"available": True} if ok else {"available": False, "why": "changed_since"}


def revert(engine: Engine, change: Mapping[Any, Any], *, author: str) -> dict[str, Any]:
    """Undo one note change (``knowledge.revert_change``)."""
    state = (change["grounds"] or {}).get("note") or {}
    now = utc_now()
    with engine.begin() as conn:
        op = state["op"]
        values: dict[str, Any]
        if op == "add":
            values = {"deleted_at": now}
        elif op == "edit":
            values = {"text": state["before"]}
            if "departs_before" in state:  # older log entries have none
                values["departs_from"] = state["departs_before"]
        else:
            values = {"deleted_at": None}
        version = _update(conn, change["target"], change["version"], **values)
        conn.execute(
            kb_change.update()
            .where(kb_change.c.id == change["id"])
            .values(status="reverted", reverted_at=now, reverted_version=version)
        )
        knowledge._feed_kb(
            conn,
            author=author,
            text_value=f"Kennisbank hersteld: {change['title']}",
            meta={
                "action": "kb.change_revert",
                "change": {"subject": "kb_change", "id": int(change["id"])},
                "kb": {"kind": KIND, "target": change["target"], "title": change["title"]},
            },
        )
    return {"change": int(change["id"]), "version": version, "restored": change["base_version"]}
