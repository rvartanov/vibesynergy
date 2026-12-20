"""The rules a knowledge-base note departs from (#331).

``kb_note.departs_from``: a nullable JSON list of rule ids (for example ``["HRV-2"]``) that the
AI coach sets when it judges that a note departs from a method or safety rule. The portal shows
it on the note as a quiet marker. Code never decides that a note departs from a rule; it only
stores and shows what the coach said. Empty (null) on every note that is there.

Plain ADD COLUMN / DROP COLUMN (SQLite 3.35+), no table rebuild. The downgrade drops the
column and with it the markers.

Revision ID: 0111
Revises: 0110
"""

import sqlalchemy as sa
from alembic import op

revision = "0111"
down_revision = "0110"
branch_labels = None
depends_on = None


def _columns(conn) -> set[str]:
    return {r[1] for r in conn.exec_driver_sql('PRAGMA table_info("kb_note")')}


def upgrade() -> None:
    """Safe to run again on a database that has the column already."""
    conn = op.get_bind()
    if "departs_from" not in _columns(conn):
        op.add_column("kb_note", sa.Column("departs_from", sa.JSON()))


def downgrade() -> None:
    conn = op.get_bind()
    if "departs_from" in _columns(conn):
        op.drop_column("kb_note", "departs_from")
