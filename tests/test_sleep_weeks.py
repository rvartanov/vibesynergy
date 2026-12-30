"""The sleep page over a long period: the average night per week. Synthetic nights only."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from vibesynergy.core.timeutil import Window
from vibesynergy.derive import unify
from vibesynergy.model import DailyMetric, SleepSession
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal.api import SLEEP_METRICS, SLEEP_WEEKS_AFTER_DAYS
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import views
from vibesynergy.runtime import Runtime

HOST = "server.example.ts.net"
ZONE = "Europe/Amsterdam"
MONDAY = date(2025, 3, 3)


def night(day: date, bed: str, wake: str, asleep_h: float, score: float = 80) -> list:
    """The night that ends on ``day``; a bedtime after noon is on the evening before."""
    tz = ZoneInfo(ZONE)
    start, end = time.fromisoformat(bed), time.fromisoformat(wake)
    evening = day - timedelta(days=1) if start > end else day
    return [
        SleepSession(
            f"night-{day}",
            day,
            start_utc=datetime.combine(evening, start, tzinfo=tz).astimezone(UTC),
            end_utc=datetime.combine(day, end, tzinfo=tz).astimezone(UTC),
            duration_s=asleep_h * 3600,
            score=score,
        ),
        DailyMetric(day, "sleep.duration", asleep_h * 3600, "s"),
        DailyMetric(day, "sleep.score", score, "score"),
        DailyMetric(day, "sleep.avg_hr", 40 + asleep_h, "bpm"),
    ]


def seed(rt, *nights: list) -> None:
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="weeks",
        payload=b"w",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, [r for n in nights for r in n], source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)


def by_week(rt, start: date, end: date) -> dict:
    return views.sleep_weeks(rt.engine, Window(start, end), SLEEP_METRICS, timezone=ZONE)


def test_missing_nights_are_left_out_and_an_empty_week_is_a_gap(runtime) -> None:
    seed(
        runtime,
        night(MONDAY, "23:00", "07:00", 6, 60),
        night(MONDAY + timedelta(days=6), "23:00", "07:00", 8, 90),  # Sunday: the same week
        night(MONDAY + timedelta(days=14), "23:00", "07:00", 7),
    )
    out = by_week(runtime, MONDAY, MONDAY + timedelta(days=20))
    weeks = [str(MONDAY + timedelta(days=d)) for d in (0, 7, 14)]
    assert [(w["week"], w["nights"]) for w in out["weeks"]] == list(
        zip(weeks, (2, 0, 1), strict=True)
    )
    series = out["series"]
    asleep = series["columns"].index("sleep.duration")
    score = series["columns"].index("sleep.score")
    assert [row[0] for row in series["rows"]] == weeks
    assert [row[asleep] for row in series["rows"]] == [7 * 3600, None, 7 * 3600]
    assert [row[score] for row in series["rows"]] == [75, None, 80]
    assert [n["sleep.duration"] for n in series["n"]] == [2, 0, 1]
    assert out["weeks"][1]["bed_min"] is None and out["weeks"][1]["wake_min"] is None


@pytest.mark.parametrize(
    ("times", "bed", "wake"),
    [
        ([("23:30", "07:00"), ("00:30", "08:00")], 12 * 60, 19 * 60 + 30),  # 00:00, 07:30
        ([("22:00", "06:00"), ("23:00", "07:00")], 10 * 60 + 30, 18 * 60 + 30),
        # Who sleeps by day: 11:30 and 12:30 average to noon, not midnight.
        ([("11:30", "19:00"), ("12:30", "20:00")], 0, 7 * 60 + 30),
    ],
)
def test_clock_times_average_right_around_midnight(runtime, times, bed, wake) -> None:
    seed(runtime, *(night(MONDAY + timedelta(days=i), *t, 7) for i, t in enumerate(times)))
    (week,) = by_week(runtime, MONDAY, MONDAY + timedelta(days=6))["weeks"]
    assert (week["bed_min"], week["wake_min"]) == (bed, wake)


def test_a_part_week_at_both_ends_counts_only_the_nights_in_the_period(runtime) -> None:
    seed(
        runtime,
        *(night(MONDAY + timedelta(days=d), "23:00", "07:00", 5 + d % 7 / 2) for d in range(21)),
    )
    friday, tuesday = MONDAY + timedelta(days=4), MONDAY + timedelta(days=15)
    out = by_week(runtime, friday, tuesday)
    # A week is named after its Monday, also when that day is before the period.
    assert [(w["week"], w["nights"]) for w in out["weeks"]] == [
        (str(MONDAY), 3),
        (str(MONDAY + timedelta(days=7)), 7),
        (str(MONDAY + timedelta(days=14)), 2),
    ]
    asleep = out["series"]["columns"].index("sleep.duration")
    assert [row[asleep] / 3600 for row in out["series"]["rows"]] == [7.5, 6.5, 5.25]


def test_no_nights_at_all(runtime) -> None:
    out = by_week(runtime, MONDAY, MONDAY + timedelta(days=500))
    assert out["weeks"] == [] and out["nights"] == [] and out["series"]["rows"] == []


def test_only_a_caller_that_asks_gets_weeks_and_the_totals_stay_those_of_the_nights(
    runtime,
) -> None:
    rt = Runtime.open(replace(runtime.settings, server={"public_url": f"https://{HOST}"}))
    days = SLEEP_WEEKS_AFTER_DAYS + 1
    start = MONDAY - timedelta(days=days - 1)
    seed(
        rt,
        *(
            night(
                start + timedelta(days=d), f"23:{d % 60:02d}", "07:00", 6 + d % 5 / 2, 60 + d % 30
            )
            for d in range(days)
            if d % 9 != 4  # some nights are missing
        ),
    )
    client = TestClient(create_portal_app(rt), base_url=f"https://{HOST}:8447")

    def ask(first: date, **more) -> dict:
        params = {"start": str(first), "end": str(MONDAY), **more}
        return client.get("/api/sleep", params=params).json()["data"]

    nights, weeks = ask(start), ask(start, weeks=1)
    assert "by" not in nights and len(nights["nights"]) == sum(d % 9 != 4 for d in range(days))
    assert weeks["by"] == "week"
    assert sum(w["nights"] for w in weeks["weeks"]) == len(nights["nights"])
    assert weeks["summary"] == nights["summary"]
    assert weeks["regularity"] == nights["regularity"]
    heart = [40 + n["duration_s"] / 3600 for n in nights["nights"]]
    assert weeks["during"]["sleep.avg_hr"]["mean"] == pytest.approx(sum(heart) / len(heart), 1e-4)
    # One by one only the latest night is left (none here has a sleep check).
    assert weeks["nights"] == nights["nights"][-1:]
    # Up to the limit nothing changes, whoever asks.
    assert ask(start + timedelta(days=1), weeks=1) == ask(start + timedelta(days=1))
    rt.close()
