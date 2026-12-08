"""A setting per source that the portal sets and every part of the app reads (#425).

``source_setting`` holds small choices about a source, one row per source and name, such
as which RunSynergy trainings come in as events (``runsynergy``, ``roles``: ``coach``,
``athlete``, both or none). No row: the choice was never made.

Revision ID: 0100
Revises: 0099
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0100"
down_revision = "0099"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "source_setting",
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("source", "name"),
    )


def downgrade() -> None:
    op.drop_table("source_setting")
