"""#424 part 2: fixed moments become repeating events, a race add, change or delete no longer
rebuilds the plan, and the plan builder follows each event kind's hard day and the day after
it from the KB. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_coach_roles import rt as rt
from test_event_plan_effect import _form, _plan, _revisions, _sessions
from test_race_events import HEADERS
from test_race_series import _today

from vibesynergy.coach_runner import replan
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    event_kinds,
    fixed_events,
    knowledge,
    plan_builder,
    plan_changes,
    race_events,
)
from vibesynergy.store.schema import calendar_item

ROOT = Path(__file__).resolve().parents[1]

# --- fixed moments become events ---------------------------------------------------------


def _moments(rt, moments: list[dict[str, Any]]) -> None:
    prefs.save(rt.settings.data_dir, {"plan_builder": {"fixed": moments}})


def _events(rt) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(calendar_item).where(calendar_item.c.deleted_at.is_(None))
            ).mappings()
        ]


def test_fixed_moments_become_repeating_events_once_with_undo(rt) -> None:
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    today = _today(rt)
    start = today + timedelta(days=3)
    _moments(
        rt,
        [
            {"day": 3, "kind": "coaching", "name": "Run group", "minutes": 75},
            {
                "day": 0,
                "kind": "pilates",
                "name": "Pilates class",
                "minutes": 45,
                "frequency": "biweekly",
                "start": start.isoformat(),
                "load": "easy",
            },
        ],
    )

    first = client.get("/api/races", headers=HEADERS).json()["data"]
    made = {e["name"]: e["id"] for e in first["converted"]["made"]}
    assert set(made) == {"Run group", "Pilates class"}
    given = race_events.get(rt.engine, made["Run group"])
    assert given["kind"] == "coaching_session"
    assert given["repeat"]["byday"] == ["TH"] and given["repeat"]["interval"] == 1
    assert given["session"] == {"sport": "run", "duration_min": 75}
    assert given["date"] >= today and given["date"].weekday() == 3
    pilates = race_events.get(rt.engine, made["Pilates class"])
    assert pilates["kind"] == "group_training" and pilates["repeat"]["interval"] == 2
    # What an event has no field for stays with it: nothing the athlete set is lost.
    assert pilates["links"][fixed_events.LINK]["kind"] == "pilates"
    assert pilates["links"][fixed_events.LINK]["load"] == "easy"

    # Once: the next read of either page converts nothing.
    again = client.get("/api/races", headers=HEADERS).json()["data"]
    assert again["converted"] is None
    assert fixed_events.convert(rt.engine, rt.settings.data_dir, today) is None
    assert len(_events(rt)) == 2

    # The builder reads the events: the moment of each date, with the moment's own kind.
    found = plan_builder.event_moments(rt.engine, today)
    kinds = {(m["kind"], m["day"]) for m in found}
    assert ("coaching", 3) in kinds and ("pilates", 0) in kinds
    assert all(m["from"] == m["until"] for m in found)

    # One undo takes the whole conversion back, and it does not run again.
    undone = client.post("/api/races/fixed-moments/undo", headers=HEADERS)
    assert undone.status_code == 200, undone.text
    assert _events(rt) == []
    assert fixed_events.convert(rt.engine, rt.settings.data_dir, today) is None


def test_an_event_on_that_weekday_and_kind_is_linked_not_made_twice(rt) -> None:
    today = _today(rt)
    tuesday = today + timedelta(days=(1 - today.weekday()) % 7 or 7)
    added = race_events.add(
        rt.engine,
        {
            "kind": "group_training",
            "name": "Track night",
            "date": tuesday,
            "repeat": {"freq": "WEEKLY", "interval": 1, "byday": ["TU"]},
        },
        reason="test",
        author="t",
    )
    ident = added["race"]["id"]
    _moments(rt, [{"day": 1, "kind": "run", "name": "Tuesday group run", "minutes": 60}])

    done = fixed_events.convert(rt.engine, rt.settings.data_dir, today)

    assert done is not None and done["made"] == []
    assert [e["id"] for e in done["linked"]] == [ident]
    assert [e["id"] for e in _events(rt)] == [ident]
    assert race_events.get(rt.engine, ident)["links"][fixed_events.LINK]["minutes"] == 60


def test_without_fixed_moments_the_conversion_is_only_noted(rt) -> None:
    today = _today(rt)
    assert fixed_events.convert(rt.engine, rt.settings.data_dir, today) is None
    assert fixed_events.state(rt.settings.data_dir)["made"] == []
    assert _events(rt) == []


# --- a race edit leaves the plan alone --------------------------------------------------------


def test_a_race_add_change_and_delete_leave_every_session_untouched(rt) -> None:
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    days = _plan(rt)
    before, revisions = _sessions(rt), _revisions(rt)
    day = days[-1]
    values = _form(kind="race", name="Test 10K", date=day.isoformat(), sport="run", priority="B")
    edit = {"subject": "race", "action": "add", "values": values}

    # No preview: a race saves directly, with undo, and says which weeks it touches.
    shown = client.post("/api/plan/preview", json={"edits": [edit]}, headers=HEADERS)
    assert shown.json()["data"] == {"reshapes": False}
    saved = client.post("/api/races", json=values, headers=HEADERS)
    assert saved.status_code == 200, saved.text
    data = saved.json()["data"]
    assert data["audit_id"]
    ident = data["race"]["id"]
    weeks = data["race"]["weeks"]
    assert weeks["first"] <= day.isoformat() <= weeks["last"]
    assert date.fromisoformat(weeks["first"]).weekday() == 0
    assert date.fromisoformat(weeks["last"]).weekday() == 6
    listed = client.get("/api/races", headers=HEADERS).json()["data"]["items"]
    assert next(i for i in listed if i["id"] == ident)["weeks"] == weeks

    # The AI coach's path and Doorvoeren rebuild nothing either.
    followed = plan_changes.follow(rt, races=[(ident, None)], author="ai_coach", today=_today(rt))
    assert followed["revision"] is None and followed["queued"] is None
    done = plan_changes.commit(
        rt,
        [{"subject": "race", "action": "change", "id": ident, "values": {"priority": "A"}}],
        author="portal",
        builder_author="athlete",
        today=_today(rt),
        reason="test",
    )
    assert done["revision"] is None
    assert race_events.get(rt.engine, ident)["priority"] == "A"
    changed = client.post(
        f"/api/races/{ident}", json={**values, "date": days[-2].isoformat()}, headers=HEADERS
    )
    assert changed.status_code == 200, changed.text
    deleted = client.post(f"/api/races/{ident}/delete", headers=HEADERS)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"]["race"]["weeks"]  # the line after a delete names them too
    assert _sessions(rt) == before and _revisions(rt) == revisions


def test_the_replan_task_does_not_run_the_generator_for_a_race(rt) -> None:
    today = _today(rt)
    added = race_events.add(
        rt.engine,
        {"name": "Test half", "date": today + timedelta(days=40), "sport": "run", "priority": "A"},
        reason="test",
        author="t",
    )
    found = {"races": {"added": [added["race"]["id"]]}}
    assert replan.first_affected(rt, found, {}, today) is None
    # A builder settings change still rebuilds, from next Monday.
    assert replan.first_affected(rt, {"settings": {"changed": ["hours_max"]}}, {}, today)


# --- each event kind's hard day and the day after it -------------------------------------------


def _event(day: date, effect: dict[str, Any], end: date | None = None) -> dict[str, Any]:
    last = end or day
    return {"date": day, "effect": effect, "extra": {"end": (last + timedelta(days=1)).isoformat()}}


def test_event_days_follow_hard_day_and_day_after() -> None:
    monday = date(2027, 3, 1)
    calm, rest = plan_builder.event_days(
        [
            _event(monday, {"blocks_day": False, "hard_day": True, "day_after": "easy"}),
            _event(
                monday + timedelta(days=3),
                {"blocks_day": False, "hard_day": False, "day_after": "rest"},
                end=monday + timedelta(days=4),
            ),
            _event(monday + timedelta(days=6), {"blocks_day": True, "hard_day": True}),
            _event(monday + timedelta(days=5), {"blocks_day": False}),  # a rule the KB lacks
        ]
    )
    assert calm == {monday, monday + timedelta(days=1)}
    assert rest == {monday + timedelta(days=5)}


def test_the_builder_keeps_hard_sessions_off_an_events_hard_day_and_the_day_after(
    runtime,
) -> None:
    from test_fixed_moments import TODAY, _settings, _weeks

    _settings(runtime, [])
    plain = _weeks(runtime)
    hard = [
        date.fromisoformat(s["date"])
        for w in plain[:6]
        for s in w["sessions"]
        if s.get("load") == "hard" or s.get("role") in plan_builder.KEY_ROLES
    ]
    assert hard, "the synthetic season has hard sessions to move"
    day = hard[0]
    # A challenge ("tocht"): the KB article event-kinds gives it a hard day and an easy day
    # after it.
    knowledge.upsert_article(
        runtime.engine,
        slug=event_kinds.SLUG,
        title="Event kinds",
        topic="season-method",
        body_md=(ROOT / "docs" / "kb" / "event-kinds.md").read_text(),
        author="athlete",
        status="active",
    )
    assert (
        race_events.effect({"kind": "tocht"}, {}, event_kinds.load(runtime.engine))["day_after"]
        == "easy"
    )
    race_events.add(
        runtime.engine,
        {"kind": "tocht", "name": "Long walk", "date": day},
        reason="test",
        author="t",
    )
    weeks = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)["weeks"]
    calm = {day.isoformat(), (day + timedelta(days=1)).isoformat()}
    on_calm = [
        s
        for w in weeks
        for s in w["sessions"]
        if s["date"] in calm
        and (s.get("load") == "hard" or s.get("role") in (*plan_builder.KEY_ROLES, "test"))
    ]
    assert on_calm == []
