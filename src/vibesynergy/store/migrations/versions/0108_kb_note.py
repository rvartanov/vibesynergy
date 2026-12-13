"""Notes on knowledge-base articles (#331, wiki step 1).

``kb_note``: a short text the athlete (or the athlete's coach) adds to an article to steer how
it applies to this athlete. It supplements the article and never replaces it. A note is
removed by setting ``deleted_at`` (so the change log can undo it).

A private article that only supplemented a product article (``supplements`` set) is the
same thing as a note, so a short one becomes a note on that product article: its text,
author and timestamps are kept. A private article stays a private (custom) article, with
its link in ``supplements``, when it is any of:

- long (more than ``LONG_CHARS`` characters): a rewrite rather than a remark;
- structured (a Markdown heading): it is an article of its own;
- carrying rules or sources of its own, with a proposal still waiting, not in use (draft or
  archived), or empty.

A migrated note keeps what the article was in ``origin`` (its row and its versions), so the
downgrade puts back exactly the articles that were there. A note made after the upgrade has
no ``origin`` and is dropped with the table by the downgrade.

Revision ID: 0108
Revises: 0107
"""

import json
import re
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0108"
down_revision = "0107"
branch_labels = None
depends_on = None

LONG_CHARS = 1500
_HEADING = re.compile(r"^ {0,3}#{1,6}(\s|$)", re.MULTILINE)

_ARTICLE_COLUMNS = (
    "id",
    "slug",
    "topic",
    "title",
    "body_md",
    "evidence_grade",
    "status",
    "version",
    "created_at",
    "updated_at",
    "author",
    "layer",
    "supplements",
    "seed_base",
)
_REVISION_COLUMNS = (
    "article_id",
    "version",
    "slug",
    "topic",
    "title",
    "body_md",
    "evidence_grade",
    "status",
    "author",
    "created_at",
    "proposal_id",
)


def becomes_note(body_md: str) -> bool:
    """Short, no heading: a remark on the product article rather than an article."""
    body = (body_md or "").strip()
    return bool(body) and len(body) <= LONG_CHARS and not _HEADING.search(body)


def upgrade() -> None:
    op.create_table(
        "kb_note",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("article_id", sa.String(), sa.ForeignKey("kb_article.id"), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("deleted_at", UTCDateTime()),
        sa.Column("origin", sa.JSON()),
    )
    op.create_index("ix_kb_note_article_id", "kb_note", ["article_id"])
    conn = op.get_bind()
    columns = ", ".join(_ARTICLE_COLUMNS)
    candidates = (
        conn.exec_driver_sql(
            f"SELECT {columns} FROM kb_article WHERE layer = 'private'"
            " AND status = 'active' AND supplements IS NOT NULL ORDER BY created_at, id"
        )
        .mappings()
        .all()
    )
    for article in candidates:
        if not becomes_note(article["body_md"]):
            continue
        target = conn.exec_driver_sql(
            "SELECT id FROM kb_article WHERE slug = ? AND layer = 'product'",
            (article["supplements"],),
        ).scalar()
        if target is None:
            continue  # nothing to attach to: stays an article of its own
        if _has_own_parts(conn, article):
            continue
        revisions = [
            dict(row)
            for row in conn.exec_driver_sql(
                f"SELECT {', '.join(_REVISION_COLUMNS)} FROM kb_article_revision"
                " WHERE article_id = ? ORDER BY version",
                (article["id"],),
            )
            .mappings()
            .all()
        ]
        origin = {"article": dict(article), "revisions": revisions}
        conn.execute(
            sa.text(
                "INSERT INTO kb_note (id, article_id, text, author, created_at, updated_at,"
                " deleted_at, origin) VALUES (:id, :target, :text, :author, :created, :updated,"
                " NULL, :origin)"
            ),
            {
                "id": f"kbnote_{uuid4().hex}",
                "target": target,
                "text": article["body_md"].strip(),
                "author": article["author"],
                "created": article["created_at"],
                "updated": article["updated_at"],
                "origin": json.dumps(origin),
            },
        )
        conn.exec_driver_sql(
            "DELETE FROM kb_article_revision WHERE article_id = ?", (article["id"],)
        )
        conn.exec_driver_sql("DELETE FROM kb_article WHERE id = ?", (article["id"],))
    _check_references()


def downgrade() -> None:
    conn = op.get_bind()
    rows = conn.exec_driver_sql(
        "SELECT origin FROM kb_note WHERE origin IS NOT NULL ORDER BY created_at, id"
    ).all()
    for (raw,) in rows:
        origin = json.loads(raw) if isinstance(raw, str) else raw
        article = origin["article"]
        names = ", ".join(article)
        marks = ", ".join("?" for _ in article)
        conn.exec_driver_sql(
            f"INSERT INTO kb_article ({names}) VALUES ({marks})",
            tuple(_stored(v) for v in article.values()),
        )
        for revision_row in origin["revisions"]:
            names = ", ".join(revision_row)
            marks = ", ".join("?" for _ in revision_row)
            conn.exec_driver_sql(
                f"INSERT INTO kb_article_revision ({names}) VALUES ({marks})",
                tuple(_stored(v) for v in revision_row.values()),
            )
    op.drop_index("ix_kb_note_article_id", table_name="kb_note")
    op.drop_table("kb_note")
    _check_references()


def _has_own_parts(conn, article) -> bool:
    """Rules or sources of its own, or a proposal still waiting for it: not a mere remark."""
    for table in ("kb_rule", "kb_source"):
        found = conn.exec_driver_sql(
            f"SELECT 1 FROM {table} WHERE article_id = ? LIMIT 1",
            (article["id"],),
        ).first()
        if found:
            return True
    waiting = conn.exec_driver_sql(
        "SELECT 1 FROM kb_proposal WHERE kind = 'article' AND target = ? AND status = 'pending'"
        " LIMIT 1",
        (article["slug"],),
    ).first()
    return bool(waiting)


def _stored(value):
    return json.dumps(value) if isinstance(value, dict | list) else value


def _check_references() -> None:
    dangling = op.get_bind().exec_driver_sql("PRAGMA foreign_key_check").all()
    if dangling:
        raise RuntimeError(f"foreign key check failed after migration 0108: {dangling!r}")
