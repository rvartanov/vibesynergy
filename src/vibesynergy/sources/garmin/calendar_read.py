"""What a Garmin calendar read covered, and whether it can be trusted (#323).

VibeSynergy puts a delivered workout back on Garmin when the athlete removed it there. It
may only conclude "removed" from a read of Garmin's calendar that is complete: one that
started after the delivery, covered that day, finished without an error and holds a
believable reply. The calendar sync (``scheduled_workouts``) notes each read it finishes
in its ``dataset_state.cursor``::

    {"read": {"started_at": "...", "first": "2026-11-01", "last": "2027-11-30",
              "doubtful": []}}

The sync clears the cursor when it starts, so a read that is still running, failed or was
cut off leaves no read at all. A read covers only the days of its window: a sync for one
day (an on-demand "today" refresh) says nothing about the other days.

Garmin sometimes answers a month with every scheduled workout left out while the rest of the
month (activities, weigh-ins, plan days) is there. Such a reply, for a month whose stored
reply held a scheduled workout from today on, is ``doubtful``: the read is not complete and
judges nothing. When the next read agrees (the stored reply is then the empty one), the
month is believed: two reads in a row are no glitch.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select, update

from vibesynergy.store.schema import dataset_state

SOURCE = "garmin"
DATASET = "scheduled_workouts"
WORKOUT = "workout"  # Garmin's item type for a scheduled workout


@dataclass(frozen=True)
class CalendarRead:
    started_at: datetime
    first: date
    last: date
    doubtful: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return not self.doubtful

    def covers(self, day: date) -> bool:
        return self.first <= day <= self.last


def workout_items(reply: Any) -> list[dict[str, Any]]:
    """The scheduled workouts in one month's calendar reply."""
    if not isinstance(reply, dict):
        return []
    items = reply.get("calendarItems")
    if not isinstance(items, list):
        return []
    return [i for i in items if isinstance(i, dict) and i.get("itemType") == WORKOUT]


def listed_ids(reply: Any) -> set[int]:
    """The scheduled-workout ids in a reply."""
    out: set[int] = set()
    for item in workout_items(reply):
        text = str(item.get("id") or "")
        if text.isdigit():
            out.add(int(text))
    return out


def lacks_workouts(reply: Any, previous: Any, today: date) -> bool:
    """A month reply without any scheduled workout, while the stored reply of that month
    had one dated today or later: Garmin most likely left them out of this answer."""
    if workout_items(reply):
        return False
    return any(str(i.get("date") or "")[:10] >= today.isoformat() for i in workout_items(previous))


def stamp(started_at: datetime, first: date, last: date, doubtful: list[str]) -> dict:
    """The cursor value for a finished read."""
    return {
        "read": {
            "started_at": _aware(started_at).isoformat(),
            "first": first.isoformat(),
            "last": last.isoformat(),
            "doubtful": sorted(doubtful),
        }
    }


def record(conn, started_at: datetime, first: date, last: date, doubtful: list[str]) -> None:
    """Note the read the calendar sync just finished without an error."""
    conn.execute(
        update(dataset_state)
        .where(dataset_state.c.source == SOURCE, dataset_state.c.dataset == DATASET)
        .values(cursor=stamp(started_at, first, last, doubtful))
    )


def parse(cursor: Any) -> CalendarRead | None:
    read = cursor.get("read") if isinstance(cursor, dict) else None
    if not isinstance(read, dict):
        return None
    try:
        return CalendarRead(
            started_at=_aware(datetime.fromisoformat(str(read["started_at"]))),
            first=date.fromisoformat(str(read["first"])),
            last=date.fromisoformat(str(read["last"])),
            doubtful=tuple(str(m) for m in read.get("doubtful") or ()),
        )
    except (KeyError, TypeError, ValueError):
        return None


def latest(engine) -> CalendarRead | None:
    """The last finished calendar read (None while one runs, after a failed one, or before
    the first)."""
    with engine.connect() as conn:
        cursor = conn.execute(
            select(dataset_state.c.cursor).where(
                dataset_state.c.source == SOURCE, dataset_state.c.dataset == DATASET
            )
        ).scalar()
    return parse(cursor)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
