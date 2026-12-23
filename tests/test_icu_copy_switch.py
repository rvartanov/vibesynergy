"""#207: the copy of the plan to intervals.icu is optional. On (the default) it copies as
before; off it copies nothing and takes VibeSynergy's own copies after today away."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_icu_writes import EVENT, Api, _client, _seed
from typer.testing import CliRunner

from vibesynergy.cli import plan_cmds
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import horizon, plan_conflict, plan_model, race_events
from vibesynergy.sources.intervals_icu import credentials
from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient
from vibesynergy.store.schema import plan_link

NOW = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)
MONDAY = NOW.date()
WRITE = {"x-vibesynergy": "portal", "origin": "http://localhost"}


@pytest.fixture
def copied(runtime, monkeypatch):
    """A plan with a session today and one on Wednesday, and a race, copied once."""
    monkeypatch.setattr(plan_model, "utc_now", lambda: NOW)
    monkeypatch.setattr("vibesynergy.core.timeutil.today_in", lambda _tz: MONDAY)
    _seed(runtime)  # an event of the athlete's own in the cached calendar
    api = Api(EVENT)
    monkeypatch.setattr(credentials, "load", lambda *a, **k: object())
    monkeypatch.setattr(IntervalsIcuClient, "from_env", classmethod(lambda cls, **k: _client(api)))
    plan_model.create_plan(
        runtime.engine,
        name="Lake 27",
        start=MONDAY,
        end=date(2026, 11, 29),
        reason="new",
        author="me",
    )
    ids = [
        plan_model.set_session(
            runtime.engine,
            session_id=None,
            day=MONDAY + timedelta(days=n),
            name=f"Easy run {n}",
            sport="Run",
            description="- 40m Z2 HR",
            reason="r",
            author="me",
        )["session_id"]
        for n in (0, 2)
    ]
    race_events.add(
        runtime.engine,
        {"name": "Forest run", "date": MONDAY + timedelta(days=20), "sport": "run"},
        author="user",
        reason="r",
    )
    out = plan_model.run_mirror(runtime.engine, runtime.settings)
    assert out is not None and out["errors"] == [] and out["races"]["errors"] == []
    assert set(ids) <= set(out["created"]) and len(out["races"]["created"]) == 1
    return runtime, api, ids


def _off(runtime, on: bool = False) -> None:
    prefs.save(runtime.settings.data_dir, {plan_model.COPY_PREF: on})


def _names(api: Api) -> set[str]:
    return {e["name"] for e in api.events.values()}


def test_off_removes_own_copies_after_today_and_copies_nothing(copied) -> None:
    runtime, api, ids = copied
    _off(runtime)
    out = plan_model.run_mirror(runtime.engine, runtime.settings)
    assert out is not None and out["off"] is True and out["errors"] == []
    assert ids[1] in out["removed"] and ids[0] not in out["removed"]
    # Today's copy and the athlete's own event stay; the race's copy is gone too.
    assert {EVENT["name"], "Easy run 0"} <= _names(api)
    assert not {"Easy run 2", "Forest run"} & _names(api)
    # A plan change is not copied, and a repeat run makes no call.
    plan_model.move_session(
        runtime.engine, session_id=ids[1], day=date(2026, 11, 5), reason="r", author="me"
    )
    calls = len(api.calls)
    again = plan_model.run_mirror(runtime.engine, runtime.settings)
    assert again is not None and again["removed"] == [] and len(api.calls) == calls


def test_on_again_makes_the_copies_anew(copied) -> None:
    runtime, api, ids = copied
    _off(runtime)
    plan_model.run_mirror(runtime.engine, runtime.settings)
    _off(runtime, on=True)
    out = plan_model.run_mirror(runtime.engine, runtime.settings)
    assert out is not None and out["errors"] == [] and ids[1] in out["created"]
    assert out["put_back"] == [] and len(out["races"]["created"]) == 1
    assert {"Easy run 0", "Easy run 2", "Forest run"} <= _names(api)


def test_an_event_vibesynergy_did_not_make_is_never_removed(copied) -> None:
    runtime, api, ids = copied
    with runtime.engine.begin() as conn:  # linked to an event with another external id
        remote = conn.execute(
            select(plan_link.c.remote_id).where(plan_link.c.session_id == ids[1])
        ).scalar_one()
        conn.exec_driver_sql("UPDATE icu_event SET external_id = 'mine' WHERE id = ?", (remote,))
    _off(runtime)
    out = plan_model.run_mirror(runtime.engine, runtime.settings)
    assert out is not None and ids[1] not in out["removed"] and remote in api.events


def test_a_copy_that_could_not_be_removed_is_tried_again(copied) -> None:
    runtime, api, ids = copied
    with runtime.engine.connect() as conn:
        remote = conn.execute(
            select(plan_link.c.remote_id).where(plan_link.c.session_id == ids[1])
        ).scalar_one()
    seen = api.events[remote]["updated"]
    api.events[remote]["updated"] = "2026-10-31T09:00:00.000Z"  # changed there since
    _off(runtime)
    first = plan_model.run_mirror(runtime.engine, runtime.settings)
    assert first is not None and [e["session_id"] for e in first["errors"]] == [ids[1]]
    api.events[remote]["updated"] = seen
    second = plan_model.run_mirror(runtime.engine, runtime.settings)
    assert second is not None and second["removed"] == [ids[1]] and remote not in api.events


def test_a_copy_without_its_link_is_removed_too(copied) -> None:
    runtime, api, ids = copied
    with runtime.engine.begin() as conn:  # a run stopped before it stored the link (#312)
        conn.execute(plan_link.delete().where(plan_link.c.session_id == ids[1]))
    _off(runtime)
    out = plan_model.run_mirror(runtime.engine, runtime.settings)
    assert out is not None and ids[1] in out["removed"] and "Easy run 2" not in _names(api)
    assert EVENT["name"] in _names(api)


def test_switched_off_during_a_run_is_carried_out_by_that_run(copied, monkeypatch) -> None:
    runtime, api, ids = copied
    real = plan_model.mirror

    def switched(*args, **kwargs):
        out = real(*args, **kwargs)
        _off(runtime)  # the queued job of the switch is dropped while this one runs
        return out

    monkeypatch.setattr(plan_model, "mirror", switched)
    out = plan_model.run_mirror(runtime.engine, runtime.settings)
    assert out is not None and out["off"] is True and ids[1] in out["removed"]
    assert "Easy run 2" not in _names(api)


def test_not_connected_does_nothing(runtime, monkeypatch) -> None:
    monkeypatch.setattr(credentials, "load", lambda *a, **k: None)
    plan_model.create_plan(
        runtime.engine, name="P", start=MONDAY, end=date(2026, 11, 29), reason="n", author="me"
    )
    assert plan_model.run_mirror(runtime.engine, runtime.settings) is None


def test_the_switch_in_settings(runtime) -> None:
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")

    def card() -> dict:
        rows = api.get("/api/settings").json()["data"]["sources"]
        return next(r for r in rows if r["id"] == "intervals_icu")

    assert card()["plan_copy_on"] is True  # on unless switched off
    with runtime.engine.begin() as conn:
        conn.execute(
            plan_conflict.mirror_hold.insert().values(mirror=plan_conflict.INTERVALS, held_at=NOW)
        )
    reply = api.post(
        "/api/prefs", json={"changes": {"intervals_icu.plan_copy": False}}, headers=WRITE
    )
    assert reply.status_code == 200 and card()["plan_copy_on"] is False
    # Carried out soon, and a held copy no longer waits for a confirmation.
    assert [j["kind"] for j in runtime.jobs.recent(limit=5)] == [plan_model.MIRROR_JOB]
    assert not plan_conflict.held(runtime.engine, plan_conflict.INTERVALS)


def test_the_watch_check_names_the_switched_off_copy(runtime, monkeypatch) -> None:
    item = {
        "source": "vibesynergy",
        "kind": "workout",
        "date": MONDAY,
        "title": "Trainer ride",
        "sport": "cycling",
        "session_id": "p:ride",
        "garmin_copies": [],
    }
    monkeypatch.setattr(horizon.plan_q, "plan", lambda *a, **k: {"items": [item]})
    causes = [
        horizon.status(None, MONDAY, 3, copy_on=on)["missing"][0]["cause"] for on in (True, False)
    ]
    assert causes == ["not_sent", "copy_off"]


def test_the_mirror_command_says_the_copy_is_off(runtime, monkeypatch) -> None:
    monkeypatch.setattr(plan_cmds, "_runtime", lambda _config: runtime)
    _off(runtime)
    out = CliRunner().invoke(plan_cmds.plan_app, ["mirror"])
    assert out.exit_code == 1 and "is off" in out.output
