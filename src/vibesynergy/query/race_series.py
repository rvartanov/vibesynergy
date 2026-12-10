"""Repeating events (#424): one series row, its dates worked out when they are read.

An event (``race`` row of a kind other than ``race``) may repeat. The rule is small and has
the shape of RFC 5545, so a calendar export or import can map onto it later:

- ``repeat`` (JSON) ``{"freq": "WEEKLY", "interval": 2, "byday": ["TU", "TH"],
  "until": "2027-06-30", "exdates": ["2027-01-05"]}``: every ``interval`` weeks on the
  weekdays in ``byday`` (``FREQ=WEEKLY;INTERVAL;BYDAY``), from the row's ``date``
  (``DTSTART``) up to and including ``until`` (``UNTIL``; None: no end), without the dates in
  ``exdates`` (``EXDATE``: "skip only this one"). Weeks are counted from the Monday of the
  start date, so a year end changes nothing.
- One date changed on its own ("only this one") is a row of its own with ``series_id`` (the
  series) and ``occurrence`` (the date it replaces, ``RECURRENCE-ID``); its id is the
  occurrence id ``<series id>@<date>``. A deleted one of those gives the date back to the
  series.
- "This and following" ends the series the day before (``until``) and starts a new series
  from that date with the change.

Why on read and not as rows per date: one row is what the athlete made and what undo, the
audit log and the AI coach talk about; an open-ended series would otherwise need rows
without end, or a job that keeps adding them. Every reader asks for a window, and a reader
without an end gets ``READ_DAYS`` from its start; one series never gives more than
``MAX_OCCURRENCES`` dates in one read. The intervals.icu mirror copies only the next
``MIRROR_DAYS`` (``mirror_rows``).

Dates are calendar dates and the start time is local clock time ("18:30"), so a change to or
from summer time moves nothing.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

FREQ = "WEEKLY"
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
SEP = "@"  # between the series id and the date in an occurrence id

# Bounds, not coaching values.
MAX_INTERVAL = 52
MAX_EXDATES = 500
READ_DAYS = 366  # a reader without an end date sees this many days of a series
MAX_OCCURRENCES = 1000  # dates of one series in one read, at most
MIRROR_DAYS = 56  # the intervals.icu mirror copies the next 8 weeks of a series


class RepeatError(ValueError):
    """The repeat rule is not valid; the message says what to fix."""


# The rule --------------------------------------------------------------------------------


def _day(value: Any, what: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError as exc:
        raise RepeatError(f"{what}: dates look like 2027-04-11, got {value!r}") from exc


def _weekday(value: Any) -> str:
    if isinstance(value, bool):
        raise RepeatError("repeat days are MO, TU, WE, TH, FR, SA or SU")
    if isinstance(value, int) and 0 <= value <= 6:
        return WEEKDAYS[value]
    code = str(value).strip().upper()[:2]
    if code not in WEEKDAYS:
        raise RepeatError("repeat days are MO, TU, WE, TH, FR, SA or SU")
    return code


def check(value: Any, start: date) -> dict[str, Any] | None:
    """The stored form of a repeat rule (``None`` or ``{}``: it does not repeat).

    Accepts ``freq`` (only weekly), ``interval`` (1 to 52, default 1), ``byday`` (codes MO to
    SU or 0 = Monday to 6; default the start date's weekday), ``until`` (a date on or after
    the start, or None) and ``exdates`` (dates). Raises ``RepeatError``."""
    if value in (None, "", {}):
        return None
    if not isinstance(value, dict):
        raise RepeatError("repeat is an object like {'byday': ['TU'], 'interval': 1}")
    freq = str(value.get("freq") or FREQ).strip().upper()
    if freq != FREQ:
        raise RepeatError("an event repeats weekly (freq WEEKLY)")
    interval = value.get("interval", 1)
    if interval in (None, ""):
        interval = 1
    if isinstance(interval, bool) or not isinstance(interval, (int, str)):
        raise RepeatError("interval is a whole number of weeks")
    try:
        interval = int(interval)
    except ValueError as exc:
        raise RepeatError("interval is a whole number of weeks") from exc
    if not 1 <= interval <= MAX_INTERVAL:
        raise RepeatError(f"interval is 1 to {MAX_INTERVAL} weeks")
    raw_days = value.get("byday")
    if raw_days in (None, "", []):
        raw_days = [start.weekday()]
    if isinstance(raw_days, str):
        raw_days = [d for d in raw_days.replace(";", ",").split(",") if d.strip()]
    if not isinstance(raw_days, list):
        raise RepeatError("byday is a list of days, like ['TU', 'TH']")
    days = sorted({_weekday(d) for d in raw_days}, key=WEEKDAYS.index)
    until = value.get("until")
    until_day = _day(until, "until") if until not in (None, "") else None
    if until_day is not None and until_day < start:
        raise RepeatError("the repeat ends before the first date")
    raw_ex = value.get("exdates") or []
    if not isinstance(raw_ex, list):
        raise RepeatError("exdates is a list of dates")
    exdates = sorted({_day(d, "exdates") for d in raw_ex})
    if len(exdates) > MAX_EXDATES:
        raise RepeatError(f"at most {MAX_EXDATES} skipped dates")
    rule = {
        "freq": FREQ,
        "interval": interval,
        "byday": days,
        "until": until_day.isoformat() if until_day else None,
        "exdates": [d.isoformat() for d in exdates if d >= start],
    }
    if not any(
        True for _ in _dates(rule, start, start, until_day or start + timedelta(weeks=interval * 2))
    ):
        raise RepeatError("this repeat has no date: check the days and the end")
    return rule


def text(rule: dict[str, Any] | None) -> str | None:
    """The rule as an RFC 5545 ``RRULE`` value (``FREQ=WEEKLY;INTERVAL=2;BYDAY=TU``)."""
    if not rule:
        return None
    parts = [f"FREQ={rule['freq']}"]
    if int(rule.get("interval") or 1) != 1:
        parts.append(f"INTERVAL={int(rule['interval'])}")
    parts.append(f"BYDAY={','.join(rule['byday'])}")
    if rule.get("until"):
        parts.append(f"UNTIL={rule['until'].replace('-', '')}")
    return ";".join(parts)


# Dates -----------------------------------------------------------------------------------


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _dates(rule: dict[str, Any], start: date, since: date, until: date):
    """The rule's dates from ``since`` to ``until`` (both included), exdates not removed."""
    interval = int(rule.get("interval") or 1)
    days = sorted(WEEKDAYS.index(d) for d in rule.get("byday") or ())
    if not days:
        return
    last = until
    if rule.get("until"):
        last = min(last, date.fromisoformat(rule["until"]))
    first = max(since, start)
    if first > last:
        return
    anchor = _monday(start)
    week = _monday(first)
    skip = ((week - anchor).days // 7) % interval
    if skip:
        week += timedelta(weeks=interval - skip)
    while week <= last:
        for wd in days:
            day = week + timedelta(days=wd)
            if first <= day <= last:
                yield day
        week += timedelta(weeks=interval)


def dates(rule: dict[str, Any], start: date, since: date, until: date) -> list[date]:
    """The dates of a series from ``since`` to ``until``: its rule without the skipped
    dates, at most ``MAX_OCCURRENCES``."""
    skipped = set(rule.get("exdates") or ())
    out: list[date] = []
    for day in _dates(rule, start, since, until):
        if day.isoformat() in skipped:
            continue
        out.append(day)
        if len(out) >= MAX_OCCURRENCES:
            break
    return out


def next_date(rule: dict[str, Any], start: date, after: date) -> date | None:
    """The first date of the series on or after ``after`` (skipped dates left out)."""
    skipped = set(rule.get("exdates") or ())
    for day in _dates(rule, start, after, after + timedelta(days=READ_DAYS)):
        if day.isoformat() not in skipped:
            return day
    return None


def occurrence_id(series_id: str, day: date) -> str:
    return f"{series_id}{SEP}{day.isoformat()}"


def split_id(ident: str) -> tuple[str, date | None]:
    """``(series id, date)`` of an occurrence id; ``(ident, None)`` for any other id."""
    head, sep, tail = (ident or "").rpartition(SEP)
    if not sep or not head:
        return ident, None
    try:
        return head, date.fromisoformat(tail)
    except ValueError:
        return ident, None


def window_end(since: date | None, until: date | None, today: date) -> date:
    """The last day a read sees: ``until``, else ``READ_DAYS`` after its start or today."""
    if until is not None:
        return until
    return max(since or today, today) + timedelta(days=READ_DAYS)


# Expanding rows --------------------------------------------------------------------------


def is_series(row: dict[str, Any]) -> bool:
    return bool(row.get("repeat")) and not row.get("series_id")


def occurrence(
    series: dict[str, Any], day: date, override: dict[str, Any] | None
) -> dict[str, Any]:
    """One date of a series as a row of its own: the series' values, or the override's
    when that date was changed on its own. ``id`` is the occurrence id, ``occurrence`` the
    date it stands for, ``series_id`` the series."""
    base = {**series, **(override or {})}
    base.update(
        {
            "id": occurrence_id(series["id"], day),
            "series_id": series["id"],
            "occurrence": day,
            "repeat": None,
            "end_date": (override or {}).get("end_date"),
            "links": dict((override or {}).get("links") or {}),
            "deleted_at": None,
            "changed": override is not None,
            "series_repeat": series.get("repeat"),
        }
    )
    if override is None:
        base["date"] = day
    # Its workout (#424 phase d1): the date's own link, else the one the series keeps for
    # that date (``links["workouts"]``, for a date that has no row of its own).
    base["workout_id"] = (override or {}).get("workout_id") or workouts(series).get(day.isoformat())
    return base


def workouts(series: dict[str, Any]) -> dict[str, str]:
    """The workout links a series keeps for its dates without a row of their own: ISO date
    to ``plan_session.id`` (#424 phase d1)."""
    found = (series.get("links") or {}).get("workouts")
    return dict(found) if isinstance(found, dict) else {}


def expand(
    rows: list[dict[str, Any]], since: date | None, until: date | None, today: date
) -> list[dict[str, Any]]:
    """Single rows as they are, and every series as one row per date that touches
    ``since`` to ``until`` (the series row itself is left out). An override stands in for
    its date (on its own, possibly other, date); one whose series is gone is left out.
    Deleted rows are left out. Sorted by date and id."""
    last = window_end(since, until, today)
    overrides: dict[str, dict[date, dict[str, Any]]] = {}
    for r in rows:
        if r.get("series_id") and r.get("occurrence") and r.get("deleted_at") is None:
            overrides.setdefault(str(r["series_id"]), {})[_as_date(r["occurrence"])] = r
    out: list[dict[str, Any]] = []
    for r in rows:
        if r.get("deleted_at") is not None or r.get("series_id"):
            continue
        if not is_series(r):
            out.append(r)
            continue
        own = overrides.get(str(r["id"]), {})
        start = _as_date(r["date"])
        # An override may move its date into the window from outside it: a week either way.
        lo = (since or start) - timedelta(days=7)
        for day in dates(r["repeat"], start, lo, last + timedelta(days=7)):
            row = occurrence(r, day, own.get(day))
            first = _as_date(row["date"])
            end = _as_date(row.get("end_date") or row["date"])
            if (since is not None and end < since) or first > last:
                continue
            out.append(row)
    return sorted(out, key=lambda r: (_as_date(r["date"]), str(r["id"])))


def _as_date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def mirror_rows(rows: list[dict[str, Any]], copied: set[str], today: date) -> list[dict[str, Any]]:
    """The rows the intervals.icu mirror works through: single rows as they are, every
    series as its dates from today for ``MIRROR_DAYS`` (one copy each), and a deleted row
    for each copy of a date that is no longer wanted (skipped, moved, past the end, or the
    series deleted), so the mirror removes it. ``copied``: the race ids the mirror has a
    copy of. A series row itself is never copied."""
    last = today + timedelta(days=MIRROR_DAYS)
    wanted = expand(rows, today, last, today)
    keep = {str(r["id"]) for r in wanted}
    from vibesynergy.core.timeutil import utc_now

    gone_at = utc_now()
    out = [r for r in rows if not r.get("repeat") and not r.get("series_id")]
    # A single event that became a series: its one copy goes.
    out += [
        {**r, "repeat": None, "deleted_at": gone_at}
        for r in rows
        if r.get("repeat") and not r.get("series_id") and str(r["id"]) in copied
    ]
    out += [r for r in wanted if r.get("series_id")]
    by_series = {str(r["id"]): r for r in rows if r.get("repeat") and not r.get("series_id")}
    for ident in sorted(copied):
        series_id, day = split_id(ident)
        if day is None or ident in keep or series_id not in by_series:
            continue
        if day < today:
            continue  # over: its copy stays as it was
        series = by_series[series_id]
        out.append({**occurrence(series, day, None), "deleted_at": gone_at})
    return out
