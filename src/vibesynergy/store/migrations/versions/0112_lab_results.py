"""Lab results the athlete types in (#219).

``lab_result``: one measured value of one test on one day, with the lab's own reference range
(per entry, because labs differ). A deleted result keeps its row with ``removed_at`` set, so
the delete can be undone. ``lab_result_change``: every add, change, delete and undo with the
values before and after. The downgrade drops both tables and with them the results.

Revision ID: 0112
Revises: 0111
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0112"
down_revision = "0111"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Safe to run again on a database that has the tables already."""
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "lab_result" not in existing:
        op.create_table(
            "lab_result",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=False),
            sa.Column("date", sa.Date(), nullable=False),
            sa.Column("test_key", sa.String(), nullable=False),
            sa.Column("custom_name", sa.String()),
            sa.Column("value", sa.Float(), nullable=False),
            sa.Column("unit", sa.String(), nullable=False),
            sa.Column("ref_low", sa.Float()),
            sa.Column("ref_high", sa.Float()),
            sa.Column("note", sa.Text()),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("removed_at", UTCDateTime()),
            sa.PrimaryKeyConstraint("id", name="pk_lab_result"),
        )
        op.create_index("ix_lab_result_test_key_date", "lab_result", ["test_key", "date"])
    if "lab_result_change" not in existing:
        op.create_table(
            "lab_result_change",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("result_id", sa.String(), nullable=False),
            sa.Column("action", sa.String(), nullable=False),
            sa.Column("before", sa.JSON()),
            sa.Column("after", sa.JSON()),
            sa.Column("author", sa.String(), nullable=False),
            sa.Column("at", UTCDateTime(), nullable=False),
            sa.ForeignKeyConstraint(
                ["result_id"],
                ["lab_result.id"],
                name="fk_lab_result_change_result_id_lab_result",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_lab_result_change"),
        )
        op.create_index("ix_lab_result_change_result_id", "lab_result_change", ["result_id"])


def downgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    for name in ("lab_result_change", "lab_result"):
        if name in existing:
            op.drop_table(name)
