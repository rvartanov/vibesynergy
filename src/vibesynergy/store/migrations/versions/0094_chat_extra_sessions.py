"""Extra chat sessions and the model level per answer (#382 step 3c).

- ``chat_session.set_aside_at``: when an extra session was set aside (hidden from the list
  and from the main session's index; restored by clearing it), or null. Sessions are never
  deleted: plan concepts and changes refer to their messages.
- ``chat_message.level``: the model level an answer of the AI coach ran on (light,
  standard, heavy, or own: a model chosen for the chat itself), or null.

Revision ID: 0094
Revises: 0093
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0094"
down_revision = "0093"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("chat_session") as batch:
        batch.add_column(sa.Column("set_aside_at", UTCDateTime(), nullable=True))
    with op.batch_alter_table("chat_message") as batch:
        batch.add_column(sa.Column("level", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("chat_message") as batch:
        batch.drop_column("level")
    with op.batch_alter_table("chat_session") as batch:
        batch.drop_column("set_aside_at")
