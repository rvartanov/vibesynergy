"""Second step: several methods at once (#548).

``auth_account.mfa`` held one of none | mail | totp. It becomes two flags, ``mfa_totp`` and
``mfa_mail``, that are on independently. Existing accounts keep exactly what they had; the
downgrade keeps the authenticator app when both are on (the old column held only one).

Revision ID: 0107
Revises: 0106
"""

import sqlalchemy as sa
from alembic import op

revision = "0107"
down_revision = "0106"
branch_labels = None
depends_on = None


# Plain ADD COLUMN / DROP COLUMN (SQLite 3.35+), never a batch rebuild: sessions, tokens and
# passkeys point at auth_account, and a rebuild drops the table under those references, which
# fails with foreign keys on. ``foreign_key_check`` confirms nothing was left dangling.


def _add_flags() -> None:
    op.add_column(
        "auth_account",
        sa.Column("mfa_totp", sa.Boolean(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "auth_account",
        sa.Column("mfa_mail", sa.Boolean(), nullable=False, server_default=sa.text("0")),
    )


def _check_references() -> None:
    dangling = op.get_bind().exec_driver_sql("PRAGMA foreign_key_check").all()
    if dangling:
        raise RuntimeError(f"foreign key check failed after migration 0107: {dangling!r}")


def upgrade() -> None:
    _add_flags()
    account = sa.table(
        "auth_account", sa.column("mfa", sa.String), sa.column("mfa_totp"), sa.column("mfa_mail")
    )
    op.execute(account.update().where(account.c.mfa == "totp").values(mfa_totp=True))
    op.execute(account.update().where(account.c.mfa == "mail").values(mfa_mail=True))
    op.execute("ALTER TABLE auth_account DROP COLUMN mfa")
    _check_references()


def downgrade() -> None:
    op.add_column(
        "auth_account",
        sa.Column("mfa", sa.String(), nullable=False, server_default=sa.text("'none'")),
    )
    account = sa.table(
        "auth_account", sa.column("mfa", sa.String), sa.column("mfa_totp"), sa.column("mfa_mail")
    )
    op.execute(account.update().where(account.c.mfa_mail.is_(True)).values(mfa="mail"))
    op.execute(account.update().where(account.c.mfa_totp.is_(True)).values(mfa="totp"))
    op.execute("ALTER TABLE auth_account DROP COLUMN mfa_mail")
    op.execute("ALTER TABLE auth_account DROP COLUMN mfa_totp")
    _check_references()
