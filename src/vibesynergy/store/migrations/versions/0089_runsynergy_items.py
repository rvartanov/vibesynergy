"""Results and messages from RunSynergy's MCP (#166).

``runsynergy_item``: a Cooper test or race result, or a message with the group coach, as the last
snapshot from RunSynergy's MCP listed it. Rows point to their raw item, so a newer snapshot
replaces them.

Revision ID: 0089
Revises: 0086 (becomes 0088 once 0087 and 0088 are merged)
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0089"
# TODO(#166): set to "0088" once 0087 and 0088 are on main.
down_revision = "0086"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "runsynergy_item",
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("club", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("extra", sa.JSON(), nullable=False),
        sa.Column("raw_item_id", sa.String(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["raw_item_id"],
            ["raw_item.id"],
            name=op.f("fk_runsynergy_item_raw_item_id_raw_item"),
        ),
        sa.PrimaryKeyConstraint("source", "source_id", name=op.f("pk_runsynergy_item")),
    )
    op.create_index(op.f("ix_runsynergy_item_date"), "runsynergy_item", ["date"], unique=False)
    op.create_index(
        op.f("ix_runsynergy_item_raw_item_id"),
        "runsynergy_item",
        ["raw_item_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_runsynergy_item_raw_item_id"), table_name="runsynergy_item")
    op.drop_index(op.f("ix_runsynergy_item_date"), table_name="runsynergy_item")
    op.drop_table("runsynergy_item")
