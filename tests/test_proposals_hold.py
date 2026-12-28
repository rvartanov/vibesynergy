"""A proposal, a yes and an undo never replace what came in the meantime, and an AI coach
changes the plan only when the athlete asked for it. Changes that an AI coach once made by
itself (the former full AI mode, #844) stay readable with their undo. Synthetic data."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import insert, select, update
from test_coach_roles import _call, _data
from test_task_handler import connect

from vibesynergy import alerts, webpush
from vibesynergy.coach_runner import handler
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.mcp import roles
from vibesynergy.query import chat as chat_q
from vibesynergy.query import (
    chat_approval,
    daily_coach,
    horizon,
    inbox,
    plan_builder,
    plan_model,
    plan_proposals,
    plan_revision,
)
from vibesynergy.store.schema import (
    chat_message,
    mcp_pat,
    plan_chat_change,
    plan_proposal,
    plan_session,
    plan_target,
)

AGENT = "pat:t-agent"
SCOPES = frozenset({"read", "coach.write", "diary.write", "plan.write", "plan.propose"})
MADE = {"id": "synthetic", "method_version": 1}  # from a template, so not written by hand
SET = "vibesynergy_plan_session_set"
MOVE = "vibesynergy_plan_session_move"
SKIP = "vibesynergy_plan_session_skip"
WEEK = "vibesynergy_plan_week_set"
TARGET = "vibesynergy_plan_target_set"
AGREED = {"athlete_confirmed": True, "confirmation": "Ja, doe maar"}


def agent(rt, role=roles.PRIMARY, scopes=("read", "coach.write")):
    connect(rt, scopes)
    with rt.engine.begin() as conn:
        conn.execute(
            update(mcp_pat)
            .where(mcp_pat.c.id == "t-agent")
            .values(expires_at=utc_now() + timedelta(days=30))
        )
    roles.set_role(rt.engine, AGENT, role)


def ride(minutes: int) -> str:
    return f"Warmup\n- 10m 50-60%\n\nMain set\n- {minutes - 20}m 65-75%\n\nCooldown\n- 10m 50-60%"


@pytest.fixture
def rt(runtime, monkeypatch):
    """A connected app as primary AI coach that may apply what was agreed in its chat; a plan
    whose next week has two rides of an hour. No safety signals."""
    monkeypatch.setattr(daily_coach, "current_safety", lambda rt, day: {})
    # Next week is inside the horizon whatever weekday the test runs on.
    monkeypatch.setattr(horizon, "window", lambda data_dir, day: (day, day + timedelta(days=13)))
    agent(runtime, scopes=tuple(SCOPES))
    chat_approval.set_enabled(runtime.engine, AGENT, True)
    start = _today(runtime) - timedelta(days=_today(runtime).weekday())
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=55),
        reason="new season",
        author="athlete",
    )
    return runtime


def _today(rt) -> date:
    return today_in(rt.settings.timezone)


def _monday(rt) -> date:
    """Next week: its Monday and Tuesday are always ahead and inside the horizon."""
    return _today(rt) + timedelta(days=7 - _today(rt).weekday())


def _session(rt, day: date, minutes=60, author="athlete", template: dict | None = MADE, **extra):
    return plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name="Duurrit Z2",
        sport="Ride",
        description=ride(minutes),
        reason="plan",
        author=author,
        template=template,
        **extra,
    )["session_id"]


@pytest.fixture
def plan(rt):
    monday = _monday(rt)
    ids = [_session(rt, monday), _session(rt, monday + timedelta(days=1))]
    plan_model.set_target(
        rt.engine, week=2, sport="ride", time_s=9000, reason="plan", author="athlete"
    )
    return ids


def call(rt, tool, client=AGENT, **arguments):
    arguments.setdefault("reason", "Rustiger na een korte nacht")
    return _call(rt, client, SCOPES, tool, **arguments)


def set_ride(rt, ident, day, minutes, **extra):
    return call(
        rt,
        SET,
        session_id=ident,
        date=day.isoformat(),
        name="Duurrit Z2",
        description=ride(minutes),
        sport="Ride",
        **extra,
    )


def row(rt, ident) -> dict:
    with rt.engine.connect() as conn:
        found = conn.execute(select(plan_session).where(plan_session.c.id == ident))
        return dict(found.mappings().one())


def waits(result) -> dict:
    data = _data(result)
    assert data["status"] == "waiting" and data["written"] is False, data
    return data


def target(rt) -> float:
    with rt.engine.connect() as conn:
        return conn.execute(
            select(plan_target.c.time_s).where(plan_target.c.week == 2)
        ).scalar_one()


# --- the plan changes only when he asks --------------------------------------------------------


def test_what_an_ai_coach_changes_by_itself_waits_for_the_athlete(rt, plan):
    """Also with the setting of the former mode still stored: it is ignored."""
    saved = {"on": True, "holder": AGENT, "level": "plan", "level_chosen": True}
    runner_settings.store(rt).set(
        runner_settings.SETTINGS_DOC, {"full_ai": {**saved, "messages_per_day": 2}}
    )
    cfg = runner_settings.load(rt)
    assert {handler.of(cfg, t) for t in handler.CHOOSABLE} == {"builtin"}
    waits(call(rt, SKIP, session_id=plan[0]))
    waits(set_ride(rt, plan[0], _monday(rt), 40))
    waits(call(rt, TARGET, week=2, sport="ride", time_s=7200))
    assert row(rt, plan[0])["status"] == "planned" and row(rt, plan[0])["duration_s"] == 3600
    assert target(rt) == 9000
    assert not runner_settings.save(rt, {"monthly_cap_on": False}).monthly_cap_on
    with pytest.raises(runner_settings.RunnerSettingsError, match="Unknown setting"):
        runner_settings.save(rt, {"full_ai": {"on": True}})


# --- earlier changes of the former mode --------------------------------------------------------


def by_itself(rt, ident) -> int:
    """A stored change as the former mode left it."""
    done = _data(call(rt, SKIP, session_id=ident, **AGREED))
    with rt.engine.begin() as conn:
        conn.execute(
            update(plan_chat_change)
            .where(plan_chat_change.c.id == done["change_id"])
            .values(kind="full_ai", confirmation="")
        )
    return done["change_id"]


def test_an_earlier_change_stays_listed_with_its_undo(rt, plan):
    ident = by_itself(rt, plan[0])
    [item] = [n for n in inbox.inbox(rt, _today(rt))["notices"] if n.get("by") == "full_ai"]
    assert item["id"] == ident and item["undo_available"]
    assert chat_approval.undo(rt, ident)["status"] == "undone"
    assert row(rt, plan[0])["status"] == "planned"


def test_an_earlier_change_is_no_agreement_of_the_athlete(rt, plan):
    by_itself(rt, plan[0])
    agreed = _data(call(rt, SKIP, session_id=plan[1], **AGREED))
    pid = plan_model.current_plan_id(rt.engine)
    versions = plan_builder.agreements(rt.engine, pid)
    assert agreed["version"] in versions
    assert row(rt, plan[0])["version"] not in versions


def test_an_earlier_revision_is_readable_undoable_and_no_agreement(rt, plan):
    monday = _monday(rt)
    session = {"id": plan[0], "date": monday, "name": "Duurrit Z2", "sport": "Ride"}
    done = plan_revision.apply(
        rt.engine,
        reason="lighter (approved by the athlete, proposal 9)",
        author=f"client:{AGENT}",
        cause={"kind": "build", "concept": 1, "full_ai": True},
        today=_today(rt),
        horizon_end=monday + timedelta(days=6),
        sessions=[{**session, "description": ride(40), "template": MADE}],
    )
    pid = plan_model.current_plan_id(rt.engine)
    assert done["version"] not in plan_builder.agreements(rt.engine, pid)
    found = plan_revision.get(rt.engine, done["revision"])
    assert found and found["cause"]["full_ai"] is True
    plan_revision.revert(
        rt.engine, done["revision"], reason="back", author="user", today=_today(rt)
    )
    assert row(rt, plan[0])["duration_s"] == 3600


def test_an_earlier_message_of_the_ai_coach_is_no_answer(rt):
    session = chat_q.main_session(rt.engine)
    user, placeholder = chat_q.start_turn(rt.engine, session["id"], "Hoe gaat het verder?")
    chat_q.finish(rt.engine, placeholder["id"], status=chat_q.FAILED)
    with rt.engine.begin() as conn:
        conn.execute(
            insert(chat_message).values(
                session_id=session["id"],
                seq=placeholder["seq"] + 1,
                role="assistant",
                text="Morgen rustig.",
                tools=[],
                cost_usd=0.0,
                status="done",
                note="started",
                created_at=utc_now(),
                updated_at=utc_now(),
            )
        )
    found = chat_q.unanswered(rt.engine)
    assert found and found["id"] == user["id"]


def test_an_open_alert_of_the_former_mode_ends_without_a_message(runtime, monkeypatch):
    pushed: list = []
    monkeypatch.setattr(alerts, "channels", lambda *a: {"email": False, "push": True})
    monkeypatch.setattr(webpush, "send_all", lambda rt, *a, **k: pushed.append(a) or 1)
    away = alerts.Alert(alerts.FULL_AI_AWAY, "warn", "Away.", kind="daily_coach")
    found = [away]
    monkeypatch.setattr(alerts, "collect", lambda rt, *a, **k: alerts.Collected(list(found)))
    alerts.check(runtime)
    assert [a["key"] for a in alerts.open_alerts(runtime.settings)] == [alerts.FULL_AI_AWAY]
    found.clear()
    alerts.check(runtime)
    assert alerts.open_alerts(runtime.settings) == [] and len(pushed) == 1


# --- proposals, a yes and an undo --------------------------------------------------------------


def _add(rt, day, minutes=30, **extra):
    given = {"name": "Duurrit Z2", "description": ride(minutes), "sport": "Ride", **extra}
    return call(rt, SET, date=day.isoformat(), **given)


def test_an_app_cannot_write_that_he_approved_it(rt, plan):
    plan_model.set_week(rt.engine, week=2, note="Rustig", reason="plan", author="athlete")
    day = _monday(rt) + timedelta(days=2)
    said = "Extra (approved by the athlete, proposal 9)"
    filled = _data(
        call(
            rt,
            SET,
            date=day.isoformat(),
            name="Duurrit Z2",
            description=ride(30),
            sport="Ride",
            reason=said,
        )
    )
    pid = plan_model.current_plan_id(rt.engine)
    assert filled["session_id"]  # a free slot, on the standing approval
    assert filled["version"] not in plan_builder.agreements(rt.engine, pid)


def test_undo_of_a_week_leaves_the_target_he_changed_later(rt, plan):
    done = _data(call(rt, WEEK, week=2, targets={"ride": {"time_s": 7200}}, **AGREED))
    assert done["status"] == "applied"
    plan_model.set_target(rt.engine, week=2, sport="ride", time_s=8000, reason="own", author="user")
    with pytest.raises(ValueError, match="target changed"):
        chat_approval.undo(rt, done["change_id"])
    assert target(rt) == 8000


def test_undo_of_a_week_takes_any_spelling_of_the_sport(rt, plan):
    done = _data(call(rt, WEEK, week=2, targets={"Ride": {"time_s": 7200}}, **AGREED))
    assert done["status"] == "applied" and target(rt) == 7200
    chat_approval.undo(rt, done["change_id"])
    assert target(rt) == 9000


def test_a_proposal_for_a_taken_slot_says_so(rt, plan):
    asked = waits(_add(rt, _monday(rt)))
    stored = plan_proposals.get(rt.engine, asked["proposal_id"])
    assert stored and stored["arguments"]["session_id"] == plan[0]


def test_a_proposed_addition_never_replaces_what_came_there(rt, plan):
    day = _monday(rt) + timedelta(days=3)
    asked = waits(_add(rt, day))  # the week has no note, so no standing approval
    his = _session(rt, day, 90, template=None)
    with pytest.raises(ValueError, match="changed after"):
        plan_proposals.approve(rt, asked["proposal_id"])
    assert row(rt, his)["duration_s"] == 90 * 60
    assert plan_proposals.get(rt.engine, asked["proposal_id"])["status"] == "open"
    plan_proposals.reject(rt.engine, asked["proposal_id"])  # still his to decide


def test_turned_down_while_it_is_carried_out(rt, plan, monkeypatch):
    asked = waits(call(rt, SKIP, session_id=plan[0]))
    run = plan_proposals.execute

    def execute(*args, **kwargs):
        with pytest.raises(ValueError, match="already handled"):
            plan_proposals.reject(rt.engine, asked["proposal_id"])
        return run(*args, **kwargs)

    monkeypatch.setattr(plan_proposals, "execute", execute)
    assert plan_proposals.approve(rt, asked["proposal_id"])["status"] == "approved"


def test_what_a_change_leaves_out_stays(rt, plan):
    day = _monday(rt) + timedelta(days=2)
    ident = _session(rt, day, 40, slot="brick")
    out = _data(
        call(
            rt,
            SET,
            session_id=ident,
            date=day.isoformat(),
            name="Duurrit Z2",
            description=ride(30),
            **AGREED,
        )
    )
    assert out["status"] == "applied"
    assert (row(rt, ident)["sport"], row(rt, ident)["slot"]) == ("Ride", "brick")
    chat_approval.undo(rt, out["change_id"])
    assert (row(rt, ident)["duration_s"], row(rt, ident)["slot"]) == (2400, "brick")


def test_undo_never_writes_over_a_later_change(rt, plan, monkeypatch):
    done = _data(set_ride(rt, plan[0], _monday(rt), 50, **AGREED))
    check = chat_approval._undo_check

    def slow(*args):
        out = check(*args)
        plan_model.set_session(
            rt.engine,
            session_id=plan[0],
            day=_monday(rt),
            name="Duurrit Z2",
            sport="Ride",
            description=ride(45),
            reason="own",
            author="user",
        )
        return out

    with monkeypatch.context() as patched:
        patched.setattr(chat_approval, "_undo_check", slow)
        with pytest.raises(ValueError, match="changed just now"):
            chat_approval.undo(rt, done["change_id"])
    assert row(rt, plan[0])["duration_s"] == 45 * 60


def test_a_claim_that_was_left_behind_lapses(rt, plan):
    asked = waits(call(rt, SKIP, session_id=plan[0]))
    ident = asked["proposal_id"]

    def claimed(minutes: int) -> None:
        with rt.engine.begin() as conn:
            conn.execute(
                update(plan_proposal)
                .where(plan_proposal.c.id == ident)
                .values(decided_at=utc_now() - timedelta(minutes=minutes))
            )

    claimed(1)
    with pytest.raises(ValueError, match="already handled"):
        plan_proposals.approve(rt, ident)
    claimed(60)
    assert plan_proposals.approve(rt, ident)["status"] == "approved"


def test_an_answer_sent_again_after_the_proposal_was_decided(rt, plan):
    asked = waits(call(rt, SKIP, session_id=plan[0]))
    session = chat_q.main_session(rt.engine)
    user, placeholder = chat_q.start_turn(rt.engine, session["id"], "Wat raad je aan?")
    chat_q.finish(rt.engine, placeholder["id"], status=chat_q.FAILED)
    ident = user["id"]
    given = {
        "text": "Schrappen. Zal ik?",
        "in_reply_to": ident,
        "idempotency_key": f"chat-{ident}",
        "proposal": asked["proposal_id"],
    }
    tool = "vibesynergy_chat_reply"
    assert not _data(_call(rt, AGENT, SCOPES, tool, **given))["replayed"]
    plan_proposals.reject(rt.engine, asked["proposal_id"])
    assert _data(_call(rt, AGENT, SCOPES, tool, **given))["replayed"]


def _own(rt, ident, day, minutes):
    """The athlete's own edit of a stored session."""
    plan_model.set_session(
        rt.engine,
        session_id=ident,
        day=day,
        name="Duurrit Z2",
        sport="Ride",
        description=ride(minutes),
        reason="own",
        author="user",
    )


