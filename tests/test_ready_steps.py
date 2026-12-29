"""Walking and running week by week: the plan's content, its days and the weekly choice."""

from __future__ import annotations

import itertools
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from vibesynergy.query import plan_model, plan_revision, ready_plans, ready_steps, workout_library
from vibesynergy.query import workout_method as method_of
from vibesynergy.store import db
from vibesynergy.store.schema import plan_session

TODAY = date(2027, 1, 6)  # a Wednesday
MONDAY = date(2027, 1, 11)
CHOICE = ready_plans.Choice(days=(1, 3, 5, 6), long_day=5)


@pytest.fixture
def engine(tmp_path):
    found = db.create_db_engine(tmp_path / "t.db")
    db.upgrade(found)
    return found


def planned(engine) -> dict[date, str]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.date, plan_session.c.name).where(
                plan_session.c.status == "planned"
            )
        )
        return {r.date: r.name for r in rows}


def start(engine) -> dict:
    return ready_plans.apply(
        engine, None, TODAY, "run-start", CHOICE, author="portal", reason="t", lang="en"
    )


def choose(engine, today: date, monday: date, choice: str) -> dict:
    return ready_steps.choose(
        engine,
        None,
        today,
        monday=monday.isoformat(),
        choice=choice,
        author="portal",
        reason="t",
        lang="en",
    )


def running(params: dict) -> float:
    return params["minutes"] if "minutes" in params else params["reps"] * params["work_min"]


def test_it_grows_in_small_steps_to_thirty_minutes():
    plan = ready_plans.load()["run-start"]
    method = method_of.seed_method()
    assert plan["weeks"] == len(plan["week"]) == 14
    totals, longest = [], []
    for week in plan["week"]:
        params = {tuple(sorted(s["params"].items())) for s in week["sessions"]}
        assert len(week["sessions"]) == 3 and len(params) == 1
        done = dict(params.pop())
        totals.append(running(done))
        longest.append(done.get("minutes") or done["work_min"])
        for s in week["sessions"]:
            for lang in ("nl", "en"):
                text = workout_library.render(s["template"], lang, method, **s["params"])["text"]
                assert "RPE" in text and "HR" not in text  # by feel: there is no threshold yet
    assert totals[0] == 8 and totals[-1] == longest[-1] == 30
    assert longest == sorted(longest)
    assert max(b - a for a, b in itertools.pairwise(totals)) <= 6


def test_the_days_have_rest_in_between(engine):
    assert ready_plans.apart((1, 3, 5, 6), 3) in {(1, 3, 5), (1, 3, 6)}
    assert ready_plans.apart(tuple(range(7)), 3) == (0, 2, 4)
    assert ready_plans.apart((4, 5, 6), 3) == ()
    plan = ready_plans.load()["run-start"]
    close = ready_plans.Choice(days=(4, 5, 6), long_day=5)
    assert ready_plans.unfit(plan, close, TODAY) == {"key": "apart", "need": 3}
    race = ready_plans.Choice(days=(1, 3, 5), long_day=5, race=date(2027, 6, 1))
    assert ready_plans.unfit(plan, race, TODAY) == {"key": "no_race"}
    start(engine)
    days = sorted(planned(engine))
    assert len(days) == 42
    assert min((b - a).days for a, b in itertools.pairwise(days)) >= 2


def test_the_question_waits_for_the_last_workout_and_goes_with_the_next_one(engine):
    assert ready_steps.question(engine, TODAY) is None
    start(engine)
    days = sorted(planned(engine))
    last, following = days[2], days[3]
    assert ready_steps.question(engine, days[1]) is None
    assert ready_steps.question(engine, last) is None  # still to do today
    asked = ready_steps.question(engine, last + timedelta(days=1))
    assert asked == {
        "monday": MONDAY.isoformat(),
        "week": 1,
        "weeks": 14,
        "last": False,
        "choices": ["on", "again"],
    }
    assert ready_steps.question(engine, following - timedelta(days=1)) == asked
    assert ready_steps.question(engine, following) is None
    assert ready_steps.question(engine, last + timedelta(days=1), MONDAY.isoformat()) is None


