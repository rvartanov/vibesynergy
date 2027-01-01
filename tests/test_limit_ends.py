"""A limit that ends gives back what it took out, the running week too, with the plan
templates on and off. All names, dates and data are synthetic."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from test_after_undo import SECOND, _choose, _per_week, _season, planned  # noqa: F401
from test_plan_form import _commit
from test_template_season import (
    FULL,
    MONDAY,
    TODAY,
    _apply,
    _settings,
    _swims_rides_and_runs,
)
from tests_helpers import add_race

from vibesynergy.query import (
    equipment_plan,
    kb_seeds,
    limits,
    plan_model,
    plan_revision,
    template_season,
    workout_method,
)
from vibesynergy.query.plan import family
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
    _ends_with(planned, ident, tuesday, "run", aims)
    now = _week(planned, NEXT, tuesday)
    assert {i: v for i, v in now.items() if i in before} == before


def _stands(rt: Any, monday: date, sport: str) -> tuple[float, float, float]:
    """Of a sport in a week: the seconds of its sessions, of its hours and of its target."""
    there = [r for r in _season(rt) if 0 <= (r["date"] - monday).days < 7]
    hours, times = _aims(rt, monday)
    seconds = sum(r["duration_s"] for r in there if family(r["sport"]) == sport)
    return seconds, (hours.get(sport) or 0) * 3600, times.get(sport) or 0


def _ends_with(rt: Any, ident: str, day: date, sport: str, most: Any) -> None:
    """The hours and the target of a sport go up by what returns, never above ``most``."""
    monday = day - timedelta(days=day.weekday())
    before = _stands(rt, monday, sport)
    _end(rt, ident, day)
    now = _stands(rt, monday, sport)
    assert now[0] > before[0]
    for had, has, top in zip(
        before[1:], now[1:], (most[0][sport] * 3600, most[1][sport]), strict=True
    ):
        assert abs(has - min(top, had + now[0] - before[0])) < 60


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


# --- a week that was laid out anew since ------------------------------------------------------


def _by_form(rt: Any) -> None:
    assert _commit(rt, TUESDAY, training_days=SECOND)["revision"]


def _by_form_undone(rt: Any) -> None:
    revision = _commit(rt, TUESDAY, training_days=SECOND)["revision"]
    plan_revision.revert(rt.engine, revision, author="portal", today=TUESDAY)
    template_season.restore(rt.engine, rt.settings.data_dir, revision)


def _by_saving(rt: Any) -> None:
    _choose(rt, training_days=SECOND)


@pytest.mark.parametrize("how", [_by_form, _by_form_undone, _by_saving])
def test_nothing_returns_in_a_week_laid_out_on_other_days(planned, how):  # noqa: F811
    ident = _add(planned, TUESDAY)
    how(planned)
    now = set(_week(planned))
    saved = limits.end(planned.engine, ident, author="portal", today=TUESDAY)
    limits.follow(planned, saved, author="portal", today=TUESDAY)
    assert set(_week(planned)) == now


@pytest.fixture(params=["off", "on"])
def three(runtime, monkeypatch, request):
    """A plan for three sports."""
    kb_seeds.sync(runtime.engine, create_only=True)
    if request.param == "on":
        monkeypatch.setenv(template_season.ENV, "1")
    else:
        monkeypatch.delenv(template_season.ENV, raising=False)
    _swims_rides_and_runs(runtime)
    _settings(runtime, **{**FULL, "builder": "template" if request.param == "on" else ""})
    assert _apply(runtime)["revision"]
    return runtime


def _gone(rt: Any, sport: str) -> str:
    return _add(rt, TUESDAY, f"no {sport} until {UNTIL}")


def _places(rt: Any) -> set[Any]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(plan_session).where(plan_session.c.status == "planned"))
        return {(r.date, family(r.sport)) for r in rows}


def test_the_build_of_the_limit_moved_the_week(three):
    """No two sets of sessions: either its days are as they were, or nothing returns."""
    tuesday = NEXT + timedelta(days=1)
    was = _places(three)
    ident = _gone(three, "running")
    held = {p for p in _places(three) if 0 <= (p[0] - NEXT).days < 7}
    _end(three, ident, tuesday)
    now = {p for p in _places(three) if 0 <= (p[0] - NEXT).days < 7}
    assert now == held if held - was else now <= was


def test_hours_follow_what_returns_while_another_pause_holds(three):
    tuesday = NEXT + timedelta(days=1)
    most = _aims(three, NEXT)
    swims, rides = _gone(three, "swimming"), _gone(three, "cycling")
    held = _stands(three, NEXT, "ride")
    _ends_with(three, swims, tuesday, "swim", most)
    assert _stands(three, NEXT, "ride") == held
    _ends_with(three, rides, tuesday, "ride", most)


@pytest.mark.parametrize("group, sport", [("pool", "swimming"), ("strength", "strength training")])
def test_what_cannot_be_used_does_not_return(three, group, sport):
    method = workout_method.load(three.engine)
    off = {**equipment_plan.groups(method), "pool": workout_method.pool_kit(method)}[group]
    method = replace(method, equipment={"off": off})
    asks = {
        r["id"]
        for r in _season(three)
        if TUESDAY < r["date"] < NEXT and equipment_plan._by_hand(method, {r["id"]: r}, set())
    }
    ident = _gone(three, sport)
    assert asks and not asks & {r["id"] for r in _season(three)}
    _choose(three, equipment={"off": off})
    saved = limits.end(three.engine, ident, author="portal", today=TUESDAY)
    limits.follow(three, saved, author="portal", today=TUESDAY)
    assert not asks & {r["id"] for r in _season(three)}
