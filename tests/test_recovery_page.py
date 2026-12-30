"""Recovery page: the recovery series and the morning check-ins."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient

from vibesynergy.portal.app import create_portal_app
from vibesynergy.store.schema import checkin, daily_unified


def test_recovery_api_gives_series_and_checkins(runtime) -> None:
    with runtime.engine.begin() as conn:
        conn.execute(
            checkin.insert().values(
                subject_id=1,
                date=date(2026, 11, 3),
                sleep_quality=4,
                soreness=2,
                note="Synthetic",
                updated_at=datetime(2026, 11, 3, 7, tzinfo=UTC),
            )
        )
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    reply = api.get("/api/recovery", params={"start": "2026-11-01", "end": "2026-11-05"}).json()
    data = reply["data"]
    assert "hrv.night_avg" in data["series"]["columns"]  # no rows without data
    (row,) = data["checkins"]
    assert row["date"] == "2026-11-03" and row["sleep_quality"] == 4 and "subject_id" not in row
    assert reply["meta"]["period"] == {"start": "2026-11-01", "end": "2026-11-05"}
    # The recovery markers moved here from Zones & thresholds (#247); none without data.
    assert data["markers"] == dict.fromkeys(("resting_hr", "hrv_low", "hrv_high", "hrv_week"))
    too_long = api.get("/api/recovery", params={"start": "2024-01-01", "end": "2026-11-05"})
    assert too_long.status_code == 400


def _put(runtime, metric: str, values: dict[date, float]) -> None:
    with runtime.engine.begin() as conn:
        conn.execute(
            daily_unified.insert(),
            [
                {
                    "subject_id": 1,
                    "date": d,
                    "metric": metric,
                    "value": v,
                    "unit": "",
                    "source": "a",
                }
                for d, v in values.items()
            ],
        )


def test_a_long_period_is_averaged_per_week_for_who_asks(runtime) -> None:
    monday, last = date(2024, 1, 1), date(2026, 11, 5)  # a Thursday
    _put(
        runtime,
        "hrv.night_avg",
        {monday: 40, monday + timedelta(days=6): 50, monday + timedelta(days=14): 60, last: 70},
    )
    _put(runtime, "hr.resting", {monday + timedelta(days=1): 48, last - timedelta(days=1): 52})
    # Sleep starts later than the rest: both reads still answer per week, over the same dates.
    _put(runtime, "sleep.duration", {last - timedelta(days=3): 25000, last: 27000})
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    asked = {"start": "2000-01-01", "end": str(last), "weeks": 1}
    reply = api.get("/api/recovery", params=asked).json()
    data, series = reply["data"], reply["data"]["series"]
    assert data["by"] == "week" and "checkins" not in data
    assert reply["meta"]["period"] == {"start": str(monday), "end": str(last)}
    hrv, rhr = (series["columns"].index(m) for m in ("hrv.night_avg", "hr.resting"))
    first, gap, third = series["rows"][:3]
    assert (first[0], first[hrv], first[rhr]) == ("2024-01-01", 45, 48)
    assert gap[0] == "2024-01-08" and set(gap[1:]) == {None}
    assert third[hrv] == 60 and third[rhr] is None
    assert [n["hrv.night_avg"] for n in series["n"][:3]] == [2, 0, 1]
    assert series["rows"][-1][0] == "2026-11-02"  # the part week at the end
    # The days that hold the latest values, for the chips.
    assert [row[0] for row in data["latest"]["rows"]] == ["2026-11-04", "2026-11-05"]
    sleep = api.get("/api/sleep", params=asked).json()
    assert sleep["data"]["by"] == "week" and sleep["meta"]["period"]["start"] == str(monday)

    # A long period with less than a year of values, and every shorter one, stay per day.
    api_start = {"start": "2026-01-01", "end": str(last), "weeks": 1}
    short = api.get("/api/recovery", params=api_start).json()
    assert "by" not in short["data"] and short["meta"]["period"]["start"] == "2026-01-01"
    plain = api.get("/api/recovery", params={**api_start, "weeks": 0}).json()["data"]
    assert short["data"]["series"] == plain["series"] and "checkins" in plain


def test_all_time_opens_without_data_and_with_a_short_history(runtime) -> None:
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    everything = {"period": "all", "weeks": 1}
    for path in ("/api/recovery", "/api/sleep"):
        assert api.get(path, params=everything).json()["data"]["series"]["rows"] == []
    today = datetime.now(UTC).date()
    _put(runtime, "hr.resting", {today - timedelta(days=d): 50 for d in range(1, 41)})
    data = api.get("/api/recovery", params=everything).json()["data"]
    assert "by" not in data and len(data["series"]["rows"]) == 40
