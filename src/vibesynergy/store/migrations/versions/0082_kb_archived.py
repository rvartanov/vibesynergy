"""Knowledge-base articles out of use are ``archived`` (#331), and search finds only text in use.

Before #331 an article out of use had the status ``retired``. Everything that reads the
knowledge base now treats ``archived`` as out of use everywhere: search, the handbook index
and its rule ids, the booklet, the plan export, the lint and every coach context. An archived
article is still read by its slug, with every version. ``retired`` is still accepted when
written and is stored as ``archived``.

This moves the current rows from ``retired`` to ``archived``. The versions keep the status
they were written with (history); bringing one back reads ``retired`` as ``archived``.

The search index ``kb_fts`` (derived, created on use) held the text of every article, rule
and source, also those out of use. It is emptied here and rebuilt on the next search with
only the articles in use, their active rules and their sources.

Revision ID: 0082
Revises: 0081
"""

import sqlalchemy as sa
from alembic import op

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None


def _drop_index(conn) -> None:
    if sa.inspect(conn).has_table("kb_fts"):
        conn.execute(sa.text("DELETE FROM kb_fts"))


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE kb_article SET status = 'archived' WHERE status = 'retired'"))
    _drop_index(conn)


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE kb_article SET status = 'retired' WHERE status = 'archived'"))
    _drop_index(conn)
