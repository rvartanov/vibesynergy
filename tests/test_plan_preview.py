"""#245: a preview before the athlete's own plan, race and event changes; Doorvoeren or a
draft; a change he asks the AI coach for applies at once with a notice.

All names, dates and data are synthetic."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from test_coach_runner import KEY
from tests_helpers import add_race

from vibesynergy import alerts
from vibesynergy.coach_runner import replan, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal import prefs
from vibesynergy.query import plan_builder, plan_changes, plan_model, plan_revision
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import metadata, plan_draft, plan_session
from vibesynergy.store.schema import plan_revision as revision_table


@pytest.fixture
def rt(runtime):
    """The runner on, and the replan task switched on in config.toml."""
    settings = replace(runtime.settings, coach_runner={"replan": True})
    opened = Runtime.open(settings)
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def _now() -> datetime:
    return utc_now()


def _today(rt) -> date:
    return _now().astimezone(runner.zone(rt)).date()


def _next_monday(day: date) -> date:
    return day + timedelta(days=(7 - day.weekday()) % 7 or 7)


def _season(rt, **extra: Any) -> date:
    """A plan and builder settings for an A race about 16 weeks on, built once."""
    today = _today(rt)
    race = _next_monday(today) + timedelta(weeks=15, days=6)  # a Sunday
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=today,
        end=today + timedelta(days=7 * 12),
        reason="new season",
        author="athlete",
    )
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown Marathon", "date": race.isoformat()}},
                "sport": "run",
                "distance": "marathon",
                "type": "road",
                "hours_min": 5,
                "hours_max": 8,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": False,
                "tests": False,
                **extra,
            }
        },
    )
    plan_builder.apply(
        rt.engine,
        rt.settings.data_dir,
        today,
        reason="Seizoen opgebouwd",
        author="athlete",
        horizon_end=today + timedelta(days=8),
    )
    return race


def _snapshot(rt) -> dict[str, Any]:
    """Every row of every table, and the stored prefs: what a dry run must leave alone."""
    out: dict[str, Any] = {}
    with rt.engine.connect() as conn:
        for table in metadata.sorted_tables:
            rows = conn.execute(select(table)).mappings().all()
            out[table.name] = sorted(json.dumps(dict(r), default=str, sort_keys=True) for r in rows)
    out["prefs"] = prefs.load(rt.settings.data_dir)
    return out


def _revisions(rt) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(revision_table)).mappings()]


# --- the preview -----------------------------------------------------------------------------


def test_a_rest_day_preview_lists_the_moved_sessions_and_changes_nothing(rt) -> None:
    _season(rt)
    before = _snapshot(rt)
    found = plan_changes.preview(
        rt.engine,
        rt.settings.data_dir,
        _today(rt),
        [{"subject": "settings", "settings": {"rest_days": [2]}}],
    )
    assert found["plan"] and found["error"] is None
    assert found["from_day"] == _next_monday(_today(rt)).isoformat()
    # The Wednesday sessions move to the next free day of their week.
    assert found["sessions"]["moved"] > 0
    first = next(w for w in found["weeks"] if "list" in w)
    assert all(m["from"] != m["date"] for m in first["list"]["moved"])
    listed = [w for w in found["weeks"] if "list" in w]
    assert 0 < len(listed) <= plan_changes.LIST_WEEKS
    # Nothing written: no table, no prefs (the side-effect-free dry run).
    assert _snapshot(rt) == before


def test_a_race_priority_change_previews_nothing_and_leaves_the_plan(rt) -> None:
    """#424 part 2: a race edit no longer rebuilds the plan; the AI coach revises its weeks."""
    race_day = _season(rt)
    later = race_day + timedelta(weeks=8)
    ident = add_race(rt.engine, "Hometown 10K", later, "C", kind="race", sport="run")
    before = _snapshot(rt)
    found = plan_changes.preview(
        rt.engine,
        rt.settings.data_dir,
        _today(rt),
        [{"subject": "race", "action": "change", "id": ident, "values": {"priority": "A"}}],
    )
    assert _snapshot(rt) == before
    assert found["weeks"] == [] and found["from_day"] is None and found["races"] == []


