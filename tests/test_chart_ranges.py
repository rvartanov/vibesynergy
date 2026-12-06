"""Ranges for colouring charts (#218): every limit comes from a rule VibeSynergy already
judges a day by (the safety floor, the blood-pressure stages), relative to the athlete's own
norm where the rule is; a kind without a known limit has no range. Synthetic data only."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from fastapi.testclient import TestClient

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chart_ranges, safety_floor
from vibesynergy.query.views import BP_CATEGORIES, _bp_category
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import daily_unified

FLOOR = safety_floor.THRESHOLDS


def _seed_resting(rt, today, value_for_age) -> None:
    rows = [
        {
            "subject_id": 1,
            "date": today - timedelta(days=age),
            "metric": "hr.resting",
            "value": value_for_age(age),
            "unit": "bpm",
            "source": "garmin",
        }
        for age in range(0, 41)
    ]
    with rt.engine.begin() as conn:
        conn.execute(daily_unified.insert(), rows)


def _shape(found: dict) -> None:
    assert found["worse"] in ("higher", "lower")
    tones = [limit["tone"] for limit in found["limits"]]
    # From mild to strict: the strictest is danger, any before it warning.
    assert tones[-1] == "danger"
    assert all(tone == "warning" for tone in tones[:-1])
    for limit in found["limits"]:
        assert limit["op"] in (">=", ">", "<=", "<")
        assert limit["rule"]


def test_daily_limits_come_from_the_safety_floor(runtime) -> None:
    today = today_in(runtime.settings.timezone)
    found = chart_ranges.daily(runtime.engine, today)
    assert found["sleep.duration"]["worse"] == "lower"
    assert found["sleep.duration"]["limits"][0]["at"] == FLOOR["short_sleep_s"]
    assert found["sleep.duration"]["limits"][0]["op"] == "<"
    assert found["recovery.readiness"]["limits"][0]["at"] == FLOOR["readiness_low"]
    assert found["recovery.readiness"]["limits"][0]["op"] == "<="
    for kind in found.values():
        _shape(kind)
    # No norm yet: resting heart rate has no limit, so its chart stays one colour.
    assert "hr.resting" not in found
    # Kinds without a known limit are never in it.
    for kind in ("sleep.score", "recovery.body_battery.max", "recovery.stress.avg", "body.weight"):
        assert kind not in found


def test_resting_heart_rate_limit_is_the_floor_rule_over_your_own_norm(runtime) -> None:
    today = today_in(runtime.settings.timezone)
    _seed_resting(runtime, today, lambda age: 48.0 if age % 2 else 52.0)
    found = chart_ranges.daily(runtime.engine, today)["hr.resting"]
    _shape(found)
    assert found["worse"] == "higher"
    assert found["norm"] == 50.0
    assert found["limits"] == [
        {"at": 50.0 + FLOOR["rhr_up_bpm"], "op": ">=", "tone": "danger", "rule": "rhr_up"}
    ]


def test_pain_has_two_steps_from_the_floor() -> None:
    found = chart_ranges.pain()
    _shape(found)
    assert [(limit["at"], limit["tone"]) for limit in found["limits"]] == [
        (FLOOR["pain_flag"], "warning"),
        (FLOOR["pain_refuse"], "danger"),
    ]


def test_blood_pressure_limits_follow_the_reading_categories() -> None:
    found = chart_ranges.blood_pressure()
    for kind in found.values():
        _shape(kind)
    systolic = [limit["at"] for limit in found["bp.systolic"]["limits"]]
    diastolic = [limit["at"] for limit in found["bp.diastolic"]["limits"]]
    assert len(systolic) == len(diastolic) == 2
    # A reading at a limit gets that stage as its category; just under, it does not.
    names = [name for name, _, dia in BP_CATEGORIES if dia is not None]
    for name, sys_at, dia_at in zip(names, systolic, diastolic, strict=True):
        assert _bp_category(sys_at, 0) == name
        assert _bp_category(0, dia_at) == name
    assert _bp_category(119, 79) == "normal"
    assert _bp_category(125, 70) == "elevated"


def test_the_pages_send_their_ranges(runtime) -> None:
    today = today_in(runtime.settings.timezone)
    _seed_resting(runtime, today, lambda age: 50.0)
    host = "server.example.ts.net"
    rt = Runtime.open(replace(runtime.settings, server={"public_url": f"https://{host}"}))
    client = TestClient(create_portal_app(rt), base_url=f"https://{host}:8447")
    recovery = client.get("/api/recovery").json()["data"]["ranges"]
    assert recovery["hr.resting"]["limits"][0]["at"] == 50.0 + FLOOR["rhr_up_bpm"]
    assert "sleep.duration" in client.get("/api/sleep").json()["data"]["ranges"]
    assert "hr.resting" in client.get("/api/today").json()["data"]["ranges"]
    assert client.get("/api/injuries").json()["data"]["pain_range"]["worse"] == "higher"
    assert set(client.get("/api/body").json()["data"]["ranges"]) == {"bp.systolic", "bp.diastolic"}
    rt.close()
