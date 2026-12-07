"""A model per task instead of model levels (#421): ``chat_message.level`` goes.

The answer's model level (light, medium, heavy or own) was shown in its cost line. With a
model per task the levels are gone; the task and model a turn ran on stay in its run record
(``coach_run.harness``).

Revision ID: 0097
Revises: 0096
"""

import sqlalchemy as sa
from alembic import op

revision = "0097"
down_revision = "0096"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("chat_message") as batch:
        batch.drop_column("level")


def downgrade() -> None:
    with op.batch_alter_table("chat_message") as batch:
        batch.add_column(sa.Column("level", sa.String(), nullable=True))