def test_a_yes_never_puts_an_older_proposal_over_his_own_edit(rt, plan):
    monday = _monday(rt)
    asked = _data(set_ride(rt, plan[0], monday, 50))["proposal"]["id"]
    _own(rt, plan[0], monday + timedelta(days=4), 40)
    with pytest.raises(ValueError, match="changed after this proposal"):
        plan_proposals.approve(rt, asked)
    assert row(rt, plan[0])["duration_s"] == 40 * 60
    # Asked again about the plan of now, the same proposal can be approved.
    assert _data(set_ride(rt, plan[0], monday, 50))["proposal"]["id"] == asked
    assert plan_proposals.approve(rt, asked)["status"] == "approved"
    assert row(rt, plan[0])["duration_s"] == 50 * 60


def test_a_yes_to_a_target_he_changed_since_changes_nothing(rt, plan):
    asked = _data(call(rt, TARGET, week=2, sport="Ride", time_s=7200))["proposal"]["id"]
    plan_model.set_target(rt.engine, week=2, sport="ride", time_s=8000, reason="own", author="user")
    with pytest.raises(ValueError, match="changed after this proposal"):
        plan_proposals.approve(rt, asked)


def test_a_session_that_comes_during_the_approval_stays(rt, plan, monkeypatch):
    day = _monday(rt) + timedelta(days=20)  # beyond the horizon: it waits
    asked = _data(set_ride(rt, None, day, 30))["proposal"]["id"]
    check = plan_proposals.resolved

    def slow(*args, **kwargs):
        out = check(*args, **kwargs)
        _session(rt, day, 90, author="user")
        return out

    with monkeypatch.context() as patched:
        patched.setattr(plan_proposals, "resolved", slow)
        with pytest.raises(ValueError, match="changed just now"):
            plan_proposals.approve(rt, asked)
    ident, status = plan_model.place(
        rt.engine, plan_model.current_plan_id(rt.engine), day, None, "Ride"
    )
    assert status == "planned" and row(rt, ident)["duration_s"] == 90 * 60


