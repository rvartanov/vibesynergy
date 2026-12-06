"""Plan changes the athlete agreed to in the chat (#319).

- ``coach_app_setting``: per coach app (an OAuth app or a personal token), whether it may
  apply plan changes the athlete agreed to in the chat. Off for every app: nothing changes
  until the athlete switches it on in Settings.
- ``plan_chat_change``: each change applied that way, once per author and idempotency key,
  with the athlete's words and the call that undoes it.

Revision ID: 0083
Revises: 0082
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "coach_app_setting",
        sa.Column("client_id", sa.String(), nullable=False),
        sa.Column("chat_apply", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("client_id", name=op.f("pk_coach_app_setting")),
    )
    op.create_table(
        "plan_chat_change",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("author_name", sa.String(), nullable=True),
        sa.Column("tool", sa.String(), nullable=False),
        sa.Column("arguments", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("confirmation", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("undo", sa.JSON(), nullable=True),
        sa.Column("undone_at", UTCDateTime(), nullable=True),
        sa.Column("undo_version", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_chat_change")),
        sa.UniqueConstraint("author", "idempotency_key", name="uq_plan_chat_change_author_key"),
    )


def downgrade() -> None:
    op.drop_table("plan_chat_change")
    op.drop_table("coach_app_setting")
