from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from vibesynergy.core.user_datetime import (
    DISPLAY_TZ,
    format_user_date,
    format_user_datetime,
    format_user_day_time,
    format_user_long_day,
    format_user_month_year,
    format_user_short_day,
)


def test_format_user_date_two_digits() -> None:
    assert format_user_date(date(2026, 12, 1)) == "01-12-2026"
    assert format_user_date(date(2026, 1, 9)) == "09-01-2026"
    assert format_user_date(date(2026, 12, 9)) == "09-12-2026"
    assert format_user_short_day(date(2026, 12, 9), "en") == "Wed 09-12-2026"
    assert format_user_short_day(date(2026, 12, 9), "nl") == "wo 09-12-2026"
    assert format_user_long_day(date(2026, 12, 9), "nl") == "woensdag 09-12-2026"


def test_format_user_datetime_amsterdam_winter() -> None:
    instant = datetime(2026, 12, 1, 12, 45, 55, tzinfo=UTC)
    assert format_user_datetime(instant, DISPLAY_TZ) == "01-12-2026 13:45"


def test_format_user_datetime_amsterdam_summer_dst() -> None:
    instant = datetime(2026, 7, 1, 10, 30, 0, tzinfo=UTC)
    assert format_user_datetime(instant, DISPLAY_TZ) == "01-07-2026 12:30"


def test_format_js_user_display() -> None:
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node is not installed")

    script = """
globalThis.document = { documentElement: {} };
const { readFile } = await import("node:fs/promises");
globalThis.fetch = async (url) => ({ json: async () => JSON.parse(await readFile(url, "utf8")) });
import { userDate, userDateTime, userTime, longDate, shortDay, dayDateTime } from "./js/format.js";
import { setLanguage } from "./js/i18n.js";
await setLanguage("en");
const winter = userDateTime("2026-12-01T12:45:55.000Z");
await setLanguage("nl");
const nlLong = longDate("2026-12-04");
const nlShort = shortDay("2026-11-12");
const nlMoment = dayDateTime("2026-11-12T18:30:00Z");
console.log(JSON.stringify({
  winter, nlLong, nlShort, nlMoment, day: userDate("2026-12-01"),
  time: userTime("2026-12-01T12:45:55.000Z"),
}));
"""
    static = Path(__file__).parents[1] / "src/vibesynergy/portal/static"
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=static,
        capture_output=True,
        text=True,
        check=True,
    )
    got = json.loads(out.stdout)
    assert got["day"] == "01-12-2026"
    assert got["winter"] == "01-12-2026 13:45"
    assert got["time"] == "13:45"
    # The page says it exactly as the server does (#373).
    assert got["nlLong"] == "vrijdag 04-12-2026" == format_user_long_day(date(2026, 12, 4), "nl")
    assert got["nlShort"] == "do 12-11-2026" == format_user_short_day(date(2026, 11, 12), "nl")
    moment = datetime(2026, 11, 12, 18, 30, tzinfo=UTC)
    assert got["nlMoment"] == "do 12-11-2026 19:30" == format_user_day_time(moment, "nl")


def test_weekday_and_month_names_follow_language() -> None:
    assert format_user_month_year(date(2026, 12, 1), "en") == "Dec 2026"
    assert format_user_month_year(date(2026, 12, 1), "nl") == "dec 2026"


def test_the_weekday_goes_in_front_where_the_day_matters() -> None:
    """#373: short in lists and tight rows, in full where there is room, Dutch and English."""
    day = date(2026, 11, 12)
    assert format_user_short_day(day, "nl") == "do 12-11-2026"
    assert format_user_short_day(day, "en") == "Thu 12-11-2026"
    assert format_user_long_day(day, "nl") == "donderdag 12-11-2026"
    assert format_user_long_day(day, "en") == "Thursday 12-11-2026"
    moment = datetime(2026, 11, 12, 18, 30, tzinfo=UTC)
    assert format_user_day_time(moment, "en") == "Thu 12-11-2026 19:30"
    assert format_user_day_time(moment, "nl", long=True) == "donderdag 12-11-2026 19:30"
    # Late in the evening in UTC is already the next day at home: the weekday follows.
    late = datetime(2026, 11, 12, 23, 30, tzinfo=UTC)
    assert format_user_day_time(late, "nl") == "vr 13-11-2026 00:30"
