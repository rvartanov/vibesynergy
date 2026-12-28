"""Full AI mode (#844), step 4: what the AI coach may change in the plan by itself, what
stays with the athlete at every level, and undo. All data is synthetic."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import func, insert, select, update
from test_coach_roles import _call, _data, _text
from test_coach_runner import enable
from test_full_ai import AGENT, agent, save

from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.mcp import roles
from vibesynergy.mcp import scopes as mcp_scopes
from vibesynergy.portal import prefs
from vibesynergy.query import (
    chat_approval,
    daily_coach,
    full_ai_changes,
    horizon,
    inbox,
    journal,
    limits,
    plan_builder,
    plan_model,
    plan_proposals,
    plan_revision,
    race_events,
)
from vibesynergy.store.schema import (
    chat_message,
    coach_decision_log,
    injury,
    plan_chat_change,
    plan_proposal,
    plan_session,
    plan_target,
    plan_version,
    plan_week,
)

SCOPES = frozenset(
    {"read", "coach.write", "diary.write", "plan.write", "plan.propose", "media.write"}
)
EVERY = frozenset(mcp_scopes.SCOPES)
REPORT = {"search_id": "x", "kind": "bug", "title": "Made up", "description": "Nothing shows."}
PUBLISH = {"id": "strava:1234567", "destination": "strava", "preview_version": "v1"}
MADE = {"id": "synthetic", "method_version": 1}  # from a template, so not written by hand
LEVELS = ("ask", "days", "plan")
SET = "vibesynergy_plan_session_set"
MOVE = "vibesynergy_plan_session_move"
SKIP = "vibesynergy_plan_session_skip"
WEEK = "vibesynergy_plan_week_set"
TARGET = "vibesynergy_plan_target_set"


def ride(minutes: int) -> str:
    return f"Warmup\n- 10m 50-60%\n\nMain set\n- {minutes - 20}m 65-75%\n\nCooldown\n- 10m 50-60%"


@pytest.fixture
def rt(runtime, monkeypatch):
    """The mode on for a connected app; a plan whose next week has two rides of an hour and
    a target of two and a half hours. No rest days, no safety signals."""
    monkeypatch.setattr(daily_coach, "current_safety", lambda rt, day: {})
    # Next week is inside the horizon whatever weekday the test runs on.
    monkeypatch.setattr(horizon, "window", lambda data_dir, day: (day, day + timedelta(days=13)))
    agent(runtime, scopes=tuple(SCOPES))
    save(runtime, on=True, level="plan")
    prefs.save(runtime.settings.data_dir, {"plan_builder": {"hours_max": 6}})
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


def held(rt, result, *codes) -> dict:
    data = _data(result)
    assert data["status"] == "waiting" and data["written"] is False, data
    assert set(codes) <= set(data.get("held_because") or []), data
    return data


def athlete_wrote(rt, text: str, *, role="user", at=None) -> str:
    from vibesynergy.query import chat

    session = chat.main_session(rt.engine)
    with rt.engine.begin() as conn:
        last = conn.execute(select(func.max(chat_message.c.seq))).scalar() or 0
        ident = conn.execute(
            insert(chat_message)
            .values(
                session_id=session["id"],
                seq=last + 1,
                role=role,
                text=text,
                tools=[],
                cost_usd=0.0,
                status="done",
                created_at=at or utc_now(),
                updated_at=at or utc_now(),
            )
            .returning(chat_message.c.id)
        ).scalar_one()
    return f"chat:{ident}"


# --- what applies at once --------------------------------------------------------------------


@pytest.mark.parametrize("level", ["days", "plan"])
def test_a_session_in_the_coming_days_changes_at_once_with_undo(rt, plan, level):
    save(rt, level=level)
    day = _monday(rt) + timedelta(days=1)
    done = _data(call(rt, MOVE, session_id=plan[0], date=day.isoformat()))
    assert done["status"] == "applied" and row(rt, plan[0])["date"] == day
    with rt.engine.connect() as conn:
        change = conn.execute(select(plan_chat_change)).mappings().one()
        meta = conn.execute(
            select(coach_decision_log.c.meta).order_by(coach_decision_log.c.id.desc()).limit(1)
        ).scalar_one()
        reason = conn.execute(
            select(plan_version.c.reason).order_by(plan_version.c.n.desc())
        ).scalar()
    assert change["kind"] == "full_ai" and change["confirmation"] == ""
    assert "chat" not in meta and meta["full_ai"]["change_id"] == done["change_id"]
    assert "agreed" not in reason and "in full AI mode" in reason
    notices = [n for n in inbox.inbox(rt, _today(rt))["notices"] if n["kind"] == "plan_chat_change"]
    assert [n["by"] for n in notices] == ["full_ai"] and notices[0]["undo_available"]
    chat_approval.undo(rt, done["change_id"])
    assert row(rt, plan[0])["date"] == _monday(rt)


def test_a_complaint_leaves_the_plan_to_the_athlete(rt, plan):
    """Logged is not agreed: what the AI coach would change for it waits for his yes."""
    from vibesynergy.query import journal

    journal.log_injury(rt.engine, today=_today(rt), body_part="calf", side="left", pain=3)
    held(rt, call(rt, SKIP, session_id=plan[1]), "complaint")
    held(rt, set_ride(rt, plan[0], _monday(rt), 40), "complaint")
    assert row(rt, plan[1])["status"] == "planned"


def test_easing_and_skipping_apply_at_once(rt, plan):
    assert _data(set_ride(rt, plan[0], _monday(rt), 40))["status"] == "applied"
    assert row(rt, plan[0])["duration_s"] == 2400
    done = _data(call(rt, SKIP, session_id=plan[1]))
    assert done["status"] == "applied" and row(rt, plan[1])["status"] != "planned"
    chat_approval.undo(rt, done["change_id"])
    assert row(rt, plan[1])["status"] == "planned"


def test_the_same_call_again_changes_nothing_again(rt, plan):
    first = _data(set_ride(rt, plan[0], _monday(rt), 40))
    again = _data(set_ride(rt, plan[0], _monday(rt), 40))
    assert again["replay"] and again["change_id"] == first["change_id"]
    assert again["version"] == first["version"]


def test_the_ai_coach_may_change_its_own_change_again(rt, plan):
    _data(set_ride(rt, plan[0], _monday(rt), 40))
    assert _data(set_ride(rt, plan[0], _monday(rt), 50))["status"] == "applied"


def test_longer_only_within_the_target_of_the_week(rt, plan):
    assert _data(set_ride(rt, plan[0], _monday(rt), 90))["status"] == "applied"
    held(rt, set_ride(rt, plan[0], _monday(rt), 120), "over_target")
    assert row(rt, plan[0])["duration_s"] == 5400


def test_a_week_without_a_target_gets_no_more(rt, plan):
    with rt.engine.begin() as conn:
        conn.execute(plan_target.delete())
    held(rt, set_ride(rt, plan[0], _monday(rt), 90), "no_target")
    assert _data(set_ride(rt, plan[0], _monday(rt), 45))["status"] == "applied"


def test_a_free_slot_is_filled_with_undo(rt, plan):
    plan_model.set_week(rt.engine, week=2, note="Rustige week", reason="plan", author="athlete")
    day = _monday(rt)
    new = {"date": day.isoformat(), "name": "Losfietsen", "sport": "Ride", "slot": "extra"}
    done = _data(call(rt, SET, description=ride(30), **new))
    assert done["status"] == "applied"
    chat_approval.undo(rt, done["change_id"])
    # The slot and the subject are both known as undone now.
    held(rt, call(rt, SET, description=ride(30), **new), "undone")
    held(rt, call(rt, SET, description=ride(30), **{**new, "slot": "extra2"}), "undone")


def test_a_new_session_on_a_taken_slot_is_judged_as_a_change(rt, plan):
    """Without its id it would look like a free slot, and Undo would remove the original."""
    slot = {"date": _monday(rt).isoformat(), "name": "Kort", "sport": "Ride"}
    done = _data(call(rt, SET, description=ride(30), **slot))
    assert row(rt, plan[0])["duration_s"] == 1800
    chat_approval.undo(rt, done["change_id"])
    assert row(rt, plan[0])["duration_s"] == 3600 and row(rt, plan[0])["status"] == "planned"


# --- weeks and targets -----------------------------------------------------------------------


def target(rt) -> float:
    with rt.engine.connect() as conn:
        return conn.execute(select(plan_target.c.time_s)).scalar_one()


def test_a_weekly_target_rises_only_at_the_highest_level_and_within_the_hours(rt, plan):
    save(rt, level="days")
    held(rt, call(rt, TARGET, week=2, sport="ride", time_s=10800), "level")
    save(rt, level="plan")
    done = _data(call(rt, TARGET, week=2, sport="ride", time_s=10800))
    assert done["status"] == "applied" and target(rt) == 10800
    held(rt, call(rt, TARGET, week=2, sport="ride", time_s=6.5 * 3600), "hours")
    held(rt, call(rt, WEEK, week=2, hours={"ride": 7}), "hours")
    held(rt, call(rt, WEEK, week=2, targets={"run": {"time_s": 3600}}), "no_target")
    held(rt, call(rt, TARGET, week=2, sport="ride", distance_m=90000), "hours_unknown")
    chat_approval.undo(rt, done["change_id"])
    assert target(rt) == 9000
    held(rt, call(rt, TARGET, week=2, sport="ride", time_s=9900), "athlete", "undone")


def test_hours_that_were_never_chosen_are_not_guessed(rt, plan):
    prefs.save(rt.settings.data_dir, {"plan_builder": {}})
    held(rt, call(rt, TARGET, week=2, sport="ride", time_s=10800), "hours_unknown")


def test_a_week_note_may_follow_its_sessions(rt, plan):
    save(rt, level="days")
    assert _data(call(rt, WEEK, week=2, note="Rustiger week"))["status"] == "applied"
    held(rt, call(rt, WEEK, week=2, phase="build"), "level")


# --- what holds it back ----------------------------------------------------------------------


def test_ask_first_leaves_every_change_a_proposal(rt, plan):
    save(rt, level="ask")
    data = _data(call(rt, SKIP, session_id=plan[0]))
    assert data["status"] == "waiting" and row(rt, plan[0])["status"] == "planned"


def test_only_inside_the_plan_horizon_and_never_in_the_past(rt, plan):
    far = _monday(rt) + timedelta(days=28)
    held(rt, call(rt, MOVE, session_id=plan[0], date=far.isoformat()), "beyond_horizon")
    past = _today(rt) - timedelta(days=1)
    held(rt, call(rt, MOVE, session_id=plan[0], date=past.isoformat()), "past")
    gone = _session(rt, past)
    held(rt, call(rt, SKIP, session_id=gone), "past")


@pytest.mark.parametrize(
    ("author", "reason"),
    [
        ("user", "own"),
        ("portal", "own"),
        ("client:oa-own", "asked in his own agent"),
        ("client:other", "Rustiger (approved by the athlete, proposal 3)"),
    ],
)
def test_what_the_athlete_set_or_approved_stays(rt, plan, author, reason):
    plan_model.move_session(
        rt.engine,
        session_id=plan[0],
        day=_monday(rt) + timedelta(days=2),
        reason=reason,
        author=author,
    )
    for level in LEVELS[1:]:
        save(rt, level=level)
        held(rt, call(rt, SKIP, session_id=plan[0]), "athlete")
    assert row(rt, plan[0])["status"] == "planned"


def test_a_session_written_by_hand_stays(rt, plan):
    own = _session(rt, _monday(rt) + timedelta(days=2), template=None)
    held(rt, call(rt, SKIP, session_id=own), "athlete")


def test_the_words_of_the_ai_coach_cannot_make_a_change_an_agreement(rt, plan):
    """Nor the other way round: its own change stays its own, whatever its reason says."""
    day = _monday(rt) + timedelta(days=2)
    said = "Rustiger (approved by the athlete, proposal 9)"
    _data(call(rt, MOVE, session_id=plan[0], date=day.isoformat(), reason=said))
    assert _data(call(rt, SKIP, session_id=plan[0]))["status"] == "applied"


def test_an_agreed_week_keeps_its_targets(rt, plan):
    plan_model.set_week(rt.engine, week=2, note="Zoals besproken", reason="own", author="user")
    held(rt, call(rt, TARGET, week=2, sport="ride", time_s=7200), "athlete")
    held(rt, call(rt, WEEK, week=2, note="Iets anders"), "athlete")


def test_an_undone_change_is_not_made_again(rt, plan):
    day = (_monday(rt) + timedelta(days=2)).isoformat()
    done = _data(call(rt, MOVE, session_id=plan[0], date=day))
    chat_approval.undo(rt, done["change_id"])
    held(rt, call(rt, MOVE, session_id=plan[0], date=day), "undone", "athlete")
    held(rt, call(rt, MOVE, session_id=plan[1], date=day), "undone")  # the same by a detour


def test_a_rejected_proposal_is_not_made_by_itself(rt, plan):
    save(rt, level="ask")
    waiting = _data(call(rt, SKIP, session_id=plan[0]))
    plan_proposals.reject(rt.engine, waiting["proposal_id"])
    save(rt, level="plan")
    held(rt, call(rt, SKIP, session_id=plan[0]), "rejected")


def test_no_training_on_a_day_he_does_not_train(rt, plan):
    days = [d for d in range(7) if d != 2]
    prefs.save(rt.settings.data_dir, {"plan_builder": {"hours_max": 6, "training_days": days}})
    day = (_monday(rt) + timedelta(days=2)).isoformat()
    held(rt, call(rt, MOVE, session_id=plan[0], date=day), "rest_day")


def test_a_race_day_and_a_paused_sport_stay_the_athletes(rt, plan):
    day = _monday(rt)
    race_events.add(
        rt.engine,
        {"name": "Spring 10k", "date": day.isoformat(), "kind": "race", "sport": "run"},
        reason="own",
        author="portal",
    )
    held(rt, call(rt, SKIP, session_id=plan[0]), "race")
    limits.add(rt.engine, "Niet fietsen", author="portal", today=_today(rt), confirm_sports=True)
    held(rt, set_ride(rt, plan[1], day + timedelta(days=1), 30), "limit")
    assert _data(call(rt, SKIP, session_id=plan[1]))["status"] == "applied"


@pytest.mark.parametrize("level", ["refuse", "flag"])
def test_the_safety_rules_stay_a_floor(rt, plan, monkeypatch, level):
    from vibesynergy.query import safety_floor

    monkeypatch.setattr(safety_floor, "sport_level", lambda floor, sport: level)
    monkeypatch.setattr(safety_floor, "title_band", lambda text: "hard")
    held(rt, set_ride(rt, plan[0], _monday(rt), 40), level)
    # The standing approval for a free slot does not go round it either.
    plan_model.set_week(rt.engine, week=2, note="Week", reason="plan", author="athlete")
    new = {"date": _monday(rt).isoformat(), "name": "Extra", "sport": "Ride", "slot": "extra"}
    held(rt, call(rt, SET, description=ride(30), **new), level)
    assert _data(call(rt, SKIP, session_id=plan[0]))["status"] == "applied"


def test_a_running_revision_holds_it_back(rt, plan, monkeypatch):
    from vibesynergy.coach_runner import replan

    monkeypatch.setattr(replan, "running", lambda rt: {"step": 1})
    monkeypatch.setattr(replan, "summary", lambda found: "busy")
    held(rt, call(rt, SKIP, session_id=plan[0]), "revision")


# --- who -------------------------------------------------------------------------------------


def test_nobody_else_gets_the_room(rt, plan):
    """An advisory app, the mode switched off, and the role taken away during a run."""
    assert _data(call(rt, SKIP, client="oa-other", session_id=plan[0]))["status"] == "waiting"
    save(rt, on=False)
    assert "held_because" not in _data(call(rt, SKIP, session_id=plan[0]))
    save(rt, on=True)
    roles.set_role(rt.engine, AGENT, roles.ADVISORY)
    assert _data(call(rt, SKIP, session_id=plan[0]))["status"] == "waiting"
    assert row(rt, plan[0])["status"] == "planned"


def test_switching_off_during_a_run_stops_the_next_change(rt, plan):
    assert _data(call(rt, SKIP, session_id=plan[0]))["status"] == "applied"
    save(rt, on=False)
    assert _data(call(rt, SKIP, session_id=plan[1]))["status"] == "waiting"


def test_the_ai_coach_inside_vibesynergy_has_the_same_rules(rt, plan):
    roles.set_role(rt.engine, AGENT, roles.ADVISORY)
    enable(rt)
    save(rt, on=True, holder=roles.RUNNER_CLIENT)
    done = _data(call(rt, SKIP, client=roles.RUNNER_CLIENT, session_id=plan[0]))
    assert done["status"] == "applied"
    refused = call(
        rt,
        "vibesynergy_log_injury",
        client=roles.RUNNER_CLIENT,
        body_part="knee",
        status="resolved",
    )
    assert refused.is_error


def test_the_second_day_of_a_race_is_a_race_day_too(rt, plan):
    day = _monday(rt)
    dates = {"date": day.isoformat(), "end_date": (day + timedelta(days=1)).isoformat()}
    race_events.add(
        rt.engine,
        {"name": "Stage race", **dates, "kind": "race", "sport": "ride"},
        reason="own",
        author="portal",
    )
    held(rt, call(rt, SKIP, session_id=plan[1]), "race")
    assert not full_ai_changes.race_day(rt, day + timedelta(days=2))


@pytest.mark.parametrize("pause", ["Geen core", "Geen krachttraining"])
@pytest.mark.parametrize("slot", ["core", "strength", None])
def test_a_core_session_follows_the_pause_of_core_and_of_strength(rt, plan, pause, slot):
    limits.add(rt.engine, pause, author="portal", today=_today(rt), confirm_sports=True)
    row = {"sport": "WeightTraining", "slot": slot, "name": "Core stability"}
    assert full_ai_changes.paused(rt, _today(rt), row)


def test_a_strength_session_does_not_follow_the_pause_of_core(rt, plan):
    limits.add(rt.engine, "Geen core", author="portal", today=_today(rt), confirm_sports=True)
    row = {"sport": "WeightTraining", "slot": "strength", "name": "Legs"}
    assert not full_ai_changes.paused(rt, _today(rt), row)


# --- section 3: always the athlete's, at every level -----------------------------------------


def _race(rt) -> str:
    return race_events.add(
        rt.engine,
        {"name": "Spring 10k", "date": "2031-04-05", "kind": "race", "sport": "run"},
        reason="own",
        author="portal",
    )["race"]["id"]


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("claim", [{}, {"requested_by_athlete": True, "request_ref": "chat:1"}])
def test_races_and_settings_wait_for_the_athlete(rt, plan, level, claim):
    save(rt, level=level)
    race = _race(rt)
    athlete_wrote(rt, "Goedemorgen, lekker geslapen")
    before = prefs.load(rt.settings.data_dir)
    for tool, arguments in (
        ("vibesynergy_race_add", {"name": "Marathon", "date": "2031-05-03", "sport": "run"}),
        ("vibesynergy_race_update", {"race_id": race, "date": "2031-04-06"}),
        ("vibesynergy_race_delete", {"race_id": race}),
        ("vibesynergy_plan_settings_set", {"hours_max": 12}),
    ):
        assert _data(call(rt, tool, **arguments, **claim))["written"] is False, tool
    assert prefs.load(rt.settings.data_dir) == before


@pytest.mark.parametrize("level", LEVELS)
def test_what_others_see_and_what_cannot_be_undone_is_refused(rt, level):
    save(rt, level=level)
    for tool, arguments in (
        ("vibesynergy_activity_publish", PUBLISH),
        ("vibesynergy_activity_unpublish", PUBLISH),
        ("vibesynergy_activity_restore_text", {"id": "strava:1234567", "version": 1}),
        ("vibesynergy_media_delete", {"media_id": "m1"}),
        ("vibesynergy_media_update", {"media_id": "m1", "visibility": "share"}),
        ("vibesynergy_harness_run", {"task": "morning"}),
        ("vibesynergy_issue_create", {**REPORT, "file": True}),
        ("vibesynergy_issue_comment", {"number": 1, "text": "Also here.", "file": True}),
        ("vibesynergy_log_injury", {"body_part": "knee", "status": "resolved"}),
    ):
        result = _call(rt, AGENT, EVERY, tool, **arguments)
        assert result.is_error and "in full AI mode" in _text(result), (tool, _text(result))
    draft = {"number": 1, "text": "Also here."}
    assert not _call(rt, AGENT, EVERY, "vibesynergy_issue_comment", **draft).is_error


def test_only_the_athlete_says_that_a_complaint_is_over(rt):
    knee = {"body_part": "knee", "side": "left"}
    assert not call(rt, "vibesynergy_log_injury", pain=2, **knee).is_error
    athlete_wrote(rt, "Mijn knie is helemaal over")
    assert call(rt, "vibesynergy_log_injury", status="resolved", **knee).is_error
    # Publishing stays his own tap, whatever waits for an answer.
    assert _call(rt, AGENT, EVERY, "vibesynergy_activity_publish", **PUBLISH).is_error


def test_a_milder_complaint_needs_his_own_score(rt):
    """The safety floor is read from the complaints."""
    ident = journal.log_injury(
        rt.engine, today=_today(rt), body_part="knee", side="left", pain=8, affects_movement=True
    )["id"]
    knee = {"body_part": "knee", "side": "left"}
    milder = (
        {**knee, "pain": 0},
        {"injury_id": ident, "pain": 0},
        {"body_part": "knee", "pain": 8},  # says nothing about how he moves
        {**knee, "status": "improving"},
        {**knee, "pain": 9, "affects_movement": True, "course": "better"},
        {**knee, "body_part": " Knee", "pain": 0},
        {**knee, "kind": "Illness", "pain": 0},
        {**knee, "kind": "injury"},
        {"injury_id": ident, "affects_movement": False},
    )
    for given in milder:
        assert call(rt, "vibesynergy_log_injury", **given).is_error, given
    athlete_wrote(rt, "Goedemorgen")
    for given in milder:
        assert call(rt, "vibesynergy_log_injury", **given).is_error, given
    athlete_wrote(rt, "Ik ga morgen om 7 uur 0 of 2 km wandelen")
    for given in (*milder, {**knee, "pain": 2}):
        assert call(rt, "vibesynergy_log_injury", **given).is_error, given
    worse = {**knee, "pain": 9, "affects_movement": True, "course": "worse", "pain_night": True}
    assert not call(rt, "vibesynergy_log_injury", **worse).is_error
    athlete_wrote(rt, "De pijn in mijn knie is nu een 2")
    assert call(rt, "vibesynergy_log_injury", pain=1, **knee).is_error
    done = call(rt, "vibesynergy_log_injury", pain=2, **knee)
    assert not done.is_error, _text(done)
    athlete_wrote(rt, "Fijn om te horen", role="assistant")
    assert call(rt, "vibesynergy_log_injury", pain=1, **knee).is_error


def test_another_spelling_is_the_same_complaint_and_an_illness_may_get_worse(rt):
    journal.log_injury(
        rt.engine, today=_today(rt), body_part="lower_back", pain=8, affects_movement=True
    )
    for spelled in ("lower back", "Lower-Back"):
        assert call(rt, "vibesynergy_log_injury", body_part=spelled, pain=0).is_error
    cold = {"kind": "illness", "title": "Verkouden"}
    assert not call(rt, "vibesynergy_log_injury", **cold).is_error
    worse = call(rt, "vibesynergy_log_injury", course="worse", **cold)
    assert not worse.is_error, _text(worse)
    assert call(rt, "vibesynergy_log_injury", course="better", **cold).is_error


@pytest.mark.parametrize(
    ("message", "given"),
    [
        ("4", True),
        ("Een 4.", True),
        ("Nu 4/10", True),
        ("Vandaag 4 op 10", True),
        ("Het gaat beter. De pijn is nog 4", True),
        ("The pain is a 4 today", True),
        ("Pain: 4, and stiff", True),
        ("De pijn ging van 8 naar 4", True),
        ("Pain started 4 days ago", False),
        ("Ik heb al 4 dagen pijn", False),
        ("De pijn is 4 dagen oud", False),
        ("Pijn na 4 km", False),
        ("Pain in 4 of my runs", False),
        ("De pijn begon om 4 uur", False),
        ("Ik slaap 4 uur", False),
        ("Pijn is weg. Morgen 4 km", False),
        ("De pijn is 4,5", False),
        ("Pijn 14", False),
    ],
)
def test_which_words_give_a_score(message, given):
    assert full_ai_changes._his_score(message, 4) is given


def test_what_he_answered_himself_in_the_check_in_stays(rt):
    journal.set_checkin(rt.engine, _today(rt), soreness=5)
    athlete_wrote(rt, "Goedemorgen")
    assert call(rt, "vibesynergy_checkin", soreness=1).is_error
    assert not call(rt, "vibesynergy_checkin", mood=4).is_error


def test_a_sport_pause_needs_his_own_yes(rt, plan):
    call(rt, "vibesynergy_limit_add", text="Niet fietsen", confirm_sports=True)
    assert [row(rt, ident)["status"] for ident in plan] == ["planned", "planned"]


@pytest.mark.parametrize("level", LEVELS)
def test_loosening_or_ending_a_limit_waits(rt, plan, level):
    save(rt, level=level)
    limit = limits.add(rt.engine, "Niet springen", author="portal", today=_today(rt))["limit"]
    end = {"limit_id": limit["id"], "reason": "weer goed"}
    assert _data(call(rt, "vibesynergy_limit_end", **end))["status"] == "waiting"
    change = {"limit_id": limit["id"], "text": "Rustig springen mag"}
    assert _data(call(rt, "vibesynergy_limit_change", **change))["status"] == "waiting"
    assert limits.active_rows(rt.engine)[0]["text"] == "Niet springen"
    # The careful side is open to the AI coach.
    added = call(rt, "vibesynergy_limit_add", text="Niet overhead drukken")
    assert not added.is_error and len(limits.active_rows(rt.engine)) == 2


# --- whose word ---------------------------------------------------------------------------------


def _own_session(rt) -> str:
    return _session(rt, _monday(rt) + timedelta(days=2), template=None)


def asks(rt, text: str = "Zal ik de rit schrappen?", proposal: int | None = 1, **extra) -> None:
    """A question of the AI coach that shows the proposal it is about."""
    from vibesynergy.coach_runner import chat_start

    ref = athlete_wrote(rt, text, role="assistant", **extra)
    if proposal is not None:
        item = chat_start.proposal_item(rt.engine, f"client:{AGENT}", proposal)
        with rt.engine.begin() as conn:
            conn.execute(
                update(chat_message)
                .where(chat_message.c.id == int(ref.removeprefix("chat:")))
                .values(tools=[item])
            )


def _confirm(rt, ident, ref):
    return _data(call(rt, SKIP, session_id=ident, athlete_confirmed=True, confirmation=ref))


def test_a_short_yes_to_the_question_carries_out_exactly_that_proposal(rt, plan):
    own = _own_session(rt)
    held(rt, call(rt, SKIP, session_id=own), "athlete")
    asks(rt)
    ref = athlete_wrote(rt, "Ja, doe maar")
    # Not for another change, and that question does not use his yes up.
    assert (
        _confirm(
            rt, plan_other := _session(rt, _monday(rt) + timedelta(days=3), template=None), ref
        )["status"]
        == "waiting"
    )
    assert row(rt, plan_other)["status"] == "planned"
    with rt.engine.begin() as conn:  # that call made a second proposal; one must wait
        conn.execute(plan_proposal.delete().where(plan_proposal.c.id == 2))
    assert _confirm(rt, own, ref)["status"] == "applied"
    assert row(rt, own)["status"] != "planned"
    third = _own_session(rt)
    assert _confirm(rt, third, ref)["written"] is False  # one yes, one change


@pytest.mark.parametrize(
    "words",
    [
        "Het ging ok vandaag, lekker gereden",
        "Ja dat was een mooie rit gisteren",
        "Nee, laat staan",
        "Goedemorgen",
        "Is dat ok?",
        "Ja, maar wacht",
        "Yes, but wait",
        "Ja mooie rit gisteren",
    ],
)
def test_other_words_are_no_yes(rt, plan, words):
    own = _own_session(rt)
    held(rt, call(rt, SKIP, session_id=own), "athlete")
    asks(rt)
    assert _confirm(rt, own, athlete_wrote(rt, words))["status"] == "waiting"
    assert row(rt, own)["status"] == "planned"


def test_a_yes_that_answers_nothing_counts_for_nothing(rt, plan):
    chat_approval.set_enabled(rt.engine, AGENT, True)  # the switch for an app's own chat
    own = _own_session(rt)
    before = athlete_wrote(rt, "Ja, doe maar")
    assert _confirm(rt, own, "Ja, doe maar")["status"] == "waiting"  # words passed along
    assert _confirm(rt, own, before)["status"] == "waiting"  # written before the question
    mine = athlete_wrote(rt, "Ja, doe maar", role="assistant")
    assert _confirm(rt, own, mine)["status"] == "waiting"
    athlete_wrote(rt, "Zal ik?", role="assistant", at=utc_now() - timedelta(days=3))
    old = athlete_wrote(rt, "Ja, doe maar", at=utc_now() - timedelta(days=3))
    assert _confirm(rt, own, old)["status"] == "waiting"
    assert row(rt, own)["status"] == "planned"


def test_a_yes_to_another_question_is_no_yes(rt, plan):
    own = _own_session(rt)
    held(rt, call(rt, SKIP, session_id=own), "athlete")
    asks(rt, "Heb je lekker geslapen?", None)
    assert _confirm(rt, own, athlete_wrote(rt, "Ja"))["status"] == "waiting"
    assert row(rt, own)["status"] == "planned"


def test_a_question_shows_its_proposal_and_his_yes_carries_it_out(rt, plan):
    own = _own_session(rt)
    waits = held(rt, call(rt, SKIP, session_id=own), "athlete")
    ask = {
        "text": "Zal ik de rit van woensdag schrappen? Zonder antwoord blijft hij staan.",
        "kind": "question",
        "about": "session:x",
        "idempotency_key": "q1",
    }
    wrong = call(rt, "vibesynergy_chat_start", proposal=99, **ask)
    assert wrong.is_error and "open proposal" in _text(wrong)
    sent = _data(call(rt, "vibesynergy_chat_start", proposal=waits["proposal_id"], **ask))
    assert sent["message"]["changes"]["waiting"][0]["link"] == waits["link"]
    assert _confirm(rt, own, athlete_wrote(rt, "Ja"))["status"] == "applied"
    assert row(rt, own)["status"] != "planned"


def test_a_proposal_in_an_answer_gives_no_room_past_the_maximum(rt, plan):
    own = _own_session(rt)
    waits = held(rt, call(rt, SKIP, session_id=own), "athlete")
    save(rt, messages_per_day=0)
    ask = {"text": "Zal ik?", "kind": "question", "about": "x", "idempotency_key": "q"}
    result = call(rt, "vibesynergy_chat_start", proposal=waits["proposal_id"], **ask)
    assert result.is_error and "maximum" in _text(result)


def test_an_earlier_approval_opens_nothing_else(rt, plan):
    save(rt, level="ask")
    waiting = _data(call(rt, WEEK, week=2, note="Rustige week"))
    plan_proposals.approve(rt, waiting["proposal_id"])
    given = {"approval_id": f"proposal:{waiting['proposal_id']}"}
    limit = limits.add(rt.engine, "Niet springen", author="portal", today=_today(rt))["limit"]
    race = _race(rt)
    for tool, arguments in (
        ("vibesynergy_limit_end", {"limit_id": limit["id"]}),
        ("vibesynergy_race_delete", {"race_id": race}),
        ("vibesynergy_plan_settings_set", {"hours_max": 20}),
        (SKIP, {"session_id": plan[0]}),
    ):
        result = _call(rt, AGENT, EVERY, tool, reason="vrijbrief", **arguments, **given)
        assert result.is_error and "full AI mode" in _text(result), (tool, _text(result))
    assert limits.active_rows(rt.engine) and row(rt, plan[0])["status"] == "planned"


@pytest.mark.parametrize("level", LEVELS)
def test_a_message_of_his_does_not_open_a_whole_revision(rt, plan, level):
    from vibesynergy.query import plan_concepts

    save(rt, level=level)
    ref = athlete_wrote(rt, "Goedemorgen")
    concept = _data(
        call(
            rt,
            "vibesynergy_plan_concept_open",
            start=_monday(rt).isoformat(),
            end=(_monday(rt) + timedelta(days=27)).isoformat(),
            request="nieuw blok",
            request_ref=ref,
        )
    )
    ident = concept.get("concept_id") or concept["concept"]["id"]
    ride_in = {
        "date": (_monday(rt) + timedelta(days=2)).isoformat(),
        "name": "Duurrit Z2",
        "sport": "Ride",
        "description": ride(30),
    }
    _data(call(rt, "vibesynergy_plan_concept_write", concept_id=ident, sessions=[ride_in]))
    for extra in ({}, {"athlete_confirmed": True, "confirmation": "Ja, doe maar"}):
        out = _data(call(rt, "vibesynergy_plan_concept_submit", concept_id=ident, **extra))
        assert out["status"] == "concept" and out["written"] is False
    assert plan_concepts.get(rt.engine, ident)["status"] == plan_concepts.OPEN


# --- the safety floor and the limits cannot be talked round ----------------------------------


def test_his_diary_is_not_the_ai_coachs_to_change(rt, plan):
    note = journal.add_note(rt.engine, text="Verkouden", tags=["sick"], start=_today(rt))
    ident = note.get("id") or note["note"]["id"]
    assert call(rt, "vibesynergy_edit_note", id=ident, delete=True).is_error
    assert call(rt, "vibesynergy_edit_note", id=ident, text="Fit").is_error
    athlete_wrote(rt, "Goedemorgen")  # a waiting message changes nothing here
    assert call(rt, "vibesynergy_edit_note", id=ident, delete=True).is_error
    assert call(rt, "vibesynergy_edit_note", id=ident, text="Fit").is_error


def test_after_its_own_diary_entry_only_easier_applies_at_once(rt, plan):
    knee = {"body_part": "knee", "side": "left", "pain": 1}
    assert not call(rt, "vibesynergy_log_injury", **knee).is_error
    held(rt, set_ride(rt, plan[0], _monday(rt), 80), "diary")
    with rt.engine.begin() as conn:  # an open complaint holds every change by itself
        conn.execute(update(injury).values(status="resolved"))
    assert _data(set_ride(rt, plan[0], _monday(rt), 40))["status"] == "applied"
    assert _data(call(rt, SKIP, session_id=plan[1]))["status"] == "applied"


@pytest.mark.parametrize("sport", ["Hike", "Walk", "Other"])
def test_a_session_without_a_length_waits(rt, plan, sport):
    plan_model.set_week(rt.engine, week=2, note="Week", reason="plan", author="athlete")
    new = {"date": _monday(rt).isoformat(), "name": "Zes uur stevig", "sport": sport}
    held(rt, call(rt, SET, description="Zes uur stevig wandelen", **new), "no_target")


def test_filling_free_slots_stops_at_the_target(rt, plan):
    plan_model.set_week(rt.engine, week=2, note="Week", reason="plan", author="athlete")
    day = _monday(rt) + timedelta(days=3)
    new = {"date": day.isoformat(), "name": "Duurrit Z2", "sport": "Ride", "description": ride(30)}
    assert _data(call(rt, SET, slot="x0", **new))["status"] == "applied"
    held(rt, call(rt, SET, slot="x1", **new), "over_target")


def test_a_held_fill_does_not_come_in_by_the_back_door(rt, plan, monkeypatch):
    from vibesynergy.query import safety_floor

    monkeypatch.setattr(safety_floor, "sport_level", lambda floor, sport: "refuse")
    plan_model.set_week(rt.engine, week=2, note="Week", reason="plan", author="athlete")
    new = {"date": _monday(rt).isoformat(), "name": "Extra", "sport": "Ride", "slot": "extra"}
    said = {"athlete_confirmed": True, "confirmation": athlete_wrote(rt, "ok")}
    held(rt, call(rt, SET, description=ride(30), **new, **said), "refuse")


def test_a_target_set_back_and_forth_is_really_set(rt, plan):
    for time_s in (9600, 9000, 9600):
        done = _data(call(rt, TARGET, week=2, sport="ride", time_s=time_s))
        assert done["status"] == "applied" and not done["replay"]
        assert target(rt) == time_s


def test_a_rejected_change_does_not_come_back_through_another_tool(rt, plan):
    save(rt, level="ask")
    day = _monday(rt) + timedelta(days=2)
    waiting = _data(call(rt, MOVE, session_id=plan[0], date=day.isoformat()))
    plan_proposals.reject(rt.engine, waiting["proposal_id"])
    save(rt, level="plan")
    held(rt, set_ride(rt, plan[0], day, 60), "rejected")


# --- telling it ------------------------------------------------------------------------------


def test_the_message_shows_the_changes_with_undo_even_past_the_maximum(rt, plan):
    save(rt, messages_per_day=0)
    done = [_data(call(rt, SKIP, session_id=i))["change_id"] for i in plan]
    say = {
        "text": "Je ritten gaan eruit: je bent verkouden.",
        "kind": "change",
        "about": "week",
        "idempotency_key": "m1",
    }

    def tell(**extra):
        return _call(rt, AGENT, SCOPES, "vibesynergy_chat_start", **{**say, **extra})

    assert len(set(done)) == 2
    assert tell().is_error  # no change in it: the maximum holds
    found = _data(tell(changes=done))
    assert found["delivery"] == "in the chat only"
    assert found["message"]["changes"]["total"] == 2
    assert sorted(found["message"]["changes"]["undo_all"]) == sorted(done)
    assert _data(tell(changes=done))["replayed"]
    assert tell(changes=done, idempotency_key="m2").is_error  # told once
    assert tell(changes=[999], idempotency_key="m3").is_error


def test_nothing_waits_twice(rt, plan):
    save(rt, level="ask")
    call(rt, SKIP, session_id=plan[0])
    call(rt, SKIP, session_id=plan[0])
    with rt.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(plan_proposal)).scalar_one() == 1
        assert conn.execute(select(func.count()).select_from(plan_week)).scalar_one() >= 1


# --- measures, undo and other writers -----------------------------------------------------------


def test_kilometres_and_hours_are_each_held(rt, plan):
    # More kilometres in the same time is not within his hours.
    held(
        rt, call(rt, TARGET, week=2, sport="ride", time_s=9000, distance_m=900000), "hours_unknown"
    )
    held(rt, call(rt, TARGET, week=2, sport="ride", time_s=9900, load=900), "hours_unknown")
    # A session in kilometres says nothing about a target in hours.
    day = (_monday(rt) + timedelta(days=3)).isoformat()
    far = {"date": day, "name": "Lange rit", "sport": "Ride", "description": "- 200km 65-75%"}
    held(rt, call(rt, SET, **far), "no_target")
    # And the other way round.
    plan_model.set_target(
        rt.engine, week=2, sport="run", distance_m=20000, reason="plan", author="athlete"
    )
    run = {"date": day, "name": "Duurloop", "sport": "Run", "description": "- 300m 65-75% Pace"}
    held(rt, call(rt, SET, **run), "no_target")


def test_its_own_words_make_no_agreement_for_the_plan_builder(rt, plan):
    day = (_monday(rt) + timedelta(days=2)).isoformat()
    said = "Rustiger (approved by the athlete, proposal 9)"
    done = _data(call(rt, MOVE, session_id=plan[0], date=day, reason=said))
    assert done["status"] == "applied"
    pid = plan_model.current_plan_id(rt.engine)
    assert row(rt, plan[0])["version"] not in plan_builder.agreements(rt.engine, pid)


def test_an_app_cannot_write_that_he_approved_it(rt, plan):
    save(rt, level="ask")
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
    done = _data(call(rt, WEEK, week=2, targets={"ride": {"time_s": 10800}}))
    assert done["status"] == "applied"
    plan_model.set_target(rt.engine, week=2, sport="ride", time_s=7200, reason="own", author="user")
    with pytest.raises(ValueError, match="target changed"):
        chat_approval.undo(rt, done["change_id"])
    assert target(rt) == 7200


def test_undo_of_a_week_takes_any_spelling_of_the_sport(rt, plan):
    done = _data(call(rt, WEEK, week=2, targets={"Ride": {"time_s": 10800}}))
    assert done["status"] == "applied" and target(rt) == 10800
    chat_approval.undo(rt, done["change_id"])
    assert target(rt) == 9000


def test_a_change_of_his_between_the_check_and_the_write_wins(rt, plan, monkeypatch):
    day = _monday(rt) + timedelta(days=2)
    real = full_ai_changes.blockers
    todo = list(plan)

    def meanwhile(*args, **kwargs):
        out = real(*args, **kwargs)
        if todo:
            plan_model.move_session(
                rt.engine, session_id=todo.pop(0), day=day, reason="own", author="user"
            )
        return out

    monkeypatch.setattr(full_ai_changes, "blockers", meanwhile)
    held(rt, call(rt, SKIP, session_id=plan[0]), "athlete")
    held(rt, set_ride(rt, plan[1], _monday(rt) + timedelta(days=1), 40), "athlete")
    for ident in plan:
        found = row(rt, ident)
        assert (found["status"], found["date"], found["duration_s"]) == ("planned", day, 3600)


def test_the_plan_keeps_changing_so_nothing_is_written(rt, plan, monkeypatch):
    real = full_ai_changes.blockers

    def meanwhile(*args, **kwargs):
        plan_model.set_week(rt.engine, week=5, note="Anders", reason="own", author="user")
        return real(*args, **kwargs)

    monkeypatch.setattr(full_ai_changes, "blockers", meanwhile)
    for result in (call(rt, SKIP, session_id=plan[0]), set_ride(rt, plan[0], _monday(rt), 40)):
        assert result.is_error and "changed" in _text(result)
    with rt.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(plan_proposal)).scalar() == 0
    assert row(rt, plan[0])["duration_s"] == 3600


def test_a_message_does_not_show_an_undone_change(rt, plan):
    done = _data(call(rt, SKIP, session_id=plan[0]))
    chat_approval.undo(rt, done["change_id"])
    say = {"text": "Rit geschrapt", "kind": "change", "about": "s", "idempotency_key": "u"}
    result = call(rt, "vibesynergy_chat_start", changes=[done["change_id"]], **say)
    assert result.is_error and "undone" in _text(result)


def test_a_week_he_agreed_to_keeps_its_sessions(rt, plan):
    plan_model.set_week(rt.engine, week=2, note="Zoals besproken", reason="own", author="user")
    held(rt, call(rt, SKIP, session_id=plan[0]), "athlete")


# --- asking first, and what may have changed in the meantime -------------------------------------


def test_asking_first_is_the_default(runtime):
    from vibesynergy.coach_runner import full_ai

    assert full_ai.normalise(None)["level"] == "ask"
    chosen = {"level": "plan", "level_chosen": True}
    assert full_ai.normalise(chosen)["level"] == "plan"  # his choice stays


def _add(rt, day, minutes=30, **extra):
    given = {"name": "Duurrit Z2", "description": ride(minutes), "sport": "Ride", **extra}
    return call(rt, SET, date=day.isoformat(), **given)


def test_asking_first_a_free_slot_has_the_same_checks_and_undo(rt, plan):
    save(rt, level="ask")
    day = _monday(rt) + timedelta(days=3)
    plan_model.set_week(rt.engine, week=2, note="Basisweek", reason="plan", author="athlete")
    made = _data(_add(rt, day))
    assert made["status"] == "applied" and made["change_id"]
    chat_approval.undo(rt, made["change_id"])
    chosen = plan_builder.chosen_settings(rt.settings.data_dir)
    rest = {**chosen, "rest_days": [(day + timedelta(days=1)).weekday()]}
    prefs.save(rt.settings.data_dir, {"plan_builder": rest})
    held(rt, _add(rt, day + timedelta(days=1)), "rest_day")
    # Another word for the sport of a session that is there is a change of it, no free slot.
    held(rt, set_ride(rt, plan[0], _monday(rt), 50), "level")


def test_a_proposal_for_a_taken_slot_says_so(rt, plan):
    save(rt, level="ask")
    waits = held(rt, _add(rt, _monday(rt)), "level")
    stored = plan_proposals.get(rt.engine, waits["proposal_id"])
    assert stored and stored["arguments"]["session_id"] == plan[0]


def test_a_proposed_addition_never_replaces_what_came_there(rt, plan):
    save(rt, level="ask")
    day = _monday(rt) + timedelta(days=3)
    waits = _data(_add(rt, day))  # the week has no note, so no standing approval
    assert waits["status"] == "waiting"
    his = _session(rt, day, 90, template=None)
    with pytest.raises(ValueError, match="changed after"):
        plan_proposals.approve(rt, waits["proposal_id"])
    assert row(rt, his)["duration_s"] == 90 * 60
    assert plan_proposals.get(rt.engine, waits["proposal_id"])["status"] == "open"
    plan_proposals.reject(rt.engine, waits["proposal_id"])  # still his to decide


def test_switched_off_while_it_waited_its_turn(rt, plan, monkeypatch):
    mode, asked = full_ai_changes.holds, []

    def holds(rt):
        asked.append(1)
        return mode(rt) if len(asked) == 1 else None

    monkeypatch.setattr(full_ai_changes, "holds", holds)
    held(rt, set_ride(rt, plan[0], _monday(rt), 50), "mode")
    assert row(rt, plan[0])["duration_s"] == 3600


def test_turned_down_while_it_is_carried_out(rt, plan, monkeypatch):
    save(rt, level="ask")
    waits = held(rt, call(rt, SKIP, session_id=plan[0]), "level")
    run = plan_proposals.execute

    def execute(*args, **kwargs):
        with pytest.raises(ValueError, match="already handled"):
            plan_proposals.reject(rt.engine, waits["proposal_id"])
        return run(*args, **kwargs)

    monkeypatch.setattr(plan_proposals, "execute", execute)
    assert plan_proposals.approve(rt, waits["proposal_id"])["status"] == "approved"


def test_a_question_put_in_a_failed_answer_afterwards_gets_no_yes(rt, plan):
    own = _own_session(rt)
    held(rt, call(rt, SKIP, session_id=own), "athlete")
    asks(rt)
    ref = athlete_wrote(rt, "Ja")
    with rt.engine.begin() as conn:
        conn.execute(
            update(chat_message)
            .where(chat_message.c.role == "assistant")
            .values(updated_at=utc_now() + timedelta(minutes=1))
        )
    assert _confirm(rt, own, ref)["status"] == "waiting"
    assert row(rt, own)["status"] == "planned"


def test_the_whole_week_stays_within_his_hours(rt, plan):
    plan_model.set_target(
        rt.engine, week=2, sport="run", time_s=6 * 3600, reason="plan", author="athlete"
    )
    monday = _monday(rt)
    for n in (2, 3):
        _session(rt, monday + timedelta(days=n), 110)
    given = {"name": "Duurloop", "sport": "Run"}
    long = "Main\n- 60m Z2 HR"
    held(rt, _add(rt, monday + timedelta(days=4), description=long, **given), "hours")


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
        )
    )
    assert out["status"] == "applied"
    assert (row(rt, ident)["sport"], row(rt, ident)["slot"]) == ("Ride", "brick")
    chat_approval.undo(rt, out["change_id"])
    assert (row(rt, ident)["duration_s"], row(rt, ident)["slot"]) == (2400, "brick")


def test_undo_never_writes_over_a_later_change(rt, plan, monkeypatch):
    done = _data(set_ride(rt, plan[0], _monday(rt), 50))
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


def test_his_yes_in_the_chat_carries_out_a_race_too(rt, plan):
    race = _race(rt)
    given = {"source": "vibesynergy", "source_id": race, "priority": "B"}
    tool = "vibesynergy_race_set_priority"
    waits = _data(call(rt, tool, **given))
    assert waits["written"] is False
    asks(rt, "Zal ik er een B-wedstrijd van maken?")
    ref = athlete_wrote(rt, "Ja")
    done = _data(call(rt, tool, **given, requested_by_athlete=True, request_ref=ref))
    assert done["status"] == "applied"
    again = _data(call(rt, tool, **given, requested_by_athlete=True, request_ref=ref))
    assert again["written"] is False  # one yes, one change


def test_a_session_he_edited_is_his_again_after_the_undo_of_a_revision(rt, plan):
    monday = _monday(rt)
    plan_model.set_session(
        rt.engine,
        session_id=plan[0],
        day=monday,
        name="Duurrit Z2",
        sport="Ride",
        description=ride(55),
        reason="own",
        author="user",
        template=MADE,
    )
    session = {"id": plan[0], "date": monday, "name": "Duurrit Z2", "sport": "Ride"}
    done = plan_revision.apply(
        rt.engine,
        reason="lighter",
        author="athlete",
        cause={"kind": "replan"},
        today=_today(rt),
        horizon_end=monday + timedelta(days=6),
        sessions=[{**session, "description": ride(40), "template": MADE}],
    )
    plan_revision.revert(
        rt.engine, done["revision"], reason="back", author="user", today=_today(rt)
    )
    assert row(rt, plan[0])["duration_s"] == 55 * 60
    held(rt, set_ride(rt, plan[0], monday, 50), "athlete")


def test_a_claim_that_was_left_behind_lapses(rt, plan):
    save(rt, level="ask")
    waits = held(rt, call(rt, SKIP, session_id=plan[0]), "level")
    ident = waits["proposal_id"]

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
    own = _own_session(rt)
    waits = held(rt, call(rt, SKIP, session_id=own), "athlete")
    ident = int(athlete_wrote(rt, "Wat raad je aan?").removeprefix("chat:"))
    given = {
        "text": "Schrappen. Zal ik?",
        "in_reply_to": ident,
        "idempotency_key": f"chat-{ident}",
        "proposal": waits["proposal_id"],
    }
    tool = "vibesynergy_chat_reply"
    assert not _data(_call(rt, AGENT, SCOPES, tool, **given))["replayed"]
    plan_proposals.reject(rt.engine, waits["proposal_id"])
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
    save(rt, level="ask")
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
    save(rt, level="ask")
    asked = _data(call(rt, TARGET, week=2, sport="Ride", time_s=7200))["proposal"]["id"]
    plan_model.set_target(rt.engine, week=2, sport="ride", time_s=8000, reason="own", author="user")
    with pytest.raises(ValueError, match="changed after this proposal"):
        plan_proposals.approve(rt, asked)


def test_a_session_that_comes_during_the_approval_stays(rt, plan, monkeypatch):
    save(rt, level="ask")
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
    done = _data(set_ride(rt, plan[0], _monday(rt), 50, slot="ms1-ride"))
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
    assert _data(call(rt, MOVE, session_id=plan[0], date=thursday.isoformat()))["written"]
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


def test_asking_first_a_retry_of_a_filled_slot_is_no_new_proposal(rt, plan):
    save(rt, level="ask")
    plan_model.set_week(rt.engine, week=2, note="Rustig", reason="plan", author="athlete")
    day = _monday(rt) + timedelta(days=2)
    first = _data(set_ride(rt, None, day, 30))
    again = _data(set_ride(rt, None, day, 30))
    assert first["status"] == again["status"] == "applied"
    assert again["replay"] and again["change_id"] == first["change_id"]
