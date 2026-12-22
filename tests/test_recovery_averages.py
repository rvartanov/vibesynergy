"""The 7-night averages (#322) and the check-in validation script, on synthetic data."""

from __future__ import annotations

import importlib.util
import math
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from vibesynergy.core.timeutil import Window
from vibesynergy.query import journal, kb_seeds
from vibesynergy.query import recovery_averages as ra
from vibesynergy.store.schema import daily_unified, kb_article, metadata

DAY = date(2026, 3, 1)
spec = importlib.util.spec_from_file_location(
    "recovery_validation", Path(__file__).parents[1] / "tools" / "recovery_validation.py"
)
assert spec and spec.loader
validation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validation)


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    metadata.create_all(engine)
    kb_seeds.sync(engine, create_only=True)
    return engine


def _put(engine, metric: str, values: dict[date, float]) -> None:
    with engine.begin() as conn:
        conn.execute(
            daily_unified.insert(),
            [
                {
                    "subject_id": 1,
                    "date": d,
                    "metric": metric,
                    "value": v,
                    "unit": "x",
                    "source": "garmin",
                }
                for d, v in values.items()
            ],
        )


def _nights(first_back: int, last_back: int, value: float) -> dict[date, float]:
    return {DAY - timedelta(days=i): value for i in range(last_back, first_back + 1)}


def test_seed_holds_the_method_values(engine) -> None:
    found = ra.rules(engine)
    assert found["missing"] is None
    assert (found["window_nights"], found["min_nights"], found["baseline_days"]) == (7, 3, 60)


def test_averages_against_the_own_range(engine) -> None:
    history = {DAY - timedelta(days=i): 50.0 + (i % 5) for i in range(7, 61)}
    _put(engine, ra.HRV, {**history, **_nights(6, 0, 30.0)})
    _put(engine, ra.DURATION, _nights(6, 0, 25_200.0))
    got = ra.averages(engine, DAY)
    assert got["ln_hrv"]["mean_ln"] == round(math.log(30), 3)
    assert got["ln_hrv"]["rmssd_ms"] == 30.0
    assert got["ln_hrv"]["position"] == "below"
    assert got["sleep_duration"] == {"nights": 7, "of": 7, "enough": True, "mean_s": 25_200}


def test_not_enough_nights_and_no_range(engine) -> None:
    _put(engine, ra.HRV, _nights(2, 0, 50.0))
    _put(engine, ra.DURATION, _nights(1, 0, 25_200.0))
    got = ra.averages(engine, DAY)
    assert got["sleep_duration"] == {"nights": 2, "of": 7, "enough": False}
    assert got["ln_hrv"]["enough"] and got["ln_hrv"]["range"] == {"nights": 2, "enough": False}
    assert "position" not in got["ln_hrv"]


def test_sick_days_are_left_out(engine) -> None:
    _put(engine, ra.DURATION, _nights(6, 0, 25_200.0))
    journal.add_note(engine, start=DAY, text="made-up", tags=["sick"])
    assert ra.averages(engine, DAY)["sleep_duration"]["nights"] == 6


def test_without_the_article_nothing_is_computed(engine) -> None:
    with engine.begin() as conn:
        conn.execute(kb_article.delete().where(kb_article.c.slug == ra.SLUG))
    assert ra.averages(engine, DAY)["missing_rule"].endswith("averages.window_nights")


def test_validation_report(engine) -> None:
    days = [DAY - timedelta(days=i) for i in range(30)]
    _put(engine, ra.DURATION, {d: 20_000.0 + 100 * i for i, d in enumerate(days)})
    for i, d in enumerate(days):
        journal.set_checkin(engine, d, sleep_quality=5 - i // 6)
    window = Window(days[-1], DAY)
    own = validation.measures(engine, window, "UTC")
    rho, n = validation.relate(
        own["Sleep duration, one night"],
        {d: float(5 - i // 6) for i, d in enumerate(days)},
        20,
    )
    assert n == 30 and rho is not None and rho < -0.9
    assert validation.relate({DAY: 1.0}, {DAY: 1.0}, 20) == (None, 1)
    text = validation.report(engine, window, "UTC", 20)
    assert "Sleep duration, 7-night average" in text and "sleep_quality" in text
