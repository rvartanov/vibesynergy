"""Media visibility, a public id and the upload transfer table (#624, media PR 2).

- ``media_item.visibility``: ``private`` (only you, in the portal; also an MCP agent with the
  ``media.read`` right), ``share`` (also on share links) or ``public_candidate`` (also on share
  links, and the only value that may later be offered for publishing). New rows default to
  ``private``. Every row that is there is set to ``share``: until now a share link showed every
  photo that was not removed, and that does not change.
- ``media_item.public_id``: a stable opaque ``med_`` alias of the row's own id, the id that
  share links and MCP show. The row's own id keeps working everywhere. The backfill derives
  the alias from the id (SHA-256 of a fixed label and the id, first 32 hex digits), so it is
  the same on every run and on every copy of the data; only rows without one are touched, so
  running it again changes nothing. A new row gets a random one.
- ``media_change.detail``: what a caption or visibility change was and replaced (JSON), so a
  change can be undone.
- ``media_transfer``: an upload in progress (used by the upload transfer of PR 3, so that PR
  needs no migration). Empty until then.

Plain ADD COLUMN / DROP COLUMN (SQLite 3.35+), no table rebuild. The whole migration runs in
one transaction: a failure leaves the database as it was.

Downgrade drops ``visibility``, so after a rollback a share link shows every item again,
including those that were private. Before downgrading, revoke the share links on the
activities page.

Revision ID: 0109
Revises: 0108
"""

import hashlib

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0109"
down_revision = "0108"
branch_labels = None
depends_on = None

ALIAS_LABEL = "vibesynergy.media.public-id:"


def public_id_for(media_id: str) -> str:
    """The deterministic alias of an existing row's id."""
    return "med_" + hashlib.sha256((ALIAS_LABEL + media_id).encode()).hexdigest()[:32]


def _begin_migration(conn) -> None:
    # pysqlite's legacy transaction mode starts a transaction on DML, but not DDL.
    conn.exec_driver_sql("UPDATE alembic_version SET version_num = version_num WHERE 0")


def _columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.exec_driver_sql(f'PRAGMA table_info("{table}")')}


def upgrade() -> None:
    """Safe to run again on a database that has it already: what is there is left alone."""
    conn = op.get_bind()
    _begin_migration(conn)
    if "visibility" not in _columns(conn, "media_item"):
        op.add_column(
            "media_item",
            sa.Column("visibility", sa.String(), nullable=False, server_default="private"),
        )
        # What a share link showed until now stays shown.
        conn.exec_driver_sql("UPDATE media_item SET visibility = 'share'")
    if "public_id" not in _columns(conn, "media_item"):
        op.add_column("media_item", sa.Column("public_id", sa.String(), nullable=True))
    if "detail" not in _columns(conn, "media_change"):
        op.add_column("media_change", sa.Column("detail", sa.JSON(), nullable=True))
    ids = [
        r[0]
        for r in conn.exec_driver_sql(
            "SELECT id FROM media_item WHERE public_id IS NULL ORDER BY id"
        )
    ]
    for media_id in ids:
        conn.exec_driver_sql(
            "UPDATE media_item SET public_id = ? WHERE id = ? AND public_id IS NULL",
            (public_id_for(media_id), media_id),
        )
    conn.exec_driver_sql(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_media_item_public_id ON media_item (public_id)"
    )
    if _columns(conn, "media_transfer"):
        return
    op.create_table(
        "media_transfer",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column("group_id", sa.String(), nullable=False),
        sa.Column("media_id", sa.String()),
        sa.Column("extension", sa.String()),
        sa.Column("content_type", sa.String()),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("offset", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("caption", sa.String()),
        sa.Column("visibility", sa.String(), nullable=False, server_default="private"),
        sa.Column("strip_location", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("client", sa.String()),
        sa.Column("state", sa.String(), nullable=False, server_default="open"),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("expires_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ux_media_transfer_token_hash", "media_transfer", ["token_hash"], unique=True)
    op.create_index("ix_media_transfer_group_id", "media_transfer", ["group_id"])


def downgrade() -> None:
    _begin_migration(op.get_bind())
    op.drop_index("ix_media_transfer_group_id", table_name="media_transfer")
    op.drop_index("ux_media_transfer_token_hash", table_name="media_transfer")
    op.drop_table("media_transfer")
    op.drop_index("ux_media_item_public_id", table_name="media_item")
    op.execute("ALTER TABLE media_change DROP COLUMN detail")
    op.execute("ALTER TABLE media_item DROP COLUMN public_id")
    op.execute("ALTER TABLE media_item DROP COLUMN visibility")
