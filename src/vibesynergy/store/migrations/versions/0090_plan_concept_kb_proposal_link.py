"""Concept plans (#382) and the proposal behind each knowledge-base version (#81).

``plan_concept`` holds a staged plan for a date range that an AI session writes, checks and
submits: the athlete's request and choices, and the weeks, targets and sessions it would
change, in the shape a plan revision takes. It changes nothing in the plan, the calendar or
a device until it is submitted as one plan revision (``revision_id``). It keeps who wrote
it (``author``), the athlete's message its request rests on (``request_ref``), and the plan
version and the range's rows when it was opened (``plan_version``, ``snapshot``), so a
submit can say what changed in the plan since.

``proposal_id`` on ``kb_article_revision``, ``kb_rule_revision`` and ``kb_source_revision``
names the knowledge-base proposal a version came from (null for a direct write). Existing
versions are linked where an approved or applied proposal has the same target and its
``base_version + 1`` is the version; every other version stays null.

Revision ID: 0090
Revises: 0086
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0090"
down_revision = "0086"
branch_labels = None
depends_on = None

# (revision table, its id column, the proposal kind)
_KB = (
    ("kb_article_revision", "slug", "article"),
    ("kb_rule_revision", "rule_id", "rule"),
    ("kb_source_revision", "source_id", "source"),
)


def upgrade() -> None:
    op.create_table(
        "plan_concept",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("plan_id", sa.String(), nullable=False),
        sa.Column("start", sa.Date(), nullable=False),
        sa.Column("end", sa.Date(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("base", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("request", sa.Text(), nullable=True),
        sa.Column("request_ref", sa.String(), nullable=True),
        sa.Column("plan_version", sa.Integer(), nullable=True),
        sa.Column("snapshot", sa.JSON(), nullable=True),
        sa.Column("choices", sa.JSON(), nullable=True),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("submitted_at", UTCDateTime(), nullable=True),
        sa.Column("revision_id", sa.Integer(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
    )
    op.create_index("ix_plan_concept_status", "plan_concept", ["status"])
    for table, _column, _kind in _KB:
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("proposal_id", sa.String(), nullable=True))
    conn = op.get_bind()
    for table, column, kind in _KB:
        # Only a link that holds without doubt: same target, the version right after the
        # proposal's base version, a proposal that was carried out, and exactly one such.
        match = (
            "FROM kb_proposal p "
            f"WHERE p.kind = :kind AND p.target = {table}.{column} "
            f"AND p.base_version + 1 = {table}.version "
            "AND p.status IN ('approved', 'applied')"
        )
        conn.execute(
            sa.text(
                f"UPDATE {table} SET proposal_id = (SELECT MIN(p.id) {match}) "
                f"WHERE proposal_id IS NULL AND (SELECT COUNT(*) {match}) = 1"
            ),
            {"kind": kind},
        )


def downgrade() -> None:
    for table, _column, _kind in _KB:
        with op.batch_alter_table(table) as batch:
            batch.drop_column("proposal_id")
    op.drop_index("ix_plan_concept_status", table_name="plan_concept")
    op.drop_table("plan_concept")
