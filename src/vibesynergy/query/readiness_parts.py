"""The morning readiness and its parts, and which of them a badly measured night touches (#125).

Garmin builds its morning readiness from six parts. After a night the sleep check (#100) marks
bad or incomplete, the score as a whole does not count, but recovery time, acute load and
stress history do not come from that night and stay usable. The sleep check and the athlete's
own choice decide; this module only says what follows from them per part.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.query import sleep_quality
from vibesynergy.store.schema import daily_unified

SCORE = "recovery.readiness.morning"


def for_day(engine: Engine, day: date, mark: dict[str, Any] | None) -> dict[str, Any] | None:
    """``{"date", "score", "score_counts", "parts": [{"key", "pct", "counts"}]}`` for ``day``,
    or None when Garmin gave no parts. ``mark`` is ``sleep_quality.night`` of that day."""
    names = {f"recovery.readiness.{key}": key for key in sleep_quality.READINESS_PARTS}
    with engine.connect() as conn:
        rows = conn.execute(
            select(daily_unified.c.metric, daily_unified.c.value).where(
                daily_unified.c.subject_id == 1,
                daily_unified.c.date == day,
                daily_unified.c.metric.in_([SCORE, *names]),
            )
        ).all()
    values = {row.metric: row.value for row in rows}
    found = {names[metric]: value for metric, value in values.items() if metric in names}
    if not found:
        return None

    def counts(metric: str) -> bool:
        return not mark or sleep_quality.group_in(metric, mark) not in mark["not_counted"]

    return {
        "date": str(day),
        "score": values.get(SCORE),
        "score_counts": counts(SCORE),
        "parts": [
            {"key": key, "pct": found[key], "counts": counts(metric)}
            for metric, key in names.items()
            if key in found
        ],
    }
