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


def upgrade() -> None:
    with op.batch_alter_table("auth_account") as batch:
        batch.add_column(
            sa.Column("mfa_totp", sa.Boolean(), nullable=False, server_default=sa.text("0"))
        )
        batch.add_column(
            sa.Column("mfa_mail", sa.Boolean(), nullable=False, server_default=sa.text("0"))
        )
    account = sa.table(
        "auth_account", sa.column("mfa", sa.String), sa.column("mfa_totp"), sa.column("mfa_mail")
    )
    op.execute(account.update().where(account.c.mfa == "totp").values(mfa_totp=True))
    op.execute(account.update().where(account.c.mfa == "mail").values(mfa_mail=True))
    with op.batch_alter_table("auth_account") as batch:
        batch.drop_column("mfa")


def downgrade() -> None:
    with op.batch_alter_table("auth_account") as batch:
        batch.add_column(
            sa.Column("mfa", sa.String(), nullable=False, server_default=sa.text("'none'"))
        )
    account = sa.table(
        "auth_account", sa.column("mfa", sa.String), sa.column("mfa_totp"), sa.column("mfa_mail")
    )
    op.execute(account.update().where(account.c.mfa_mail.is_(True)).values(mfa="mail"))
    op.execute(account.update().where(account.c.mfa_totp.is_(True)).values(mfa="totp"))
    with op.batch_alter_table("auth_account") as batch:
        batch.drop_column("mfa_mail")
        batch.drop_column("mfa_totp")
