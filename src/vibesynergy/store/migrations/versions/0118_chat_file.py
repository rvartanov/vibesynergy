"""Photos and files in the chat with the AI coach (#1014).

``chat_file``: one row per photo or file, from the athlete or made by the AI coach.
``chat_file_use``: where it stands, in a message or (without one) in a message field. The files
themselves stand in the data folder (``query.chat_files``). The downgrade drops both tables; the
files stay in the folder, where nothing shows them any more.

Revision ID: 0118
Revises: 0117
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0118"
down_revision = "0117"
branch_labels = None
depends_on = None

FILE, USE = "chat_file", "chat_file_use"


def upgrade() -> None:
    """Safe to run again on a database that has the tables already."""
    there = sa.inspect(op.get_bind()).get_table_names()
    if FILE not in there:
        op.create_table(
            FILE,
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("origin", sa.String(), nullable=False),
            sa.Column("kind", sa.String(), nullable=False),
            sa.Column("name", sa.String()),
            sa.Column("content_type", sa.String(), nullable=False),
            sa.Column("size", sa.Integer(), nullable=False),
            sa.Column("width", sa.Integer()),
            sa.Column("height", sa.Integer()),
            sa.Column("pages", sa.Integer()),
            sa.Column("text", sa.Text()),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("removed_at", UTCDateTime()),
            sa.PrimaryKeyConstraint("id", name="pk_chat_file"),
        )
    if USE not in there:
        op.create_table(
            USE,
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("file_id", sa.String(), nullable=False),
            sa.Column("session_id", sa.Integer(), nullable=False),
            sa.Column("message_id", sa.Integer()),
            sa.PrimaryKeyConstraint("id", name="pk_chat_file_use"),
            sa.ForeignKeyConstraint(
                ["file_id"], ["chat_file.id"], name="fk_chat_file_use_file_id_chat_file"
            ),
            sa.ForeignKeyConstraint(
                ["session_id"],
                ["chat_session.id"],
                name="fk_chat_file_use_session_id_chat_session",
            ),
            sa.ForeignKeyConstraint(
                ["message_id"],
                ["chat_message.id"],
                name="fk_chat_file_use_message_id_chat_message",
            ),
        )
    # Beside the table's check: an upgrade that stopped after the table still gets them.
    op.create_index("ix_chat_file_use_file_id", USE, ["file_id"], if_not_exists=True)
    op.create_index("ix_chat_file_use_message_id", USE, ["message_id"], if_not_exists=True)
    op.create_index(
        "uq_chat_file_use_waiting",
        USE,
        ["session_id", "file_id"],
        unique=True,
        sqlite_where=sa.text("message_id IS NULL"),
        if_not_exists=True,
    )


def downgrade() -> None:
    there = sa.inspect(op.get_bind()).get_table_names()
    for table in (USE, FILE):
        if table in there:
            op.drop_table(table)
