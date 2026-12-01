"""The season layer (#229, phase 2): hours per sport on a plan week, and plan revisions.

``plan_week.hours`` holds a week's planned hours per sport (``{"run": 3.5}``); the existing
``hours_label`` stays the week's short label. ``plan_revision`` keeps each rewrite of the
season: every week, target and session it changed in one plan version, with the state
before and after, so it can be shown and reverted as one. ``plan_revision_comment`` holds
the athlete's comments on a revision. No existing row changes.

Revision ID: 0073
Revises: 0072
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("plan_week") as batch:
        batch.add_column(sa.Column("hours", sa.JSON()))
    op.create_table(
        "plan_revision",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("plan_id", sa.String(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("cause", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=False),
        sa.Column("flags", sa.JSON(), nullable=False),
        sa.Column("reverted_at", UTCDateTime()),
        sa.Column("reverted_version", sa.Integer()),
    )
    op.create_index("ix_plan_revision_plan_id", "plan_revision", ["plan_id", "id"])
    op.create_table(
        "plan_revision_comment",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("revision_id", sa.Integer(), nullable=False),
        sa.Column("at", UTCDateTime(), nullable=False),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
    )
    op.create_index(
        "ix_plan_revision_comment_revision_id", "plan_revision_comment", ["revision_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_plan_revision_comment_revision_id", table_name="plan_revision_comment")
    op.drop_table("plan_revision_comment")
    op.drop_index("ix_plan_revision_plan_id", table_name="plan_revision")
    op.drop_table("plan_revision")
    with op.batch_alter_table("plan_week") as batch:
        batch.drop_column("hours")
