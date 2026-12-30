"""Today → Diary in parts: a long period is read a month at a time, newest first. The parts
together hold exactly what the whole period holds, each entry once."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import Engine

from vibesynergy.core.timeutil import Window
from vibesynergy.query import journal, periods

# What is left of a period is not split when it is this short: no button for a day or two.
MONTH_DAYS = 31


@dataclass(frozen=True)
class Part:
    window: Window  # the days to read
    start: date  # covered from here: before the window when nothing older is there
    more: bool  # whether the period holds something older


def choose(
    engine: Engine,
    span: Window,
    *,
    months: int = 1,
    before: date | None = None,
    since: date | None = None,
) -> Part | None:
    """The newest ``months`` of ``span``, or those before the day ``before``; with ``since``
    everything from that day on (what a page already shows). A stretch without entries is
    skipped, so a part always holds something. None when there is nothing (left)."""
    end = min(span.end, before - timedelta(days=1)) if before else span.end
    newest = journal.newest_feed_day(engine, span, end)
    if newest is None:
        return None
    if since and since <= newest:
        start = since
    elif (newest - span.start).days < MONTH_DAYS * months:
        start = span.start
    else:
        start = periods.resolve(f"last_{months}m", today=newest).start
    start = max(start, span.start)
    more = journal.newest_feed_day(engine, span, start - timedelta(days=1)) is not None
    return Part(Window(start, newest), start if more else span.start, more)
