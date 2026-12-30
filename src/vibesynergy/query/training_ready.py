"""The Form page's figures, worked out before anyone asks (``/api/training``).

The load and the time in zones of an activity are counted from its stream, second by second, and
kept with a fingerprint of what they came from (``training.activity_loads``, ``zone_times``).
New history, a rewritten stream or another threshold means counting again, which took the first
visit after it ten seconds or more. So new data queues this job, which asks for the same figures
in the background. A visit meanwhile counts what is not there yet by itself: a figure is only
used while its fingerprint fits, so nothing older than the data is ever shown.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select

from vibesynergy.core.timeutil import Window, today_in, utc_now
from vibesynergy.query import request_memo
from vibesynergy.store.schema import activity_unified, job

log = logging.getLogger(__name__)

JOB = "training_ready"
# What the page opens with: three months, and the 126 days its fitness curve needs before them.
FIRST_DAYS = 92 + 126
STEP_DAYS = 365
PRIORITY = -2


def _oldest(engine: Any) -> date | None:
    """The day of the oldest activity with a stream."""
    t = activity_unified
    with engine.connect() as conn:
        return conn.scalar(select(func.min(t.c.local_date)).where(t.c.stream_key.is_not(None)))


def _queue(rt: Any, payload: dict[str, Any]) -> None:
    """Below the syncs: this only saves time later. With one already running, one more waits,
    for the data that came in meanwhile."""
    for key in (JOB, f"{JOB}:next"):
        if rt.jobs.enqueue(JOB, payload, dedupe_key=key, priority=PRIORITY, max_attempts=2):
            return


def after_derive(rt: Any) -> None:
    """Queue the work after new data; never lets a problem here fail the sync."""
    try:
        if _oldest(rt.engine) is not None:
            _queue(rt, {})
    except Exception:
        log.exception("queueing the training figures failed")


def _windows(oldest: date, end: date, days: int) -> Iterator[Window]:
    """``days`` up to ``end``, then the years before them, newest first."""
    while end >= oldest:
        start = max(end - timedelta(days=days - 1), oldest)
        yield Window(start, end)
        end, days = start - timedelta(days=1), STEP_DAYS


def _others_wait(engine: Any) -> bool:
    """Whether a job that goes first, such as a sync, is waiting for this worker."""
    due = select(job.c.id).where(
        job.c.status == "queued", job.c.run_after <= utc_now(), job.c.priority > PRIORITY
    )
    with engine.connect() as conn:
        return conn.scalar(due.limit(1)) is not None


def run(rt: Any, payload: Mapping[str, Any] | None = None) -> None:
    """Count what is missing or no longer fits, and keep it. Between two periods it makes way
    for a job that waits and goes on after it (``until`` in the payload)."""
    from vibesynergy.query import training, zone_times

    oldest = _oldest(rt.engine)
    if oldest is None:
        return
    athlete = rt.settings.athlete
    until = (payload or {}).get("until")
    first = True
    end = date.fromisoformat(until) if until else today_in(rt.settings.timezone)
    for window in _windows(oldest, end, STEP_DAYS if until else FIRST_DAYS):
        if not first and _others_wait(rt.engine):
            _queue(rt, {"until": window.end.isoformat()})
            return
        first = False
        with request_memo.scope():  # the thresholds are read once per period
            training.activity_loads(rt.engine, window, athlete, parquet=rt.parquet)
            for kind in zone_times.KINDS:
                zone_times.for_window(rt.engine, rt.parquet, window, kind, athlete)
