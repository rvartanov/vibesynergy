"""Runs bundled once a day (AI cost proposal, part B).

Two kinds of run follow events that can come many times a day: the workout insight (one per
published workout) and the replan (one per batch of plan changes). Each run pays its fixed
context again, so both now wait for one moment a day: the time of the evening report
(Coach → Settings → Schedule, ``evening``; also when that report is off).

- **Insights** of the workouts published before that moment are written in one run at that
  moment (``insight_run_after``, ``schedule.on_agent_event``); a workout published after it
  gets its insight at once. A redo, a rewrite after a text change and the Publish tick are
  the athlete's own action and go at once, as before.
- **Replans** wait for that moment too and run at most ``replan.per_day`` times a local day
  (default once). An injury or an illness does not wait and does not count toward that
  limit (``replan.URGENT_KINDS``), and neither does a change the athlete carried out on
  purpose (his Doorvoeren, or a change he asked the AI coach for, #245).

``[coach_runner] insight_batch = false`` or ``replan_batch = false`` in config.toml gives the
earlier behaviour back.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Any

DEFAULT_TIME = "21:45"  # the evening report's default time (``settings.DEFAULT_SCHEDULE``)


def _config(rt) -> dict[str, Any]:
    return getattr(getattr(rt, "settings", None), "coach_runner", None) or {}


def insight_batched(rt) -> bool:
    return _config(rt).get("insight_batch", True) is not False


def replan_batched(rt) -> bool:
    return _config(rt).get("replan_batch", True) is not False


def evening_at(rt, cfg, now: datetime) -> datetime:
    """Today's moment of the evening report, in the athlete's time zone."""
    from vibesynergy.coach_runner import runner

    tz = runner.zone(rt)
    spec = (getattr(cfg, "schedule", None) or {}).get("evening") or {}
    try:
        at = time.fromisoformat(str(spec.get("time") or DEFAULT_TIME))
    except ValueError:
        at = time.fromisoformat(DEFAULT_TIME)
    return datetime.combine(now.astimezone(tz).date(), at, tzinfo=tz)


def insight_run_after(rt, cfg, now: datetime) -> datetime:
    """When an insight for a workout published ``now`` runs: the evening moment, or now when
    that has passed today (or bundling is off)."""
    if not insight_batched(rt):
        return now
    at = evening_at(rt, cfg, now)
    return at if now < at else now


def replan_waits(rt, cfg, now: datetime) -> bool:
    """A replan that is not urgent waits for the evening moment."""
    return replan_batched(rt) and now < evening_at(rt, cfg, now)
