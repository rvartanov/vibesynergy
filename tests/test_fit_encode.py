"""The FIT writer (``vibesynergy.fit.encode``): what it writes is read back by fitdecode with
its checksums, and by VibeSynergy's own decoder. Synthetic data only."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import fitdecode

from vibesynergy.fit.decode import decode, map_fit
from vibesynergy.fit.encode import Summary, activity_file, crc, sport_of
from vibesynergy.model import Activity, Stream

START = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)


def _ride(n: int = 300, **channels):
    times = [START + timedelta(seconds=i) for i in range(n)]
    summary = Summary(
        start=START,
        elapsed_s=n,
        moving_s=n - 10,
        distance_m=n * 8.0,
        ascent_m=42.0,
        calories=150.0,
        avg_hr=140.0,
        max_hr=160.0,
        avg_power=210.0,
        avg_speed=8.0,
        sport_type="Ride",
        tz_offset_s=3600,
    )
    return activity_file(summary, times, channels, serial=7)


def test_fitdecode_reads_it_with_valid_checksums() -> None:
    data = _ride(hr=[150.0] * 300, power=[210.0] * 300)
    kinds = []
    with fitdecode.FitReader(io.BytesIO(data), check_crc=fitdecode.CrcCheck.RAISE) as reader:
        for frame in reader:
            if isinstance(frame, fitdecode.FitDataMessage):
                kinds.append(frame.name)
    assert kinds[0] == "file_id" and kinds[-1] == "activity"
    assert kinds.count("record") == 300 and kinds.count("session") == 1
    assert crc(data) == 0  # a file with its CRC appended checks to zero


def test_the_totals_and_channels_come_back() -> None:
    n = 300
    data = _ride(
        n,
        lat=[52.1 + i * 1e-5 for i in range(n)],
        lon=[5.1] * n,
        alt=[12.4] * n,
        hr=[150.0] * n,
        cadence=[88.0] * n,
        dist=[i * 8.0 for i in range(n)],
        speed=[8.0] * n,
        power=[210.0] * n,
        temp=[18.0] * n,
    )
    fit = decode(data)
    session = fit.first("session")
    assert session.get("sport") == "cycling"
    assert session.get("total_elapsed_time") == 300 and session.get("total_timer_time") == 290
    assert session.get("total_distance") == 2400 and session.get("total_ascent") == 42
    assert session.get("avg_heart_rate") == 140 and session.get("max_heart_rate") == 160
    assert session.get("avg_power") == 210 and session.get("max_power") == 210
    records = map_fit(data, timezone="UTC", with_activity=True)
    stream = next(r for r in records if isinstance(r, Stream))
    assert abs(stream.columns["lat"][10] - (52.1 + 10e-5)) < 1e-6
    assert stream.columns["hr"][0] == 150 and stream.columns["power"][0] == 210
    assert abs(stream.columns["alt"][0] - 12.4) < 0.2 and stream.columns["dist"][10] == 80
    activity = next(r for r in records if isinstance(r, Activity))
    assert activity.start_utc == START and activity.distance_m == 2400


def test_missing_values_stay_empty_and_a_summary_alone_is_a_file() -> None:
    hr = [None if i % 2 else 120.0 for i in range(10)]
    stream = next(r for r in map_fit(_ride(10, hr=hr), timezone="UTC") if isinstance(r, Stream))
    assert stream.columns["hr"][0] == 120 and stream.columns["hr"][1] is None
    fit = decode(_ride(10))
    assert fit.file_type == "activity" and len(fit.messages["record"]) == 10
    bare = activity_file(Summary(start=START, elapsed_s=600))
    assert decode(bare).first("session").get("total_elapsed_time") == 600


def test_the_file_never_poses_as_a_garmin_device_and_serials_differ() -> None:
    one, two = decode(_ride(5)), decode(activity_file(Summary(START, 5), serial=8))
    assert one.first("file_id").get("manufacturer") in ("development", 255)
    assert one.fit_id != two.fit_id


def test_sports() -> None:
    assert sport_of("Run") == (1, 0) and sport_of("TrailRun") == (1, 3)
    assert sport_of("VirtualRide") == (2, 58) and sport_of("weight_training") == (10, 20)
    assert sport_of("Kitesurf") == (0, 0) and sport_of(None) == (0, 0)