def test_again_and_back_move_the_plan_and_undo_brings_it_back(engine):
    first = start(engine)
    before = planned(engine)
    sunday = MONDAY + timedelta(days=13)  # the end of week 2
    again = choose(engine, sunday, MONDAY + timedelta(weeks=1), "again")
    after = planned(engine)
    assert len(after) == 45
    assert again["end"] == (date.fromisoformat(first["end"]) + timedelta(weeks=1)).isoformat()
    tuesday = MONDAY + timedelta(weeks=2, days=1)
    assert after[tuesday] == before[tuesday - timedelta(weeks=1)]
    # Chosen: no second question, and a second window or a repeated answer changes nothing.
    assert ready_steps.question(engine, sunday) is None
    with pytest.raises(ValueError, match="no longer open"):
        choose(engine, sunday, MONDAY + timedelta(weeks=1), "again")
    assert planned(engine) == after
    # Week 2 for the second time, then back to week 1.
    monday = MONDAY + timedelta(weeks=2)
    asked = ready_steps.question(engine, sunday + timedelta(weeks=1))
    assert asked and (asked["week"], asked["choices"]) == (2, ["on", "again", "back"])
    back = choose(engine, sunday + timedelta(weeks=1), monday, "back")
    assert planned(engine)[tuesday + timedelta(weeks=1)] == before[MONDAY + timedelta(days=1)]
    flags = plan_revision.get(engine, back["revision"])["flags"]
    assert not [f for f in flags if f["kind"] == "no_clear_cause"]
    for done in (back, again):
        plan_revision.revert(engine, done["revision"], author="portal", today=sunday)
    assert planned(engine) == before


def test_on_changes_nothing_and_a_past_week_is_closed(engine):
    start(engine)
    before = planned(engine)
    sunday = MONDAY + timedelta(days=6)
    assert choose(engine, sunday, MONDAY, "on")["revision"] is None
    assert planned(engine) == before
    with pytest.raises(ValueError, match="no longer open"):
        choose(engine, sunday, MONDAY - timedelta(weeks=1), "again")
    with pytest.raises(ValueError, match="choice"):
        choose(engine, sunday, MONDAY, "back")


def test_the_last_week_and_other_plans(engine):
    start(engine)
    asked = ready_steps.question(engine, MONDAY + timedelta(weeks=14, days=-1))
    assert asked and asked["last"] and asked["week"] == 14
    ready_plans.apply(engine, None, TODAY, "run-10k", CHOICE, author="portal", reason="t")
    assert ready_steps.question(engine, MONDAY + timedelta(days=6)) is None


def own(engine, session_id: str | None, day: date, name: str, sport: str = "Ride") -> None:
    plan_model.set_session(
        engine,
        session_id=session_id,
        day=day,
        name=name,
        sport=sport,
        description="- 40m Z2 HR",
        reason="t",
        author="athlete",
    )


def test_your_own_training_stays_and_a_run_that_makes_way_is_named(engine):
    start(engine)
    sunday, third = MONDAY + timedelta(days=13), MONDAY + timedelta(weeks=2)
    own(engine, None, third + timedelta(days=2), "Bike ride")
    changed = next(d for d in sorted(planned(engine)) if d >= third)
    with engine.connect() as conn:
        ident = conn.execute(
            select(plan_session.c.id).where(plan_session.c.date == changed)
        ).scalar_one()
    own(engine, ident, changed, "My run", "Run")
    before = planned(engine)
    done = choose(engine, sunday, MONDAY + timedelta(weeks=1), "again")
    after = planned(engine)
    assert after[third + timedelta(days=2)] == "Bike ride"
    assert after[changed] != "My run" and done["replaces_own"] == 1
    assert len(after) == 46
    plan_revision.revert(engine, done["revision"], author="portal", today=sunday)
    assert planned(engine) == before


def test_no_question_once_the_week_has_begun_or_another_plan_took_over(engine):
    start(engine)
    second = MONDAY + timedelta(weeks=1)
    with engine.connect() as conn:
        ident = conn.execute(
            select(plan_session.c.id).where(plan_session.c.date == second + timedelta(days=1))
        ).scalar_one()
    plan_model.move_session(
        engine,
        session_id=ident,
        day=second + timedelta(days=4),
        reason="t",
        author="athlete",
    )
    assert ready_steps.question(engine, second)  # Monday: nothing has begun
    assert ready_steps.question(engine, second + timedelta(days=2)) is None

    sunday = second + timedelta(days=6)
    assert ready_steps.question(engine, sunday)
    with engine.connect() as conn:
        ahead = conn.execute(select(plan_session.c.id).where(plan_session.c.date > sunday))
        gone = [{"id": r.id, "remove": True} for r in ahead]
    plan_revision.apply(
        engine,
        reason="t",
        author="portal",
        cause={"kind": "build"},
        today=sunday,
        horizon_end=sunday + timedelta(days=14),
        sessions=gone,
    )
    assert ready_steps.question(engine, sunday) is None
