"""Put back a skipped session (#330): the portal and the MCP skip tool put it back exactly as
it was before the skip; the change log shows both; intervals.icu and Garmin follow; a past
day, a later change or a replacement is refused with a one-line reason."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_garmin_strength import BLOCK, Garmin

from vibesynergy.coach_runner.tools import COACH_SCOPES as RUNNER_SCOPES
from vibesynergy.coach_runner.tools import ToolBox
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import garmin_strength as gs
from vibesynergy.query import icu_plan, plan_model, plan_proposals, plan_revision, schedule
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import coach_decision_log, plan_link, plan_session

HOST = "https://server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": HOST}
RIDE = "Warmup\n- 10m 50-60%\n\nMain set\n- 40m 65-75%\n\nCooldown\n- 10m 50-60%"
SESSION_KEYS = ("date", "slot", "sport", "name", "duration_s", "distance_m", "workout")


FROZEN_NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)


def freeze_clock(monkeypatch) -> None:
    from vibesynergy.core import timeutil
    from vibesynergy.mcp import server
    from vibesynergy.portal import api

    for module in (timeutil, api, server):
        monkeypatch.setattr(module, "today_in", lambda _zone: FROZEN_NOW.date())

    for module in (timeutil, plan_model, plan_revision, plan_proposals):
        monkeypatch.setattr(module, "utc_now", lambda: FROZEN_NOW)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch) -> None:
    freeze_clock(monkeypatch)


def _today(rt) -> date:
    return FROZEN_NOW.date()


def _plan(rt, *, day: date | None = None, sport: str = "Ride", text: str = RIDE) -> str:
    start = _today(rt) - timedelta(days=_today(rt).weekday())
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=27),
        reason="new season",
        author="athlete",
    )
    return plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day or _today(rt) + timedelta(days=1),
        name="Duurrit Z2 60'" if sport == "Ride" else "Kracht AA 40'",
        sport=sport,
        description=text,
        reason="plan",
        author="athlete",
    )["session_id"]


def _row(rt, session_id: str) -> dict:
    with rt.engine.connect() as conn:
        return dict(
            conn.execute(select(plan_session).where(plan_session.c.id == session_id))
            .mappings()
            .one()
        )


def _feed(rt) -> list[str]:
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(coach_decision_log.c.meta)
            .where(coach_decision_log.c.entry_type == "plan_change")
            .order_by(coach_decision_log.c.id)
        ).all()
    return [r.meta["action"] for r in rows]


def _portal(rt):
    portal_rt = Runtime.open(replace(rt.settings, server={"public_url": HOST}))
    return portal_rt, TestClient(create_portal_app(portal_rt), base_url=HOST)


def test_put_back_after_a_portal_skip_restores_the_session_as_it_was(runtime) -> None:
    rt = runtime
    session = _plan(rt)
    before = _row(rt, session)
    portal_rt, client = _portal(rt)
    try:
        skipped = client.post("/api/plan/session/skip", json={"session_id": session}, headers=WRITE)
        assert skipped.status_code == 200, skipped.text
        day = before["date"].isoformat()
        cal = client.get("/api/schedule", params={"start": day, "end": day}).json()["data"]
        shown = cal["days"][0]
        assert shown["planned"] == []
        assert [s["session_id"] for s in shown["skipped"]] == [session]
        assert shown["skipped"][0]["put_back"] == {"available": True, "why": None}
        assert shown["skipped"][0]["skipped_by"] == "portal"
        # Plan → Week lists it too, with the same action.
        page = client.get("/api/planning").json()["data"]
        assert [s["session_id"] for s in page["plan"]["upcoming"]["skipped"]] == [session]

        back = client.post(
            "/api/plan/session/put-back", json={"session_id": session}, headers=WRITE
        )
        assert back.status_code == 200, back.text
        assert back.json()["data"]["status"] == "planned"
        again = client.post(
            "/api/plan/session/put-back", json={"session_id": session}, headers=WRITE
        )
        assert again.status_code == 400 and "not skipped" in again.text
        cal = client.get("/api/schedule", params={"start": day, "end": day}).json()["data"]
        assert cal["days"][0]["skipped"] == []
        assert [p["session_id"] for p in cal["days"][0]["planned"]] == [session]
    finally:
        portal_rt.close()
    after = _row(rt, session)
    assert after["status"] == "planned"
    assert {k: after[k] for k in SESSION_KEYS} == {k: before[k] for k in SESSION_KEYS}
    assert after["description"] == before["description"]
    # The change log shows the skip and the put-back.
    assert _feed(rt)[-2:] == ["plan.session_skip", "plan.session_put_back"]


def test_an_approved_ai_coach_skip_is_put_back_the_same_way(runtime) -> None:
    rt = runtime
    session = _plan(rt)
    box = ToolBox(rt, RUNNER_SCOPES)  # the primary AI coach

    def call(**extra):
        text, is_error = box.call(
            "vibesynergy_plan_session_skip",
            {"reason": "Te veel deze week", "session_id": session, **extra},
        )
        assert not is_error, text
        return json.loads(text)["data"]

    held = call()
    assert held["written"] is False  # without the athlete's yes: a proposal
    plan_proposals.approve(rt, held["proposal"]["id"])
    assert _row(rt, session)["status"] == plan_model.SKIPPED

    # Putting it back has the same rights: a proposal first, the athlete's yes carries it out.
    held = call(put_back=True)
    assert held["written"] is False
    assert held["proposal"]["summary"]["action"] == "put_back"
    assert _row(rt, session)["status"] == plan_model.SKIPPED
    plan_proposals.approve(rt, held["proposal"]["id"])
    assert _row(rt, session)["status"] == "planned"
    assert _feed(rt)[-2:] == ["plan.session_skip", "plan.session_put_back"]

    # Not skipped: a put-back proposal is refused when made.
    text, is_error = box.call(
        "vibesynergy_plan_session_skip",
        {"reason": "x", "session_id": session, "put_back": True},
    )
    assert is_error and "not skipped" in text


def test_garmin_delivery_follows_the_put_back(runtime) -> None:
    rt = runtime
    day = _today(rt) + timedelta(days=1)
    session = _plan(rt, day=day, sport="WeightTraining", text=BLOCK)
    api = Garmin()
    assert gs.reconcile(rt.engine, lambda: api, _today(rt))["delivered"] == 1
    plan_model.skip_session(rt.engine, session_id=session, reason="ziek", author="athlete")
    assert gs.reconcile(rt.engine, lambda: api, _today(rt))["withdrawn"] == 1
    plan_model.put_back_session(
        rt.engine, session_id=session, reason="toch", author="athlete", today=_today(rt)
    )
    api.calls.clear()
    out = gs.reconcile(rt.engine, lambda: api, _today(rt))
    assert out["delivered"] == 1
    assert api.calls[-1] == ("schedule", 502, day.isoformat())


def test_the_mirror_copies_it_to_intervals_again(runtime, monkeypatch) -> None:
    rt = runtime
    session = _plan(rt)
    calls: list[tuple] = []
    monkeypatch.setattr(
        icu_plan,
        "create_event",
        lambda engine, client, **k: (
            calls.append(("create", k["external_id"])) or {"event_id": f"e{len(calls)}"}
        ),
    )
    monkeypatch.setattr(
        icu_plan, "delete_event", lambda engine, client, **k: calls.append(("delete",)) or {}
    )
    plan_model.mirror(rt.engine, None)
    plan_model.skip_session(rt.engine, session_id=session, reason="ziek", author="athlete")
    out = plan_model.mirror(rt.engine, None)
    assert out["removed"] == [session]
    plan_model.put_back_session(
        rt.engine, session_id=session, reason="toch", author="athlete", today=_today(rt)
    )
    out = plan_model.mirror(rt.engine, None)
    assert out["created"] == [session]
    assert calls[-1] == ("create", session)


def test_a_past_day_is_refused_with_its_reason(runtime) -> None:
    rt = runtime
    session = _plan(rt)
    plan_model.skip_session(rt.engine, session_id=session, reason="ziek", author="athlete")
    later = _row(rt, session)["date"] + timedelta(days=1)
    with pytest.raises(ValueError) as found:
        plan_model.put_back_session(
            rt.engine, session_id=session, reason="toch", author="athlete", today=later
        )
    assert str(found.value) == plan_model.PUT_BACK_PAST
    shown = plan_model.skipped_sessions(rt.engine, later - timedelta(days=7), later, later)
    assert shown[0]["put_back"] == {"available": False, "why": "past"}
    assert _row(rt, session)["status"] == plan_model.SKIPPED


def test_a_session_replaced_since_the_skip_is_refused(runtime) -> None:
    rt = runtime
    session = _plan(rt)
    day = _row(rt, session)["date"]
    plan_model.skip_session(rt.engine, session_id=session, reason="ziek", author="athlete")
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name="Korte rit",
        sport="Ride",
        description=RIDE,
        reason="in plaats van",
        author="athlete",
        slot="ride-2",
    )
    with pytest.raises(ValueError, match="took its place"):
        plan_model.put_back_session(
            rt.engine, session_id=session, reason="toch", author="athlete", today=_today(rt)
        )


def test_a_session_a_revision_took_out_is_refused(runtime) -> None:
    rt = runtime
    session = _plan(rt)
    revision = plan_revision.apply(
        rt.engine,
        reason="herzien",
        author="coach",
        cause={"kind": "disruption"},
        today=_today(rt),
        horizon_end=_today(rt) + timedelta(days=14),
        sessions=[{"id": session, "remove": True}],
    )
    assert _row(rt, session)["status"] == plan_model.SKIPPED
    with pytest.raises(ValueError, match="plan revision"):
        plan_model.put_back_session(
            rt.engine, session_id=session, reason="toch", author="athlete", today=_today(rt)
        )
    found = schedule.calendar(
        rt.engine, _row(rt, session)["date"], _row(rt, session)["date"], _today(rt)
    )
    assert found["days"][0]["skipped"][0]["put_back"]["why"] == "revision"

    assert found["days"][0]["skipped"][0]["put_back"]["revision"] == {
        "id": revision["revision"],
        "undo": {"available": True},
    }


@pytest.mark.parametrize("state", ["reverted", "past", "changed"])
def test_revision_undo_unavailable_matches_the_revision_log(runtime, state) -> None:
    from sqlalchemy import update

    rt = runtime
    session = _plan(rt)
    day = _row(rt, session)["date"]
    revision = plan_revision.apply(
        rt.engine,
        reason="Shorter week",
        author="coach",
        cause={"kind": "disruption"},
        today=_today(rt),
        horizon_end=day + timedelta(days=14),
        sessions=[{"id": session, "remove": True}],
    )["revision"]
    today = _today(rt)
    if state == "changed":
        with rt.engine.begin() as conn:
            conn.execute(
                update(plan_session).where(plan_session.c.id == session).values(name="Edited")
            )
    else:
        today = day + timedelta(days=1)
    if state == "reverted":
        # Undo a revision that added a future session: undo leaves that session skipped.
        added = plan_revision.apply(
            rt.engine,
            reason="Extra ride",
            author="coach",
            cause={"kind": "disruption"},
            today=today,
            horizon_end=today + timedelta(days=14),
            sessions=[
                {
                    "date": today + timedelta(days=2),
                    "sport": "Ride",
                    "name": "Extra ride",
                    "description": RIDE,
                }
            ],
        )
        revision = added["revision"]
        with rt.engine.begin() as conn:
            conn.execute(
                plan_link.insert().values(
                    session_id=added["changes"]["sessions"][0]["id"],
                    target="intervals",
                    remote_id="99",
                )
            )
        plan_revision.revert(rt.engine, revision, author="athlete", today=today)
        day = today + timedelta(days=2)
    shown = schedule.calendar(rt.engine, day, day, today)["days"][0]["skipped"][0]
    expected = {"available": False, "why": "reverted" if state == "reverted" else "past_or_changed"}
    assert shown["put_back"]["revision"] == {"id": revision, "undo": expected}
    entry = plan_revision.entry(plan_revision.get(rt.engine, revision, today=today))
    assert entry["undo"] == expected


def test_a_plan_without_weeks_still_shows_the_revision_that_emptied_it(runtime) -> None:
    """The revision a skipped session links to stays visible on Build a plan, also when it
    took out the plan's only session (#557)."""
    from vibesynergy.query import season_view

    today = _today(runtime)
    session = _plan(runtime, day=today + timedelta(days=1))
    revision = plan_revision.apply(
        runtime.engine,
        reason="A shorter training week",
        author="coach",
        cause={"kind": "disruption"},
        today=today,
        horizon_end=today + timedelta(days=14),
        sessions=[{"id": session, "remove": True}],
    )["revision"]
    out = season_view.overview(
        runtime.engine, today, today + timedelta(days=14), revisions=3, include=revision
    )
    assert out["weeks"] == []
    assert [r["id"] for r in out["revisions"]] == [revision]
