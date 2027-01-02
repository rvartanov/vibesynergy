"""Ready-made plans (#430): the shipped content, fitting and applying with undo."""

from __future__ import annotations

import re
import tomllib
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from tests_helpers import add_race

from vibesynergy.query import (
    plan_model,
    plan_revision,
    ready_plans,
    template_season,
    workout_library,
    workout_method,
)
from vibesynergy.store import db
from vibesynergy.store.schema import plan_session, plan_week

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2027, 1, 6)  # a Wednesday
NEXT_MONDAY = date(2027, 1, 11)
DAYS = (1, 3, 5, 6)


@pytest.fixture
def engine(tmp_path):
    found = db.create_db_engine(tmp_path / "t.db")
    db.upgrade(found)
    return found


def limits_of(role: str, sport: str) -> dict:
    text = (ROOT / "docs/kb/season-method.md").read_text(encoding="utf-8")
    block = re.search(r"```toml\n(.*?)```", text, re.S)
    assert block
    return tomllib.loads(block[1])["limits"][sport][role]


def _ceiling(most: dict, week: dict) -> float:
    return most.get(week["kind"], most.get(week["phase"], most.get("default", 999)))


@pytest.mark.parametrize("key", ["run-10k", "run-half", "ride-base"])
def test_content_follows_the_knowledge_base(key):
    plan = ready_plans.load()[key]
    assert plan["version"] >= 1 and plan["sources"]
    assert plan["weeks"] == len(plan["week"])
    assert (ROOT / f"docs/plan-methods/method-{plan['method']}.md").is_file()
    for text in (plan["name"], plan["summary"]):
        assert text["nl"] and text["en"]
    method = workout_method.seed_method()
    longest = 0
    for week in plan["week"]:
        for s in week["sessions"]:
            assert s["role"] in ready_plans.ROLES
            workout_library.render(s["template"], "nl", method, **s["params"])
            if s["role"] == "long":
                minutes = s["params"]["minutes"]
                rule = limits_of("long", plan["sport"])
                assert rule["min"] <= minutes <= _ceiling(rule["max"], week)
                if week["kind"] == "load":
                    assert minutes - longest <= rule["grow"]["step"] or not longest
                    longest = max(longest, minutes)


def test_placing_keeps_the_long_day_and_drops_the_lowest_priority():
    sessions = ready_plans.load()["run-10k"]["week"][4]["sessions"]
    placed = ready_plans.place(sessions, [1, 3, 5], long_day=5)
    by_role = {s["role"]: d for d, s in placed}
    assert by_role["long"] == 5
    assert set(by_role) == {"long", "key", "easy"}
    assert len({d for d, _ in placed}) == 3


def test_too_few_weeks_or_days_greys_the_plan(engine, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")  # with the plans toward a race
    race = NEXT_MONDAY + timedelta(weeks=8, days=5)
    choice = ready_plans.Choice(days=DAYS, long_day=5, race=race)
    found = {p["id"]: p for p in ready_plans.catalogue(engine, None, TODAY, choice, "nl")}
    assert found["run-10k"]["reason"] == {"key": "weeks", "need": 10, "have": 9}
    assert found["ride-base"]["reason"] is None
    few = ready_plans.Choice(days=(1, 5), long_day=5)
    assert ready_plans.unfit(ready_plans.load()["ride-base"], few, TODAY) == {
        "key": "days",
        "need": 3,
        "have": 2,
    }


def test_the_sources_read_as_titles_and_studies(engine, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")  # with the plans toward a race
    choice = ready_plans.Choice(days=DAYS, long_day=5)
    for lang, title in (("nl", "Methode: Piramidaal"), ("en", "Method: Pyramidal")):
        plan = next(
            p
            for p in ready_plans.catalogue(engine, None, TODAY, choice, lang)
            if p["id"] == "run-10k"
        )
        assert plan["sources"][0] == title
        assert plan["sources"][-1].startswith("Casado et al. 2022")
        assert not {"method-pyramidal", "season-method"} & set(plan["sources"])


def test_a_race_date_counts_back_and_keeps_race_day_free(engine):
    race = date(2027, 3, 20)  # a Saturday
    choice = ready_plans.Choice(days=DAYS, long_day=5, race=race)
    done = ready_plans.apply(
        engine, None, TODAY, "run-10k", choice, author="portal", reason="t", dry_run=True
    )
    assert done["revision"] is None and done["replaces"] == 0
    assert done["weeks"][-1]["monday"] == "2027-03-15"
    assert all(s["date"] < race.isoformat() for s in done["weeks"][-1]["sessions"])
    assert plan_model.current_plan_id(engine) is None  # a preview writes nothing


def planned(engine) -> dict[str, str]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.id, plan_session.c.name).where(plan_session.c.status == "planned")
        )
        return {r.id: r.name for r in rows}


def test_apply_replaces_the_plan_and_undo_restores_it(engine):
    choice = ready_plans.Choice(days=DAYS, long_day=5)
    first = ready_plans.apply(engine, None, TODAY, "run-half", choice, author="portal", reason="a")
    assert first["start"] == NEXT_MONDAY.isoformat()
    before = planned(engine)
    assert before and ready_plans.active(engine, TODAY)

    second = ready_plans.apply(
        engine, None, TODAY, "ride-base", choice, author="portal", reason="b"
    )
    assert second["replaces"] == len(before)
    assert not [sid for sid in planned(engine) if sid.endswith(":run")]
    with engine.connect() as conn:
        hours = conn.execute(
            select(plan_week.c.hours).order_by(plan_week.c.monday.desc()).limit(1)
        ).scalar()
    assert not hours  # the replaced plan's later weeks are empty

    flags = plan_revision.get(engine, second["revision"])["flags"]
    assert not [f for f in flags if f["kind"] == "no_clear_cause"]
    plan_revision.revert(engine, second["revision"], author="portal", today=TODAY)
    assert planned(engine) == before
    plan_revision.revert(engine, first["revision"], author="portal", today=TODAY)
    assert planned(engine) == {}
    assert not ready_plans.active(engine, TODAY)


