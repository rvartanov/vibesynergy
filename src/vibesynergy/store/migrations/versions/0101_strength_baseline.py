"""A strength baseline per exercise: a working weight the athlete gave, or a test result (#448).

``strength_baseline`` holds one row per entry: the exercise library's id, the weight in kg
(null: bodyweight), reps, reps in reserve, ``basis`` (``baseline`` or ``test``), the day it
was lifted, a note, who entered it and when. The newest row of an exercise is the starting
point of its next load when the athlete has no recent session of it.

Revision ID: 0101
Revises: 0100
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0101"
down_revision = "0100"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "strength_baseline",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("exercise", sa.String(), nullable=False),
        sa.Column("weight_kg", sa.Float(), nullable=True),
        sa.Column("reps", sa.Integer(), nullable=False),
        sa.Column("rir", sa.Float(), nullable=False),
        sa.Column("basis", sa.String(), nullable=False),
        sa.Column("lifted_on", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_strength_baseline_exercise", "strength_baseline", ["exercise", "lifted_on"])


def downgrade() -> None:
    op.drop_index("ix_strength_baseline_exercise", table_name="strength_baseline")
    op.drop_table("strength_baseline")
