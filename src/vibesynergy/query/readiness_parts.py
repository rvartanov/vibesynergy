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

from vibesynergy.store.schema import daily_unified

SCORE = "recovery.readiness.morning"
# Each part with the measurement of the night it comes from; None: not from that night. The
# sleep history has the marked night in it.
PARTS: tuple[tuple[str, str | None], ...] = (
    ("sleep", "sleep"),
    ("sleep_history", "sleep"),
    ("hrv", "hrv"),
    ("recovery_time", None),
    ("acute_load", None),
    ("stress_history", None),
)


def for_day(engine: Engine, day: date, mark: dict[str, Any] | None) -> dict[str, Any] | None:
    """``{"date", "score", "score_counts", "parts": [{"key", "pct", "counts"}]}`` for ``day``,
    or None when Garmin gave no parts. ``mark`` is ``sleep_quality.night`` of that day."""
    names = {f"recovery.readiness.{key}": key for key, _ in PARTS}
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
    dropped = set((mark or {}).get("not_counted") or [])
    score_counts = "readiness" not in dropped  # as the safety floor counts it
    # A readiness computed on half the night: both the sleep and the HRV in it are partial.
    if "readiness" in dropped and any(
        reason.get("rule") == "readiness_partial" for reason in (mark or {}).get("reasons") or []
    ):
        dropped |= {"sleep", "hrv"}
    return {
        "date": str(day),
        "score": values.get(SCORE),
        "score_counts": score_counts,
        "parts": [
            {"key": key, "pct": found[key], "counts": night not in dropped}
            for key, night in PARTS
            if key in found
        ],
    }
