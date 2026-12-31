"""The one plan form behind the switch of the plan templates (#1189): its goals and methods,
what starting again and keeping only answers do, the undo, and the settings tool of the
connected AI apps. All names, dates and data are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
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

from vibesynergy.coach_runner import functions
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
    template_season,
)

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
    _settings(runtime, plan=False, **HALF)
    said = _said(TODAY, MONDAY, longest=60)
    seen = _look(runtime, TODAY, core={"on": True}, starting_point=said)
    assert seen["template"]["kind"] == "weeks" and seen["template"]["why"] == "coretrainingen"


def test_without_the_choice_for_a_template_the_preview_is_as_it_was(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    _settings(runtime, **{**HALF, "builder": ""})
    assert not {"template", "answers_only"} & set(_look(runtime, TODAY, hours_max=7))


# --- the goals and methods of the form ----------------------------------------------------------


def _race(rt, name: str, weeks: int, **more: Any) -> str:
    return add_race(rt.engine, name, MONDAY + timedelta(weeks=weeks, days=6), **more)


def _goals(rt, today: date = TODAY) -> dict[str, dict[str, Any]]:
    found = plan_start.form(rt.engine, rt.settings.data_dir, today, "en")
    return {g["name"]: g for g in found["goals"]}


def test_a_goal_without_a_template_says_why(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    _race(runtime, "Made-up Ten", 0, sport="run", distance_m=10 * 1000)
    _race(runtime, "Made-up Marathon", 30, sport="run", distance_m=42.2 * 1000)
    _race(runtime, "Made-up Trail", 31, sport="trail", distance_m=21.1 * 1000)
    goals = _goals(runtime)
    assert goals["Made-up Marathon"]["reason"] == "goal"
    assert goals["Made-up Trail"]["reason"] == "road_type"
    # Another race is no reason to grey a goal, but the form says it beforehand.
    assert goals["Made-up Ten"]["reason"] is None
    assert "another race after your main race" in goals["Made-up Ten"]["lacks"]
    assert _goals(runtime, MONDAY)["Made-up Ten"]["reason"] == "too_close"


def test_only_methods_with_key_sessions_for_the_goal_are_offered(runtime):
    kb_seeds.sync(runtime.engine, create_only=True)
    _race(runtime, "Made-up Half", 20, sport="run", distance_m=21.1 * 1000)
    _race(runtime, "Made-up Full", 30, sport="triathlon", distance_m=226 * 1000)
    goals = _goals(runtime)
    fits = {name: [m["id"] for m in g["methods"] if not m["reason"]] for name, g in goals.items()}
    assert fits == {"Made-up Half": ["friel", "pyramidal"], "Made-up Full": ["friel"]}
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
    monkeypatch.delenv(template_season.ENV)
    assert client.get("/api/plan/form").status_code == 404
    assert "plan_form" not in client.get("/api/meta").json()["data"]


def test_a_share_link_sees_nothing_of_the_form(public):  # noqa: F811
    rt, client = public
    code, _ = share.create(rt.engine, "person-a", ["*"])
    base = f"/vibesynergy/share/{code}"
    assert "plan_form" not in client.get(f"{base}/api/meta").json()["data"]
    for path in ("form", "start-answers", "threshold-from-result?metres=5000&seconds=1500"):
        assert client.get(f"{base}/api/plan/{path}").status_code in (403, 404)


# --- the answers on their way to the plan -----------------------------------------------------


def _details(**settings: Any) -> dict[str, Any]:
    return {"settings": settings}


def test_the_form_sends_the_answers_only_while_switched_on(monkeypatch):
    given = _details(starting_point=_said(TODAY, MONDAY, longest=60), builder="template")
    assert functions.clean_details(given)["settings"]["builder"] == "template"
    monkeypatch.delenv(template_season.ENV)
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
