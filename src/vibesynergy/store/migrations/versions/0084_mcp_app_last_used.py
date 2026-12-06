"""Last use of each connected MCP app (#345).

``oauth_client.last_used_at``: the time of the last authenticated MCP call of the app,
refreshed at most once a minute. (Personal tokens already had ``mcp_pat.last_used_at``.)

Revision ID: 0084
Revises: 0083
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("oauth_client") as batch:
        batch.add_column(sa.Column("last_used_at", UTCDateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("oauth_client") as batch:
        batch.drop_column("last_used_at")
