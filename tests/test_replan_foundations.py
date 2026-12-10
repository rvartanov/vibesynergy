"""#229 phase 1, the foundations of the season plan: one horizon setting, race priority
through the audit and the gate, the replan fingerprint (logging only) and the taper read
from the plan."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import select, update
from tests_helpers import add_race

from vibesynergy.coach_runner import context, replan
from vibesynergy.core.timeutil import today_in
from vibesynergy.mcp import roles
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    horizon,
    plan,
    plan_model,
    plan_proposals,
    race_events,
    race_priority,
)
from vibesynergy.store.schema import audit_log, calendar_item, coach_decision_log, injury, plan_week

ADVISOR = "oa-advisor"
FULL = frozenset({"read", "coach.write", "diary.write", "plan.propose", "plan.write", "publish"})


def _today(rt) -> date:
    return today_in(rt.settings.timezone)


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _plan(rt, start: date, weeks: int = 12) -> None:
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=7 * weeks - 1),
        reason="new season",
        author="athlete",
    )


def _week(rt, start: date, n: int, phase: str, kind: str) -> None:
    plan_model.set_week(rt.engine, week=n, note=f"Week {n}.", reason="plan", author="athlete")
    with rt.engine.begin() as conn:
        conn.execute(
            update(plan_week)
            .where(plan_week.c.n == n)
            .values(phase=phase, kind=kind, monday=start + timedelta(days=7 * (n - 1)))
        )


# --- one horizon setting ---------------------------------------------------------------------


def test_the_horizon_is_one_setting(runtime) -> None:
    data_dir = runtime.settings.data_dir
    today = _today(runtime)
    assert prefs.horizon_days(data_dir) == prefs.HORIZON_DEFAULT
    assert prefs.horizon_days(None) == prefs.HORIZON_DEFAULT
    prefs.save(data_dir, {"plan_horizon_days": 12})
    assert horizon.window(data_dir, today) == (today, today + timedelta(days=11))
    block = context._plan_horizon(runtime, today, {})  # pyright: ignore[reportPrivateUsage]
    assert block["days"] == 12 and block["through"] == str(today + timedelta(days=11))
    with pytest.raises(ValueError, match="7 to 14"):
        prefs.save(data_dir, {"plan_horizon_days": 15})


def test_a_fill_holds_only_inside_the_horizon(runtime) -> None:
    today = _today(runtime)
    start = _monday(today)
    _plan(runtime, start)
    for n in range(1, 6):
        plan_model.set_week(runtime.engine, week=n, note="Rustig.", reason="plan", author="a")
    window = (today, today + timedelta(days=8))
    tool = "vibesynergy_plan_session_set"

    def fill(day: date, horizon_window=window) -> bool:
        args = {"date": day.isoformat(), "sport": "Run"}
        return plan_proposals.is_horizon_fill(runtime.engine, tool, args, horizon_window)

    assert fill(today + timedelta(days=8))
    # A week with a note beyond the horizon is season planning: never a standing approval.
    assert not fill(today + timedelta(days=9))
    assert not fill(today + timedelta(days=20))
    assert not fill(today - timedelta(days=1))
    assert not fill(today + timedelta(days=1), None)


# --- race priority through the audit and the gate ------------------------------------------


def test_the_portal_priority_is_audited_on_the_feed_and_undoable(runtime) -> None:
    today = _today(runtime)
    ident = add_race(runtime.engine, "Hometown 10K", today + timedelta(days=30), "B", sport="run")
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    saved = client.post(
        "/api/race-priority",
        json={"source": "vibesynergy", "source_id": ident, "priority": "A"},
        headers={"x-vibesynergy": "portal"},
    )
    assert saved.status_code == 200, saved.text
    data = saved.json()["data"]
    assert data["priority"] == "A" and data["audit_id"]
    with runtime.engine.connect() as conn:
        row = conn.execute(select(audit_log).where(audit_log.c.id == data["audit_id"])).one()
        entry = coach_decision_log.c.entry_type == "plan_change"
        feed = conn.execute(select(coach_decision_log.c.meta).where(entry)).all()
    assert row.action == "race.update" and row.author == "portal"
    assert row.detail["before"]["priority"] == "B" and row.detail["after"]["priority"] == "A"
    assert [m.meta["plan"]["race_id"] for m in feed] == [ident]
    race_events.revert(runtime.engine, data["audit_id"], reason="undo", author="portal")
    assert race_events.get(runtime.engine, ident)["priority"] == "B"  # pyright: ignore[reportOptionalSubscript]
    # Clearing it is a change too; the same letter again is none.
    cleared = race_priority.set_priority(runtime.engine, "vibesynergy", ident, None)
    assert cleared["priority"] is None and cleared["audit_id"]
    again = race_priority.set_priority(runtime.engine, "vibesynergy", ident, None)
    assert again["audit_id"] is None


def _call(rt, client: str | None, tool: str, **arguments):
    async def go():
        tokens = set_connection(client, scopes=FULL, label="App") if client else None
        try:
            async with Client(build_server(rt)) as session:
                return await session.call_tool(tool, arguments)
        finally:
            if tokens is not None:
                reset_connection(tokens)

    result = anyio.run(go)
    assert not result.is_error, result.content[0].text
    return result.structured_content["data"]


def test_an_ai_coachs_priority_change_goes_through_the_gate(runtime) -> None:
    today = _today(runtime)
    ident = add_race(runtime.engine, "Hometown 10K", today + timedelta(days=30), "B", sport="run")
    roles.set_role(runtime.engine, ADVISOR, roles.ADVISORY)
    held = _call(
        runtime,
        ADVISOR,
        "vibesynergy_race_set_priority",
        source="vibesynergy",
        source_id=ident,
        priority="A",
        reason="This is the season goal.",
    )
    assert held["written"] is False
    assert held["proposal"]["summary"]["action"] == "race_change"
    assert race_events.get(runtime.engine, ident)["priority"] == "B"  # pyright: ignore[reportOptionalSubscript]
    # Approving it carries it out, with the audit row in the proposer's name.
    done = plan_proposals.approve(runtime, held["proposal"]["id"])
    assert done["status"] == "approved"
    assert race_events.get(runtime.engine, ident)["priority"] == "A"  # pyright: ignore[reportOptionalSubscript]
    # The athlete himself (a local caller) writes at once, audited.
    own = _call(
        runtime, None, "vibesynergy_race_set_priority", source="vibesynergy", source_id=ident
    )
    assert own["written"] is True and own["priority"] is None and own["audit_id"]
    history = race_events.history(runtime.engine, ident)
    assert [h["action"] for h in history] == ["race.update", "race.update"]


# --- the replan fingerprint (logs only) -----------------------------------------------------


NOW = datetime(2026, 12, 2, 9, 0).astimezone()


def _would_run(rt) -> list:
    with rt.engine.connect() as conn:
        return [
            r.detail
            for r in conn.execute(
                select(audit_log).where(audit_log.c.action == replan.ACTION)
            ).all()
        ]


def test_the_replan_fingerprint_logs_what_changed_and_queues_nothing(runtime) -> None:
    today = NOW.date()
    assert replan.check(runtime, NOW) is None  # the first check only stores the fingerprint
    assert replan.check(runtime, NOW) is None
    ident = add_race(runtime.engine, "Hometown 10K", today + timedelta(days=40), "B", sport="run")
    found = replan.check(runtime, NOW)
    assert found == {"races": {"added": [ident]}}
    assert replan.check(runtime, NOW) is None
    # A field a revision does not depend on is no change; the priority is.
    with runtime.engine.begin() as conn:
        conn.execute(
            update(calendar_item).where(calendar_item.c.id == ident).values(notes="Bring gels.")
        )
    assert replan.check(runtime, NOW) is None
    race_priority.set_priority(runtime.engine, "vibesynergy", ident, "A")
    assert replan.check(runtime, NOW) == {"races": {"changed": [ident]}}
    race_events.delete(runtime.engine, ident, reason="not going", author="portal")
    assert replan.check(runtime, NOW) == {"races": {"changed": [ident]}}
    # The plan settings.
    prefs.save(runtime.settings.data_dir, {"plan_builder": {"hours_min": 5.0, "rest_days": [0]}})
    assert replan.check(runtime, NOW) == {"settings": {"added": ["hours_min", "training_days"]}}
    # A new injury starts.
    with runtime.engine.begin() as conn:
        conn.execute(
            injury.insert().values(
                id="inj_1",
                subject_id=1,
                body_part="calf",
                side="left",
                kind="injury",
                title="Calf",
                onset=today,
                status="active",
                notes="",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    assert replan.check(runtime, NOW) == {"injury": {"started": [f"inj_1@{today.isoformat()}"]}}
    logged = _would_run(runtime)
    assert [sorted(d["changes"]) for d in logged] == [
        ["races"],
        ["races"],
        ["races"],
        ["settings"],
        ["injury"],
    ]
    assert all(d["queued"] is False for d in logged)
    state = replan.state(runtime)
    assert state["last"]["changes"] == {"injury": {"started": [f"inj_1@{today.isoformat()}"]}}


def test_a_missed_week_is_a_change_and_rolling_on_is_not(runtime) -> None:
    today = NOW.date()
    last_monday = _monday(today) - timedelta(days=7)
    _plan(runtime, last_monday)
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=last_monday + timedelta(days=1),
        name="Duurloop Z2 40'",
        sport="Run",
        description="- 40m Z2 HR",
        reason="plan",
        author="athlete",
    )
    replan.check(runtime, NOW - timedelta(days=7))  # the week before: nothing missed yet
    assert replan.check(runtime, NOW) == {"missed_week": {"monday": last_monday.isoformat()}}
    # A week on, the missed week rolls out of view: no change.
    assert replan.check(runtime, NOW + timedelta(days=7)) is None


# --- the taper read from the plan --------------------------------------------------------------


def test_the_taper_is_the_plans_taper_weeks(runtime) -> None:
    today = _today(runtime)
    start = _monday(today)
    race_day = start + timedelta(days=7 * 3 + 6)  # the Sunday of week 4
    add_race(runtime.engine, "Hometown Marathon", race_day, "A", sport="run")
    # No plan: no taper is known, only the race week counts.
    phase = plan.race_phase(runtime.engine, today)["plan_phase"]
    assert phase["phase"] == "build" and phase["source"] == "race_date"
    assert phase["days_left"] == (start + timedelta(days=21) - today).days
    _plan(runtime, start)
    _week(runtime, start, 1, "Peak", "load")
    _week(runtime, start, 2, "Peak", "recovery")
    _week(runtime, start, 3, "Taper", "taper")
    _week(runtime, start, 4, "Taper", "race")
    phase = plan.race_phase(runtime.engine, today)["plan_phase"]
    assert phase == {
        "phase": "build",
        "days_left": (start + timedelta(days=14) - today).days,
        "source": "plan",
        "week_phase": "Peak",
        "week_kind": "load",
    }
    in_taper = plan.race_phase(runtime.engine, start + timedelta(days=15))["plan_phase"]
    assert in_taper["phase"] == "taper" and in_taper["days_left"] == (race_day - start).days - 15
    race_week = plan.race_phase(runtime.engine, start + timedelta(days=22))["plan_phase"]
    assert race_week["phase"] == "race_week" and race_week["week_kind"] == "race"
    # A longer taper in the plan is a longer taper here: no fixed number of days.
    with runtime.engine.begin() as conn:
        conn.execute(update(plan_week).where(plan_week.c.n == 2).values(kind="taper"))
    longer = plan.race_phase(runtime.engine, start + timedelta(days=8))["plan_phase"]
    assert longer["phase"] == "taper"


def test_the_race_brief_reads_the_phase(runtime) -> None:
    today = _today(runtime)
    add_race(runtime.engine, "Hometown 10K", today + timedelta(days=3), "A", sport="run")
    block = context._races(runtime, today, {})  # pyright: ignore[reportPrivateUsage]
    assert block["plan_phase"]["phase"] in plan.TAPERING | {"build"}
    assert block["next_race"]["name"] == "Hometown 10K"
    assert json.dumps(block, default=str)