def test_a_name_change_does_not_reshape_the_plan(rt) -> None:
    race_day = _season(rt)
    ident = add_race(
        rt.engine, "Hometown 10K", race_day - timedelta(weeks=5), "B", kind="race", sport="run"
    )
    edit = plan_changes.check(
        rt.engine,
        {"subject": "race", "action": "change", "id": ident, "values": {"name": "Other 10K"}},
    )
    assert plan_changes.reshapes(rt.engine, edit) is False
    edit = plan_changes.check(
        rt.engine,
        {"subject": "race", "action": "change", "id": ident, "values": {"priority": "C"}},
    )
    # A race change no longer reshapes the plan either (#424 part 2).
    assert plan_changes.reshapes(rt.engine, edit) is False


def test_bad_edits_are_refused_with_what_to_fix(rt) -> None:
    _season(rt)
    with pytest.raises(plan_changes.ChangeError, match="rest_days"):
        plan_changes.check(rt.engine, {"subject": "settings", "settings": {"rest_days": [9]}})
    with pytest.raises(plan_changes.ChangeError, match="no race or event"):
        plan_changes.check(rt.engine, {"subject": "race", "action": "delete", "id": "nope"})
    with pytest.raises(plan_changes.ChangeError) as caught:
        plan_changes.check(rt.engine, {"subject": "race", "action": "add", "values": {}})
    assert "name" in str(caught.value)


# --- drafts and Doorvoeren --------------------------------------------------------------------


def test_a_draft_changes_nothing_and_applying_it_gives_one_revision(rt) -> None:
    _season(rt)
    now = _now()
    cfg = runner_settings.load(rt)
    replan.due(rt, cfg, now)  # the first check stores the fingerprint
    revisions = len(_revisions(rt))
    fingerprint = replan.fingerprint(rt, _today(rt))
    draft = plan_changes.save_draft(
        rt.engine,
        {"subject": "settings", "settings": {"rest_days": [1, 2]}},
        author="portal",
    )
    # A second settings draft replaces the first: one per subject.
    again = plan_changes.save_draft(
        rt.engine,
        {"subject": "settings", "settings": {"rest_days": [1]}},
        author="portal",
    )
    assert again["id"] == draft["id"] and len(plan_changes.drafts(rt.engine)) == 1
    assert replan.fingerprint(rt, _today(rt)) == fingerprint
    assert replan.check(rt, now) is None and "pending" not in replan.state(rt)
    assert len(_revisions(rt)) == revisions
    assert "training_days" not in prefs.load(rt.settings.data_dir)["plan_builder"]

    edits = plan_changes.edits_of(rt.engine, [draft["id"]])
    done = plan_changes.commit(
        rt, edits, author="portal", builder_author="athlete", today=_today(rt), reason="test"
    )
    plan_changes.discard(rt.engine, [draft["id"]])
    assert done["revision"] and len(_revisions(rt)) == revisions + 1
    assert prefs.load(rt.settings.data_dir)["plan_builder"]["training_days"] == [0, 2, 3, 4, 5, 6]
    # The replan is queued at once (no quiet wait) and will tune that same revision.
    assert done["queued"]["queued"] is True
    pending = replan.state(rt)["pending"]
    assert pending["now"] is True and pending["revisions"] == [done["revision"]]
    queued = [i for i in schedule.due_runs(rt, now) if i["job"] == "replan"]
    assert not queued  # already queued: never twice
    revision = plan_revision.get(rt.engine, done["revision"])
    assert revision["author"] == "athlete" and revision["cause"]["kind"] == "settings"
    assert not plan_changes.drafts(rt.engine)


def test_the_replan_run_tunes_the_revision_the_change_made(rt) -> None:
    _season(rt)
    now = _now()
    replan.due(rt, runner_settings.load(rt), now)
    done = plan_changes.commit(
        rt,
        [{"subject": "settings", "settings": {"rest_days": [2]}}],
        author="portal",
        builder_author="athlete",
        today=_today(rt),
        reason="test",
    )
    payload = {
        "changes": replan.state(rt)["pending"]["changes"],
        "revisions": [done["revision"]],
        "requests": [],
    }
    prepared = replan.prepare(rt, {"harness": {}}, payload, _today(rt))
    assert prepared["revision"] == done["revision"]
    assert not replan.nothing_to_do(prepared)


