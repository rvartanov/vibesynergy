"""Write a small FIT activity file from a summary and per-second channels (#477 follow-up).

Used for an activity that is only on Strava: the Strava API gives no original file, so
VibeSynergy builds one from what it read (the summary and the streams) and sends that to
Garmin. The file holds what Garmin needs to file the activity and compute its load:

- ``file_id`` (an activity, made by a development tool, never posing as a Garmin device);
- a timer start and stop ``event``;
- one ``record`` per sample: time, position, altitude, heart rate, cadence, distance,
  speed, power and temperature, each only when the channel has a value;
- one ``lap`` and one ``session`` with the totals, and the ``activity``.

Only the FIT protocol is used (little-endian, no compressed timestamps, no developer
fields). ``vibesynergy.fit.decode`` and ``fitdecode`` read the result back in the tests.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

FIT_EPOCH = 631065600  # 1989-12-31T00:00:00Z in Unix seconds
_SEMICIRCLES = 2**31 / 180
# Profile version 21.40; protocol 2.0.
_PROFILE = 2140
_PROTOCOL = 0x20
# "development": a file made by a tool, not by a device (FIT manufacturer 255).
MANUFACTURER_DEVELOPMENT = 255

# Base types: (id, struct format, invalid value).
ENUM = (0x00, "B", 0xFF)
SINT8 = (0x01, "b", 0x7F)
UINT8 = (0x02, "B", 0xFF)
UINT16 = (0x84, "H", 0xFFFF)
SINT32 = (0x85, "i", 0x7FFFFFFF)
UINT32 = (0x86, "I", 0xFFFFFFFF)
UINT32Z = (0x8C, "I", 0x00000000)

# FIT enums used here.
EVENT_TIMER, EVENT_SESSION, EVENT_LAP, EVENT_ACTIVITY = 0, 8, 9, 26
TYPE_START, TYPE_STOP, TYPE_STOP_ALL = 0, 1, 4
FILE_ACTIVITY = 4
ACTIVITY_MANUAL = 0

# Strava's sport_type -> FIT (sport, sub_sport). Anything else is "generic".
SPORTS: dict[str, tuple[int, int]] = {
    "run": (1, 0),
    "trailrun": (1, 3),
    "virtualrun": (1, 45),
    "ride": (2, 0),
    "virtualride": (2, 58),
    "gravelride": (2, 46),
    "mountainbikeride": (2, 8),
    "emountainbikeride": (2, 8),
    "ebikeride": (2, 28),
    "swim": (5, 0),
    "walk": (11, 0),
    "hike": (17, 0),
    "weighttraining": (10, 20),
    "workout": (10, 0),
    "yoga": (10, 43),
    "pilates": (10, 44),
    "rowing": (15, 0),
    "virtualrow": (15, 14),
    "alpineski": (13, 0),
    "nordicski": (12, 0),
    "elliptical": (4, 15),
    "stairstepper": (4, 16),
}


def sport_of(sport_type: str | None) -> tuple[int, int]:
    """FIT (sport, sub_sport) for a Strava sport type; (0, 0) "generic" when unknown."""
    return SPORTS.get(str(sport_type or "").replace("_", "").casefold(), (0, 0))


@dataclass(frozen=True)
class Summary:
    """The totals of the activity. Times are UTC; a missing value is None."""

    start: datetime
    elapsed_s: float
    moving_s: float | None = None
    distance_m: float | None = None
    ascent_m: float | None = None
    calories: float | None = None
    avg_hr: float | None = None
    max_hr: float | None = None
    avg_power: float | None = None
    avg_speed: float | None = None
    sport_type: str | None = None
    tz_offset_s: int | None = None


def _ts(when: datetime) -> int:
    when = when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)
    return max(0, int(when.timestamp()) - FIT_EPOCH)


def _scaled(value: float | None, scale: float = 1, offset: float = 0) -> float | None:
    if value is None or value != value:  # None or NaN
        return None
    return (value + offset) * scale


def _fit(kind: tuple[int, str, int], value: float | None) -> int:
    """``value`` rounded into ``kind``'s range, or its invalid value."""
    _, fmt, invalid = kind
    if value is None:
        return invalid
    number = round(value)
    low, high = {
        "B": (0, 0xFE),
        "b": (-0x7F, 0x7E),
        "H": (0, 0xFFFE),
        "i": (-0x7FFFFFFF, 0x7FFFFFFE),
        "I": (0, 0xFFFFFFFE),
    }[fmt]
    return min(max(number, low), high)


class _Writer:
    """FIT records: a definition per local message type, then its data messages."""

    def __init__(self) -> None:
        self.body = bytearray()
        self._local: dict[tuple[int, tuple[tuple[int, tuple[int, str, int]], ...]], int] = {}

    def message(self, number: int, fields: Sequence[tuple[int, tuple[int, str, int], Any]]) -> None:
        layout = tuple((num, kind) for num, kind, _ in fields)
        key = (number, layout)
        local = self._local.get(key)
        if local is None:
            local = len(self._local) % 16
            # A local type that is reused drops its old definition.
            for old, value in list(self._local.items()):
                if value == local:
                    del self._local[old]
            self._local[key] = local
            self.body += struct.pack("<BBBHB", 0x40 | local, 0, 0, number, len(fields))
            for num, kind in layout:
                self.body += struct.pack("<BBB", num, struct.calcsize(kind[1]), kind[0])
        self.body += struct.pack("<B", local)
        for _, kind, value in fields:
            self.body += struct.pack("<" + kind[1], _fit(kind, value))

    def file(self) -> bytes:
        header = struct.pack("<BBHI4s", 14, _PROTOCOL, _PROFILE, len(self.body), b".FIT")
        header += struct.pack("<H", crc(header))
        data = header + bytes(self.body)
        return data + struct.pack("<H", crc(data))