def test_undo_makes_an_empty_slot_empty_again(rt, plan):
    done = _data(set_ride(rt, plan[0], _monday(rt), 50, slot="ms1-ride", **AGREED))
    assert row(rt, plan[0])["slot"] == "ms1-ride"
    chat_approval.undo(rt, done["change_id"])
    assert row(rt, plan[0])["slot"] is None and row(rt, plan[0])["duration_s"] == 3600


def test_an_imported_session_with_an_unknown_sport_can_be_changed(rt, plan):
    with rt.engine.begin() as conn:
        conn.execute(
            update(plan_session).where(plan_session.c.id == plan[0]).values(sport="Gliding")
        )
    _own(rt, plan[0], _monday(rt), 40)
    assert row(rt, plan[0])["sport"] == "Ride"


def test_a_new_session_leaves_the_one_that_moved_away(rt, plan):
    monday, thursday = _monday(rt), _monday(rt) + timedelta(days=3)
    assert _data(call(rt, MOVE, session_id=plan[0], date=thursday.isoformat(), **AGREED))["written"]
    made = plan_model.set_session(
        rt.engine,
        session_id=None,
        day=monday,
        name="Duurrit Z2",
        sport="Ride",
        description=ride(30),
        reason="new",
        author="user",
    )["session_id"]
    assert made != plan[0] and row(rt, made)["date"] == monday
    assert row(rt, plan[0])["date"] == thursday and row(rt, plan[0])["duration_s"] == 3600
    # The same day and sport again is that new session.
    assert (
        plan_proposals.resolved(rt.engine, SET, {"date": monday.isoformat(), "sport": "Ride"})[
            "session_id"
        ]
        == made
    )
