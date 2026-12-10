"""An event starts as an estimate and is corrected by what was measured (#451): the
activity of the day is linked to its date, a date without one is "not recorded", a series
learns from its done dates, and the athlete's own setting beats the kind's default.
Synthetic data only."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import insert

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import event_kinds, knowledge, race_events, races, training
from vibesynergy.store.schema import activity_effort, activity_unified

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2027, 3, 17)  # a Wednesday
RULE = {"byday": ["TU"], "interval": 1}


@pytest.fixture
def kb(runtime):
    knowledge.upsert_article(
        runtime.engine,
        slug=event_kinds.SLUG,
        title="Event kinds",
        topic="season-method",
        body_md=(ROOT / "docs" / "kb" / "event-kinds.md").read_text(),
        author="athlete",
        status="active",
    )
    return runtime


def _activity(rt, day: date, *, hour: int = 18, minutes: int = 60, sport: str = "running") -> str:
    ident = f"g-{day.isoformat()}-{hour}-{sport}"
    with rt.engine.begin() as conn:
        conn.execute(
            insert(activity_unified).values(
                group_id=ident,
                subject_id=1,
                start_utc=datetime(day.year, day.month, day.day, hour, 30, tzinfo=UTC),
                local_date=day,
                tz_offset_s=0,
                sport=sport,
                name="Evening run",
                elapsed_s=minutes * 60,
                moving_s=minutes * 60,
                primary_source="garmin",
                sources=[f"strava:{ident}"],
                updated_at=utc_now(),
            )
        )
    return ident


def _rpe(rt, ident: str, rpe: int) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            insert(activity_effort).values(
                source_ref=f"strava:{ident}", subject_id=1, rpe=rpe, updated_at=utc_now()
            )
        )


def _loads(monkeypatch, per_id: dict[str, float]) -> None:
    monkeypatch.setattr(
        training,
        "own_loads",
        lambda engine, window, ids: {i: per_id[i] for i in ids if i in per_id},
    )


def _series(rt, **extra) -> str:
    done = race_events.add(
        rt.engine,
        {
            "kind": "group_training",
            "name": "Run group",
            "date": date(2027, 2, 16),
            "start_time": "18:00",
            "duration_min": 60,
            "sport": "run",
            "repeat": RULE,
            **extra,
        },
        reason="test",
        author="t",
    )
    return done["race"]["id"]


def _effects(rt) -> dict[str, dict]:
    rows = races.event_rows(rt.engine, date(2027, 2, 1), date(2027, 4, 30), today=TODAY)
    return {r["date"].isoformat(): r["effect"] for r in rows}


def test_an_event_with_a_matching_activity_counts_its_measured_load(kb, monkeypatch) -> None:
    _series(kb)
    ident = _activity(kb, date(2027, 3, 16), hour=17)  # 17:30 to 18:30 overlaps 18:00
    _activity(kb, date(2027, 3, 16), hour=6, minutes=30)  # an earlier one, not linked
    _loads(monkeypatch, {ident: 90.0})  # 90 per hour: hard
    outcome = _effects(kb)["2027-03-16"]["outcome"]
    assert outcome["state"] == "measured"
    assert outcome["activity"]["id"] == ident
    assert outcome["activity"]["load"] == 90
    assert outcome["level"] == "hard"


def test_a_past_date_without_activity_is_not_recorded_and_a_rpe_counts(kb, monkeypatch) -> None:
    _series(kb)
    _loads(monkeypatch, {})
    effects = _effects(kb)
    assert effects["2027-03-09"]["outcome"]["state"] == "not_recorded"
    assert effects["2027-03-23"]["outcome"]["state"] == "estimate"
    # A manual activity with only a felt effort: its RPE decides the level.
    ident = _activity(kb, date(2027, 3, 9))
    _rpe(kb, ident, 8)
    outcome = _effects(kb)["2027-03-09"]["outcome"]
    assert outcome["state"] == "measured"
    assert outcome["activity"]["rpe"] == 8
    assert outcome["level"] == "hard"


def test_the_next_dates_start_from_the_mean_of_the_done_ones(kb, monkeypatch) -> None:
    _series(kb)
    ids = [_activity(kb, date(2027, 3, d)) for d in (2, 9, 16)]
    _loads(monkeypatch, {ids[0]: 30.0, ids[1]: 20.0, ids[2]: 25.0})  # mean 25 per hour
    effect = _effects(kb)["2027-03-23"]
    assert effect["load"] == "easy"  # the kind's default is moderate
    assert effect["load_source"] == "series"
    assert effect["learned_from"] == 3


def test_a_single_event_keeps_the_kinds_estimate(kb, monkeypatch) -> None:
    race_events.add(
        kb.engine,
        {"kind": "group_training", "name": "Once", "date": date(2027, 3, 16), "sport": "run"},
        reason="test",
        author="t",
    )
    ident = _activity(kb, date(2027, 3, 16))
    _loads(monkeypatch, {ident: 20.0})
    rows = races.event_rows(kb.engine, date(2027, 3, 1), date(2027, 3, 31), today=TODAY)
    effect = rows[0]["effect"]
    assert effect["load"] == "moderate"
    assert effect["load_source"] == "kind"
    assert effect["outcome"]["level"] == "easy"  # measured, but nothing learned from it


def test_an_override_wins_over_the_kind_default_until_learning_refines_it(kb, monkeypatch) -> None:
    _series(kb, load="easy")
    _loads(monkeypatch, {})
    effect = _effects(kb)["2027-03-23"]
    assert (effect["load"], effect["load_source"]) == ("easy", "override")
    ident = _activity(kb, date(2027, 3, 16))
    _loads(monkeypatch, {ident: 100.0})
    effect = _effects(kb)["2027-03-23"]
    assert (effect["load"], effect["load_source"]) == ("hard", "series")


def test_the_override_is_for_a_kind_that_counts_as_load_and_must_be_valid(kb) -> None:
    with pytest.raises(race_events.RaceError):
        race_events.validate({"kind": "group_training", "name": "x", "date": TODAY, "load": "huge"})
    row = race_events.validate({"kind": "other", "name": "x", "date": TODAY, "load": "hard"})
    assert row["load"] is None


def test_the_plan_builder_moment_starts_from_the_learned_load(kb, monkeypatch) -> None:
    from vibesynergy.query import fixed_events

    _series(kb, session={"sport": "run", "duration_min": 60})
    ident = _activity(kb, date(2027, 3, 16))
    _loads(monkeypatch, {ident: 100.0})
    moments = fixed_events.moments(kb.engine, date(2027, 3, 23), date(2027, 3, 23), TODAY)
    assert [m["load"] for m in moments] == ["hard"]


def test_the_seed_holds_the_learning_rules() -> None:
    kinds = event_kinds.load(None)
    assert event_kinds.learning(kinds)["missing"] == "learning.window"
    from vibesynergy.query import season_method

    parsed = season_method.parse((ROOT / "docs" / "kb" / "event-kinds.md").read_text())
    rule = event_kinds.learning(parsed)
    assert rule["missing"] is None and rule["window"] == 4
    assert "group_training" in rule["kinds"]
    assert event_kinds.level_of(parsed, per_hour=10) == "easy"
    assert event_kinds.level_of(parsed, rpe=9) == "hard"
