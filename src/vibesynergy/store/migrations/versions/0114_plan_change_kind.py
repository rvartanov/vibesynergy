"""On whose word a plan change was applied (#844).

``plan_chat_change.kind``: ``chat`` (the athlete agreed to it in a chat, #319; every row that
is there) or ``full_ai`` (the AI coach made it by itself in full AI mode).

Plain ADD COLUMN / DROP COLUMN (SQLite 3.35+), no table rebuild. Without
the column a ``full_ai`` row would read as agreed by the athlete, so the downgrade says in its
words that it was not, and takes its Undo away. The rows stay: messages in the chat refer to
them by id.

Revision ID: 0114
Revises: 0113
"""

import sqlalchemy as sa
from alembic import op

revision = "0114"
down_revision = "0113"
branch_labels = None
depends_on = None


def _columns(conn) -> set[str]:
    return {r[1] for r in conn.exec_driver_sql('PRAGMA table_info("plan_chat_change")')}


def upgrade() -> None:
    """Safe to run again on a database that has the column already."""
    if "kind" not in _columns(op.get_bind()):
        op.add_column(
            "plan_chat_change",
            sa.Column("kind", sa.String(), nullable=False, server_default="chat"),
        )


def downgrade() -> None:
    conn = op.get_bind()
    if "kind" in _columns(conn):
        conn.exec_driver_sql(
            "UPDATE plan_chat_change SET confirmation = 'full AI mode, not agreed in a chat', "
            "undo = NULL WHERE kind = 'full_ai'"
        )
        op.drop_column("plan_chat_change", "kind")
