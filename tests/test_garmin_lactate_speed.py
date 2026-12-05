"""Garmin's lactate threshold speed is m/s divided by ten (#320). Made-up values only."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from vibesynergy.sources.garmin import lactate_speed
from vibesynergy.store import db


@pytest.mark.parametrize(
    ("pace", "speed"),
    [
        (300, 0.33333),  # 5:00 /km = 12.0 km/h
        (240, 0.41667),  # 4:00 /km = 15.0 km/h
        (360, 0.27778),  # 6:00 /km = 10.0 km/h
    ],
)
def test_known_pairs(pace: float, speed: float) -> None:
    assert lactate_speed.to_garmin(pace) == speed
    assert lactate_speed.to_pace(speed) == pace


def test_garmins_own_step_is_a_tenth_of_a_km_per_hour() -> None:
    # Garmin's detected values move in steps of 0.0027778: 0.1 km/h.
    assert lactate_speed.to_pace(0.33333 + 0.0027778) == pytest.approx(297.5, abs=0.1)


def test_round_trip() -> None:
    for pace in range(150, 601, 7):
        assert lactate_speed.to_pace(lactate_speed.to_garmin(pace)) == pytest.approx(pace, abs=0.1)


def test_no_value() -> None:
    for speed in (None, 0, -0.1, True, "0.3"):
        assert lactate_speed.to_pace(speed) is None
    with pytest.raises(ValueError):
        lactate_speed.to_garmin(0)


def test_migration_converts_paces_stored_with_the_old_reading(tmp_path) -> None:
    """0079: a pace stored as speed * 1000 becomes 100 / speed (only Garmin rows)."""
    engine = create_engine(f"sqlite:///{tmp_path / 'before.sqlite'}")
    try:
        db.upgrade(engine, "0078")
        now = "2026-09-20T12:00:00.000000+00:00"
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO raw_item (id, source, dataset, item_key, sha256, content_type, "
                    "size, request, fetched_at, last_seen_at, is_current) VALUES ('r1', 'garmin', "
                    "'profile', 'current', 'x', 'application/json', 0, '{}', :now, :now, 1)"
                ),
                {"now": now},
            )
            metric = "fitness.lactate_threshold.pace"
            for source, value in (("garmin", 333.3), ("other", 333.3)):
                conn.execute(
                    text(
                        "INSERT INTO daily_metric (subject_id, date, metric, source, value, unit, "
                        "raw_item_id, updated_at) VALUES (1, '2026-09-03', :metric, :source, "
                        ":value, 's/km', 'r1', :now)"
                    ),
                    {"metric": metric, "source": source, "value": value, "now": now},
                )
            conn.execute(
                text(
                    "INSERT INTO daily_unified (subject_id, date, metric, value, unit, source) "
                    "VALUES (1, '2026-09-03', :metric, 333.3, 's/km', 'garmin')"
                ),
                {"metric": metric},
            )
            for kind, extra in (
                ("lt", {"from": "garmin_profile", "pace_s_per_km": 240.0, "auto_detect": False}),
                ("lt", None),
                ("hr", {"pace_s_per_km": 240.0}),
            ):
                conn.execute(
                    text(
                        "INSERT INTO zone_set (source, kind, sport, valid_from, subject_id, "
                        "boundaries, threshold, extra, raw_item_id, updated_at) VALUES ('garmin', "
                        ":kind, :sport, '2026-09-20', 1, '[]', 170, :extra, 'r1', :now)"
                    ),
                    {
                        "kind": kind,
                        "sport": "running" if extra else "cycling",
                        "extra": json.dumps(extra or {}),
                        "now": now,
                    },
                )
        db.upgrade(engine)
        with engine.connect() as conn:
            values = dict(conn.execute(text("SELECT source, value FROM daily_metric")).fetchall())
            unified = conn.execute(text("SELECT value FROM daily_unified")).scalar()
            zones = {
                (kind, sport): json.loads(extra)
                for kind, sport, extra in conn.execute(
                    text("SELECT kind, sport, extra FROM zone_set")
                ).fetchall()
            }
        assert values == {"garmin": 300.0, "other": 333.3}
        assert unified == 300.0
        assert zones[("lt", "running")]["pace_s_per_km"] == 416.7  # 0.240 read as m/s / 10
        assert zones[("lt", "running")]["auto_detect"] is False
        assert zones[("lt", "cycling")] == {}
        assert zones[("hr", "running")] == {"pace_s_per_km": 240.0}
    finally:
        engine.dispose()
