"""RPE and Feel per activity: Garmin's value, and your own entry, which always wins (12-11)."""

from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from vibesynergy.query import activity_effort as effort
from vibesynergy.sources.intervals_icu.client import (
    API_KEY_ENV,
    ATHLETE_ID_ENV,
    IntervalsIcuClient,
)
from vibesynergy.store.schema import activity

DAY = date(2026, 10, 29)
START = "2026-10-29T18:32:35+00:00"


def _garmin(rt, source_id: str, *, start: str = START, extra: dict | None = None) -> str:
    stored = rt.raw.put(
        source="garmin",
        dataset="activities",
        item_key=source_id,
        payload=json.dumps({"id": source_id}).encode(),
        content_type="application/json",
    )
    with rt.engine.begin() as conn:
        conn.execute(
            activity.insert().values(
                source="garmin",
                source_id=source_id,
                subject_id=1,
                start_utc=datetime.fromisoformat(start),
                tz_offset_s=3600,
                local_date=DAY,
                sport="running",
                name="Easy run",
                elapsed_s=2400,
                moving_s=2400,
                distance_m=6000,
                extra=extra or {},
                raw_item_id=stored.id,
                updated_at=datetime.fromisoformat("2026-10-29T20:00:00+00:00"),
            )
        )
    rt.derive()
    return f"garmin:{source_id}"


def _icu_month(rt, items: list[dict]) -> None:
    rt.raw.put(
        source="intervals_icu",
        dataset="activities",
        item_key="2026-10",
        payload=json.dumps(items).encode(),
        content_type="application/json",
    )


def _connected(monkeypatch) -> None:
    """intervals.icu looks set up; every call in these tests goes to a mocked client."""
    monkeypatch.setenv(API_KEY_ENV, "secret-key")
    monkeypatch.setenv(ATHLETE_ID_ENV, "i000001")


class ActivityApi:
    """intervals.icu activity GET/PUT, mocked."""

    def __init__(self, record: dict) -> None:
        self.record = dict(record)
        self.calls: list[tuple] = []

    def exchange(self, method, url, params, headers, body):
        self.calls.append((method, url, json.loads(body) if body else None))
        assert "/api/v1/activity/" in url
        if method == "GET":
            return 200, {}, json.dumps(self.record).encode()
        if method == "PUT":
            self.record.update(json.loads(body))
            return 200, {}, json.dumps(self.record).encode()
        return 405, {}, b""

    def client(self) -> IntervalsIcuClient:
        return IntervalsIcuClient(
            "secret-key", "i000001", exchange=self.exchange, interval=0, write_interval=0
        )


def test_scales() -> None:
    # Garmin effort 10-100 is RPE x 10; Garmin feel 100 (very strong) is Feel 1 (Strong).
    assert [effort.garmin_rpe(v) for v in (10, 30, 80, 100)] == [1, 3, 8, 10]
    assert [effort.garmin_feel(v) for v in (100, 75, 50, 25, 0)] == [1, 2, 3, 4, 5]
    assert effort.garmin_rpe(None) is None and effort.garmin_feel("x") is None
    assert effort.RPE_LABELS[1] == "Nothing at all" and effort.RPE_LABELS[10] == "Max effort"
    assert effort.FEEL_LABELS == {1: "Strong", 2: "Good", 3: "Normal", 4: "Poor", 5: "Weak"}
    with pytest.raises(effort.EffortError):
        effort.validate("rpe", 11)
    with pytest.raises(effort.EffortError):
        effort.validate("feel", 0)


