"""Log in with your own sign-in service (#1139).

``auth_openid``: which person at the service an account is connected to. ``auth_openid_request``:
a sign-in on its way to the service and back. ``auth_openid_ended``: a sign-in the service
ended, or a connection that changed, in the order of ``turn``. Five columns on ``auth_session``
for a session that came through the service. The downgrade ends those sessions: without the
columns nothing would limit them.

Revision ID: 0119
Revises: 0118
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0119"
down_revision = "0118"
branch_labels = None
depends_on = None

LINK, REQUEST, SESSION = "auth_openid", "auth_openid_request", "auth_session"
ENDED = "auth_openid_ended"
COLUMNS = {
    "openid_grant": sa.String(),
    "openid_sid": sa.String(),
    "openid_asking": UTCDateTime(),
    "openid_asker": sa.String(),
    "openid_until": UTCDateTime(),
}


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(SESSION)}


def upgrade() -> None:
    """Safe to run again on a database that has part of it already."""
    there = sa.inspect(op.get_bind()).get_table_names()
    if LINK not in there:
        op.create_table(
            LINK,
            sa.Column("account_id", sa.Integer(), autoincrement=False, nullable=False),
            sa.Column("issuer", sa.String(), nullable=False),
            sa.Column("client_id", sa.String(), nullable=False),
            sa.Column("subject", sa.String(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("connected_at", UTCDateTime(), nullable=False),
            sa.Column("turn", sa.Integer(), nullable=False),
            sa.PrimaryKeyConstraint("account_id", name="pk_auth_openid"),
            sa.ForeignKeyConstraint(
                ["account_id"], ["auth_account.id"], name="fk_auth_openid_account_id_auth_account"
            ),
            sa.UniqueConstraint("issuer", "client_id", "subject", name="uq_auth_openid_subject"),
        )
    if REQUEST not in there:
        op.create_table(
            REQUEST,
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("purpose", sa.String(), nullable=False),
            sa.Column("issuer", sa.String(), nullable=False),
            sa.Column("client_id", sa.String(), nullable=False),
            sa.Column("state", sa.String(), nullable=False),
            sa.Column("nonce", sa.String(), nullable=False),
            sa.Column("verifier", sa.String(), nullable=False),
            sa.Column("next", sa.String(), nullable=False),
            sa.Column("session_id", sa.String()),
            sa.Column("subject", sa.String()),
            sa.Column("name", sa.String()),
            sa.Column("turn", sa.Integer(), nullable=False),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("expires_at", UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_auth_openid_request"),
        )
    if ENDED not in there:
        op.create_table(
            ENDED,
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("turn", sa.Integer(), nullable=False),
            sa.Column("expires_at", UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_auth_openid_ended"),
        )
    # Plain ADD COLUMN, never a batch rebuild of a table others may point at.
    have = _columns()
    for name, kind in COLUMNS.items():
        if name not in have:
            op.add_column(SESSION, sa.Column(name, kind))


def downgrade() -> None:
    have = _columns()
    if "openid_until" in have:
        op.execute(f"DELETE FROM {SESSION} WHERE openid_until IS NOT NULL")
    for name in COLUMNS:
        if name in have:
            op.execute(f"ALTER TABLE {SESSION} DROP COLUMN {name}")
    there = sa.inspect(op.get_bind()).get_table_names()
    for table in (ENDED, REQUEST, LINK):
        if table in there:
            op.drop_table(table)
