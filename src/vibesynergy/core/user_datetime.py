"""User-facing date and time formatting: the ONE place on the Python side (#373).

Mail, push, notices, exports for reading and MCP texts meant for people use these helpers;
machine formats (ISO in APIs, files, logs, MCP data fields) stay ISO. The portal's twin is
``portal/static/js/format.js`` and gives the same output.

* The order and the clock follow the localisation (``core/localisation.py``, #436). The
  default (Netherlands, also Germany/Europe and the United Kingdom) is day-month-year, two
  digits for day and month, in Dutch and English alike: ``12-11-2026``; the United States
  have ``11/12/2026``.
* Clock times are ``19:30`` (24 h, no seconds), or ``7:30 PM`` with the 12-hour clock;
  durations, laps and splits keep their seconds and are formatted elsewhere.
* Where the day matters to the reader (a training, a planned session, a message, an alert)
  the weekday goes in front: short in lists, subjects and tight rows (``do 12-11-2026 19:30``,
  English ``Thu 12-11-2026 19:30``), in full where there is room (``donderdag 12-11-2026``).
* Without a weekday where the day does not matter (a birth date, a version date, a log).

Timestamps are shown in the given IANA zone (default Europe/Amsterdam).
``tests/test_date_format_guard.py`` fails on ad-hoc date formatting elsewhere.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from vibesynergy.core.localisation import Localisation, active

DISPLAY_TZ = "Europe/Amsterdam"

_MONTH_SHORT = {
    "en": (
        "Jan",
        "Feb",
        "Mar",
        "Apr",
        "May",
        "Jun",
        "Jul",
        "Aug",
        "Sep",
        "Oct",
        "Nov",
        "Dec",
    ),
    "nl": (
        "jan",
        "feb",
        "mrt",
        "apr",
        "mei",
        "jun",
        "jul",
        "aug",
        "sep",
        "okt",
        "nov",
        "dec",
    ),
}

_WEEKDAY_SHORT = {
    "en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
    "nl": ("ma", "di", "wo", "do", "vr", "za", "zo"),
}

_WEEKDAY_LONG = {
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "nl": ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"),
}


def _lang(language: str) -> str:
    return "nl" if language.startswith("nl") else "en"


def format_user_date(value: date, loc: Localisation | None = None) -> str:
    if (loc or active()).date_order == "mdy":
        return f"{value.month:02d}/{value.day:02d}/{value.year}"
    return f"{value.day:02d}-{value.month:02d}-{value.year}"


def format_user_time(local: datetime, loc: Localisation | None = None) -> str:
    if (loc or active()).clock == "12":
        hour = local.hour % 12 or 12
        return f"{hour}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"
    return f"{local.hour:02d}:{local.minute:02d}"


_CLOCK_TEXT = re.compile(r"(\d{1,2}):(\d{2})(?::\d{2})?(?: ([AP])M)?")


def format_user_clock(value: str, loc: Localisation | None = None) -> str:
    """A stored clock time ("19:30") in the user's notation, like ``format_user_time``. Reads
    "7:30 PM" too; anything else comes back as it is."""
    found = _CLOCK_TEXT.fullmatch(value.strip())
    if found is None:
        return value
    hour, minute = int(found[1]), int(found[2])
    if found[3]:
        hour = hour % 12 + (12 if found[3] == "P" else 0)
    if hour > 23 or minute > 59:
        return value
    return format_user_time(datetime(2000, 1, 1, hour, minute), loc)


def format_user_datetime(
    value: datetime, timezone: str = DISPLAY_TZ, loc: Localisation | None = None
) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    local = value.astimezone(ZoneInfo(timezone))
    return f"{format_user_date(local.date(), loc)} {format_user_time(local, loc)}"


def format_user_month_year(value: date, language: str = "en") -> str:
    lang = _lang(language)
    return f"{_MONTH_SHORT[lang][value.month - 1]} {value.year}"


def format_user_weekday(value: date, language: str = "en", *, long: bool = False) -> str:
    """The weekday alone: "do" / "Thu", or "donderdag" / "Thursday" with ``long``."""
    names = _WEEKDAY_LONG if long else _WEEKDAY_SHORT
    return names[_lang(language)][value.weekday()]


def format_user_short_day(
    value: date, language: str = "en", loc: Localisation | None = None
) -> str:
    """Short weekday and the date: "zo 01-11-2026" or "Sun 01-11-2026" (lists, subjects)."""
    return f"{format_user_weekday(value, language)} {format_user_date(value, loc)}"


def format_user_long_day(value: date, language: str = "en", loc: Localisation | None = None) -> str:
    """Full weekday and the date: "zondag 01-11-2026" or "Sunday 01-11-2026"."""
    return f"{format_user_weekday(value, language, long=True)} {format_user_date(value, loc)}"


def format_user_day_time(
    value: datetime,
    language: str = "en",
    timezone: str = DISPLAY_TZ,
    *,
    long: bool = False,
    loc: Localisation | None = None,
) -> str:
    """A moment with its weekday: "do 12-11-2026 19:30" (or "donderdag ..." with ``long``)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    local = value.astimezone(ZoneInfo(timezone))
    day = format_user_long_day if long else format_user_short_day
    return f"{day(local.date(), language, loc)} {format_user_time(local, loc)}"


def format_user_local_time_hhmm(local: datetime) -> str:
    """Activity-local clock for API fields (HH:MM, no seconds)."""
    return local.strftime("%H:%M")