def test_a_race_draft_carried_out_with_settings_together(rt) -> None:
    race_day = _season(rt)
    one = plan_changes.save_draft(
        rt.engine,
        {
            "subject": "race",
            "action": "add",
            "values": {
                "kind": "race",
                "name": "Hometown 10K",
                "date": (race_day - timedelta(weeks=6)).isoformat(),
                "sport": "run",
                "priority": "B",
            },
        },
        author="portal",
    )
    two = plan_changes.save_draft(
        rt.engine, {"subject": "settings", "settings": {"hours_max": 7}}, author="portal"
    )
    assert [d["kind"] for d in plan_changes.drafts(rt.engine)] == ["settings", "race"]
    edits = plan_changes.edits_of(rt.engine, [one["id"], two["id"]])
    shown = plan_changes.preview(rt.engine, rt.settings.data_dir, _today(rt), edits)
    assert [e["subject"].split(":")[0] for e in shown["edits"]] == ["settings", "race"]
    assert any(r["title"] == "Hometown 10K" for r in shown["races"])
    done = plan_changes.commit(
        rt, edits, author="portal", builder_author="athlete", today=_today(rt), reason="test"
    )
    assert done["revision"]
    assert len([r for r in _revisions(rt) if r["id"] == done["revision"]]) == 1
    kinds = plan_revision.get(rt.engine, done["revision"])["cause"]["kinds"]
    assert kinds == ["race", "settings"]


# --- the portal --------------------------------------------------------------------------------


def _client(rt):
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    return TestClient(create_portal_app(rt), base_url="http://localhost")


HEADERS = {"x-vibesynergy": "portal"}


def test_the_portal_previews_drafts_and_carries_out(rt) -> None:
    from vibesynergy.core.timeutil import today_in

    _season(rt)
    client = _client(rt)
    edit = {"subject": "settings", "settings": {"rest_days": [2]}}
    before = _snapshot(rt)
    shown = client.post("/api/plan/preview", json={"edits": [edit]}, headers=HEADERS)
    assert shown.status_code == 200, shown.text
    data = shown.json()["data"]
    assert data["reshapes"] is True and data["plan"] is True
    assert _snapshot(rt) == before
    bad = client.post(
        "/api/plan/preview",
        json={"edits": [{"subject": "settings", "settings": {"rest_days": [8]}}]},
        headers=HEADERS,
    )
    assert bad.status_code == 400
    saved = client.post("/api/plan/drafts", json={"edit": edit}, headers=HEADERS)
    assert saved.status_code == 200, saved.text
    draft_id = saved.json()["data"]["draft"]["id"]
    assert [
        d["id"] for d in client.get("/api/plan/drafts", headers=HEADERS).json()["data"]["drafts"]
    ] == [draft_id]
    done = client.post("/api/plan/changes", json={"drafts": [draft_id]}, headers=HEADERS)
    assert done.status_code == 200, done.text
    assert done.json()["data"]["revision"] and done.json()["data"]["drafts"] == []
    assert prefs.load(rt.settings.data_dir)["plan_builder"]["training_days"] == [0, 1, 3, 4, 5, 6]
    gone = client.post(f"/api/plan/drafts/{draft_id}/delete", headers=HEADERS)
    assert gone.status_code == 404
    assert today_in(rt.settings.timezone)


def test_carrying_out_is_bound_to_the_preview_the_athlete_saw(rt) -> None:
    """The preview carries a token; carrying out sends it back. The same state carries out;
    a plan that moved in between (a second window) writes nothing and shows the new preview."""
    _season(rt)
    client = _client(rt)
    edit = {"subject": "settings", "settings": {"rest_days": [2]}}
    first = client.post("/api/plan/preview", json={"edits": [edit]}, headers=HEADERS).json()["data"]
    again = client.post("/api/plan/preview", json={"edits": [edit]}, headers=HEADERS).json()["data"]
    assert first["token"] and first["token"] == again["token"]  # the same state, the same token
    # Window A changes something the preview rests on (a setting) and carries it out.
    other = {"subject": "settings", "settings": {"hours_max": 7}}
    assert (
        client.post("/api/plan/changes", json={"edits": [other]}, headers=HEADERS).status_code
        == 200
    )
    before = _snapshot(rt)
    # Window B confirms the old preview.
    stale = client.post(
        "/api/plan/changes", json={"edits": [edit], "token": first["token"]}, headers=HEADERS
    )
    assert stale.status_code == 200, stale.text
    body = stale.json()["data"]
    assert body["changed"] is True and body["saved"] == [] and body["revision"] is None
    assert body["preview"]["token"] and body["preview"]["token"] != first["token"]
    assert _snapshot(rt) == before  # nothing was written
    assert "training_days" not in prefs.load(rt.settings.data_dir)["plan_builder"]
    # Confirming what is shown now carries it out.
    done = client.post(
        "/api/plan/changes",
        json={"edits": [edit], "token": body["preview"]["token"]},
        headers=HEADERS,
    )
    assert done.status_code == 200, done.text
    assert done.json()["data"].get("changed") is None and done.json()["data"]["revision"]
    assert prefs.load(rt.settings.data_dir)["plan_builder"]["training_days"] == [0, 1, 3, 4, 5, 6]


