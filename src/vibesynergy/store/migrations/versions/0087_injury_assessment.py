"""Injury rules, part two (#328): night pain kind, functional limits, a professional's
assessment, an approximate start and retrospective periods.

- ``injury_log.pain_night_kind``: what the night pain is like, when there is any:
  ``positional`` (only when lying on the area, eases when changing position), ``wakes``
  (wakes you whatever the position) or ``constant``. Only positional night pain may still be
  scoped; the other two keep the whole-day rest.
- ``injury_log.functional``: functional limits in the athlete's words (a list: "stairs",
  "lifting the arm").
- ``injury.assessed_by`` / ``assessed_on`` / ``assessed_verdict`` / ``assessed_advice``: a
  physiotherapist or doctor assessed the complaint, with the verdict (``train``: keep
  training, ``avoid``: keep training but avoid named movements, ``rest``) and the advice in
  words.
- ``injury.onset_precision``: how exact the start is (``day``, ``week``, ``month``); NULL is
  a day, as before.
- ``injury_span``: a retrospective period with a range of scores ("between 3 and 6 since
  about October"), without inventing exact dates or daily scores.

Every column is nullable and nothing is filled in: existing complaints and entries keep
their meaning, and unknown stays NULL, never 0.

Revision ID: 0087
Revises: 0086
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0087"
down_revision = "0086"
branch_labels = None
depends_on = None

LOG_COLUMNS = (
    ("pain_night_kind", sa.String()),
    ("functional", sa.JSON()),
)
INJURY_COLUMNS = (
    ("onset_precision", sa.String()),
    ("assessed_by", sa.String()),
    ("assessed_on", sa.Date()),
    ("assessed_verdict", sa.String()),
    ("assessed_advice", sa.Text()),
)


def upgrade() -> None:
    # Plain ADD COLUMNs: the rows that are there stay exactly as they are (all NULL).
    for name, kind in LOG_COLUMNS:
        op.add_column("injury_log", sa.Column(name, kind, nullable=True))
    for name, kind in INJURY_COLUMNS:
        op.add_column("injury", sa.Column(name, kind, nullable=True))
    op.create_table(
        "injury_span",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("injury_id", sa.String(), sa.ForeignKey("injury.id"), nullable=False),
        sa.Column("start", sa.Date(), nullable=False),
        sa.Column("start_precision", sa.String(), nullable=False),
        sa.Column("end", sa.Date(), nullable=True),
        sa.Column("pain_low", sa.Integer(), nullable=True),
        sa.Column("pain_high", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_injury_span_injury_id", "injury_span", ["injury_id"])


def downgrade() -> None:
    op.drop_index("ix_injury_span_injury_id", table_name="injury_span")
    op.drop_table("injury_span")
    with op.batch_alter_table("injury") as batch:
        for name, _ in reversed(INJURY_COLUMNS):
            batch.drop_column(name)
    with op.batch_alter_table("injury_log") as batch:
        for name, _ in reversed(LOG_COLUMNS):
            batch.drop_column(name)
