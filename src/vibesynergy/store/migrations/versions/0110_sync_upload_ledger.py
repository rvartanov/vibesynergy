"""The ledger of "Send missing activities" for the targets after Garmin (#559, Strava).

One row per target and activity: the file's hash, the id the target gave the copy (for Strava
the upload id and the activity id, as text: Strava ids do not fit a 32-bit integer), the state
and the reason of a failure. Garmin keeps ``garmin_upload_ledger``. A new table only; nothing
else changes.

Revision ID: 0110
Revises: 0109
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0110"
down_revision = "0109"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sync_upload_ledger",
        sa.Column("target", sa.String(), primary_key=True),
        sa.Column("activity_key", sa.String(), primary_key=True),
        sa.Column("file_sha256", sa.String(64)),
        sa.Column("remote_id", sa.String()),
        sa.Column("upload_id", sa.String()),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("start_utc", UTCDateTime()),
        sa.Column("elapsed_s", sa.Float()),
        sa.Column("name", sa.String()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("sync_upload_ledger")
