"""Functions in the chat with the AI coach (#382 step 3b).

- ``chat_session.function``: the function active in the session now (``{"id", "since",
  "message_id", "concept_id"}``), or null. "Make my plan" is the first.
- ``chat_message.form``: the preset choices a message was sent with (``{"function",
  "answers"}``), or null.

Revision ID: 0093
Revises: 0092
"""

import sqlalchemy as sa
from alembic import op

revision = "0093"
down_revision = "0092"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("chat_session") as batch:
        batch.add_column(sa.Column("function", sa.JSON(), nullable=True))
    with op.batch_alter_table("chat_message") as batch:
        batch.add_column(sa.Column("form", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("chat_message") as batch:
        batch.drop_column("form")
    with op.batch_alter_table("chat_session") as batch:
        batch.drop_column("function")
