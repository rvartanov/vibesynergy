"""When the AI coach's runs that follow events happen (AI cost proposal, part B; the insight
timing setting).

Two kinds of run follow events that can come many times a day: the workout insight (one per
activity) and the replan (one per batch of plan changes). Each run pays its fixed context
again, so they can wait for one moment a day.

- **Insights** follow the setting on the Insight task card (Settings, AI coach, Tasks,
  ``tasks.insight.timing``): ``direct`` (default; written as soon as the activity is ready,
  ``activity.ready``, which already waits a few quiet minutes for a second source copy to
  merge), ``next_run`` (with the next scheduled report of the day, or a triggered run, with the
  day's other insights in one run; at once when none is left today) or ``fixed`` (at a time
  the athlete sets; none set: the evening report's time). A redo, a rewrite after a text
  change and the Publish tick are the athlete's own action and go at once.
- **Replans** wait for the evening report's moment (Coach, Settings, Schedule, ``evening``;
  also when that report is off) and run at most ``replan.per_day`` times a local day (default
  once). An injury or an illness does not wait and does not count toward that limit
  (``replan.URGENT_KINDS``), and neither does a change the athlete carried out on purpose
  (his Doorvoeren, or a change he asked the AI coach for, #245).

``[coach_runner] insight_batch = false`` or ``replan_batch = false`` in config.toml makes
that kind run at once, whatever the setting says.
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


def insight_timing(cfg) -> str:
    """The saved choice: ``direct`` (default), ``next_run`` or ``fixed``."""
    value = (cfg.tasks.get("insight") or {}).get("timing")
    return value if value in ("direct", "next_run", "fixed") else "direct"


def fixed_at(rt, cfg, now: datetime) -> datetime:
    """Today's moment of the "at a fixed time" choice: the time the athlete set, else the
    evening report's."""
    from vibesynergy.coach_runner import runner

    saved = (cfg.tasks.get("insight") or {}).get("time")
    if not saved:
        return evening_at(rt, cfg, now)
    return datetime.combine(
        now.astimezone(runner.zone(rt)).date(), time.fromisoformat(saved), tzinfo=runner.zone(rt)
    )


# Reports that run only on some days for a reason of their own: not a moment to wait for.
_CONDITIONAL = ("race", "block", "thresholds")


def next_run_at(rt, cfg, now: datetime) -> datetime | None:
    """The next scheduled report of today after ``now`` that is switched on, or None."""
    from vibesynergy.coach_runner import runner

    tz = runner.zone(rt)
    local = now.astimezone(tz)
    found = []
    for name, spec in cfg.schedule.items():
        if name in _CONDITIONAL or not spec["on"] or local.weekday() not in spec["days"]:
            continue
        if "monthday" in spec and local.day != spec["monthday"]:
            continue
        start = datetime.combine(local.date(), time.fromisoformat(spec["time"]), tzinfo=tz)
        if start > now:
            found.append(start)
    return min(found) if found else None


def insight_run_after(rt, cfg, now: datetime) -> datetime:
    """When the first insight of an activity that is ready or published ``now`` runs: now for
    "Right away" (or when bundling is off), else the moment the choice names, or now when it
    has passed today."""
    timing = insight_timing(cfg)
    if timing == "direct" or not insight_batched(rt):
        return now
    if timing == "next_run":
        return next_run_at(rt, cfg, now) or now
    at = fixed_at(rt, cfg, now)
    return at if now < at else now


def replan_waits(rt, cfg, now: datetime) -> bool:
    """A replan that is not urgent waits for the evening moment."""
    return replan_batched(rt) and now < evening_at(rt, cfg, now)
