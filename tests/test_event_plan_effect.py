"""An event that is no race never rebuilds the plan (#424): saving a repeating group training
leaves every planned session as it is, a day you are not available only takes out the
sessions on its own dates, and "this and later dates" is one undo. Synthetic data only."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_coach_roles import rt as rt
from test_race_events import HEADERS
from test_race_series import TUESDAY, _next, _today

from vibesynergy.coach_runner import replan
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_changes, plan_model, race_events
from vibesynergy.store.schema import plan_revision, plan_session


def _plan(rt) -> list[Any]:
    """A plan of four weeks with one run every day from tomorrow on."""
    today = _today(rt)
    start = today - timedelta(days=today.weekday())
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=27),
        reason="new",
        author="athlete",
    )
    days = [today + timedelta(days=n) for n in range(1, 22)]
    for day in days:
        plan_model.set_session(
            rt.engine,
            session_id=None,
            day=day,
            name="Easy run",
            sport="Run",
            description="Easy run\n\n- 40m Z2 HR",
            reason="planned",
            author="ai_coach",
        )
    return days


def _sessions(rt) -> dict[str, tuple[Any, ...]]:
    with rt.engine.connect() as conn:
        return {
            r["id"]: (r["date"], r["status"], r["name"], r["description"], r["version"])
            for r in conn.execute(select(plan_session)).mappings()
        }


def _revisions(rt) -> int:
    with rt.engine.connect() as conn:
        return len(conn.execute(select(plan_revision.c.id)).all())


def _form(**values: Any) -> dict[str, Any]:
    return {"location": "", "url": "", "notes": "", "sport": "", **values}


def test_a_repeating_light_load_event_leaves_every_session_untouched(rt) -> None:
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    days = _plan(rt)
    tuesday = _next(days[0], 1)
    added = race_events.add(
        rt.engine,
        {"kind": "group_training", "name": "Run group training", "date": tuesday},
        reason="test",
        author="t",
    )
    ident = added["race"]["id"]
    before, revisions = _sessions(rt), _revisions(rt)
    values = _form(
        kind="group_training",
        name="Run group training",
        date=tuesday.isoformat(),
        start_time="18:30",
        repeat={"freq": "WEEKLY", "interval": 1, "byday": TUESDAY, "until": None},
        session={},
    )
    edit = {"subject": "race", "action": "change", "id": ident, "values": values}

    # No preview: it saves directly.
    shown = client.post("/api/plan/preview", json={"edits": [edit]}, headers=HEADERS)
    assert shown.json()["data"] == {"reshapes": False}
    saved = client.post(f"/api/races/{ident}", json=values, headers=HEADERS)
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["audit_id"]  # with undo
    assert race_events.get(rt.engine, ident)["repeat"]["byday"] == TUESDAY

    # The AI coach's path (follow) and the replan's fingerprint leave the plan alone too.
    followed = plan_changes.follow(
        rt,
        races=[(ident, {"date": tuesday.isoformat(), "kind": "group_training"})],
        author="ai_coach",
        today=_today(rt),
    )
    assert followed["revision"] is None and followed["queued"] is None
    assert ident not in replan.fingerprint(rt, _today(rt))["races"]
    deleted = client.post(
        "/api/plan/preview",
        json={"edits": [{"subject": "race", "action": "delete", "id": ident}]},
        headers=HEADERS,
    )
    assert deleted.json()["data"] == {"reshapes": False}
    assert _sessions(rt) == before and _revisions(rt) == revisions


def test_a_day_not_available_only_touches_its_own_dates(rt) -> None:
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    days = _plan(rt)
    away = days[9]
    before = _sessions(rt)
    on_day = {k for k, v in before.items() if v[0] == away}
    assert len(on_day) == 1
    values = _form(kind="unavailable", name="Work", date=away.isoformat())
    edit = {"subject": "race", "action": "add", "values": values}

    shown = client.post("/api/plan/preview", json={"edits": [edit]}, headers=HEADERS).json()
    data = shown["data"]
    assert data["reshapes"] is True
    assert data["sessions"] == {"added": 0, "moved": 0, "changed": 0, "removed": 1}
    monday = away - timedelta(days=away.weekday())
    assert [w["monday"] for w in data["weeks"]] == [monday.isoformat()]
    assert _sessions(rt) == before  # a preview writes nothing

    done = client.post("/api/plan/changes", json={"edits": [edit]}, headers=HEADERS)
    assert done.status_code == 200, done.text
    assert done.json()["data"]["revision"]
    after = _sessions(rt)
    for ident, row in before.items():
        if ident in on_day:
            assert ident not in after or after[ident][1] != "planned"
        else:
            assert after[ident] == row

    # A holiday (the kind that went) is a time you are not available.
    old = race_events.validate({"kind": "holiday", "name": "Holiday", "date": away})
    assert old["kind"] == "unavailable"


def test_this_and_later_dates_is_one_undo(rt) -> None:
    today = _today(rt)
    first = _next(today + timedelta(days=1), 1)
    added = race_events.add(
        rt.engine,
        {
            "kind": "group_training",
            "name": "Run group training",
            "date": first,
            "repeat": {"freq": "WEEKLY", "interval": 1, "byday": TUESDAY},
        },
        reason="test",
        author="t",
    )
    ident = added["race"]["id"]
    rule = race_events.get(rt.engine, ident)["repeat"]
    later = first + timedelta(weeks=2)
    split = race_events.change(
        rt.engine,
        f"{ident}@{later.isoformat()}",
        {"start_time": "19:00"},
        reason="test",
        author="t",
        scope="following",
    )
    new_id = split["race"]["id"]
    assert race_events.get(rt.engine, ident)["repeat"]["until"]

    back = race_events.revert(rt.engine, split["audit_id"], reason="undo", author="t")
    assert back["race"]["id"] == ident
    assert race_events.get(rt.engine, ident)["repeat"] == rule
    assert race_events.get(rt.engine, new_id)["deleted_at"] is not None
