"""Drafts of the athlete's own plan changes (#245).

``plan_draft`` holds a builder-settings or race/event edit the athlete saved as a draft
("Opslaan als concept") instead of carrying it out. One draft per subject: ``settings``, a
race or event (``race:<id>``) or a new race or event (``race:new:<token>``). Nothing else
reads it: the replan fingerprint, the plan, the mirrors, Garmin and iCal ignore drafts.

Revision ID: 0076
Revises: 0075
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "plan_draft",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("subject", sa.String(), nullable=False, unique=True),
        sa.Column("edit", sa.JSON(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("plan_draft")
