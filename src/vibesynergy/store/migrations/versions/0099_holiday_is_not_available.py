"""A holiday is a time you are not available (#424, part 3).

The event kind ``holiday`` goes: a holiday is a block in the plan, like any time you are not
available, so its rows become kind ``unavailable``. Their name (the reason, such as the
holiday) stays. Only data changes; the table is as it was.

Revision ID: 0099
Revises: 0098
"""

import sqlalchemy as sa
from alembic import op

revision = "0099"
down_revision = "0098"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("UPDATE race SET kind = 'unavailable' WHERE kind = 'holiday'"))


def downgrade() -> None:
    # Which of the "not available" rows were a holiday is not kept: they stay as they are.
    pass
