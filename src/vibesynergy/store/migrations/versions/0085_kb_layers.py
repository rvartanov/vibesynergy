"""Knowledge-base layers and seed bookkeeping (#331, step 3).

``kb_article.layer``: ``product`` (the same for every install; its seed is in the repository,
``docs/kb/seeds.toml``) or ``private`` (the athlete's own, never in the repository). Every
article that exists now is ``product``; the athlete's private articles are made from here on.

``kb_article.supplements``: for a private article, the slug of the product article it adds
to. A private article supplements a product article and never replaces it.

``kb_article.seed_base``: what the last seed sync wrote or found equal for a product article
(title, topic, grade, status, body, rules and sources, with the seed's hash). It is the base
of the three-way merge between the repository's seed and the article as it is now, so a
local edit is kept and a conflict is reported, never overwritten. Empty until the first sync.

Revision ID: 0085
Revises: 0084
"""

import sqlalchemy as sa
from alembic import op

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "kb_article", sa.Column("layer", sa.String(), nullable=False, server_default="product")
    )
    op.add_column("kb_article", sa.Column("supplements", sa.String(), nullable=True))
    op.add_column("kb_article", sa.Column("seed_base", sa.JSON(), nullable=True))


def downgrade() -> None:
    # Plain DROP COLUMN (SQLite 3.35+): a batch copy of kb_article would trip the foreign
    # keys of its rules, sources and revisions.
    op.drop_column("kb_article", "seed_base")
    op.drop_column("kb_article", "supplements")
    op.drop_column("kb_article", "layer")