def test_a_fixed_moment_stays(engine):
    choice = ready_plans.Choice(days=DAYS, long_day=5)
    ready_plans.apply(engine, None, TODAY, "run-10k", choice, author="portal", reason="a")
    kept = plan_model.set_session(
        engine,
        session_id=None,
        day=NEXT_MONDAY + timedelta(days=2),
        name="Club swim",
        sport="Swim",
        description="- 45m free",
        template={"id": "fixed"},
        reason="t",
        author="portal",
    )["session_id"]
    ready_plans.apply(engine, None, TODAY, "ride-base", choice, author="portal", reason="b")
    assert kept in planned(engine)


def test_a_session_that_stays_keeps_its_id(engine):
    choice = ready_plans.Choice(days=DAYS, long_day=5)
    ready_plans.apply(engine, None, TODAY, "run-10k", choice, author="portal", reason="a")
    from_day = NEXT_MONDAY + timedelta(days=5)
    wanted = next(i for i in planned(engine) if f":{from_day.isoformat()}:run" in i)
    # Linked to the calendar (a fixed moment), and moved from the day the new plan wants.
    plan_model.set_session(
        engine,
        session_id=wanted,
        day=NEXT_MONDAY + timedelta(days=1),
        name="Club run",
        sport="Run",
        description="- 45m Z2 HR",
        template={"id": "fixed"},
        reason="t",
        author="portal",
    )
    ready_plans.apply(engine, None, TODAY, "run-half", choice, author="portal", reason="b")
    after = planned(engine)
    assert after[wanted] == "Club run"
    assert f"{wanted}-2" in after


def test_a_race_further_away_fills_the_weeks_before(engine):
    race = NEXT_MONDAY + timedelta(weeks=15, days=6)  # six weeks more than the plan has
    choice = ready_plans.Choice(days=DAYS, long_day=5, race=race)
    done = ready_plans.apply(engine, None, TODAY, "run-10k", choice, author="portal", reason="t")
    assert (done["start"], done["lead"], len(done["weeks"])) == (NEXT_MONDAY.isoformat(), 6, 16)
    own = done["weeks"][6:]
    lead = done["weeks"][:6]
    assert [w["kind"] for w in lead] == ["load", "recovery", "load", "load", "load", "recovery"]
    assert all(w["sessions"] for w in lead)
    # The level of the plan's own first block, not more.
    assert max(w["seconds"] for w in lead) <= max(w["seconds"] for w in own[:4])
    exact = ready_plans.Choice(days=DAYS, long_day=5, race=race - timedelta(weeks=6))
    assert (
        ready_plans.apply(
            engine, None, TODAY, "run-10k", exact, author="portal", reason="t", dry_run=True
        )["lead"]
        == 0
    )


def test_a_race_more_than_a_year_away(engine):
    race = NEXT_MONDAY + timedelta(weeks=60, days=6)
    choice = ready_plans.Choice(days=DAYS, long_day=5, race=race)
    done = ready_plans.apply(engine, None, TODAY, "run-10k", choice, author="portal", reason="t")
    assert done["revision"] and len(done["weeks"]) == 61


def test_the_race_to_plan_around(engine, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")  # with the plans toward a race
    assert ready_plans.main_race(engine, TODAY) is None
    add_race(engine, "Past run", TODAY - timedelta(days=9), "A", kind="race", sport="run")
    add_race(engine, "Swim", TODAY + timedelta(days=20), "A", kind="race", sport="swim")
    assert ready_plans.main_race(engine, TODAY) is None
    add_race(engine, "Town run", TODAY + timedelta(days=30), "C", kind="race", sport="run")
    found = ready_plans.main_race(engine, TODAY)
    assert found and found["name"] == "Town run"
    main = TODAY + timedelta(days=90)
    add_race(engine, "Spring half", main, "A", kind="race", sport="run")
    assert ready_plans.main_race(engine, TODAY) == {"name": "Spring half", "date": main.isoformat()}


def test_with_plan_templates_on_the_plans_toward_a_race_make_way(engine, monkeypatch):
    """The plan form makes those plans; ride base and walking and running stay to choose."""
    add_race(engine, "Town run", TODAY + timedelta(days=90), "A", kind="race", sport="run")
    choice = ready_plans.Choice(days=DAYS, long_day=5)
    monkeypatch.setenv(template_season.ENV, "0")
    fixed = {"run-10k", "run-half"}
    assert {p["id"] for p in ready_plans.catalogue(engine, None, TODAY, choice, "nl")} == set(
        ready_plans.load()
    )
    monkeypatch.delenv(template_season.ENV)
    left = {p["id"] for p in ready_plans.catalogue(engine, None, TODAY, choice, "nl")}
    assert left == set(ready_plans.load()) - fixed and {"ride-base", "run-start"} <= left
    assert ready_plans.main_race(engine, TODAY) is None  # no plan for a running race is offered


def test_a_running_plan_toward_a_race_stays_with_plan_templates_on(engine, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")
    choice = ready_plans.Choice(days=DAYS, long_day=5)
    done = ready_plans.apply(engine, None, TODAY, "run-10k", choice, author="portal", reason="a")
    before = planned(engine)
    monkeypatch.delenv(template_season.ENV)
    assert planned(engine) == before and ready_plans.active(engine, TODAY)
    plan_revision.revert(engine, done["revision"], author="portal", today=TODAY)
    assert planned(engine) == {}
