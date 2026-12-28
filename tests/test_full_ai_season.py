"""Full AI mode (#844), step 4 beyond the plan horizon: when the AI coach's own concept plan
applies by itself as one revision, and what keeps it a concept. All data is synthetic."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, update
from test_coach_roles import _data, _text
from test_full_ai import AGENT, save
from test_full_ai_changes import MADE, _monday, _session, _today, athlete_wrote, call, ride
from test_full_ai_changes import rt as rt  # the mode on, a plan of eight weeks

from vibesynergy.coach_runner import chat_start
from vibesynergy.mcp import roles
from vibesynergy.portal import prefs
from vibesynergy.query import (
    daily_coach,
    full_ai_changes,
    full_ai_season,
    horizon,
    plan_checks,
    plan_model,
    plan_revision,
)
from vibesynergy.store.schema import (
    audit_log,
    plan_concept,
    plan_session,
    plan_target,
)

OPEN = "vibesynergy_plan_concept_open"
WRITE = "vibesynergy_plan_concept_write"
MARK = "vibesynergy_plan_concept_mark"
SUBMIT = "vibesynergy_plan_concept_submit"


@pytest.fixture
def season(rt, monkeypatch):
    """Weeks 4 and 5 lie beyond the horizon: each a ride of an hour and a target of three
    hours. The whole season was put in place in one revision, so nothing in it is an
    agreement by itself. No plan-check findings unless a test adds them."""
    first = _monday(rt) + timedelta(days=14)
    monkeypatch.setattr(horizon, "window", lambda data_dir, day: (day, first - timedelta(days=1)))
    monkeypatch.setattr(plan_checks, "concept", lambda *a, **k: {"findings": []})
    plan_revision.apply(
        rt.engine,
        reason="the season",
        author="athlete",
        cause={"kind": "build"},
        today=_today(rt),
        horizon_end=_today(rt),
        weeks=[{"monday": first + timedelta(days=7 * n), "phase": "Base"} for n in (0, 1)],
        targets=[
            {"monday": first + timedelta(days=7 * n), "sport": "ride", "time_s": 10800}
            for n in (0, 1)
        ],
        sessions=[
            {
                "id": None,
                "date": first + timedelta(days=7 * n),
                "name": "Duurrit Z2",
                "sport": "Ride",
                "description": ride(60),
                "template": MADE,
                "layer": plan_model.SEASON,
            }
            for n in (0, 1)
        ],
    )
    return first


def concept(rt, first, *, days=14, **items) -> int:
    ident = _data(
        call(
            rt,
            OPEN,
            start=first.isoformat(),
            end=(first + timedelta(days=days - 1)).isoformat(),
            request="Lighter after a missed week",
        )
    )["concept"]["id"]
    if items:
        _data(call(rt, WRITE, concept_id=ident, **items))
    return ident


def one(day, minutes=60, sport="Ride", **extra) -> dict:
    return {
        "date": day.isoformat(),
        "name": "Duurrit Z2",
        "sport": sport,
        "description": ride(minutes),
        **extra,
    }


def submit(rt, ident, **extra) -> dict:
    return _data(call(rt, SUBMIT, concept_id=ident, **extra))


def kept(rt, ident, *codes, **extra) -> dict:
    before = planned(rt)
    out = submit(rt, ident, **extra)
    assert out["status"] == "concept" and out["written"] is False, out
    assert set(codes) <= set(out.get("held_because") or []), out
    assert planned(rt) == before
    with rt.engine.connect() as conn:
        status = conn.execute(
            select(plan_concept.c.status).where(plan_concept.c.id == ident)
        ).scalar_one()
    assert status == "open"
    return out


def planned(rt) -> list[tuple]:
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.date, plan_session.c.sport, plan_session.c.duration_s)
            .where(plan_session.c.status == "planned")
            .order_by(plan_session.c.date, plan_session.c.sport, plan_session.c.duration_s)
        ).all()
    return [tuple(r) for r in rows]


def ids(rt) -> list[str]:
    with rt.engine.connect() as conn:
        return list(
            conn.execute(
                select(plan_session.c.id)
                .where(plan_session.c.status == "planned")
                .order_by(plan_session.c.date)
            ).scalars()
        )


# --- what applies ----------------------------------------------------------------------------


def test_two_weeks_change_as_one_revision_with_one_undo(rt, season):
    before = planned(rt)
    ident = concept(
        rt,
        season,
        sessions=[
            one(season + timedelta(days=2), 40),
            one(season + timedelta(days=9), 40),
        ],
        weeks=[{"monday": season.isoformat(), "note": "Rustiger na een gemiste week"}],
    )
    out = submit(rt, ident)
    assert out["status"] == "applied" and out["revision"], out
    assert len(planned(rt)) == len(before) + 2
    revision = plan_revision.get(rt.engine, out["revision"])
    assert revision["cause"]["full_ai"] is True and revision["author"] == f"client:{AGENT}"
    with rt.engine.connect() as conn:
        actions = conn.execute(select(audit_log.c.action)).scalars().all()
    assert "plan.full_ai_change.apply" in actions
    plan_revision.revert(rt.engine, out["revision"], author="athlete", today=_today(rt))
    assert planned(rt) == before


def test_its_own_revision_is_no_agreement_so_it_can_adjust_it(rt, season):
    submit(rt, concept(rt, season, sessions=[one(season + timedelta(days=2), 40)]))
    mine = next(i for i, d in zip(ids(rt), planned(rt), strict=True) if d[2] == 2400)
    again = concept(rt, season, sessions=[one(season + timedelta(days=2), 30, session_id=mine)])
    assert submit(rt, again)["status"] == "applied"


def test_a_higher_target_within_the_hours_applies(rt, season):
    raised = [{"monday": season.isoformat(), "sport": "ride", "time_s": 5 * 3600}]
    assert submit(rt, concept(rt, season, targets=raised))["status"] == "applied"


# --- what stays a concept --------------------------------------------------------------------


@pytest.mark.parametrize("level", ["ask", "days"])
def test_only_at_the_level_of_the_whole_plan(rt, season, level):
    save(rt, level=level)
    ident = concept(rt, season, sessions=[one(season + timedelta(days=2), 30)])
    kept(rt, ident, "level")


def test_the_mode_off_leaves_a_concept(rt, season):
    save(rt, on=False)
    kept(rt, concept(rt, season, sessions=[one(season + timedelta(days=2), 30)]))


def test_days_inside_the_horizon_go_through_the_session_tools(rt, season):
    early = season - timedelta(days=5)
    ident = concept(rt, early, days=19, sessions=[one(early, 30), one(season, 30)])
    kept(rt, ident, "inside_horizon")


def test_open_findings_hold_it_until_each_is_accepted(rt, season, monkeypatch):
    found = {"check": "synthetic", "severity": "warn", "title": "Two hard days", "text": "x"}
    monkeypatch.setattr(plan_checks, "concept", lambda *a, **k: {"findings": [dict(found)]})
    ident = concept(rt, season, sessions=[one(season + timedelta(days=2), 30)])
    kept(rt, ident, "findings")
    checked = _data(call(rt, "vibesynergy_plan_concept_check", concept_id=ident))
    key = checked["findings"][0]["key"]
    asked = {"key": key, "status": "asked", "question": "Is that fine?"}
    _data(call(rt, MARK, concept_id=ident, marks=[asked]))
    kept(rt, ident, "question")
    accepted = {"key": key, "status": "accepted", "reason": "easy weeks around it"}
    _data(call(rt, MARK, concept_id=ident, marks=[accepted]))
    assert submit(rt, ident)["status"] == "applied"


def test_an_agreed_week_or_session_holds_the_whole_concept(rt, season):
    his = _session(rt, season + timedelta(days=3), 30, template=None)
    ident = concept(
        rt,
        season,
        sessions=[
            {"session_id": his, "remove": True},
            one(season + timedelta(days=9), 30),
        ],
    )
    kept(rt, ident, "athlete")
    plan_model.set_week(rt.engine, week=5, note="Mijn week", reason="own choice", author="user")
    ident = concept(
        rt, season, weeks=[{"monday": (season + timedelta(days=7)).isoformat(), "note": "Anders"}]
    )
    kept(rt, ident, "athlete")


def test_more_than_the_week_s_target_stays_a_concept(rt, season):
    two = [one(season + timedelta(days=n), 90) for n in (2, 4)]
    kept(rt, concept(rt, season, sessions=two), "over_target")


def test_a_target_past_the_hours_or_for_a_new_sport_stays_a_concept(rt, season):
    monday = season.isoformat()
    ident = concept(rt, season, targets=[{"monday": monday, "sport": "ride", "time_s": 8 * 3600}])
    kept(rt, ident, "hours")
    ident = concept(rt, season, targets=[{"monday": monday, "sport": "swim", "time_s": 3600}])
    kept(rt, ident, "no_target")
    ident = concept(rt, season, sessions=[one(season + timedelta(days=2), 30, sport="Run")])
    kept(rt, ident, "no_target")
    prefs.save(rt.settings.data_dir, {"plan_builder": {}})
    ident = concept(rt, season, targets=[{"monday": monday, "sport": "ride", "time_s": 4 * 3600}])
    kept(rt, ident, "hours_unknown")


def test_core_work_without_a_target_and_kilometres_without_hours_stay_a_concept(rt, season):
    core = {"name": "Core", "sport": "Pilates", "description": '[garmin]\npilates time=240m "Core"'}
    ident = concept(rt, season, sessions=[{"date": season.isoformat(), **core}])
    kept(rt, ident, "no_target")
    far = {**one(season + timedelta(days=2)), "description": "- 200km 65-75%"}
    kept(rt, concept(rt, season, sessions=[far]), "no_target")
    more = {"monday": season.isoformat(), "sport": "ride", "time_s": 10800, "distance_m": 900000}
    kept(rt, concept(rt, season, targets=[more]), "hours_unknown")


def test_a_week_whose_target_or_note_he_set_stays(rt, season):
    monday = season.isoformat()
    plan_model.set_target(rt.engine, week=4, sport="ride", time_s=9000, reason="own", author="user")
    kept(rt, concept(rt, season, weeks=[{"monday": monday, "phase": "Build"}]), "athlete")
    plan_model.set_week(rt.engine, week=5, note="Van mij", reason="own", author="user")
    ident = concept(rt, season, sessions=[one(season + timedelta(days=9), 30)])
    kept(rt, ident, "athlete")


def test_the_built_in_ai_coach_has_the_same_limits(rt, season, monkeypatch):
    ident = concept(rt, season, sessions=[one(season + timedelta(days=2), 300)])
    monkeypatch.setattr(roles, "RUNNER_CLIENT", AGENT)  # the holder is the built-in one
    with rt.engine.begin() as conn:
        conn.execute(
            update(plan_concept)
            .where(plan_concept.c.id == ident)
            .values(request_ref=athlete_wrote(rt, "Goedemorgen"))
        )
    kept(rt, ident, "over_target")


def test_a_change_of_his_between_the_check_and_the_write_wins(rt, season, monkeypatch):
    real = full_ai_season.blockers

    def meanwhile(*args, **kwargs):
        out = real(*args, **kwargs)
        plan_model.set_week(rt.engine, week=5, note="Van mij", reason="own", author="user")
        return out

    monkeypatch.setattr(full_ai_season, "blockers", meanwhile)
    kept(rt, concept(rt, season, sessions=[one(season + timedelta(days=2), 30)]), "moved")


def test_a_refused_day_on_the_safety_floor_stays_a_concept(rt, season, monkeypatch):
    ident = concept(rt, season, sessions=[one(season + timedelta(days=2), 30)])

    def unknown(rt, day):
        raise RuntimeError("no floor")

    monkeypatch.setattr(daily_coach, "current_safety", unknown)
    kept(rt, ident, "safety_unknown")


def test_an_undone_revision_is_not_made_again(rt, season):
    change = [one(season + timedelta(days=2), 40)]
    first = submit(rt, concept(rt, season, sessions=change))
    plan_revision.revert(rt.engine, first["revision"], author="athlete", today=_today(rt))
    kept(rt, concept(rt, season, sessions=change), "undone")


def test_words_passed_along_and_an_approval_id_open_nothing(rt, season):
    save(rt, level="ask")
    ident = concept(rt, season, sessions=[one(season + timedelta(days=2), 30)])
    kept(rt, ident, "level", athlete_confirmed=True, confirmation="ja")
    ref = athlete_wrote(rt, "Ja")
    kept(rt, ident, "level", athlete_confirmed=True, confirmation=ref)
    result = call(rt, SUBMIT, concept_id=ident, approval_id=ref)
    assert result.is_error and "full AI mode" in _text(result)


# --- the message about it --------------------------------------------------------------------


def test_the_message_points_at_the_revision_and_is_told_once(rt, season):
    done = submit(rt, concept(rt, season, sessions=[one(season + timedelta(days=2), 40)]))
    author = f"client:{AGENT}"
    item = chat_start.change_items(rt.engine, author, None, done["revision"])[0]
    assert item["undo"] == {"link": plan_revision.revision_link(done["revision"])}
    told = {
        "text": "Week 4 heeft een rustige rit erbij, zodat je opbouw doorloopt.",
        "kind": "change",
        "revision": done["revision"],
    }
    sent = _data(call(rt, "vibesynergy_chat_start", about="week:4", idempotency_key="k1", **told))
    assert sent["message"]["changes"]["total"] == 1
    athlete_wrote(rt, "Prima")
    again = call(rt, "vibesynergy_chat_start", about="week:4b", idempotency_key="k2", **told)
    assert again.is_error and "already" in _text(again)


def test_a_revision_it_did_not_make_by_itself_is_not_told_as_its_own(rt, season):
    with rt.engine.connect() as conn:
        assert conn.execute(select(plan_target.c.week)).scalars().all()
    with pytest.raises(chat_start.chat.ChatError):
        chat_start.change_items(rt.engine, f"client:{AGENT}", None, 1)


def test_after_its_own_diary_entry_a_harder_session_stays_a_concept(rt, season, monkeypatch):
    monkeypatch.setattr(full_ai_changes, "wrote_diary", lambda conn: True)
    hard = "Main set\n- 60m 105-115%"
    changed = one(season, session_id=ids(rt)[-2])
    kept(rt, concept(rt, season, sessions=[{**changed, "description": hard}]), "diary")
    easier = one(season, 40, session_id=ids(rt)[-2])
    assert submit(rt, concept(rt, season, sessions=[easier]))["status"] == "applied"
