"""#229 phase 3, the replan task: the trigger queues it (debounced, one at a time, off by
default), the builder rebuilds from the first affected week, the AI coach fine-tunes inside
the same revision and answers comments, and the entry and notice name the cause.

The model is a scripted fake; nothing leaves the test. All names and data are synthetic."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from test_coach_runner import KEY, FakeModel, done, tool_use
from tests_helpers import add_race

from vibesynergy import alerts, i18n
from vibesynergy.coach_runner import replan, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox, replan_guard
from vibesynergy.core.config import ConfigError
from vibesynergy.core.config import _validate as validate
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal import prefs
from vibesynergy.query import plan_builder, plan_model, plan_proposals, plan_revision
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log, coach_decision_log, plan_session


@pytest.fixture
def rt(runtime):
    """The runner on, and the replan task switched on in config.toml. The once-a-day batch
    (AI cost part B) is off here: these tests follow one change at the real clock; its own
    tests are in test_ai_cost_b.py."""
    settings = replace(runtime.settings, coach_runner={"replan": True, "replan_batch": False})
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


def _season(rt, *, taper_weeks: int = 2) -> tuple[str, date]:
    """A plan and builder settings for an A race about 16 weeks on, built once."""
    today = _today(rt)
    race = _next_monday(today) + timedelta(weeks=15, days=6)  # a Sunday
    pid = plan_model.create_plan(
        rt.engine,
        name="Season",
        start=today,
        end=today + timedelta(days=7 * 12),
        reason="new season",
        author="athlete",
    )["plan_id"]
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
                "taper_weeks": taper_weeks,
                "strength": False,
                "tests": False,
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
    return pid, race


def _audit(rt, action: str) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        return [
            r.detail
            for r in conn.execute(select(audit_log).where(audit_log.c.action == action)).all()
        ]


# --- the switch -------------------------------------------------------------------------------


def test_off_by_default_it_only_logs(runtime) -> None:
    """Deploying phase 3 changes nothing live: without [coach_runner] replan the trigger
    logs as in phase 1 and queues nothing."""
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(runtime, {"enabled": True})
    assert replan.enabled(runtime) is False
    now = _now()
    cfg = runner_settings.load(runtime)
    assert replan.due(runtime, cfg, now) is None  # the first check stores the fingerprint
    add_race(runtime.engine, "Hometown 10K", _today(runtime) + timedelta(days=40), "B")
    assert replan.due(runtime, cfg, now) is None
    assert replan.due(runtime, cfg, now + timedelta(hours=1)) is None
    assert [d["queued"] for d in _audit(runtime, replan.ACTION)] == [False]
    assert "pending" not in replan.state(runtime)
    assert not [i for i in schedule.due_runs(runtime, now) if i["job"] == "replan"]


def test_config_checks_the_switch(runtime) -> None:
    validate(replace(runtime.settings, coach_runner={"replan": True, "replans_per_day": 2}))
    with pytest.raises(ConfigError, match="replan must be true or false"):
        validate(replace(runtime.settings, coach_runner={"replan": "yes"}))
    with pytest.raises(ConfigError, match="replans_per_day"):
        validate(replace(runtime.settings, coach_runner={"replans_per_day": 1.5}))


# --- queueing ---------------------------------------------------------------------------------


def test_several_edits_in_a_few_minutes_give_one_replan(rt) -> None:
    now = _now()
    cfg = runner_settings.load(rt)
    assert replan.due(rt, cfg, now) is None
    first = add_race(rt.engine, "Hometown 10K", _today(rt) + timedelta(days=40), "B")
    assert replan.due(rt, cfg, now) is None  # waits for a quiet moment
    second = add_race(rt.engine, "Hometown half", _today(rt) + timedelta(days=50), "C")
    # An event that is no race never rebuilds the plan (#424): not in the replan.
    add_race(rt.engine, "Run group camp", _today(rt) + timedelta(days=45), None, kind="camp")
    assert replan.due(rt, cfg, now + timedelta(minutes=2)) is None
    item = replan.due(rt, cfg, now + timedelta(minutes=8))
    assert item is not None and item["job"] == "replan" and item["trigger"] == "replan"
    assert item["payload"]["changes"] == {"races": {"added": sorted([first, second])}}
    # Asked twice in one tick (the scheduler's probe and its queue step): the same run.
    assert replan.due(rt, cfg, now + timedelta(minutes=8)) == item
    queued = schedule.enqueue_due(rt, now + timedelta(minutes=8))
    assert len(queued) >= 1
    assert [d["run_key"] for d in _audit(rt, replan.QUEUED)] == [item["run_key"]]
    # Never two at once: a new change waits while the replan is queued.
    add_race(rt.engine, "Hometown 5K", _today(rt) + timedelta(days=60), "C")
    assert replan.due(rt, cfg, now + timedelta(minutes=20)) is None
    assert replan.busy(rt)


def test_the_daily_limit_and_the_task_switch(rt) -> None:
    now = _now()
    rt.settings.coach_runner["replans_per_day"] = 0
    cfg = runner_settings.load(rt)
    replan.due(rt, cfg, now)
    add_race(rt.engine, "Hometown 10K", _today(rt) + timedelta(days=40), "B")
    assert replan.due(rt, cfg, now) is None  # found now: waits for a quiet moment
    assert replan.due(rt, cfg, now + timedelta(minutes=10)) is None  # limit 0: waits
    rt.settings.coach_runner["replans_per_day"] = 4
    runner_settings.save(rt, {"tasks": {"replan": {"on": False}}})
    assert replan.due(rt, runner_settings.load(rt), now + timedelta(minutes=10)) is None
    runner_settings.save(rt, {"tasks": {"replan": {"on": True}}})
    assert replan.due(rt, runner_settings.load(rt), now + timedelta(minutes=10)) is not None


def test_a_comment_on_a_revision_queues_a_replan_and_its_answer_does_not(rt) -> None:
    _season(rt)
    now = _now()
    cfg = runner_settings.load(rt)
    replan.due(rt, cfg, now)
    ident = plan_revision.latest(rt.engine, 1)[0]["id"]
    comment = plan_revision.add_comment(rt.engine, ident, "Liever op zondag lang.", author="user")
    assert replan.due(rt, cfg, now) is None  # found now: waits for a quiet moment
    item = replan.due(rt, cfg, now + timedelta(minutes=10))
    assert item is not None
    assert item["payload"]["changes"] == {"comments": {"new": [comment["id"]]}}
    # The AI coach's own comments never start one.
    plan_revision.add_comment(rt.engine, ident, "Gezien.", author=runner.RUNNER_AUTHOR)
    assert replan.check(rt, now + timedelta(minutes=11)) is None


# --- the cause and the first affected week ------------------------------------------------


def test_the_cause_names_the_race_and_its_priority_in_the_athletes_language(rt) -> None:
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    ident = add_race(rt.engine, "Hometown 10K", _today(rt) + timedelta(days=40), "B")
    cause = replan.cause_of(rt, {"races": {"added": [ident]}, "injury": {"started": ["x@1"]}})
    assert cause["kind"] == "race" and cause["kinds"] == ["race", "injury"]
    assert cause["text"] == "Wedstrijd toegevoegd: Hometown 10K (B); Blessure begonnen"
    prefs.save(rt.settings.data_dir, {"language": "en"})
    event = add_race(
        rt.engine, "Run group camp", _today(rt) + timedelta(days=30), None, kind="camp"
    )
    assert replan.cause_of(rt, {"races": {"changed": [event]}})["text"] == (
        "Event changed: Run group camp"
    )


def test_the_first_affected_week(rt) -> None:
    _, goal = _season(rt)
    today = _today(rt)
    start = _next_monday(today)
    b_day = start + timedelta(weeks=8, days=6)
    b_race = add_race(rt.engine, "Hometown 10K", b_day, "B")
    add_race(rt.engine, "Hometown Marathon", goal, "A")
    # A race added or moved is the AI coach's, not the generator's (#424 part 2).
    found = {"races": {"added": [b_race]}}
    assert replan.first_affected(rt, found, {}, today) is None
    a_race = add_race(rt.engine, "Hometown Half", start + timedelta(weeks=5, days=6), "A")
    assert replan.first_affected(rt, {"races": {"added": [a_race]}}, {}, today) is None
    # A settings change moves the whole season; an injury is not the builder's.
    assert replan.first_affected(rt, {"settings": {"changed": ["hours_max"]}}, {}, today) == start
    assert replan.first_affected(rt, {"injury": {"started": ["x"]}}, {}, today) is None


# --- the run ----------------------------------------------------------------------------------


def _tune_first_session(rt, answer_to: int | None = None):
    """A model step that changes the first session the revision added, and answers."""

    def step(request):
        found = plan_revision.latest(rt.engine, 1)[0]
        monday = date.fromisoformat(min(w["monday"] for w in found["weeks"]))
        session = next(
            s
            for s in plan_model.view(rt.engine, monday, monday + timedelta(days=6))["sessions"]
            if s.get("status") == "planned" and "Duurloop" not in (s.get("name") or "")
        )
        arguments: dict[str, Any] = {
            "reason": "Rustige duurloop in de week van de 10K.",
            "sessions": [
                {
                    "session_id": session["session_id"],
                    "date": session["date"],
                    "template_id": "run_easy",
                }
            ],
        }
        if answer_to:
            arguments["answers"] = [{"comment_id": answer_to, "answer": "Verwerkt in week 9."}]
        step.session = session["session_id"]
        return tool_use("vibesynergy_revision_tune", arguments)

    return step


def test_a_replan_run_rebuilds_tunes_in_the_same_revision_and_answers(rt) -> None:
    _, _ = _season(rt)
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    today = _today(rt)
    built = plan_revision.latest(rt.engine, 1)[0]["id"]
    comment = plan_revision.add_comment(rt.engine, built, "Graag rustiger.", author="user")
    # A builder settings change rebuilds; a race no longer does (#424 part 2).
    prefs.save(
        rt.settings.data_dir,
        {"plan_builder": {**plan_builder.chosen_settings(rt.settings.data_dir), "hours_max": 9}},
    )
    payload = {"changes": {"settings": {"changed": ["hours_max"]}}}
    tune = _tune_first_session(rt, answer_to=comment["id"])
    model = FakeModel(tune, done("Klaar."))
    result = runner.run(
        rt, "replan", "replan-test", today, trigger="replan", payload=payload, client=model
    )
    assert result.status == "done", result.error
    revisions = plan_revision.latest(rt.engine, 5)
    assert len(revisions) == 2  # the build, and this run's one revision
    mine = plan_revision.get(rt.engine, revisions[0]["id"])
    assert mine["cause"]["kind"] == "settings"
    reason = mine["reason"]
    # From the first affected week on: next Monday for a settings change.
    assert min(w["monday"] for w in mine["weeks"]) >= _next_monday(today).isoformat()
    # The AI coach's change is inside the same revision, with its reason.
    assert len(mine["tuning"]) == 1 and mine["tuning"][0]["reason"].startswith("Rustige")
    tuned = next(i for i in mine["changes"]["sessions"] if i["id"] == tune.session)
    with rt.engine.connect() as conn:
        row = conn.execute(select(plan_session).where(plan_session.c.id == tune.session)).first()
        feed = conn.execute(
            select(coach_decision_log.c.text, coach_decision_log.c.meta).where(
                coach_decision_log.c.entry_type == "plan_change",
                coach_decision_log.c.plan_version_id == str(mine["version"]),
            )
        ).one()
    assert row is not None and row.name == tuned["after"]["name"]
    assert feed.text.startswith(reason)
    assert "AI-coach: Rustige duurloop" in feed.text
    assert feed.meta["plan"]["tuning"][0]["version"] > mine["version"]
    # The comment was read by this run and answered.
    answered = plan_revision.get(rt.engine, built)["comments"][0]
    assert answered["answer"] == "Verwerkt in week 9." and answered["read_at"]
    assert answered["read_run_id"] == result.run_id
    assert plan_revision.open_comments(rt.engine) == []
    # The run saw its revision, its cause and the comment before its first turn.
    first = model.requests[0]["messages"][0]["content"]
    assert f"Aanleiding: {reason}." in first
    assert f"herziening #{mine['id']}" in first and "Graag rustiger." in first
    system = "".join(b["text"] for b in model.requests[0]["system"])
    assert "vibesynergy_revision_tune" in system
    # One undo reverts the whole revision, the fine-tuning included.
    plan_revision.revert(rt.engine, mine["id"], author="portal", today=today)
    with rt.engine.connect() as conn:
        name = conn.execute(
            select(plan_session.c.name).where(plan_session.c.id == tune.session)
        ).scalar()
    assert name == tuned["before"]["name"]


def test_nothing_changed_means_no_model_call(rt) -> None:
    _season(rt)
    today = _today(rt)
    # The builder runs for a settings change that leaves the plan as it is.
    payload = {"changes": {"settings": {"changed": ["hours_max"]}}}
    model = FakeModel()  # any call would fail: the script is empty
    result = runner.run(
        rt, "replan", "replan-quiet", today, trigger="replan", payload=payload, client=model
    )
    assert result.status == "done" and result.stop == "no_change"
    assert model.requests == []


COMPLAINT = {"changes": {"injury": {"started": ["inj_x@2026-12-01"]}}}


def _planned(rt) -> list[dict[str, Any]]:
    today = _today(rt)
    view = plan_model.view(rt.engine, today + timedelta(days=2), today + timedelta(days=20))
    return [s for s in view["sessions"] if s.get("status") == "planned"]


def _complaint_run(rt, key: str, *calls: dict[str, Any]) -> tuple[Any, FakeModel]:
    model = FakeModel(*(tool_use("vibesynergy_revision_tune", c) for c in calls), done())
    today = _today(rt)
    result = runner.run(rt, "replan", key, today, trigger="replan", payload=COMPLAINT, client=model)
    assert result.status == "done", result.error
    return result, model


def _drop(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "reason": "Lichter, als je dat wilt.",
        "sessions": [{"session_id": session["session_id"], "remove": True}],
    }


def test_a_complaint_gives_one_proposal_and_the_athlete_decides(rt) -> None:
    _season(rt)
    first, second = _planned(rt)[:2]
    revision = plan_revision.latest(rt.engine, 1)
    # A second call takes the place of the first: one proposal waits.
    _, model = _complaint_run(rt, "replan-injury", _drop(first), _drop(second))
    assert "verandert niets aan het plan" in str(model.requests[0])
    assert plan_revision.latest(rt.engine, 1) == revision
    assert {first["session_id"], second["session_id"]} <= {s["session_id"] for s in _planned(rt)}
    waiting = plan_proposals.pending(rt.engine)
    assert [p["tool"] for p in waiting] == [plan_proposals.ADJUST_TOOL]
    assert [i["what"] for i in waiting[0]["summary"]["items"]] == ["removed"]
    # A new run about a complaint replaces it too.
    _complaint_run(rt, "replan-injury-2", _drop(second))
    waiting = plan_proposals.pending(rt.engine)
    assert len(waiting) == 1
    plan_proposals.approve(rt, waiting[0]["id"])
    newest = plan_revision.latest(rt.engine, 1)[0]
    assert newest["cause"]["kind"] == "injury" and newest["counts"]["sessions"] == 1
    left = {s["session_id"] for s in _planned(rt)}
    assert first["session_id"] in left and second["session_id"] not in left


def test_a_complaint_that_needs_nothing_leaves_everything_as_it_is(rt) -> None:
    _season(rt)
    revision = plan_revision.latest(rt.engine, 1)
    _complaint_run(rt, "replan-injury")
    assert plan_revision.latest(rt.engine, 1) == revision
    assert plan_proposals.pending(rt.engine) == []


def test_a_proposal_for_a_week_that_changed_since_is_refused(rt) -> None:
    _season(rt)
    session = _planned(rt)[0]
    _complaint_run(rt, "replan-injury", _drop(session))
    waiting = plan_proposals.pending(rt.engine)[0]
    plan_model.set_session(
        rt.engine,
        session_id=session["session_id"],
        day=session["date"]
        if isinstance(session["date"], date)
        else date.fromisoformat(session["date"]),
        name="Duurloop Z2 40'",
        sport="Run",
        description="- 40m Z2 HR",
        reason="mijn keuze",
        author="portal",
    )
    with pytest.raises(ValueError, match="plan changed"):
        plan_proposals.approve(rt, waiting["id"])
    assert session["session_id"] in {s["session_id"] for s in _planned(rt)}


def test_what_the_athlete_chose_runs_apart_from_what_is_only_weighed() -> None:
    found = {
        "settings": {"changed": ["hours_max"]},
        "injury": {"started": ["inj_x@2026-12-01"]},
        "triggers": {"fired": ["new_threshold:bike.ftp=262", "low_readiness:2026-12-01"]},
    }
    own, weighed = replan.split(found)
    assert own == {
        "settings": found["settings"],
        "triggers": {"fired": ["new_threshold:bike.ftp=262"]},
    }
    assert weighed == {
        "injury": found["injury"],
        "triggers": {"fired": ["low_readiness:2026-12-01"]},
    }
    assert replan.proposes(weighed) and not replan.proposes(own) and not replan.proposes(found)
    # A limit is the athlete's own signal: the plan follows it at once.
    assert not replan.proposes({"limits": {"started": ["lim_1"]}})


def test_the_replan_run_writes_the_plan_only_through_its_revision(rt) -> None:
    check = replan_guard()
    assert "vibesynergy_revision_tune" in (check("vibesynergy_plan_session_set", {}) or "")
    assert check("vibesynergy_coach_write", {}) is not None
    assert check("vibesynergy_revision_tune", {}) is None
    assert check("vibesynergy_kb_propose_change", {}) is None
    assert check("vibesynergy_plan_model", {}) is None
    # Outside a replan run the tool is refused, over MCP too.
    text, is_error = ToolBox(rt, COACH_SCOPES).call(
        "vibesynergy_revision_tune", {"reason": "x", "sessions": []}
    )
    assert is_error and "only in the AI coach's replan run" in text


# --- settings that do not fit, and the notice ------------------------------------------------


def test_a_setting_that_did_not_fit_is_named_in_the_entry_and_the_notice(rt) -> None:
    today = _today(rt)
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=today,
        end=today + timedelta(days=60),
        reason="new",
        author="athlete",
    )
    race = _next_monday(today) + timedelta(weeks=1, days=6)
    prefs.save(
        rt.settings.data_dir,
        {
            "language": "nl",
            "plan_builder": {
                "goal": {"new": {"name": "Hometown 10K", "date": race.isoformat()}},
                "sport": "run",
                "distance": "10k",
                "type": "road",
                "hours_min": 4,
                "hours_max": 6,
                "rhythm": "3:1",
                "taper_weeks": 4,
            },
        },
    )
    out = plan_builder.apply(
        rt.engine,
        rt.settings.data_dir,
        today,
        reason="Planinstellingen gewijzigd",
        author=runner.RUNNER_AUTHOR,
        cause={"kind": "settings"},
        horizon_end=today + timedelta(days=8),
    )
    flag = next(f for f in out["flags"] if f["kind"] == "setting")
    assert "Je gekozen afbouw van 4 weken paste niet vóór Hometown 10K" in flag["text"]
    with rt.engine.connect() as conn:
        text = conn.execute(
            select(coach_decision_log.c.text).where(
                coach_decision_log.c.entry_type == "plan_change"
            )
        ).scalar()
    assert flag["text"] in text
    notice = alerts.plan_revision_text(
        plan_revision.get(rt.engine, out["revision"]), i18n.translator("nl")
    )
    assert notice.startswith("Schema herzien: Planinstellingen gewijzigd")
    assert "Je gekozen afbouw van 4 weken paste niet vóór Hometown 10K" in notice


def test_the_ai_coachs_revision_notice_waits_for_the_contact_window(rt, monkeypatch) -> None:
    _season(rt)
    since = _now() - timedelta(minutes=5)
    today = _today(rt)
    session = next(
        s
        for s in plan_model.view(rt.engine, today + timedelta(days=2), today + timedelta(days=20))[
            "sessions"
        ]
        if s.get("status") == "planned"
    )
    plan_revision.apply(
        rt.engine,
        reason="Blessure begonnen",
        author=runner.RUNNER_AUTHOR,
        cause={"kind": "injury"},
        today=today,
        horizon_end=today + timedelta(days=8),
        sessions=[{"id": session["session_id"], "remove": True}],
    )
    from vibesynergy.coach_runner import contact

    monkeypatch.setattr(contact, "coach_since", lambda rt, since, now=None: None)
    found = alerts._plan_revisions(rt, since)
    assert [a.text for a in found if "Blessure" in a.text] == []
    monkeypatch.setattr(contact, "coach_since", lambda rt, since, now=None: since)
    found = alerts._plan_revisions(rt, since)
    assert any("Blessure begonnen" in a.text for a in found)
    assert all(a.dedupe == a.key for a in found)


# --- an optional fixed moment that happens after all (#275) -----------------------------------


def test_an_optional_moment_that_happens_queues_a_tune_for_that_week(rt) -> None:
    """Adopting the group training of an optional moment (never planned) queues the replan
    at once, cause ``moment`` with action tune: the builder does not rebuild, the AI coach
    adjusts that one week and its revision names the moment."""
    _season(rt)
    today = _today(rt)
    now = _now()
    cfg = runner_settings.load(rt)
    assert replan.due(rt, cfg, now) is None  # the first check stores the fingerprint
    day = today + timedelta(days=3)
    out = replan.queue_moment(rt, day=day, name="Training geven Run group 60'", now=now)
    assert out["queued"] is True, out
    pending = replan.state(rt)["pending"]
    said = f"{day.isoformat()} Training geven Run group 60'"
    assert pending["changes"] == {"moment": {"happened": [said]}} and pending["now"] is True
    payload = {"changes": pending["changes"]}
    prepared = replan.prepare(rt, {}, payload, today)
    assert prepared["from_day"] is None and prepared["revision"] is None  # no rebuild
    item = prepared["cause"]["items"][0]
    assert (prepared["cause"]["kind"], item["action"], item["date"]) == (
        "moment",
        "tune",
        day.isoformat(),
    )
    assert "Training geven Run group 60'" in item["text"]
    assert not replan.nothing_to_do(prepared)
    lines = replan.start_lines(prepared)
    assert f"Actie tune, alleen voor de week van {day.isoformat()}" in lines
    # The AI coach's change is one revision with the moment as its clear cause.
    session = next(
        s
        for s in plan_model.view(rt.engine, day, day + timedelta(days=6))["sessions"]
        if s.get("status") == "planned"
    )
    args = {
        "reason": "Harde training verplaatst: groepstraining gaat door.",
        "sessions": [{"session_id": session["session_id"], "remove": True}],
    }
    model = FakeModel(tool_use("vibesynergy_revision_tune", args), done())
    result = runner.run(
        rt, "replan", "replan-moment", today, trigger="replan", payload=payload, client=model
    )
    assert result.status == "done", result.error
    newest = plan_revision.latest(rt.engine, 1)[0]
    assert newest["cause"]["kind"] == "moment"
    assert not any(f["kind"] == "no_clear_cause" for f in newest["flags"])


def test_an_optional_moment_with_the_task_off_is_only_logged(runtime) -> None:
    out = replan.queue_moment(runtime, day=date(2026, 12, 8), name="Training geven Run group")
    assert out == {"queued": False, "why": "off"}
    assert [d["kinds"] for d in _audit(runtime, replan.ACTION)] == [["moment"]]
    assert "pending" not in replan.state(runtime)


def test_the_replan_tool_promises_a_notice_only_where_one_goes_out(runtime) -> None:
    """``alerts._plan_revisions`` is silent about a revision the athlete made or asked for."""
    import anyio

    from vibesynergy.mcp import server

    tools = {t.name: t for t in anyio.run(server.build_server(runtime).list_tools)}
    text = " ".join((tools["vibesynergy_plan_replan_apply"].description or "").split())
    assert "a notice and one undo" not in text
    assert "a notice only of a revision they did not make or ask for" in text