_CRC_TABLE = (
    0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
    0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400,
)  # fmt: skip


def crc(data: bytes, value: int = 0) -> int:
    """The FIT CRC-16 of ``data``."""
    for byte in data:
        tmp = _CRC_TABLE[value & 0xF]
        value = (value >> 4) & 0x0FFF
        value = value ^ tmp ^ _CRC_TABLE[byte & 0xF]
        tmp = _CRC_TABLE[value & 0xF]
        value = (value >> 4) & 0x0FFF
        value = value ^ tmp ^ _CRC_TABLE[(byte >> 4) & 0xF]
    return value


# Channel -> (record field number, base type, scale, offset).
_RECORD = {
    "lat": (0, SINT32, _SEMICIRCLES, 0),
    "lon": (1, SINT32, _SEMICIRCLES, 0),
    "alt": (2, UINT16, 5, 500),
    "hr": (3, UINT8, 1, 0),
    "cadence": (4, UINT8, 1, 0),
    "dist": (5, UINT32, 100, 0),
    "speed": (6, UINT16, 1000, 0),
    "power": (7, UINT16, 1, 0),
    "temp": (13, SINT8, 1, 0),
}


def _peak(values: Iterable[Any]) -> float | None:
    numbers = [v for v in values if isinstance(v, int | float) and v == v]
    return max(numbers) if numbers else None


def activity_file(
    summary: Summary,
    times: Sequence[datetime] = (),
    channels: dict[str, Sequence[Any]] | None = None,
    *,
    serial: int = 1,
) -> bytes:
    """A FIT activity file: one record per entry of ``times`` with the values of
    ``channels`` (lat, lon, alt, hr, cadence, dist, speed, power, temp) at the same index,
    and the totals of ``summary``. ``serial`` tells files apart (Garmin refuses a second file
    with the same file_id as a duplicate)."""
    channels = {k: v for k, v in (channels or {}).items() if k in _RECORD and len(v) == len(times)}
    start = summary.start
    end_ts = _ts(start) + round(summary.elapsed_s)
    if times:
        end_ts = max(end_ts, _ts(times[-1]))
    timer = summary.moving_s if summary.moving_s else summary.elapsed_s
    sport, sub_sport = sport_of(summary.sport_type)
    w = _Writer()
    w.message(
        0,
        [
            (0, ENUM, FILE_ACTIVITY),
            (1, UINT16, MANUFACTURER_DEVELOPMENT),
            (2, UINT16, 0),
            (3, UINT32Z, serial or 1),
            (4, UINT32, _ts(start)),
        ],
    )
    w.message(21, [(253, UINT32, _ts(start)), (0, ENUM, EVENT_TIMER), (1, ENUM, TYPE_START)])
    for index, when in enumerate(times):
        fields: list[tuple[int, tuple[int, str, int], Any]] = [(253, UINT32, _ts(when))]
        for name in sorted(channels, key=lambda c: _RECORD[c][0]):
            num, kind, scale, offset = _RECORD[name]
            raw = channels[name][index]
            fields.append((num, kind, _scaled(raw, scale, offset)))
        w.message(20, fields)
    w.message(21, [(253, UINT32, end_ts), (0, ENUM, EVENT_TIMER), (1, ENUM, TYPE_STOP_ALL)])
    max_speed = _peak(channels.get("speed", ()))
    max_power = _peak(channels.get("power", ()))
    max_hr = summary.max_hr if summary.max_hr is not None else _peak(channels.get("hr", ()))
    totals: list[tuple[int, tuple[int, str, int], Any]] = [
        (2, UINT32, _ts(start)),
        (7, UINT32, _scaled(summary.elapsed_s, 1000)),
        (8, UINT32, _scaled(timer, 1000)),
        (9, UINT32, _scaled(summary.distance_m, 100)),
        (11, UINT16, summary.calories),
    ]
    w.message(
        19,
        [
            (253, UINT32, end_ts),
            (0, ENUM, EVENT_LAP),
            (1, ENUM, TYPE_STOP),
            *totals,
            (13, UINT16, _scaled(summary.avg_speed, 1000)),
            (14, UINT16, _scaled(max_speed, 1000)),
            (15, UINT8, summary.avg_hr),
            (16, UINT8, max_hr),
            (19, UINT16, summary.avg_power),
            (20, UINT16, max_power),
            (21, UINT16, summary.ascent_m),
            (25, ENUM, sport),
            (254, UINT16, 0),
        ],
    )
    w.message(
        18,
        [
            (253, UINT32, end_ts),
            (0, ENUM, EVENT_SESSION),
            (1, ENUM, TYPE_STOP),
            *totals,
            (5, ENUM, sport),
            (6, ENUM, sub_sport),
            (14, UINT16, _scaled(summary.avg_speed, 1000)),
            (15, UINT16, _scaled(max_speed, 1000)),
            (16, UINT8, summary.avg_hr),
            (17, UINT8, max_hr),
            (20, UINT16, summary.avg_power),
            (21, UINT16, max_power),
            (22, UINT16, summary.ascent_m),
            (25, UINT16, 0),
            (26, UINT16, 1),
            (254, UINT16, 0),
        ],
    )
    local = end_ts + (summary.tz_offset_s or 0)
    w.message(
        34,
        [
            (253, UINT32, end_ts),
            (0, UINT32, _scaled(timer, 1000)),
            (1, UINT16, 1),
            (2, ENUM, ACTIVITY_MANUAL),
            (3, ENUM, EVENT_ACTIVITY),
            (4, ENUM, TYPE_STOP),
            (5, UINT32, local),
        ],
    )
    return w.file()