def test_portal_note_about_an_activity_with_pain_tag(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.core.timeutil import Window
    from vibesynergy.portal.app import create_portal_app
    from vibesynergy.query import journal

    key = _garmin(runtime, "606")
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal"}
    saved = client.post(
        "/api/diary/note",
        json={"text": "Calf tight at 5 km", "tags": ["pain"], "activity_id": key, "date": str(DAY)},
        headers=headers,
    )
    assert saved.status_code == 200
    page = client.get("/api/activity", params={"id": key}, headers=headers).json()["data"]
    assert [n["text"] for n in page["notes"]] == ["Calf tight at 5 km"]
    assert page["notes"][0]["tags"] == ["pain"]
    assert journal.notes(runtime.engine, Window(DAY, DAY), tag="pain")
    assert "pain" in client.get("/api/diary", headers=headers).json()["data"]["choices"]["tags"]
    unknown = client.post(
        "/api/diary/note", json={"text": "x", "activity_id": "garmin:nope"}, headers=headers
    )
    assert unknown.status_code == 404 and unknown.json()["code"] == "no_activity"


def test_your_entry_wins_over_garmin_and_clearing_brings_garmin_back(runtime) -> None:
    key = _garmin(runtime, "101", extra={"rpe": 30.0, "feel": 75.0})
    got = effort.for_activity(runtime.engine, runtime.raw, key)
    assert got["rpe"] == {
        "value": 3,
        "source": "garmin",
        "label": "Easy",
        "editable": True,
        "others": [],
    }
    saved = effort.set_effort(runtime.engine, runtime.raw, key, rpe=7)
    assert (saved["rpe"]["value"], saved["rpe"]["source"]) == (7, "vibesynergy")
    assert saved["rpe"]["others"] == [{"source": "garmin", "value": 3}]
    assert (saved["feel"]["value"], saved["feel"]["source"]) == (2, "garmin")
    cleared = effort.set_effort(runtime.engine, runtime.raw, key, rpe=None, fields={"rpe"})
    assert (cleared["rpe"]["value"], cleared["rpe"]["source"]) == (3, "garmin")


def test_nothing_goes_to_intervals_icu(runtime, monkeypatch) -> None:
    def refuse(*_args, **_kwargs):
        raise AssertionError("intervals.icu must not be called for RPE/Feel")

    monkeypatch.setattr(IntervalsIcuClient, "update_activity_effort", refuse, raising=False)
    key = _garmin(runtime, "202")
    effort.set_effort(runtime.engine, runtime.raw, key, rpe=5, feel=2)
    assert not hasattr(effort, "push") and not hasattr(effort, "retry_pending")


def test_portal_and_mcp_show_and_save_effort(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    key = _garmin(runtime, "505", extra={"rpe": 20.0})
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal"}
    page = client.get("/api/activity", params={"id": key}, headers=headers).json()["data"]
    assert page["effort"]["rpe"]["source"] == "garmin" and page["effort"]["rpe"]["editable"]
    saved = client.post(
        "/api/activity-effort", json={"id": key, "feel": 3, "rpe": 9}, headers=headers
    ).json()["data"]
    assert saved["feel"]["source"] == saved["rpe"]["source"] == "vibesynergy"
    listed = client.get("/api/activities", params={"period": "all"}, headers=headers).json()[
        "data"
    ]["activities"]
    assert listed[0]["effort"] == {
        "rpe": 9,
        "rpe_source": "vibesynergy",
        "feel": 3,
        "feel_source": "vibesynergy",
    }


# Suggestions (#463) -----------------------------------------------------------------------


def test_rpe_is_suggested_from_heart_rate_zones_and_the_length_of_the_session() -> None:
    easy = {1: 600.0, 2: 1800.0}
    # Mostly zone 2 for 40 minutes: easy, no long-session bonus.
    assert effort.suggest_rpe(easy, 2400) == {"value": 3, "basis": ["heart_rate"]}
    # The same zones for 100 minutes feel one point harder; for 160 minutes two.
    assert effort.suggest_rpe(easy, 6000)["value"] == 4
    assert effort.suggest_rpe(easy, 9600) == {"value": 5, "basis": ["heart_rate", "duration"]}
    # Hard intervals read between the anchors of zones 4 and 5.
    hard = {1: 300.0, 4: 900.0, 5: 900.0}
    assert effort.suggest_rpe(hard, 2400)["value"] == 7
    # Too little heart-rate time (or none) gives no suggestion: the chips stay plain.
    assert effort.suggest_rpe({2: 300.0}, 300) is None
    assert effort.suggest_rpe({}, 3600) is None


def test_a_session_inside_its_planned_zone_is_not_suggested_harder_than_the_plan() -> None:
    zones = {2: 1500.0, 3: 300.0}  # 17% in zone 3
    assert effort.suggest_rpe(zones, 1800)["value"] == 3
    # Planned up to zone 3 and stayed in it: capped at the plan's anchor plus one, noted as plan.
    capped = effort.suggest_rpe({2: 600.0, 3: 1800.0}, 2400, ceiling=2)
    assert capped is not None and capped["value"] >= 4
    inside = effort.suggest_rpe({2: 2400.0}, 2400, ceiling=3)
    assert inside == {"value": 3, "basis": ["heart_rate", "plan"]}


def test_feel_is_suggested_only_against_a_planned_zone() -> None:
    zones = {1: 600.0, 2: 1800.0}
    assert effort.suggest_feel(zones, 2400, None) is None
    assert effort.suggest_feel(zones, 2400, 2) == {"value": 3, "basis": ["heart_rate", "plan"]}
    above = {2: 1200.0, 4: 1200.0}  # half of it above an easy session's zone
    assert effort.suggest_feel(above, 2400, 2)["value"] == 4
    assert effort.suggest_feel({2: 200.0}, 200, 2) is None


def _zones(rt, group_id: str, zones: dict[int, float]) -> None:
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.store.schema import activity_zone_own

    with rt.engine.begin() as conn:
        conn.execute(
            activity_zone_own.insert().values(
                group_id=group_id, kind="hr", inputs="x", zones=zones, computed_at=utc_now()
            )
        )


def test_the_activity_page_suggests_but_stores_nothing_until_you_tap(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    key = _garmin(runtime, "707")
    group = effort._group(runtime.engine, effort_resolve(runtime, key))["group_id"]
    _zones(runtime, group, {1: 300.0, 2: 1800.0})
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal"}
    page = client.get("/api/activity", params={"id": key}, headers=headers).json()["data"]
    rpe = page["effort"]["rpe"]
    assert rpe["value"] is None and rpe["source"] is None
    assert rpe["suggested"]["value"] == 3 and rpe["suggested"]["label"] == "Easy"
    assert "suggested" not in page["effort"]["feel"]  # no plan zone: Feel is left to you
    # The suggestion is not an entry: the plan comparison and the list see no value.
    assert effort.for_activity(runtime.engine, runtime.raw, key)["rpe"]["value"] is None
    # The coach, MCP and publication reads never see a suggestion as if it were an answer.
    assert "suggested" not in effort.for_activity(runtime.engine, runtime.raw, key)["rpe"]
    # One tap on the suggested chip stores it, and then it is yours, with no suggestion.
    saved = client.post(
        "/api/activity-effort",
        json={"id": key, "fields": ["rpe"], "rpe": 3},
        headers=headers,
    )
    assert saved.status_code == 200
    again = client.get("/api/activity", params={"id": key}, headers=headers).json()["data"]
    assert again["effort"]["rpe"]["value"] == 3 and "suggested" not in again["effort"]["rpe"]


def test_a_watch_value_means_no_suggestion(runtime) -> None:
    key = _garmin(runtime, "808", extra={"rpe": 60.0})
    group = effort._group(runtime.engine, effort_resolve(runtime, key))["group_id"]
    _zones(runtime, group, {2: 1800.0})
    full = effort.for_activity(runtime.engine, runtime.raw, key)
    assert full["rpe"]["value"] == 6
    rows = [{"group_id": group, "sources": [key], "start_utc": START, "local_date": DAY}]
    effort.attach_full(runtime.engine, runtime.raw, rows, suggest=True)
    assert "suggested" not in rows[0]["effort"]["rpe"]


def effort_resolve(rt, key: str) -> str:
    from vibesynergy.query import views

    return views.resolve_activity(rt.engine, key)


def test_the_plan_item_a_session_completed_gives_the_zone_to_judge_by(runtime) -> None:
    key = _garmin(runtime, "909")
    group = effort._group(runtime.engine, effort_resolve(runtime, key))["group_id"]
    _zones(runtime, group, {2: 1500.0, 4: 900.0})
    item = {"title": "Easy run Z2", "done_by": [{"id": group}], "extra": {}}
    planned = effort.planned_by_group([item, {"title": "Rest", "done_by": []}])
    assert planned == {group: item}
    found = effort.suggestions(runtime.engine, [{"group_id": group}], planned)[group]
    assert found["feel"] == {"value": 4, "basis": ["heart_rate", "plan"]}  # well above the plan
    assert effort.suggestions(runtime.engine, [{"group_id": group}])[group]["feel"] is None