def test_the_replan_apply_checks_the_token_of_its_preview(rt) -> None:
    _season(rt)
    shown = _mcp(rt, "oa-own", "vibesynergy_plan_replan_preview")
    token = shown["data"]["token"]
    assert token
    revisions = plan_revision.latest(rt.engine, 10)
    moved = prefs.load(rt.settings.data_dir)["plan_builder"]
    prefs.save(rt.settings.data_dir, {"plan_builder": {**moved, "hours_max": 7}})
    held = _mcp(
        rt, "oa-own", "vibesynergy_plan_replan_apply", reason="rebuild", preview_token=token
    )
    data = held["data"]
    assert data["written"] is False and data["changed"] is True
    assert data["preview"]["token"] != token
    assert plan_revision.latest(rt.engine, 10) == revisions


def test_a_race_edit_through_the_portal_needs_no_preview_for_its_name(rt) -> None:
    race_day = _season(rt)
    ident = add_race(
        rt.engine, "Hometown 10K", race_day - timedelta(weeks=5), "B", kind="race", sport="run"
    )
    client = _client(rt)
    edit = {"subject": "race", "action": "change", "id": ident, "values": {"notes": "Flat"}}
    shown = client.post("/api/plan/preview", json={"edits": [edit]}, headers=HEADERS)
    assert shown.json()["data"] == {"reshapes": False}


# --- the AI coach applies directly -------------------------------------------------------------


def _mcp(rt, client_id: str, tool: str, **arguments: Any) -> dict[str, Any]:
    import anyio
    from mcp import Client

    from vibesynergy.mcp.identity import reset_connection, set_connection
    from vibesynergy.mcp.server import build_server

    scopes = frozenset({"read", "coach.write", "plan.propose", "plan.write"})

    async def go():
        tokens = set_connection(client_id, scopes=scopes, label="App")
        try:
            async with Client(build_server(rt)) as session:
                result = await session.call_tool(tool, arguments)
                return json.loads(result.content[0].text)
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def test_the_ai_coach_changes_mobility_at_once_with_a_notice(rt) -> None:
    from vibesynergy.mcp import roles

    _season(rt)
    replan.due(rt, runner_settings.load(rt), _now())
    roles.set_role(rt.engine, "oa-coach", roles.PRIMARY)
    since = _now() - timedelta(seconds=1)
    out = _mcp(
        rt,
        "oa-coach",
        "vibesynergy_plan_settings_set",
        reason="Mobiliteit aan",
        mobility={"on": True},
        requested_by_athlete=True,
        request_ref="Zet mobiliteit aan",
    )
    data = out["data"]
    assert data["written"] is True, out
    stored = prefs.load(rt.settings.data_dir)["plan_builder"]["mobility"]
    assert stored == {"on": True}
    revision = plan_revision.get(rt.engine, data["revision"])
    assert "Zet mobiliteit aan" in revision["reason"]
    assert revision["cause"]["request"] == "Zet mobiliteit aan"
    assert revision["author"] == "client:oa-coach"
    # The notice goes out at once (not the runner's own revision, which waits for contact).
    texts = [a.text for a in alerts._plan_revisions(rt, since)]  # pyright: ignore[reportPrivateUsage]
    assert any("Zet mobiliteit aan" in t for t in texts)
    assert data["queued"]["queued"] is True
    # How often is the method's now (#339): a new value is refused, an echo is ignored.
    from mcp.server.mcpserver.exceptions import ToolError

    from vibesynergy.mcp.tools.races import _without_echoed_settings

    stored = {"mobility": {"on": True, "per_week": 2}, "doubles": True}
    with pytest.raises(ToolError, match=r"mobility\.per_week"):
        _without_echoed_settings({"mobility": {"on": True, "per_week": 3}}, stored)
    with pytest.raises(ToolError, match="doubles"):
        _without_echoed_settings({"doubles": False}, stored)
    assert _without_echoed_settings(
        {"mobility": {"on": False, "per_week": 2}, "doubles": True}, stored
    ) == {"mobility": {"on": False, "per_week": 2}}


