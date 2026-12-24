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
from vibesynergy.store.schema import coach_decision_log, plan_session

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
    # What a plan change took out is no skipped session in the views (#767); the revision
    # log keeps it.
    day = _row(rt, session)["date"]
    assert schedule.calendar(rt.engine, day, day, _today(rt))["days"][0]["skipped"] == []
    assert plan_model.skipped_sessions(rt.engine, day, day, _today(rt)) == []
    assert plan_revision.get(rt.engine, revision["revision"], today=_today(rt))["id"]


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


def _event_plan_removal(rt, session: str) -> None:
    plan_revision.apply(
        rt.engine,
        reason="The event ended",
        author="event_sync",
        cause={"kind": "event"},
        today=_today(rt),
        horizon_end=_today(rt) + timedelta(days=14),
        sessions=[{"id": session, "remove": True}],
    )


def test_a_session_a_gone_event_took_out_is_not_shown_as_skipped(runtime) -> None:
    """#767: only skips by the athlete or an AI coach on his word show as skipped, in the
    calendar, the plan page and the plan model; a sibling the athlete skipped still does."""
    rt = runtime
    day = _today(rt) + timedelta(days=1)
    removed = _plan(rt, day=day)
    own = plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name="Korte rit",
        sport="Ride",
        description=RIDE,
        reason="extra",
        author="athlete",
        slot="ride-2",
    )["session_id"]
    _event_plan_removal(rt, removed)
    plan_model.skip_session(rt.engine, session_id=own, reason="moe", author="portal")
    assert _row(rt, removed)["status"] == plan_model.SKIPPED
    listed = plan_model.skipped_sessions(rt.engine, day, day, _today(rt))
    assert [s["session_id"] for s in listed] == [own]
    assert [
        s["session_id"]
        for s in schedule.calendar(rt.engine, day, day, _today(rt))["days"][0]["skipped"]
    ] == [own]
    model = plan_model.view(rt.engine, day, day)["sessions"]
    assert {s["session_id"]: s["status"] for s in model} == {own: "skipped"}
    everything = plan_model.view(rt.engine, day, day, include_superseded=True)["sessions"]
    assert {s["session_id"]: s.get("superseded") for s in everything} == {removed: True, own: None}


@pytest.mark.parametrize("author", ["runsynergy", "event_sync", "plan_builder"])
def test_a_skip_written_by_a_sync_is_a_plan_change_not_a_skip(runtime, author) -> None:
    """Rows stored before the rule: the skip version's author decides, no migration."""
    rt = runtime
    session = _plan(rt)
    day = _row(rt, session)["date"]
    plan_model.skip_session(rt.engine, session_id=session, reason="date cancelled", author=author)
    assert plan_model.skipped_sessions(rt.engine, day, day, _today(rt)) == []
    assert plan_model.view(rt.engine, day, day)["sessions"] == []


def test_a_coach_skip_on_the_athletes_word_still_shows(runtime) -> None:
    rt = runtime
    session = _plan(rt)
    day = _row(rt, session)["date"]
    plan_model.skip_session(rt.engine, session_id=session, reason="ziek", author="ai:runner")
    assert [
        s["session_id"] for s in plan_model.skipped_sessions(rt.engine, day, day, _today(rt))
    ] == [session]


def test_a_skip_that_an_undo_put_back_still_shows_as_skipped(runtime) -> None:
    rt = runtime
    session = _plan(rt)
    row = _row(rt, session)
    plan_model.skip_session(rt.engine, session_id=session, reason="busy", author="portal")
    done = plan_revision.apply(
        rt.engine,
        reason="made-up",
        author="coach",
        cause={"kind": "disruption"},
        today=_today(rt),
        horizon_end=_today(rt) + timedelta(days=14),
        sessions=[
            {
                "id": session,
                "date": row["date"],
                "name": row["name"],
                "sport": row["sport"],
                "description": "- 30m Z1 HR",
            }
        ],
    )
    assert _row(rt, session)["status"] == "planned"
    plan_revision.revert(rt.engine, done["revision"], author="portal", today=_today(rt))
    assert _row(rt, session)["status"] == plan_model.SKIPPED
    shown = plan_model.skipped_sessions(rt.engine, row["date"], row["date"], _today(rt))
    assert [s["session_id"] for s in shown] == [session]


def test_an_old_skip_does_not_make_a_revisions_removal_the_athletes(runtime) -> None:
    """Skipped, put back, taken out by a revision; a later revision that planned it again is
    undone: it is out through the first revision, not through the old skip."""
    rt = runtime
    session = _plan(rt)
    row = _row(rt, session)
    plan_model.skip_session(rt.engine, session_id=session, reason="busy", author="portal")
    plan_model.put_back_session(
        rt.engine, session_id=session, reason="free again", author="portal", today=_today(rt)
    )
    again = {
        "id": session,
        "date": row["date"],
        "name": row["name"],
        "sport": row["sport"],
        "description": "- 30m Z1 HR",
    }
    done = {}
    for change in ({"id": session, "date": row["date"], "remove": True}, again):
        done = plan_revision.apply(
            rt.engine,
            reason="made-up",
            author="coach",
            cause={"kind": "disruption"},
            today=_today(rt),
            horizon_end=_today(rt) + timedelta(days=14),
            sessions=[change],
        )
    plan_revision.revert(rt.engine, done["revision"], author="portal", today=_today(rt))
    assert _row(rt, session)["status"] == plan_model.SKIPPED
    assert plan_model.skipped_sessions(rt.engine, row["date"], row["date"], _today(rt)) == []


def test_a_skip_between_a_revision_and_its_fine_tuning_stays_the_athletes(runtime) -> None:
    rt = runtime
    session = _plan(rt)
    row = _row(rt, session)
    until = _today(rt) + timedelta(days=14)

    def run(minutes: int) -> list[dict]:
        said = {k: row[k] for k in ("date", "name", "sport")}
        return [{"id": session, **said, "description": f"- {minutes}m Z1 HR"}]

    done = plan_revision.apply(
        rt.engine,
        reason="made-up",
        author="coach",
        cause={"kind": "disruption"},
        today=_today(rt),
        horizon_end=until,
        weeks=[{"monday": row["date"], "note": "made up"}],
    )
    plan_model.skip_session(rt.engine, session_id=session, reason="busy", author="portal")
    plan_revision.amend(
        rt.engine,
        done["revision"],
        reason="made-up",
        author="coach",
        today=_today(rt),
        horizon_end=until,
        sessions=run(30),
    )
    assert _row(rt, session)["status"] == "planned"
    plan_revision.revert(rt.engine, done["revision"], author="portal", today=_today(rt))
    shown = plan_model.skipped_sessions(rt.engine, row["date"], row["date"], _today(rt))
    assert [s["session_id"] for s in shown] == [session]
