"""Limits (#332): lasting conditions the athlete trains around, with their history.

``athlete_limit`` holds one limit: the athlete's own words (``text``, the source), what
VibeSynergy understood from them (``reading``: sports paused, exercises left out or taken
care with, until when; a cache), who made that reading, and whether it is active or ended.
``athlete_limit_change`` keeps every change: old and new text and reading, who, when and the
plan revision it caused. Nothing is filled in: limits start empty.

Revision ID: 0085
Revises: 0084
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "athlete_limit",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("reading", sa.JSON(), nullable=False),
        sa.Column("read_by", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("started_on", sa.Date(), nullable=False),
        sa.Column("ended_on", sa.Date(), nullable=True),
        sa.Column("end_reason", sa.Text(), nullable=True),
        sa.Column("injury_id", sa.String(), nullable=True),
        sa.Column("origin", sa.String(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_table(
        "athlete_limit_change",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("limit_id", sa.String(), sa.ForeignKey("athlete_limit.id"), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("old_text", sa.Text(), nullable=True),
        sa.Column("new_text", sa.Text(), nullable=True),
        sa.Column("old_reading", sa.JSON(), nullable=True),
        sa.Column("new_reading", sa.JSON(), nullable=True),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("at", UTCDateTime(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_athlete_limit_change_limit_id_at", "athlete_limit_change", ["limit_id", "at"]
    )


def downgrade() -> None:
    op.drop_index("ix_athlete_limit_change_limit_id_at", table_name="athlete_limit_change")
    op.drop_table("athlete_limit_change")
    op.drop_table("athlete_limit")
