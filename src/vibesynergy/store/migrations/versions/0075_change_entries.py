"""One entry model for applied changes (#236): KB changes next to plan revisions.

``plan_revision_comment`` becomes ``change_comment``, the comments on any applied change:
``subject`` (``plan_revision`` for every existing row) and ``subject_id`` (the old
``revision_id``). ``kb_change`` holds a grounded knowledge-base change applied without
approval; ``kb_proposal.grounds`` keeps why a proposal may apply. Existing rows keep their
ids and contents.

Revision ID: 0075
Revises: 0074
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_plan_revision_comment_revision_id", table_name="plan_revision_comment")
    op.rename_table("plan_revision_comment", "change_comment")
    with op.batch_alter_table("change_comment") as batch:
        batch.add_column(
            sa.Column("subject", sa.String(), nullable=False, server_default="plan_revision")
        )
        batch.alter_column(
            "revision_id",
            new_column_name="subject_id",
            existing_type=sa.Integer(),
            existing_nullable=False,
        )
    op.create_index("ix_change_comment_subject", "change_comment", ["subject", "subject_id"])
    with op.batch_alter_table("kb_proposal") as batch:
        batch.add_column(sa.Column("grounds", sa.JSON()))
    op.create_table(
        "kb_change",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("proposal_id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("target", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("article", sa.String()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("grounds", sa.JSON(), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("diff", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("reverted_at", UTCDateTime()),
        sa.Column("reverted_version", sa.Integer()),
    )
    op.create_index("ix_kb_change_created_at", "kb_change", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_kb_change_created_at", table_name="kb_change")
    op.drop_table("kb_change")
    with op.batch_alter_table("kb_proposal") as batch:
        batch.drop_column("grounds")
    # Comments on other changes than plan revisions have no place in the old table.
    op.execute("DELETE FROM change_comment WHERE subject != 'plan_revision'")
    op.drop_index("ix_change_comment_subject", table_name="change_comment")
    with op.batch_alter_table("change_comment") as batch:
        batch.alter_column(
            "subject_id",
            new_column_name="revision_id",
            existing_type=sa.Integer(),
            existing_nullable=False,
        )
        batch.drop_column("subject")
    op.rename_table("change_comment", "plan_revision_comment")
    op.create_index(
        "ix_plan_revision_comment_revision_id", "plan_revision_comment", ["revision_id"]
    )
