"""Indoor rides sent to Garmin (#477): the ledger of what VibeSynergy uploaded.

One row per intervals.icu activity: the file's hash, the Garmin activity id read back after the
upload, the state and the reason of a failure. Only a row with a Garmin id can be taken off
Garmin again, so VibeSynergy never touches an activity of the athlete's own.

Revision ID: 0106
Revises: 0105
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0106"
down_revision = "0105"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "garmin_upload_ledger",
        sa.Column("icu_activity_id", sa.String(), primary_key=True),
        sa.Column("file_sha256", sa.String(64)),
        sa.Column("garmin_activity_id", sa.Integer()),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("start_utc", UTCDateTime()),
        sa.Column("elapsed_s", sa.Float()),
        sa.Column("name", sa.String()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("garmin_upload_ledger")