def test_the_ai_coach_switches_core_on_with_a_preview_and_a_notice(rt) -> None:
    """Core and stability (#250): the preview shows the sessions it adds and the method's
    defaults; the settings tool keeps the other core values and stores only what changed."""
    from vibesynergy.mcp import roles

    _season(rt, core={"on": False, "minutes": 25})
    found = plan_changes.preview(
        rt.engine,
        rt.settings.data_dir,
        _today(rt),
        [{"subject": "settings", "settings": {"core": {"on": True, "minutes": 25}}}],
    )
    assert found["error"] is None and found["sessions"]["added"] > 0
    core = [w for w in found["warnings"] if w["kind"] == "core"]
    assert core and "Core en stabiliteit" in core[0]["text"]
    replan.due(rt, runner_settings.load(rt), _now())
    roles.set_role(rt.engine, "oa-coach", roles.PRIMARY)
    out = _mcp(
        rt,
        "oa-coach",
        "vibesynergy_plan_settings_set",
        reason="Core aan",
        core={"on": True},
        requested_by_athlete=True,
        request_ref="Zet core en stabiliteit aan",
    )
    assert out["data"]["written"] is True, out
    stored = prefs.load(rt.settings.data_dir)["plan_builder"]["core"]
    assert stored == {"on": True, "minutes": 25}
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.slot).where(plan_session.c.slot.like("core%"))
        ).all()
    assert rows


def test_an_advisory_coach_settings_change_is_a_proposal(rt) -> None:
    from vibesynergy.mcp import roles
    from vibesynergy.query import plan_proposals

    _season(rt)
    roles.set_role(rt.engine, "oa-advisor", roles.ADVISORY)
    out = _mcp(
        rt,
        "oa-advisor",
        "vibesynergy_plan_settings_set",
        reason="Rustdag op vrijdag",
        rest_days=[4],
        requested_by_athlete=True,
        request_ref="Liever vrijdag rust",
    )
    assert out["data"]["written"] is False
    assert "training_days" not in prefs.load(rt.settings.data_dir)["plan_builder"]
    found = plan_proposals.pending(rt.engine)
    assert found[-1]["tool"] == "vibesynergy_plan_settings_set"
    plan_proposals.approve(rt, found[-1]["id"])
    assert prefs.load(rt.settings.data_dir)["plan_builder"]["training_days"] == [0, 1, 2, 3, 5, 6]


def test_a_primary_coach_without_the_athletes_request_proposes(rt) -> None:
    from vibesynergy.mcp import roles

    _season(rt)
    roles.set_role(rt.engine, "oa-coach", roles.PRIMARY)
    out = _mcp(rt, "oa-coach", "vibesynergy_plan_settings_set", reason="x", hours_max=6)
    assert out["data"]["written"] is False
    with pytest.raises(Exception, match="request_ref"):
        plan_changes.request_text(rt.engine, True, "")


def test_the_mcp_preview_tool_returns_the_same_before_after(rt) -> None:
    _season(rt)
    before = _snapshot(rt)
    out = _mcp(rt, "oa-any", "vibesynergy_plan_preview", settings={"rest_days": [2]})
    data = out["data"]
    assert data["plan"] is True and data["sessions"]["moved"] > 0
    assert "settings" in data
    after = _snapshot(rt)
    # Only the MCP's own record of the call (every tool call is audited) is new.
    assert {k for k in after if after[k] != before[k]} == {"audit_log"}


def test_drafts_table_is_not_read_by_the_fingerprint(rt) -> None:
    _season(rt)
    before = replan.fingerprint(rt, _today(rt))
    with rt.engine.begin() as conn:
        conn.execute(
            plan_draft.insert().values(
                subject="settings",
                edit={"subject": "settings", "settings": {"hours_max": 6}},
                title="",
                author="portal",
                created_at=_now(),
                updated_at=_now(),
            )
        )
    assert replan.fingerprint(rt, _today(rt)) == before
