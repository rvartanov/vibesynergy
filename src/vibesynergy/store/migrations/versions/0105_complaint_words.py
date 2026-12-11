"""Complaints from the athlete's own words (#461): where a log entry came from.

``source_text`` is what the athlete wrote, ``author`` who made the entry (``user`` or
``coach``) and ``advice`` the one line of what it means for training. All three are
nullable: an entry of the old form keeps its meaning and shows in the log without "Your
words". The complaint kind ``illness`` needs no column (``injury.kind`` is free text).

Revision ID: 0105
Revises: 0104
"""

import sqlalchemy as sa
from alembic import op

revision = "0105"
down_revision = "0104"
branch_labels = None
depends_on = None

COLUMNS = (
    ("source_text", sa.Text()),
    ("author", sa.String()),
    ("advice", sa.Text()),
)


def upgrade() -> None:
    # Plain ADD COLUMNs: the rows that are there stay exactly as they are (all NULL).
    for name, kind in COLUMNS:
        op.add_column("injury_log", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("injury_log") as batch:
        for name, _ in reversed(COLUMNS):
            batch.drop_column(name)
