"""The athlete's own load estimate for an event or a repeating series (#451).

New nullable column ``race.load`` (``easy``, ``moderate`` or ``hard``): it starts the
estimate of a group training, a training you give or a ``tocht`` instead of the kind's
default in the KB article ``event-kinds``; what was measured on its done dates refines it.
No data changes.

Revision ID: 0103
Revises: 0102
"""

import sqlalchemy as sa
from alembic import op

revision = "0103"
down_revision = "0102"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("race", sa.Column("load", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("race") as batch:
        batch.drop_column("load")
