"""Garmin's lactate threshold speed read in its real unit (#320).

Garmin keeps the running lactate threshold speed (the profile's ``lactateThresholdSpeed``
and the ``speed`` series of its threshold history) as m/s divided by ten. VibeSynergy read
it as seconds per metre and stored ``speed * 1000`` as the pace in s/km. The right pace is
``100 / speed``, so a stored pace ``p`` becomes ``100_000 / p``. The same formula turns it
back, which is also the downgrade.

Converted in place, only rows that came from Garmin:

- ``daily_metric`` and ``daily_unified``: ``fitness.lactate_threshold.pace``;
- ``zone_set`` kind ``lt``: ``extra.pace_s_per_km`` (the profile's threshold).

The raw archive is unchanged; ``vibesynergy normalise garmin`` maps it again with the new
mapper and gives the same values.

Revision ID: 0079
Revises: 0078
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None

METRIC = "fitness.lactate_threshold.pace"
FACTOR = 100_000.0  # old pace (speed * 1000) -> new pace (100 / speed)


def _convert(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return value
    return round(FACTOR / float(value), 1)


def _run() -> None:
    conn = op.get_bind()
    for table in ("daily_metric", "daily_unified"):
        conn.execute(
            sa.text(
                f"UPDATE {table} SET value = round(:factor / value, 1) "
                "WHERE metric = :metric AND source = 'garmin' AND value > 0"
            ),
            {"factor": FACTOR, "metric": METRIC},
        )
    rows = conn.execute(
        sa.text(
            "SELECT subject_id, sport, valid_from, extra FROM zone_set "
            "WHERE source = 'garmin' AND kind = 'lt'"
        )
    ).fetchall()
    for subject_id, sport, valid_from, extra in rows:
        data = json.loads(extra) if isinstance(extra, str) else extra
        if not isinstance(data, dict) or data.get("pace_s_per_km") is None:
            continue
        data = {**data, "pace_s_per_km": _convert(data["pace_s_per_km"])}
        conn.execute(
            sa.text(
                "UPDATE zone_set SET extra = :extra WHERE source = 'garmin' AND kind = 'lt' "
                "AND subject_id = :subject_id AND sport = :sport AND valid_from = :valid_from"
            ),
            {
                "extra": json.dumps(data),
                "subject_id": subject_id,
                "sport": sport,
                "valid_from": valid_from,
            },
        )


def upgrade() -> None:
    _run()


def downgrade() -> None:
    _run()
