"""The one plan form behind the switch of the plan templates (#1189): its goals and methods,
what starting again and keeping only answers do, the undo, and the settings tool of the
connected AI apps. All names, dates and data are synthetic."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_plan_preview import _mcp
from test_share import public  # noqa: F401  (a fixture)
from test_template_season import (
    HALF,
    MONDAY,
    TODAY,
    _apply,
    _choose,
    _out_of_reach,
    _plan,
    _record,
    _settings,
    _trained,
    _waiting,
)
from tests_helpers import add_race

from vibesynergy.coach_runner import functions, replan
from vibesynergy.mcp import roles
from vibesynergy.portal import share
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    chat_results,
    kb_seeds,
    plan_builder,
    plan_changes,
    plan_model,
    plan_revision,
    plan_start,
    plan_templates,
    plan_texts,
    season_chart,
    template_season,
)
from vibesynergy.store.schema import coach_decision_log

LATER = MONDAY + timedelta(weeks=3, days=2)
NEXT = MONDAY + timedelta(weeks=4)


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setenv(template_season.ENV, "1")


def _stored(rt) -> dict[str, Any]:
    return plan_builder.chosen_settings(rt.settings.data_dir)


def _said(day: date, again: date | None = None, **run: Any) -> dict[str, Any]:
    more = {"again": again.isoformat()} if again else {}
    return {"day": day.isoformat(), "run": run, **more}


def _edit(**settings: Any) -> list[dict[str, Any]]:
    return [{"subject": "settings", "settings": settings}]


def _look(rt, day: date, **settings: Any) -> dict[str, Any]:
    return plan_changes.preview(rt.engine, rt.settings.data_dir, day, _edit(**settings))


def _commit(rt, day: date, **settings: Any) -> dict[str, Any]:
    who = {"author": "portal", "builder_author": "athlete", "reason": "changed in the portal"}
    return plan_changes.commit(rt, _edit(**settings), today=day, **who)


def _under_way(rt) -> None:
    """A half marathon plan from a template, begun on ``MONDAY``."""
    _settings(rt, **HALF)
    _choose(rt, starting_point=_said(TODAY, longest=60, week=150, quality=15))
    _apply(rt)


# --- the starting point: again ----------------------------------------------------------------


def test_again_is_a_monday():
    given = _said(TODAY, MONDAY, longest=60)
    kept = plan_builder.validate({"starting_point": given})["starting_point"]
    assert kept["again"] == MONDAY.isoformat()
    for wrong in (TODAY.isoformat(), "soon", 5):
        with pytest.raises(ValueError):
            plan_builder.validate({"starting_point": {**given, "again": wrong}})


def test_a_plan_under_way_starts_again_from_the_new_answers(runtime):
    _under_way(runtime)
    said = _said(LATER, NEXT, longest=40, week=90, quality=0)
    seen = _look(runtime, LATER, starting_point=said)
    assert seen["template"]["fresh"] and seen["template"]["first"] == NEXT.isoformat()
    assert seen["template"]["starts"]["run"] == {
        "longest": 40,
        "week": 90,
        "quality": 0,
        "said": ["longest", "quality", "week"],
    }
    assert _record(runtime)["first"] == MONDAY.isoformat()  # a look changes nothing
    done = _commit(runtime, LATER, starting_point=said)
    assert done["revision"]
    record = _record(runtime)
    assert (record["first"], record["sports"]["run"]["longest"]) == (NEXT.isoformat(), 40)
    # Once: a later build goes on from there.
    after = NEXT + timedelta(days=9)
    season = template_season.answer(runtime.engine, runtime.settings.data_dir, after).season
    assert season is not None and season[template_season.RECORD]["first"] == NEXT.isoformat()


def test_a_plan_of_the_week_calculation_can_start_again_from_a_template(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    _settings(runtime, **{**HALF, "builder": ""})
    _apply(runtime)
    assert template_season.stored(runtime.engine, "season") is None
    without = _look(runtime, LATER, builder="template", starting_point=_said(LATER, longest=60))
    assert (without.get("template") or {}).get("kind") != "template"
    said = _said(LATER, NEXT, longest=60, week=150, quality=15)
    assert _commit(runtime, LATER, builder="template", starting_point=said)["revision"]
    assert _record(runtime)["kind"] == "template"


def test_undo_brings_back_the_plan_and_the_settings(runtime):
    _under_way(runtime)
    before, plan = _stored(runtime), _plan(runtime)
    said = _said(LATER, NEXT, longest=40, week=90, quality=0)
    done = _commit(runtime, LATER, starting_point=said, hours_max=6)
    assert _stored(runtime) != before and _plan(runtime) != plan
    shown = plan_revision.get(runtime.engine, done["revision"])
    assert template_season.CHOICE not in shown["cause"]  # for the undo, not to read
    plan_revision.revert(runtime.engine, done["revision"], author="athlete", today=LATER)
    template_season.restore(runtime.engine, runtime.settings.data_dir, done["revision"])
    assert _stored(runtime) == before and _plan(runtime) == plan


def test_undo_leaves_a_newer_choice(runtime):
    _under_way(runtime)
    said = _said(LATER, NEXT, longest=40, week=90, quality=0)
    done = _commit(runtime, LATER, starting_point=said, hours_max=6)
    _choose(runtime, hours_max=7)
    plan_revision.revert(runtime.engine, done["revision"], author="athlete", today=LATER)
    template_season.restore(runtime.engine, runtime.settings.data_dir, done["revision"])
    assert _stored(runtime)["hours_max"] == 7
    assert _stored(runtime)["starting_point"]["day"] == TODAY.isoformat()


def _undo(rt, revision: int, day: date = LATER) -> None:
    plan_revision.revert(rt.engine, revision, author="athlete", today=day)
    template_season.restore(rt.engine, rt.settings.data_dir, revision)


def test_undo_after_going_on_brings_the_settings_back_too(runtime):
    _under_way(runtime)
    before, plan = _stored(runtime), _plan(runtime)
    done = _commit(runtime, LATER, hours_max=5, training_days=[0, 2, 4, 6])
    assert done["revision"] and _stored(runtime)["hours_max"] == 5
    _undo(runtime, done["revision"])
    assert _stored(runtime) == before and _plan(runtime) == plan


def test_a_change_that_waited_for_another_revision_can_be_undone_whole(runtime, monkeypatch):
    _under_way(runtime)
    before = _stored(runtime)
    _choose(runtime, hours_max=5, training_days=[0, 2, 4, 6])
    choice = template_season.choice(before, _stored(runtime))
    with monkeypatch.context() as busy:
        busy.setattr(replan, "running", lambda rt: {"revision": 1})
        who = {"author": "athlete", "today": LATER}
        out = plan_changes.follow(runtime, settings=["hours_max"], choice=choice, **who)
    assert out["behind"] and out["revision"] is None
    released = replan.release(runtime, datetime.fromisoformat(f"{LATER}T12:00:00+00:00"))
    revision = released["follow"]["revision"]
    assert revision and _stored(runtime) != before
    _undo(runtime, revision)
    assert _stored(runtime) == before


def test_a_revision_keeps_its_cause_to_what_each_reader_may_see(public):  # noqa: F811
    rt, client = public
    _under_way(rt)
    since = datetime.fromisoformat("2020-01-01T00:00:00+00:00")
    said = _said(LATER, NEXT, longest=40, week=90, quality=0)
    revision = _commit(rt, LATER, starting_point=said, hours_max=6)["revision"]
    code, _ = share.create(rt.engine, "person-a", ["coach"])
    feed = client.get(f"/vibesynergy/share/{code}/api/coach/feed")
    assert feed.status_code == 200 and "plan.revision" in feed.text
    roles.set_role(rt.engine, "agent-a", roles.PRIMARY)
    with rt.engine.connect() as conn:
        rows = conn.execute(select(coach_decision_log.c.meta))
        logged = [r.meta for r in rows if (r.meta or {}).get("plan")]
    readers = {
        "feed": feed.json(),
        "coach log": logged,  # as stored: every reader of the log gets it from here
        "changes": _mcp(rt, "agent-a", "vibesynergy_changes"),
        "revisions": _mcp(rt, "agent-a", "vibesynergy_plan_revisions"),
        "one revision": plan_revision.get(rt.engine, revision),
        "list": plan_revision.latest(rt.engine, 5),
        "notice": plan_revision.applied_since(rt.engine, since),
    }
    for name, found in readers.items():
        text = json.dumps(found, default=str).replace('\\"', '"')
        assert "settings" in text, name
        for key in ("choice", "builder", "starting_point"):
            assert f'"{key}": {{' not in text, (name, key)


# --- again counts once ---------------------------------------------------------------------------


def test_again_is_used_up_by_the_plan_it_makes(runtime):
    _under_way(runtime)
    said = _said(LATER, NEXT, longest=40, week=90, quality=0)
    _commit(runtime, LATER, starting_point=said)
    assert "again" not in _stored(runtime)["starting_point"]
    assert _stored(runtime)["starting_point"]["run"]["longest"] == 40


def _by_the_coach(rt, monkeypatch, day: date, **settings: Any) -> int:
    """The athlete applies a concept of the AI coach that came from the plan form."""
    text = "Easy.\n\nMain set\n- 45m Z2 HR"
    session = {"date": NEXT + timedelta(days=1), "sport": "Run", "name": "Made-up easy run"}
    made = plan_revision.apply(
        rt.engine,
        reason="from the chat",
        author="portal",
        cause={"kind": "concept"},
        today=day,
        horizon_end=day + timedelta(days=14),
        sessions=[{**session, "description": text}],
    )
    answers = {"details": {"settings": settings}}
    monkeypatch.setattr(chat_results, "form_answers", lambda engine, concept: answers)
    chat_results.save_choices(rt, {}, today=day, revision=made["revision"])
    return made["revision"]


def test_a_small_change_after_the_plan_of_the_coach_goes_on_with_that_plan(runtime, monkeypatch):
    kb_seeds.sync(runtime.engine, create_only=True)
    _under_way(runtime)
    before = _stored(runtime)
    said = _said(LATER, NEXT, longest=40, week=90, quality=0)
    revision = _by_the_coach(runtime, monkeypatch, LATER, starting_point=said, builder="template")
    assert "again" not in _stored(runtime)["starting_point"]
    for day in (LATER, NEXT + timedelta(weeks=2, days=2)):
        seen = _look(runtime, day, hours_max=7)
        assert not (seen.get("template") or {}).get("fresh"), day
        # Another time from the start is still the athlete's to choose.
        monday = template_season.next_start(day)
        fresh = _look(runtime, day, starting_point=_said(day, monday, longest=40, week=90))
        assert fresh["template"]["fresh"], day
    _undo(runtime, revision)
    assert _stored(runtime) == before
    assert _record(runtime)["kind"] == "template"


# --- something keeps a template from being used ---------------------------------------------


def _with_another_main_race(rt, **more: Any) -> dict[str, Any]:
    """A half marathon with answers about the start, and a main race before it."""
    race = _settings(rt, plan=False, **{**HALF, "starting_point": _said(TODAY), **more})
    add_race(rt.engine, "Made-up Early", race - timedelta(weeks=3), "A", sport="run")
    return _look(rt, TODAY, tests=False)


def test_a_season_a_template_cannot_hold_waits_for_the_athlete(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    seen = _with_another_main_race(runtime)
    blocked = seen["stays"]["blocked"]
    assert seen["error"] and not seen.get("weeks")
    assert blocked["what"] == ["een andere wedstrijd vóór je hoofdwedstrijd"]
    assert blocked["leave_out"]["what"] == [template_season.RACE_BETWEEN]
    assert blocked["calendar"] and not blocked["settings"]
    with pytest.raises(plan_changes.ChangeError):
        _commit(runtime, TODAY, tests=False)
    assert plan_model.current_plan_id(runtime.engine) is None

    # Left out: the plan follows the answers, and says what it does not count on.
    leave = blocked["leave_out"]
    without = _look(runtime, TODAY, leave_out=leave)
    assert without["template"]["kind"] == "template" and without["first_weeks"]
    assert any("uit je schema weggelaten" in w.get("text", "") for w in without["warnings"])
    # Or knowingly as it was worked out before.
    former = _look(runtime, TODAY, builder=None)
    assert former["weeks"] and (former.get("template") or {}).get("kind") != "template"

    _commit(runtime, TODAY, leave_out=leave)
    assert template_season.stored(runtime.engine, plan_model.current_plan_id(runtime.engine))
    # A later change of a setting goes on with that choice.
    assert not _look(runtime, TODAY, training_days=[0, 2, 4, 6]).get("stays")


def test_what_is_left_out_counts_for_that_goal_and_those_things_only(runtime):
    leave = _with_another_main_race(runtime)["stays"]["blocked"]["leave_out"]
    more = _look(runtime, TODAY, leave_out=leave, calm_start=True)
    blocked = more["stays"]["blocked"]
    assert blocked["leave_out"]["what"] == sorted(
        [template_season.CALM_START, template_season.RACE_BETWEEN]
    )
    assert blocked["settings"]
    other = _look(runtime, TODAY, leave_out=leave, method="polarised")
    assert other["stays"]["blocked"]["leave_out"]["goal"] != leave["goal"]
    checked = plan_builder.validate({"leave_out": leave})
    assert checked == {"leave_out": leave}
    assert plan_builder.validate({"leave_out": None}, removals=True) == {"leave_out": None}
    for wrong in (
        5,
        {},
        {**leave, "what": []},
        {**leave, "what": ["hours"]},
        {**leave, "goal": "x"},
    ):
        with pytest.raises(ValueError):
            plan_builder.validate({"leave_out": wrong})


def test_too_little_time_is_said_with_what_is_in_the_way(runtime):
    """Leaving the race out is not enough here, so that is not offered as if it were."""
    blocked = _with_another_main_race(runtime, weeks=6)["stays"]["blocked"]
    assert blocked["leave_out"] is None and len(blocked["what"]) == 2
    assert plan_texts.unfit([template_season.NOT_ENOUGH], "nl") in blocked["what"]


def test_what_a_plan_cannot_go_without_has_no_way_to_leave_it_out(runtime):
    seen = _with_another_main_race(runtime, hours_min=1, hours_max=1.5)
    blocked = seen["stays"]["blocked"]
    assert blocked["leave_out"] is None and "minder uren per week" in blocked["what"][1]


def test_the_ai_coach_hears_that_the_athlete_knows_there_is_too_little_time(runtime):
    key = _no_time(runtime)["stays"]["short_of_goal"]
    details = functions.clean_details({"settings": {"short_of_goal": key}})
    said = functions.plan_describe({"details": details}, {"options": {}})
    assert "het doel is nu niet haalbaar" in said and key not in said


# --- not enough time for the goal --------------------------------------------------------------


NOTHING = {"longest": 0, "week": 0, "quality": 0}


def _no_time(rt, **chosen: Any) -> dict[str, Any]:
    """A 5 km in six weeks from nothing, or another goal there is not enough time for."""
    wanted = {"weeks": 6, "distance": "5k", "starting_point": _said(TODAY, **NOTHING), **chosen}
    _settings(rt, plan=False, **wanted)
    return _look(rt, TODAY, tests=False)


def test_a_plan_short_of_the_goal_counts_for_that_plan_only(runtime):
    stays = _no_time(runtime)["stays"]
    before = _stored(runtime)
    done = _commit(runtime, TODAY, short_of_goal=stays["short_of_goal"])
    made = template_season.stored(runtime.engine, plan_model.current_plan_id(runtime.engine))
    assert done["revision"] and made and made["short"]
    assert "short_of_goal" not in _stored(runtime)
    # Before it begins, a change of a setting goes on with the plan as it was chosen.
    kept = _look(runtime, TODAY, training_days=[0, 2, 4, 6])
    assert not kept.get("stays") and kept["template"]["outlook"]["state"] == "not_enough"
    # Starting again asks again.
    again = _look(runtime, TODAY, starting_point=_said(TODAY, MONDAY, **NOTHING))
    assert again["stays"]["short_of_goal"] == stays["short_of_goal"]
    _undo(runtime, done["revision"], TODAY)
    assert _stored(runtime) == before


def test_a_plan_short_of_the_goal_keeps_saying_so(runtime):
    def chart() -> str | None:
        season = season_chart.season(runtime.engine, TODAY, data_dir=runtime.settings.data_dir)
        return season.get("short")

    stays = _no_time(runtime)["stays"]
    seen = _look(runtime, TODAY, short_of_goal=stays["short_of_goal"])
    assert seen["template"]["outlook"]["state"] == "not_enough" and seen["first_weeks"]
    assert chart() is None
    _commit(runtime, TODAY, short_of_goal=stays["short_of_goal"])
    assert "haalt je doel niet: " in str(chart()) and "weken tot de wedstrijd" in str(chart())
    _settings(runtime, plan=False, **HALF)
    _apply(runtime)
    assert chart() is None


def test_without_enough_time_the_page_gets_what_does_work(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    found = _no_time(runtime)["stays"]["no_time"]
    assert any("weken tot de wedstrijd" in x for x in found["lacks"]) and "shorter" not in found
    assert found["first_steps"]["plan"] == "run-start" and found["first_steps"]["minutes"] > 0
    assert date.fromisoformat(found["from"]) > MONDAY + timedelta(weeks=6)
    fit = _said(TODAY, longest=100, week=350, quality=25)
    ten = _no_time(runtime, weeks=10, distance="marathon", hours_max=12, starting_point=fit)
    found = ten["stays"]["no_time"]
    assert found["shorter"] == {"name": "halve marathon", "race": {"distance_m": 21097.5}}
    assert "first_steps" not in found


def test_what_a_goal_lacks_is_said_in_whole_minutes():
    lacks = [{"code": "minutes", "reached": 536.7, "wanted": 540}]
    assert plan_texts.lacks(lacks, "en") == ["fullest week 536 of 540 minutes"]


def test_a_triathlon_without_enough_time_gets_a_shorter_one_too(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    fit = {"longest": 60, "week": 150, "quality": 10}
    said = {"day": TODAY.isoformat(), "run": fit, "ride": {**fit, "longest": 90}, "swim": fit}
    tri = {"sport": "triathlon", "method": "friel", "hours_max": 12, "starting_point": said}
    found = _no_time(runtime, weeks=10, distance="full", **tri)["stays"]["no_time"]
    race = found["shorter"]["race"]
    legs = [leg["distance_m"] for leg in race["legs"] if leg["sport"] != "transition"]
    assert race["format"] == "triathlon" and "triatlon" in found["shorter"]["name"]
    distances = {750: "sprint", 1500: "olympic", 1900: "middle"}
    # It really works: a season is made for it.
    _settings(runtime, plan=False, weeks=10, distance=distances[legs[0]], **tri)
    assert not _look(runtime, TODAY, tests=False).get("stays")


# --- only answers -------------------------------------------------------------------------------


def test_only_answers_on_a_plan_under_way_are_kept_and_nothing_is_built(runtime):
    _under_way(runtime)
    plan = _plan(runtime)
    said = _said(LATER, longest=40, week=90)
    assert _look(runtime, LATER, starting_point=said)["answers_only"]
    done = _commit(runtime, LATER, starting_point=said)
    assert done["answers_only"] and done["revision"] is None and done["queued"] is None
    assert _stored(runtime)["starting_point"]["run"] == {"longest": 40, "week": 90}
    assert _plan(runtime) == plan


def test_only_answers_do_not_store_the_lighter_weeks_that_wait(runtime):
    back, waiting = _out_of_reach(runtime)
    plan = _plan(runtime)
    assert _commit(runtime, back, starting_point=_said(back, longest=30))["revision"] is None
    assert _plan(runtime) == plan
    assert [p["id"] for p in _waiting(runtime)] == [waiting["id"]]


def test_a_plan_that_has_not_begun_follows_the_answers(runtime):
    _settings(runtime, **HALF)
    _apply(runtime)
    said = _said(TODAY, longest=90, week=240, quality=20)
    done = _commit(runtime, TODAY, starting_point=said)
    assert done["revision"] and _record(runtime)["sports"]["run"]["longest"] == 90


def test_answers_alone_make_no_first_plan_unless_they_say_when(runtime):
    _settings(runtime, plan=False, **HALF)
    assert _commit(runtime, TODAY, starting_point=_said(TODAY, longest=60))["revision"] is None
    assert plan_model.current_plan_id(runtime.engine) is None
    assert _commit(runtime, TODAY, starting_point=_said(TODAY, MONDAY, longest=60))["new_plan"]


# --- the preview ----------------------------------------------------------------------------


def test_the_preview_of_a_first_plan_says_where_you_start_and_the_outlook(runtime):
    _trained(runtime)
    race = MONDAY + timedelta(weeks=19, days=6)
    made = add_race(runtime.engine, "Made-up Half", race, sport="run", distance_m=21.1 * 1000)
    seen = _look(
        runtime,
        TODAY,
        goal={"race": made},
        sport="run",
        distance="half",
        method="pyramidal",
        hours_max=8,
        builder="template",
        starting_point=_said(TODAY, MONDAY, quality=15),
    )
    assert seen["new_plan"] and seen["glance"] and not seen["error"]
    template = seen["template"]
    assert template["kind"] == "template" and template["starts"]["run"]["longest"] == 75
    assert template["outlook"]["state"] in ("on_course", "tight") and template["asks"]["run"] > 0


def test_the_preview_says_why_no_template_fits(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    _settings(runtime, plan=False, **{**HALF, "method": "maf"})
    said = _said(TODAY, MONDAY, longest=60)
    seen = _look(runtime, TODAY, starting_point=said)
    assert (
        seen["template"]["kind"] == "weeks" and seen["template"]["why"] == "deze trainingsmethode"
    )


def test_without_the_choice_for_a_template_the_preview_is_as_it_was(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    _settings(runtime, **{**HALF, "builder": ""})
    assert not {"template", "answers_only"} & set(_look(runtime, TODAY, hours_max=7))


def test_the_preview_has_the_sessions_of_the_first_weeks(runtime):
    _under_way(runtime)
    said = _said(LATER, NEXT, longest=40, week=90, quality=0)
    weeks = _look(runtime, LATER, starting_point=said)["first_weeks"]
    assert [w["monday"] for w in weeks] == [str(NEXT + timedelta(weeks=n)) for n in range(4)]
    _commit(runtime, LATER, starting_point=said)
    made = {(str(d), name) for d, name in _sessions(runtime, NEXT, NEXT + timedelta(days=27))}
    seen = [s for w in weeks for s in w["sessions"]]
    assert {(s["date"], s["name"]) for s in seen} == made
    assert all(s["sport"] and s["seconds"] for s in seen)
    assert "first_weeks" not in _look(runtime, NEXT + timedelta(days=2), hours_max=6)


def _sessions(rt, first: date, last: date) -> list[Any]:
    from vibesynergy.store.schema import plan_session as t

    where = (t.c.date.between(first, last), t.c.status == "planned")
    with rt.engine.connect() as conn:
        return [(r.date, r.name) for r in conn.execute(select(t.c.date, t.c.name).where(*where))]


def test_the_preview_says_when_nothing_would_be_stored(runtime):
    _under_way(runtime)
    same = _look(runtime, TODAY, hours_max=_stored(runtime)["hours_max"])
    assert same["unchanged"] and not any(same["counts"].values())
    assert not _look(runtime, TODAY, hours_max=5)["unchanged"]


# --- the goals and methods of the form ----------------------------------------------------------


def _race(rt, name: str, weeks: int, **more: Any) -> str:
    return add_race(rt.engine, name, MONDAY + timedelta(weeks=weeks, days=6), **more)


def _goals(rt, today: date = TODAY) -> dict[str, dict[str, Any]]:
    found = plan_start.form(rt.engine, rt.settings.data_dir, today, "en")
    return {g["name"]: g for g in found["goals"]}


def test_each_goal_begins_with_the_method_recommended_first(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    _race(runtime, "Made-up Ten", 20, sport="run", distance_m=10 * 1000)
    metres = {"swim": 1500, "ride": 40000, "run": 10000}
    legs = [{"sport": s, "distance_m": m, "goal_time": None} for s, m in metres.items()]
    more = {"sport": "multisport", "format": "triathlon", "distance_m": 51500, "legs": legs}
    _race(runtime, "Half Made-up Lake", 24, **more)  # its distance counts, not its name
    goals = _goals(runtime)
    assert goals["Made-up Ten"]["method"] == "pyramidal"
    assert goals["Half Made-up Lake"]["method"] == "friel"
    assert goals["Half Made-up Lake"]["distance"] == "olympic"


def test_a_goal_without_a_template_says_why(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    _race(runtime, "Made-up Ten", 0, sport="run", distance_m=10 * 1000, priority="A")
    _race(runtime, "Made-up Half", 20, sport="run", distance_m=21.1 * 1000)
    _race(runtime, "Made-up Ultra", 30, sport="run", distance_m=80 * 1000)
    _race(runtime, "Made-up Trail", 31, sport="trail", distance_m=21.1 * 1000)
    goals = _goals(runtime)
    assert goals["Made-up Ultra"]["reason"] == "goal"
    assert goals["Made-up Trail"]["reason"] is None  # as on the road
    # A main race before it is no reason to grey a goal, but the form says it beforehand.
    assert goals["Made-up Half"]["reason"] is None
    assert "another race before your main race" in goals["Made-up Half"]["lacks"]
    assert goals["Made-up Ten"]["reason"] is goals["Made-up Ten"]["lacks"] is None
    assert _goals(runtime, MONDAY)["Made-up Ten"]["reason"] == "too_close"


def test_only_methods_with_key_sessions_for_the_goal_are_offered(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    _race(runtime, "Made-up Half", 20, sport="run", distance_m=21.1 * 1000)
    _race(runtime, "Made-up Full", 30, sport="triathlon", distance_m=226 * 1000)
    goals = _goals(runtime)
    fits = {name: [m["id"] for m in g["methods"] if not m["reason"]] for name, g in goals.items()}
    # Friel has key sessions for a triathlon only, though a run has sizes with the same names.
    running = ["8020", "polarised", "pyramidal"]
    assert fits == {"Made-up Half": running, "Made-up Full": ["friel"]}
    assert any(m["reason"] == "method" for m in goals["Made-up Half"]["methods"])
    kb = plan_templates.load(None)
    for goal in kb["goals"]:
        assert any(template_season.has_template(kb, goal, m) for m in kb["methods"])


def test_the_form_says_that_a_plan_for_this_goal_is_under_way(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    ident = _race(runtime, "Made-up Half", 19, sport="run", distance_m=21.1 * 1000)
    _settings(runtime, **{**HALF, "goal": {"race": ident}})
    _apply(runtime)

    def running(day: date) -> Any:
        methods = _goals(runtime, day)["Made-up Half"]["methods"]
        return next(m["under_way"] for m in methods if m["id"] == "pyramidal")

    assert running(TODAY) is None
    assert running(LATER) == {"since": MONDAY.isoformat(), "template": True}


def test_the_plans_without_a_race_stay_and_the_fixed_ones_go(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    found = plan_start.form(runtime.engine, runtime.settings.data_dir, TODAY, "en")
    assert [p["id"] for p in found["ready"]] == ["run-start", "ride-base"]


def test_the_form_is_the_owners_and_only_when_switched_on(runtime, monkeypatch):
    kb_seeds.sync(runtime.engine, create_only=True)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    reply = client.get("/api/plan/form", params={"lang": "en"})
    assert reply.status_code == 200 and reply.json()["data"]["coach"] == "off"
    assert client.get("/api/meta").json()["data"]["plan_form"] is True
    monkeypatch.setenv(template_season.ENV, "0")
    assert client.get("/api/plan/form").status_code == 404
    assert "plan_form" not in client.get("/api/meta").json()["data"]


def test_a_share_link_sees_nothing_of_the_form(public):  # noqa: F811
    rt, client = public
    code, _ = share.create(rt.engine, "person-a", ["*"])
    base = f"/vibesynergy/share/{code}"
    assert "plan_form" not in client.get(f"{base}/api/meta").json()["data"]
    result, test = "metres=5000&seconds=1500", "sport=ride&watts=250"
    paths = (f"threshold-from-result?{result}", f"threshold-from-test?{test}")
    for path in ("form", "start-answers", *paths):
        assert client.get(f"{base}/api/plan/{path}").status_code in (403, 404)


# --- the answers on their way to the plan -----------------------------------------------------


def _details(**settings: Any) -> dict[str, Any]:
    return {"settings": settings}


def test_the_form_sends_the_answers_only_while_switched_on(monkeypatch):
    given = _details(starting_point=_said(TODAY, MONDAY, longest=60), builder="template")
    assert functions.clean_details(given)["settings"]["builder"] == "template"
    monkeypatch.setenv(template_season.ENV, "0")
    with pytest.raises(functions.FormError):
        functions.clean_details(given)
    with pytest.raises(functions.FormError):
        functions.clean_details(_details(hours_max=5))


def test_the_most_hours_go_before_the_least(runtime):
    answers = {"details": _details(hours_max=4.0)}
    assert chat_results.settings_change(answers, {"hours_min": 6.0}) == {
        "hours_max": 4.0,
        "hours_min": 2.0,
    }
    assert "hours_min" not in chat_results.settings_change(answers, {"hours_min": 3.0})


def test_only_the_changed_long_days_go_over_what_is_stored_by_then(runtime):
    given = functions.clean_details({"long_days": {"run": [5]}})
    stored = {"preferences": {"swim_days": [1], "long_run_days": [6], "long_ride_days": [3]}}
    change = chat_results.settings_change({"details": given}, stored)
    assert change["preferences"] == {"swim_days": [1], "long_run_days": [5], "long_ride_days": [3]}
    for wrong in ({"swim": [1]}, {"run": [9]}, [1]):
        with pytest.raises(functions.FormError):
            functions.clean_details({"long_days": wrong})


def test_what_the_athlete_clears_is_gone(runtime):
    _under_way(runtime)
    _commit(runtime, LATER, training_days=[0, 2, 4, 6], hours_max=5, strength=False)
    given = functions.clean_details({"cleared": ["training_days", "hours_max", "strength"]})
    change = chat_results.settings_change({"details": given}, _stored(runtime))
    assert change == {"training_days": None, "hours_max": None, "strength": None}
    before = _stored(runtime)
    done = _commit(runtime, LATER, **change)
    assert not {"training_days", "hours_max", "strength"} & set(_stored(runtime))
    _undo(runtime, done["revision"])
    assert _stored(runtime) == before
    with pytest.raises(functions.FormError):
        functions.clean_details({"cleared": ["method"]})
    words = functions.plan_describe({"details": given}, {"options": {}})
    assert "geen eigen keuze meer" in words and "trainingsdagen" in words


def test_taking_back_a_setting_exists_only_while_switched_on(monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")
    with pytest.raises(functions.FormError):
        functions.clean_details({"cleared": ["hours_max"]})
    with pytest.raises(ValueError):
        plan_builder.validate({"hours_max": None}, removals=True)


def test_an_estimate_is_not_called_the_athletes_own(runtime):
    said = _said(
        TODAY, MONDAY, longest=60.0, week=150.0, quality=25.0, sessions=3.0, estimated=["quality"]
    )
    said["run"]["days"] = {"week": "2027-01-02"}
    words = functions._start_words(said)
    assert "hooguit 25 minuten zwaar werk in één training (geschat uit zijn opnames" in words
    assert "gewone week 150 minuten (gezegd op 2027-01-02)" in words
    assert "3 trainingen in een gewone week" in words
    _settings(runtime, plan=False, **HALF)
    starts = _look(runtime, TODAY, starting_point=said)["template"]["starts"]["run"]
    assert (starts["quality"], starts["said"]) == (25, ["longest", "week"])


def test_the_coach_reads_the_answers_in_words_and_does_not_ask_them_again():
    said = _said(TODAY, MONDAY, week=150.0, quality=None)
    words = functions.plan_describe(
        {"details": _details(starting_point=said, builder="template")}, {"options": {}}
    )
    assert "vraag dit niet opnieuw" in words
    assert "gewone week 150 minuten" in words and "zwaar werk weet hij niet" in words
    assert "starting_point" not in words


# --- the settings tool ----------------------------------------------------------------------


def _tool(rt, monkeypatch, day: date, **point: Any) -> dict[str, Any]:
    monkeypatch.setattr("vibesynergy.mcp.server.today_in", lambda zone: day)
    roles.set_role(rt.engine, "agent-a", roles.PRIMARY)
    asked = {"requested_by_athlete": True, "request_ref": "I run three times a week"}
    name = "vibesynergy_plan_settings_set"
    return _mcp(rt, "agent-a", name, reason="answers", starting_point=point, **asked)["data"]


def test_a_connected_app_sets_the_answers_in_plain_words(runtime, monkeypatch):
    _under_way(runtime)
    plan = _plan(runtime)
    out = _tool(runtime, monkeypatch, LATER, run={"week": 120, "longest": None, "faster": "weekly"})
    assert out["answers_only"] and out["revision"] is None and _plan(runtime) == plan
    weekly = plan_templates.load(None)["rules"]["hard_first_minutes"]
    stored = _stored(runtime)["starting_point"]
    assert stored["run"] == {"week": 120, "longest": None, "quality": weekly}
    said = {"week": 90, "longest": 40, "faster": "never"}
    again = _tool(runtime, monkeypatch, LATER, run=said, again=NEXT.isoformat())
    assert again["revision"] and _record(runtime)["first"] == NEXT.isoformat()
    plan_revision.revert(runtime.engine, again["revision"], author="athlete", today=LATER)
    template_season.restore(runtime.engine, runtime.settings.data_dir, again["revision"])
    assert _stored(runtime)["starting_point"] == stored and _plan(runtime) == plan
