"""The replan task (#229, phase 3): the AI coach's tuning of a revision, and read comments.

``plan_revision.tuning`` lists the AI coach's fine-tuning of a revision after the builder
applied it (when, by whom, why, in which plan version, what it changed): the tuned items are
part of the revision's own changes, so one undo still reverts all of it.
``plan_revision_comment`` gets ``read_at`` and ``read_run_id`` (the replan run that read the
comment) and ``answer`` with ``answered_at`` (the AI coach's answer to it). No existing row
changes.

Revision ID: 0074
Revises: 0073
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("plan_revision") as batch:
        batch.add_column(sa.Column("tuning", sa.JSON()))
    with op.batch_alter_table("plan_revision_comment") as batch:
        batch.add_column(sa.Column("read_at", UTCDateTime()))
        batch.add_column(sa.Column("read_run_id", sa.Integer()))
        batch.add_column(sa.Column("answer", sa.Text()))
        batch.add_column(sa.Column("answered_at", UTCDateTime()))


def downgrade() -> None:
    with op.batch_alter_table("plan_revision_comment") as batch:
        batch.drop_column("answered_at")
        batch.drop_column("answer")
        batch.drop_column("read_run_id")
        batch.drop_column("read_at")
    with op.batch_alter_table("plan_revision") as batch:
        batch.drop_column("tuning")
