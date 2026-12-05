"""The pattern of a pain entry (#328): optional fields beside the one score.

Before #328 a pain entry was one score (the day's worst) and one ``timing``. Pain that is
short, intermittent and comes with one movement could not be told apart from constant pain
at rest. These columns describe it: the score at rest, during specific movements, during
exercise (with the sport), after exercise, at night (yes/no), how often (intermittent,
frequent, continuous), how long (seconds, minutes, hours, persistent), its character, the
movements that provoke it and the course (better, stable, worse).

Every column is nullable and nothing is filled in: an existing entry keeps its meaning (one
score and its timing), and unknown stays NULL, never 0. ``pain`` stays the day's maximum.

Revision ID: 0081
Revises: 0080
"""

import sqlalchemy as sa
from alembic import op

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None

COLUMNS = (
    ("pain_rest", sa.Integer()),
    ("pain_movement", sa.Integer()),
    ("pain_exercise", sa.Integer()),
    ("pain_exercise_sport", sa.String()),
    ("pain_after", sa.Integer()),
    ("pain_night", sa.Boolean()),
    ("frequency", sa.String()),
    ("duration", sa.String()),
    ("character", sa.JSON()),
    ("provoking", sa.JSON()),
    ("course", sa.String()),
)


def upgrade() -> None:
    # Plain ADD COLUMNs: the rows that are there stay exactly as they are (all NULL).
    for name, kind in COLUMNS:
        op.add_column("injury_log", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("injury_log") as batch:
        for name, _ in reversed(COLUMNS):
            batch.drop_column(name)
