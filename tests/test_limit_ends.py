"""A limit that ends gives back what it took out, the running week too, with the plan
templates on and off. All names, dates and data are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from test_after_undo import _per_week, _season, planned  # noqa: F401
from test_template_season import MONDAY, TODAY
from tests_helpers import add_race

from vibesynergy.query import limits, plan_model, plan_revision
from vibesynergy.store.schema import plan_session, plan_target, plan_week

TUESDAY, THURSDAY = MONDAY + timedelta(days=1), MONDAY + timedelta(days=3)
NEXT = MONDAY + timedelta(weeks=1)
UNTIL = (MONDAY + timedelta(days=34)).isoformat()
WHO = {"reason": "made up", "author": "portal"}


def _add(rt: Any, today: date, text: str = f"no running until {UNTIL}", **more: Any) -> str:
    more = more or {"confirm_sports": True}
    saved = limits.add(rt.engine, text, author="portal", today=today, **more)
    _follow(rt, saved, today)
    return saved["limit"]["id"]


def _end(rt: Any, ident: str, today: date) -> int:
    return _follow(rt, limits.end(rt.engine, ident, author="portal", today=today), today)


def _follow(rt: Any, saved: dict[str, Any], today: date) -> int:
    done = limits.follow(rt, saved, author="portal", today=today)
    assert done and done["revision"] and not done["error"]
    return done["revision"]


def _week(rt: Any, monday: date = MONDAY, after: date = TUESDAY) -> dict[str, Any]:
    """The sessions still to come of a week, as they are planned."""
    return {
        r["id"]: (r["date"], r["name"], r["duration_s"], r["workout"])
        for r in _season(rt)
        if after < r["date"] < monday + timedelta(days=7) and r["date"] >= monday
    }


def _aims(rt: Any, monday: date) -> Any:
    """The hours and the targets of a week."""
    with rt.engine.connect() as conn:
        week = conn.execute(select(plan_week).where(plan_week.c.monday == monday)).one()
        goals = conn.execute(select(plan_target).where(plan_target.c.week == week.n)).all()
    return week.hours, {g.sport: g.time_s for g in goals if g.time_s}


def _sports(rt: Any, monday: date = MONDAY, after: date = TUESDAY) -> set[str]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(plan_session.c.id, plan_session.c.sport)).all()
    sport = {r.id: r.sport for r in rows}
    return {sport[i] for i in _week(rt, monday, after)}


def test_a_pause_ended_the_same_day_gives_the_week_back(planned):  # noqa: F811
    before, all_weeks = _week(planned), _per_week(planned)
    ident = _add(planned, TUESDAY)
    assert "Run" not in _sports(planned)
    _end(planned, ident, TUESDAY)
    assert _week(planned) == before and _per_week(planned) == all_weeks


def test_ended_later_in_the_week_only_what_is_still_to_come_returns(planned):  # noqa: F811
    before = _week(planned, after=THURSDAY)
    passed = {i for i, (day, *_) in _week(planned).items() if day <= THURSDAY}
    ident = _add(planned, TUESDAY)
    _end(planned, ident, THURSDAY)
    assert "Run" in _sports(planned, after=THURSDAY)
    assert _week(planned, after=THURSDAY) == before
    runs = {r["id"] for r in _season(planned) if r["sport"] == "Run"}
    assert passed and not passed & runs


def test_a_week_the_pause_had_built_again_returns_too(planned):  # noqa: F811
    """Given the week before: then the season builder left the runs out of this week."""
    tuesday = NEXT + timedelta(days=1)
    before, aims = _week(planned, NEXT, tuesday), _aims(planned, NEXT)
    ident = _add(planned, TUESDAY)
    assert "Run" not in _sports(planned, NEXT, tuesday) and _aims(planned, NEXT) != aims
    _end(planned, ident, tuesday)
    now = _week(planned, NEXT, tuesday)
    assert {i: v for i, v in now.items() if i in before} == before
    assert _aims(planned, NEXT) == aims


def test_what_the_athlete_skipped_or_moved_stays_so(planned):  # noqa: F811
    first, last = (r for r in _season(planned) if r["id"] in _week(planned) and r["sport"] == "Run")
    friday = MONDAY + timedelta(days=4)
    plan_model.skip_session(planned.engine, session_id=first["id"], **WHO)
    ident = _add(planned, TUESDAY)
    # While it holds: a training of next week comes to the day of the other run.
    later = next(r for r in _season(planned) if r["date"] >= NEXT)
    plan_model.move_session(planned.engine, session_id=later["id"], day=friday, **WHO)
    _end(planned, ident, TUESDAY)
    now = _week(planned)
    assert first["id"] not in now and last["id"] in now and now[later["id"]][0] == friday


def test_another_pause_still_holds(planned):  # noqa: F811
    before = _week(planned)
    one = _add(planned, TUESDAY)
    two = limits.add(
        planned.engine,
        f"no running until {UNTIL}, doctor said",
        author="portal",
        today=TUESDAY,
        confirm_sports=True,
    )
    limits.follow(planned, two, author="portal", today=TUESDAY)
    ended = limits.end(planned.engine, one, author="portal", today=TUESDAY, reason="made up")
    limits.follow(planned, ended, author="portal", today=TUESDAY)
    assert "Run" not in _sports(planned)
    last = limits.end(
        planned.engine, two["limit"]["id"], author="portal", today=TUESDAY, reason="made up"
    )
    _follow(planned, last, TUESDAY)
    assert _week(planned) == before


def test_a_holiday_entered_during_the_pause_stays_free(planned):  # noqa: F811
    before = _week(planned)
    ident = _add(planned, TUESDAY)
    add_race(planned.engine, "Away", THURSDAY, None, kind="unavailable", end_date=THURSDAY)
    _end(planned, ident, TUESDAY)
    runs = {i for i, (day, *_) in before.items() if i.endswith(":run") and day != THURSDAY}
    gone = {i for i, (day, *_) in before.items() if i.endswith(":run") and day == THURSDAY}
    assert runs and gone and runs <= set(_week(planned)) and not gone & set(_week(planned))


def test_the_end_can_be_undone_and_done_again(planned):  # noqa: F811
    before = _week(planned)
    ident = _add(planned, TUESDAY)
    revision = _end(planned, ident, TUESDAY)
    plan_revision.revert(planned.engine, revision, author="portal", today=TUESDAY)
    assert "Run" not in _sports(planned)
    assert limits.get(planned.engine, ident, TUESDAY)["status"] == "active"
    _end(planned, ident, TUESDAY)
    assert _week(planned) == before


def test_other_exercises_that_give_way_still_do(planned):  # noqa: F811
    """A limit on exercises that holds on reaches what comes back."""
    _add(planned, TODAY, "no squats", confirm_sports=False)
    ident = _add(planned, TUESDAY)
    _end(planned, ident, TUESDAY)
    assert "Run" in _sports(planned)
    assert not [r for r in _season(planned) if "SQUAT/" in plan_model.session_text(r)]
