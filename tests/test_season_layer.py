"""#229 phase 2, the season layer: the week writer, plan revisions (one version, per-week
before and after, undo, comments, flags instead of a gate) and the builder's apply step."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from strength_kb import seed_strength
from tests_helpers import add_race, as_seed

from vibesynergy import alerts, i18n
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal import prefs
from vibesynergy.query import (
    knowledge,
    plan_builder,
    plan_model,
    plan_proposals,
    plan_revision,
)
from vibesynergy.store.schema import (
    coach_decision_log,
    plan_link,
    plan_session,
    plan_target,
    plan_version,
    plan_week,
)
from vibesynergy.store.schema import (
    plan_revision as revision_table,
)

TODAY = date(2026, 11, 9)  # a Monday
HORIZON_END = TODAY + timedelta(days=8)
RACE = date(2027, 3, 7)  # a Sunday, 17 weeks on


def _plan(rt, start: date = TODAY) -> str:
    return plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=7 * 12 - 1),
        reason="new season",
        author="athlete",
    )["plan_id"]


def _settings(rt, **extra: Any) -> None:
    seed_strength(rt)
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown 70.3", "date": RACE.isoformat()}},
                "sport": "triathlon",
                "distance": "middle",
                "type": "road",
                "hours_min": 6,
                "hours_max": 10,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": True,
                "tests": True,
                **extra,
            }
        },
    )


def _season_kb(rt, body: str) -> None:
    knowledge.upsert_article(
        as_seed(rt.engine, "season-method"),
        slug="season-method",
        title="Seizoensmethode",
        topic="workout-method",
        body_md=f"# Seizoensmethode\n\n```toml\n{body}\n```\n",
        author="athlete",
        status="active",
    )


def _feed(rt) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(coach_decision_log).where(coach_decision_log.c.entry_type == "plan_change")
            ).mappings()
        ]


# --- the week writer -------------------------------------------------------------------------


def test_week_set_writes_phase_kind_hours_and_targets_in_one_version(runtime) -> None:
    _plan(runtime)
    out = plan_model.set_week(
        runtime.engine,
        week=3,
        phase="build",
        kind="load",
        hours={"run": 3.5, "Ride": 4.25},
        targets={"run": {"time_s": 12600}, "ride": {"time_s": 15300, "load": 300}},
        reason="season layer",
        author="athlete",
    )
    assert out["version"] == 2 and out["hours_label"] == "~7,75u"
    with runtime.engine.connect() as conn:
        week = conn.execute(select(plan_week)).mappings().one()
        goals = {r.sport: r for r in conn.execute(select(plan_target))}
    assert (week["phase"], week["kind"]) == ("build", "load")
    assert week["hours"] == {"run": 3.5, "ride": 4.25}
    assert week["note"] is None and week["version"] == 2
    assert goals["ride"].load == 300 and goals["run"].time_s == 12600
    # Only what is given changes: a note keeps the season fields.
    plan_model.set_week(runtime.engine, week=3, note="Opbouw.", reason="note", author="athlete")
    with runtime.engine.connect() as conn:
        week = conn.execute(select(plan_week)).mappings().one()
    assert (week["phase"], week["note"]) == ("build", "Opbouw.")
    assert [e["meta"]["plan"]["action"] for e in _feed(runtime)] == ["week_set", "week_note"]
    view = plan_model.view(runtime.engine, TODAY, TODAY + timedelta(days=30))
    assert view["weeks"][0]["hours_by_sport"] == {"run": 3.5, "ride": 4.25}


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "easy"},
        {"hours": {"run": -1}},
        {"hours": {"run": "3"}},
        {"targets": {"run": {"time_s": 0}}},
        {"targets": {"run": {"pace": 4}}},
        {},
    ],
)
def test_week_set_refuses_bad_values(runtime, bad) -> None:
    _plan(runtime)
    with pytest.raises(ValueError):
        plan_model.set_week(runtime.engine, week=1, reason="x", author="athlete", **bad)


def test_week_set_through_the_gate_keeps_its_approval_semantics(runtime) -> None:
    _plan(runtime)
    args = {"week": 2, "phase": "base", "kind": "recovery", "hours": {"run": 2}}
    summary = plan_proposals.describe(runtime.engine, "vibesynergy_plan_week_set", args)
    assert summary["action"] == "week" and summary["kind"] == "recovery"
    out = plan_proposals.execute(
        runtime.engine, "vibesynergy_plan_week_set", args, author="athlete", reason="own"
    )
    assert out["kind"] == "recovery"
    # A week change is never a horizon fill: the primary AI coach needs an approval.
    assert not plan_proposals.is_horizon_fill(
        runtime.engine, "vibesynergy_plan_week_set", args, (TODAY, HORIZON_END)
    )


# --- revisions -------------------------------------------------------------------------------


def _session(day: date, name: str = "Duurloop 45'", minutes: int = 45) -> dict[str, Any]:
    return {
        "date": day,
        "name": name,
        "sport": "Run",
        "description": f"Rustig.\n\n- {minutes}m Z2 HR",
    }


def test_a_revision_is_one_version_with_before_after_feed_and_notice(runtime) -> None:
    _plan(runtime)
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=TODAY + timedelta(days=2),
        reason="plan",
        author="athlete",
        **{k: v for k, v in _session(TODAY).items() if k != "date"},
    )
    pid = plan_model.current_plan_id(runtime.engine)
    existing = f"{pid}:{(TODAY + timedelta(days=2)).isoformat()}:run"
    before = utc_now()
    out = plan_revision.apply(
        runtime.engine,
        reason="Race added: Hometown 10K (B)",
        author="ai-coach",
        cause={"kind": "race", "race": "hometown-10k"},
        today=TODAY,
        horizon_end=HORIZON_END,
        weeks=[
            {"monday": TODAY + timedelta(days=7), "phase": "build", "kind": "load"}
            | {"hours": {"run": 4}}
        ],
        targets=[{"monday": TODAY + timedelta(days=7), "sport": "run", "time_s": 14400}],
        sessions=[
            {"id": existing, "remove": True},
            _session(TODAY + timedelta(days=8), "Duurloop 60'", 60),
        ],
    )
    assert out["counts"] == {"weeks": 1, "targets": 1, "sessions": 2}
    # The race is a clear cause and nothing is beyond the horizon: nothing to flag.
    assert out["flags"] == []
    with runtime.engine.connect() as conn:
        versions = conn.execute(select(plan_version.c.n, plan_version.c.summary)).all()
        rows = {r.id: r for r in conn.execute(select(plan_session))}
    assert versions[-1].n == out["version"] and versions[-1].summary["revision"] == out["revision"]
    assert len(versions) == 3  # create, the session, the one revision
    assert rows[existing].status == "skipped" and rows[existing].version == out["version"]
    this, week = out["weeks"]
    assert [s["name"] for s in this["removed"]] == ["Duurloop 45'"]
    assert week["after"]["phase"] == "build" and week["before"] is None
    assert [s["name"] for s in week["added"]] == ["Duurloop 60'"]
    entry = _feed(runtime)[-1]
    assert entry["meta"]["plan"]["action"] == "revision"
    assert entry["meta"]["plan"]["cause"]["kind"] == "race"
    # The notice: "Schema herzien: …" in Dutch, with undo and comment.
    found = plan_revision.applied_since(runtime.engine, before - timedelta(seconds=1))
    text = alerts.plan_revision_text(found[0], i18n.translator("nl"))
    assert text.startswith("Schema herzien: Race added")


def test_a_revision_never_changes_past_days(runtime) -> None:
    _plan(runtime)
    with pytest.raises(ValueError, match="before today"):
        plan_revision.apply(
            runtime.engine,
            reason="x",
            author="ai-coach",
            cause={"kind": "race"},
            today=TODAY,
            horizon_end=HORIZON_END,
            sessions=[_session(TODAY)],
        )


def test_flags_say_large_beyond_horizon_and_no_clear_cause_but_apply(runtime) -> None:
    _plan(runtime)
    far = TODAY + timedelta(days=28)
    out = plan_revision.apply(
        runtime.engine,
        reason="tidy",
        author="ai-coach",
        cause=None,
        today=TODAY,
        horizon_end=HORIZON_END,
        weeks=[{"monday": far, "phase": "base", "hours": {"run": 5}}],
    )
    kinds = [f["kind"] for f in out["flags"]]
    # Without the KB stability rule every change beyond the horizon is large; it applies.
    assert kinds == ["large_beyond_horizon", "no_clear_cause"]
    assert out["revision"] is not None and out["flags"][0]["rule"] is False
    # With the rule, a change within it is not called large.
    _season_kb(runtime, "[stability]\nmax_weeks = 2\nmax_hours_share = 0.2\nmax_sessions = 4")
    small = plan_revision.apply(
        runtime.engine,
        reason="a bit more",
        author="ai-coach",
        cause={"kind": "injury"},
        today=TODAY,
        horizon_end=HORIZON_END,
        weeks=[{"monday": far, "hours": {"run": 5.5}}],
    )
    assert small["flags"] == []
    big = plan_revision.apply(
        runtime.engine,
        reason="much more",
        author="ai-coach",
        cause={"kind": "injury"},
        today=TODAY,
        horizon_end=HORIZON_END,
        weeks=[{"monday": far, "hours": {"run": 9}}],
    )
    assert big["flags"][0]["kind"] == "large_beyond_horizon" and big["flags"][0]["rule"]


def test_beyond_counts_weeks_sessions_and_days_apart() -> None:
    horizon = date(2026, 6, 30)

    def session(day: str) -> dict:
        return {"date": day, "sport": "run", "status": "planned"}

    changes = {
        "weeks": [],
        "targets": [],
        "sessions": [
            {"id": "a", "before": session("2026-07-06"), "after": session("2026-07-06")},
            {"id": "b", "before": session("2026-07-06"), "after": session("2026-07-08")},
            {"id": "c", "before": session("2026-06-20"), "after": session("2026-06-21")},
        ],
    }
    got = plan_revision._beyond(changes, horizon)
    assert got["sessions"] == 2 and got["days"] == 2 and got["weeks"] == 0


def test_revert_undoes_the_whole_revision_and_keeps_later_changes(runtime) -> None:
    _plan(runtime)
    plan_model.set_week(runtime.engine, week=2, phase="base", kind="load", reason="x", author="a")
    monday = TODAY + timedelta(days=7)
    out = plan_revision.apply(
        runtime.engine,
        reason="Event added: camp",
        author="ai-coach",
        cause={"kind": "event"},
        today=TODAY,
        horizon_end=HORIZON_END,
        weeks=[
            {"monday": monday, "phase": "build"},
            {"monday": monday + timedelta(days=7), "phase": "build", "kind": "load"},
        ],
        targets=[{"monday": monday, "sport": "run", "time_s": 3600}],
        sessions=[_session(monday + timedelta(days=1)), _session(monday + timedelta(days=8))],
    )
    pid = plan_model.current_plan_id(runtime.engine)
    later = f"{pid}:{(monday + timedelta(days=8)).isoformat()}:run"
    # The athlete changes one session afterwards: undo keeps his change.
    plan_model.set_session(
        runtime.engine,
        session_id=later,
        day=monday + timedelta(days=8),
        name="Duurloop 50'",
        sport="Run",
        description="Rustig.\n\n- 50m Z2 HR",
        reason="mine",
        author="portal",
    )
    plan_revision.add_comment(runtime.engine, out["revision"], "Liever op zondag.", author="user")
    undone = plan_revision.revert(runtime.engine, out["revision"], author="portal", today=TODAY)
    assert undone["restored"] == {"weeks": 2, "targets": 1, "sessions": 1}
    assert undone["kept"] == [{"kind": "sessions", "id": later, "why": "changed since"}]
    with runtime.engine.connect() as conn:
        weeks = {r.n: r for r in conn.execute(select(plan_week))}
        targets = conn.execute(select(plan_target)).all()
        sessions = {r.id: r for r in conn.execute(select(plan_session))}
    assert weeks[2].phase == "base" and 3 not in weeks and targets == []
    assert f"{pid}:{(monday + timedelta(days=1)).isoformat()}:run" not in sessions
    assert sessions[later].name == "Duurloop 50'"
    found = plan_revision.get(runtime.engine, out["revision"])
    assert found["status"] == "reverted" and found["reverted_version"] == undone["version"]
    assert [c["text"] for c in found["comments"]] == ["Liever op zondag."]
    assert _feed(runtime)[-1]["meta"]["plan"]["action"] == "revision_revert"
    with pytest.raises(ValueError, match="nothing to undo"):
        plan_revision.revert(runtime.engine, out["revision"], author="portal", today=TODAY)


def test_an_undone_added_session_with_a_copy_leaves_the_plan(runtime) -> None:
    _plan(runtime)
    day = TODAY + timedelta(days=3)
    out = plan_revision.apply(
        runtime.engine,
        reason="x",
        author="ai-coach",
        cause={"kind": "race"},
        today=TODAY,
        horizon_end=HORIZON_END,
        sessions=[_session(day)],
    )
    ident = out["changes"]["sessions"][0]["id"]
    with runtime.engine.begin() as conn:
        conn.execute(
            plan_link.insert().values(session_id=ident, target="intervals", remote_id="99")
        )
    plan_revision.revert(runtime.engine, out["revision"], author="portal", today=TODAY)
    with runtime.engine.connect() as conn:
        status = conn.execute(select(plan_session.c.status)).scalar()
    assert status == "skipped"  # the mirror removes the intervals.icu copy


def test_comments_need_text_and_a_revision(runtime) -> None:
    _plan(runtime)
    with pytest.raises(LookupError):
        plan_revision.add_comment(runtime.engine, 42, "x", author="user")
    out = plan_revision.apply(
        runtime.engine,
        reason="x",
        author="ai-coach",
        cause={"kind": "race"},
        today=TODAY,
        horizon_end=HORIZON_END,
        weeks=[{"monday": TODAY, "phase": "base"}],
    )
    with pytest.raises(ValueError):
        plan_revision.add_comment(runtime.engine, out["revision"], "  ", author="user")
    assert plan_revision.latest(runtime.engine)[0]["id"] == out["revision"]


# --- horizon-only delivery ---------------------------------------------------------------------


def test_season_sessions_beyond_the_horizon_are_not_copied_or_delivered(runtime) -> None:
    _plan(runtime)
    near, far = TODAY + timedelta(days=3), TODAY + timedelta(days=20)
    plan_revision.apply(
        runtime.engine,
        reason="season",
        author="ai-coach",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=HORIZON_END,
        sessions=[{**_session(d), "layer": "season"} for d in (near, far)],
    )
    out = plan_model.mirror(runtime.engine, None, dry_run=True, horizon_end=HORIZON_END)
    assert len(out["created"]) == 1 and out["later"] == 1
    rows = plan_model.delivery_rows(runtime.engine, TODAY, TODAY + timedelta(days=30))
    assert [r.date for r in rows] == [near]


# --- the builder's apply step --------------------------------------------------------------------


def _sessions(rt) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(plan_session.c.status == "planned")
            ).mappings()
        ]


def test_apply_stores_the_whole_season_up_to_the_race(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    out = plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="Seizoen opgebouwd",
        author="athlete",
        horizon_end=HORIZON_END,
    )
    assert out["revision"] and out["counts"]["weeks"] == 16
    with runtime.engine.connect() as conn:
        weeks = list(conn.execute(select(plan_week).order_by(plan_week.c.n)).mappings())
        end = conn.execute(select(plan_model.plan.c.end)).scalar()
    assert weeks[-1]["phase"] == "race" and weeks[-1]["monday"] == RACE - timedelta(days=6)
    assert weeks[0]["hours"] and set(weeks[0]["hours"]) == {"swim", "ride", "run"}
    assert end >= RACE
    sessions = _sessions(runtime)
    assert max(s["date"] for s in sessions) <= RACE
    assert all(s["date"] > TODAY for s in sessions)
    assert all(s["workout"].get("layer") == "season" for s in sessions)
    # Every session is complete on its own and records the template that built it.
    assert all(s["workout"]["steps"] or s["workout"]["garmin_block"] for s in sessions)
    assert all(s["workout"].get("template") for s in sessions if s["sport"] != "WeightTraining")
    assert not any(s["date"] == RACE for s in sessions)  # the race is that day's session
    # The builder run again changes nothing: one engine, idempotent.
    again = plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="again",
        author="athlete",
        horizon_end=HORIZON_END,
    )
    assert again["revision"] is None and not any(again["counts"].values())


def test_apply_keeps_hand_edits_agreements_and_names_missing_rules(runtime) -> None:
    pid = _plan(runtime)
    _settings(runtime)
    add_race(runtime.engine, "Hometown 10K", date(2027, 1, 17), "B", kind="race")
    away = date(2027, 2, 2)
    add_race(runtime.engine, "Away", away, None, kind="unavailable", end_date=date(2027, 2, 4))
    hand = TODAY + timedelta(days=9)  # Wednesday next week
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=hand,
        name="Run group",
        sport="Run",
        description="Samen.\n\n- 75m Z2 HR",
        reason="mine",
        author="ai-coach",
    )
    plan_model.set_week(
        runtime.engine,
        week=4,
        phase="base",
        kind="recovery",
        reason="Rustweek (approved by the athlete, proposal 7)",
        author="ai-coach",
    )
    out = plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="athlete",
        horizon_end=HORIZON_END,
    )
    why = {(k.get("session") or k.get("week")): k["why"] for k in out["kept"]}
    assert why[f"{pid}:{hand.isoformat()}:run"] == "hand_edit" and why[4] == "agreement"
    sessions = _sessions(runtime)
    runs_on_hand_day = [s for s in sessions if s["date"] == hand and s["sport"] == "Run"]
    assert [s["name"] for s in runs_on_hand_day] == ["Run group"]
    assert not any(date(2027, 2, 2) <= s["date"] <= date(2027, 2, 4) for s in sessions)
    assert not any(s["date"] == date(2027, 1, 17) for s in sessions)
    with runtime.engine.connect() as conn:
        kind4 = conn.execute(select(plan_week.c.kind).where(plan_week.c.n == 4)).scalar()
    assert kind4 == "recovery"
    rules = {f.get("rule") for f in out["flags"] if f["kind"] == "kb_rule_missing"}
    assert "races.B" in rules


def test_a_taper_that_does_not_fit_applies_the_closest_fit_and_says_so(runtime) -> None:
    _plan(runtime)
    _settings(runtime, taper_weeks=4, goal={"new": {"name": "Hometown 10K", "date": "2026-11-29"}})
    out = plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="athlete",
        horizon_end=HORIZON_END,
    )
    setting = next(f for f in out["flags"] if f["kind"] == "setting")
    assert (setting["setting"], setting["chosen"], setting["used"]) == ("taper_weeks", 4, 1)
    assert out["revision"]  # applied, not parked
    # The chosen setting itself is never changed.
    assert prefs.load(runtime.settings.data_dir)["plan_builder"]["taper_weeks"] == 4


def test_b_race_rules_from_the_kb_ease_the_days_around_it(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    add_race(runtime.engine, "Hometown 10K", date(2027, 1, 17), "B", kind="race")
    plain = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    _season_kb(
        runtime,
        "[races.B]\nweek_hours_share = 0.8\neasy_days_before = 3\neasy_days_after = 1",
    )
    eased = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    week = next(w for w in eased["weeks"] if w["start"] == "2027-01-11")
    before = next(w for w in plain["weeks"] if w["start"] == "2027-01-11")
    assert week["hours"] < before["hours"]
    window = [s for s in week["sessions"] if "2027-01-14" <= s["date"] <= "2027-01-18"]
    assert all(s.get("load") in (None, "easy") for s in window)
    assert week["races"] == [{"title": "Hometown 10K", "date": "2027-01-17", "priority": "B"}]


def test_revision_tools_over_the_gate(runtime) -> None:
    from vibesynergy.core.timeutil import utc_now

    today = utc_now().date()  # the gate's undo runs on the real day
    _plan(runtime, today - timedelta(days=today.weekday()))
    out = plan_revision.apply(
        runtime.engine,
        reason="x",
        author="ai-coach",
        cause={"kind": "race"},
        today=today,
        horizon_end=today + timedelta(days=8),
        weeks=[{"monday": today + timedelta(days=14), "phase": "base"}],
    )
    args = {"revision_id": out["revision"]}
    summary = plan_proposals.describe(runtime.engine, "vibesynergy_plan_revision_revert", args)
    assert summary == {"action": "revision_revert", "revision": out["revision"], "text": "x"}
    assert "vibesynergy_plan_revision_revert" in plan_proposals.PLAN_TOOLS
    plan_proposals.execute(
        runtime.engine, "vibesynergy_plan_revision_revert", args, author="athlete", reason="undo"
    )
    with runtime.engine.connect() as conn:
        assert conn.execute(select(revision_table.c.status)).scalar() == "reverted"
    with pytest.raises(ValueError):
        plan_proposals.describe(runtime.engine, "vibesynergy_plan_revision_revert", args)


def test_agreements_are_approved_versions_and_the_athletes_own(runtime) -> None:
    pid = _plan(runtime)
    plan_model.set_week(runtime.engine, week=1, note="a", reason="x", author="ai-coach")
    plan_model.set_week(runtime.engine, week=1, note="b", reason="y", author="portal")
    plan_model.set_week(
        runtime.engine, week=1, note="c", reason="z (approved by the athlete, reply:3)", author="ai"
    )
    assert plan_builder.agreements(runtime.engine, pid) == {3, 4}


# --- portal API and MCP tools ----------------------------------------------------------------


def _real_today_revision(rt) -> tuple[date, int]:
    from vibesynergy.core.timeutil import today_in

    today = today_in(rt.settings.timezone)
    monday = today - timedelta(days=today.weekday())
    _plan(rt, monday)
    out = plan_revision.apply(
        rt.engine,
        reason="Race added: Hometown 10K (B)",
        author="ai-coach",
        cause={"kind": "race"},
        today=today,
        horizon_end=today + timedelta(days=8),
        # A real Monday well past the horizon, whatever weekday today is.
        weeks=[{"monday": monday + timedelta(days=21), "phase": "build", "hours": {"run": 4}}],
    )
    return today, out["revision"]


def test_the_portal_reads_undoes_and_comments_on_a_revision(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    _, ident = _real_today_revision(runtime)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"x-vibesynergy": "portal"}
    listed = client.get("/api/plan/revisions", headers=headers).json()["data"]["revisions"]
    assert [r["id"] for r in listed] == [ident] and "changes" not in listed[0]
    assert listed[0]["flags"][0]["kind"] == "large_beyond_horizon"
    one = client.get(f"/api/plan/revisions/{ident}", headers=headers).json()["data"]
    assert one["revision"]["changes"]["weeks"][0]["after"]["phase"] == "build"
    said = client.post(
        f"/api/plan/revisions/{ident}/comments", json={"text": "Liever rustiger."}, headers=headers
    )
    assert said.status_code == 200, said.text
    undone = client.post(f"/api/plan/revisions/{ident}/revert", headers=headers)
    assert undone.status_code == 200, undone.text
    assert client.post(f"/api/plan/revisions/{ident}/revert", headers=headers).status_code == 400
    assert client.get("/api/plan/revisions/999", headers=headers).status_code == 404
    found = plan_revision.get(runtime.engine, ident)
    assert found["status"] == "reverted" and found["comments"][0]["author"] == "user"


def test_the_mcp_tools_read_comment_and_gate_the_undo(runtime) -> None:
    import anyio
    from mcp import Client

    from vibesynergy.mcp import roles
    from vibesynergy.mcp.identity import reset_connection, set_connection
    from vibesynergy.mcp.server import build_server

    _, ident = _real_today_revision(runtime)
    advisor = "oa-advisor"
    roles.set_role(runtime.engine, advisor, roles.ADVISORY)
    scopes = frozenset({"read", "coach.write", "plan.propose", "plan.write"})

    def call(tool: str, **arguments: Any) -> dict[str, Any]:
        async def go():
            tokens = set_connection(advisor, scopes=scopes, label="App")
            try:
                async with Client(build_server(runtime)) as session:
                    return await session.call_tool(tool, arguments)
            finally:
                reset_connection(tokens)

        result = anyio.run(go)
        assert not result.is_error, result.content[0].text
        return result.structured_content["data"]

    call("vibesynergy_revision_comment", revision_id=ident, text="Zie je opmerking.")
    listed = call("vibesynergy_plan_revisions")["revisions"]
    assert listed[0]["comments"][0]["text"] == "Zie je opmerking."
    held = call("vibesynergy_plan_revision_revert", reason="te veel", revision_id=ident)
    assert held["written"] is False and held["proposal"]["summary"]["action"] == "revision_revert"
    assert plan_revision.get(runtime.engine, ident)["status"] == "applied"
    week = call("vibesynergy_plan_week_set", reason="opbouw", week=2, phase="base", kind="load")
    assert week["written"] is False and week["proposal"]["summary"]["phase"] == "base"


# --- the hours maximum reaches agreed weeks, or a flag says it cannot (#731) ----------------


def test_a_lower_hours_maximum_cannot_reach_an_agreed_week_and_one_flag_says_so(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="athlete",
        horizon_end=HORIZON_END,
    )
    # The athlete agreed to week 5 with 14 hours; the settings then say at most 8.
    plan_model.set_week(
        runtime.engine,
        week=5,
        phase="build",
        kind="load",
        hours={"swim": 3, "ride": 7, "run": 4},
        reason="my own week",
        author="portal",
    )
    _settings(runtime, hours_max=8, hours_min=5)
    out = plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="lower hours",
        author="athlete",
        horizon_end=HORIZON_END,
    )
    caps = [f for f in out["flags"] if f["kind"] == "hours_cap" and f.get("why") == "agreed"]
    assert len(caps) == 1  # one flag, not one per week
    week5 = (TODAY + timedelta(weeks=4)).isoformat()
    assert caps[0]["weeks"] == caps[0]["over"] == [week5]
    assert "8 uur" in caps[0]["text"]
    assert any(caps[0]["text"] in str(e) for e in _feed(runtime))
    # The agreed week keeps its hours; the other weeks follow the new maximum.
    with runtime.engine.connect() as conn:
        rows = {r["n"]: r["hours"] for r in conn.execute(select(plan_week)).mappings()}
    assert sum(rows[5].values()) == 14
    assert all(sum(h.values()) <= 8 for n, h in rows.items() if n != 5 and h)


def test_no_flag_when_the_agreed_weeks_already_fit(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="athlete",
        horizon_end=HORIZON_END,
    )
    again = plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="again",
        author="athlete",
        horizon_end=HORIZON_END,
    )
    assert not [f for f in again["flags"] if f["kind"] == "hours_cap" and f["why"] == "agreed"]


def _load_weeks(rt) -> list[dict[str, Any]]:
    season = plan_builder.draft(rt.engine, rt.settings.data_dir, TODAY)
    return [w for w in season["weeks"] if w["kind"] == "load" and not w["races"]]


def test_hours_covering_endurance_only_count_strength_apart(runtime) -> None:
    _plan(runtime)
    _settings(runtime)
    everything = _load_weeks(runtime)
    _settings(runtime, hours_covers="endurance")
    endurance = _load_weeks(runtime)
    assert everything and len(endurance) == len(everything)
    assert {w["hours_detail"]["covers"] for w in everything} == {"all"}
    assert {w["hours_detail"]["covers"] for w in endurance} == {"endurance"}
    strength = [w for w in endurance if any(s["sport"] == "strength" for s in w["sessions"])]
    assert strength, "the made-up athlete trains strength"
    for w in strength:
        detail = w["hours_detail"]
        # Strength is extra: the endurance sessions fill the hours, strength is counted apart.
        assert detail["non_counting_min"] >= sum(
            s["minutes"] for s in w["sessions"] if s["sport"] == "strength"
        )
        assert abs(detail["counted_min"] - w["hours"] * 60) <= 5 * len(w["sessions"])
    # With all training, the same weeks hold less endurance: strength used up hours.
    first = {w["start"]: w for w in everything}
    more = [
        w
        for w in strength
        if w["start"] in first
        and w["hours_detail"]["counted_min"] > first[w["start"]]["hours_detail"]["counted_min"]
    ]
    assert more


def test_hours_covers_is_a_checked_setting() -> None:
    assert plan_builder.validate({"hours_covers": "endurance"}) == {"hours_covers": "endurance"}
    with pytest.raises(ValueError, match="hours_covers"):
        plan_builder.validate({"hours_covers": "everything"})
