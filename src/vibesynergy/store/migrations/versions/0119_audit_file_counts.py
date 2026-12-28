"""The audit log keeps how many files a chat answer brought, not what is in them (#1014).

New rows are written that way already (``mcp.server._audit_arguments``); this brings the older
rows of ``vibesynergy_chat_reply`` in line. Only the argument ``files`` changes, from the list to
its length: the row, its other arguments, the files themselves and the conversations stay.
``secure_delete`` has SQLite write zeros over what goes, so it is not left in the free space of
the database file. Backups made before keep it until they expire. The downgrade changes nothing.

Revision ID: 0119
Revises: 0118
"""

import logging

from alembic import op

revision = "0119"
down_revision = "0118"
branch_labels = None
depends_on = None

log = logging.getLogger("vibesynergy.store.migrations")


def upgrade() -> None:
    """Safe to run again: a row that has a number already is left as it is."""
    conn = op.get_bind()
    before = conn.exec_driver_sql("PRAGMA secure_delete").scalar() or 0
    conn.exec_driver_sql("PRAGMA secure_delete = ON")
    try:
        done = conn.exec_driver_sql(
            "UPDATE audit_log SET detail = json_set(detail, '$.arguments.files',"
            " json_array_length(detail, '$.arguments.files'))"
            " WHERE action = 'vibesynergy_chat_reply'"
            " AND json_type(detail, '$.arguments.files') = 'array'"
        ).rowcount
    finally:
        conn.exec_driver_sql(f"PRAGMA secure_delete = {int(before)}")
    log.info("audit log: %d rows keep the number of files instead of their content", done)


def downgrade() -> None:
    """What was in the files is not in the database any more, so there is nothing to put back."""
