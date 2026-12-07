"""#417: the plan form is one form whose every field follows from the answers before it.

The option state comes from one call (``functions.fit``, over ``plan_builder.form_reasons``)
with the knowledge-base methods' own data: their sports, ``no_race``, hours and add-ons. An
option that does not fit is greyed with its reason; a later answer that no longer fits after
an earlier one changed is cleared with its reason; and the server refuses on submit exactly
what the form greys. Checked over the matrix goal x method x sports x hours x period on the
seed methods. The free text goes to the AI coach with the choices. All races are made up.
"""

from __future__ import annotations

import itertools
import json
from datetime import timedelta
from pathlib import Path

import pytest
from test_chat import WRITE, FakeModel, enable, said
from test_chat_functions import DAY, portal, send_form
from test_plan_methods import _method_kb, _workout_kb
from tests_helpers import add_race

from vibesynergy.coach_runner import chat, functions
from vibesynergy.query import plan_builder
from vibesynergy.runtime import Runtime

NL = json.loads(
    (Path(__file__).parents[1] / "src/vibesynergy/portal/static/i18n/nl.json").read_text()
)
PLAN = functions.PLAN


@pytest.fixture
def rt(runtime, monkeypatch):
    from dataclasses import replace

    from test_chat_functions import TAILNET, freeze

    rt = Runtime.open(replace(runtime.settings, server={"public_url": f"https://{TAILNET}"}))
    freeze(monkeypatch)
    _workout_kb(rt)
    _method_kb(rt)
    yield rt
    chat._LANES.clear()
    rt.close()


def _races(rt) -> dict[str, str]:
    """One made-up race per sport, the run race close, the others later."""
    return {
        "run": add_race(rt.engine, "Example city run", DAY + timedelta(weeks=9), "A", sport="run"),
        "triathlon": add_race(
            rt.engine, "Example lake tri", DAY + timedelta(weeks=20), "B", sport="triathlon"
        ),
        "ride": add_race(rt.engine, "Example fondo", DAY + timedelta(weeks=26), "C", sport="ride"),
        "swim": add_race(
            rt.engine, "Example open water", DAY + timedelta(weeks=30), "C", sport="swim"
        ),
    }


def _values(built, field):
    return [o["value"] for o in built["options"][field]]


def test_every_greyed_option_has_a_reason_and_submit_refuses_exactly_what_is_greyed(rt):
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    methods = _values(built, "method")
    assert len(methods) > 5  # the seed methods are there
    goals = [*races.values(), "none", None]
    endurance = list(functions.SPORTS)
    sport_sets = [
        list(c) for n in range(1, len(endurance) + 1) for c in itertools.combinations(endurance, n)
    ]
    hours = [None, *_values(built, "hours")]
    periods = [None, "race", "4", "12", "24"]
    seen = {"ok": 0, "refused": 0}
    for goal, method, hour, period in itertools.product(goals, methods, hours, periods):
        for sports in sport_sets if goal == "none" else [None]:
            answers = {
                k: v
                for k, v in {
                    "goal": goal,
                    "sports": sports,
                    "hours": hour,
                    "method": method,
                    "period": period,
                    "days": ["1", "3", "5"],
                }.items()
                if v is not None
            }
            found = functions.fit(PLAN, built, answers, DAY)
            # Every greyed option says why, in words the portal has in Dutch too.
            for field, reasons in found["states"].items():
                for value, reason in reasons.items():
                    assert value in _values(built, field), (field, value)
                    assert reason["text"] in NL, reason
            # What is cleared is exactly what the form greys with the answers before it.
            for item in found["cleared"]:
                assert item["value"] in found["states"][item["field"]]
            for field, value in answers.items():
                if not isinstance(value, list) and value not in found["states"].get(field, {}):
                    assert found["answers"].get(field) == value, (field, answers)
            if found["cleared"]:
                with pytest.raises(functions.FormError, match="do not fit"):
                    functions.clean_answers(PLAN, answers, built, DAY)
                seen["refused"] += 1
            else:
                functions.clean_answers(PLAN, answers, built, DAY)  # never refused
                seen["ok"] += 1
    assert seen["ok"] and seen["refused"]  # both occur: the check is not trivially one way


def test_a_triathlon_greys_the_methods_not_made_for_it_with_the_reason(rt):
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    found = functions.fit(PLAN, built, {"goal": races["triathlon"]}, DAY)
    greyed = found["states"]["method"]
    assert greyed["hansons"] == {"text": "Not made for a triathlon."}
    assert greyed["pfitzinger"] == {"text": "Not made for a triathlon."}
    # Generous: every method that names the triathlon stays open, and so does the AI coach.
    for ident in ("friel", "8020", "polarised", "pyramidal", "coggan", "css", "daniels"):
        assert ident not in greyed, ident
    assert functions.COACH_CHOOSES not in greyed
    # A run race: the triathlon-only methods would be greyed for running instead.
    run = functions.fit(PLAN, built, {"goal": races["run"]}, DAY)["states"]["method"]
    assert "hansons" not in run and "css" in run
    assert run["css"] == {"text": "Not made for running."}


def test_no_race_leaves_only_a_method_that_works_without_one(rt):
    _races(rt)
    built = PLAN.form(rt, DAY)
    found = functions.fit(PLAN, built, {"goal": "none", "sports": ["swim"]}, DAY)
    greyed = found["states"]["method"]
    open_ = [v for v in _values(built, "method") if v not in greyed]
    assert open_ == [functions.COACH_CHOOSES, "stayfit"]
    assert greyed["friel"] == {"text": "Needs a race."}
    assert found["states"]["period"]["race"] == {"text": "Pick a race first."}
    assert found["asked"]["sports"] is True


def test_the_hours_grey_a_method_made_for_more_or_less_time(rt):
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    little = functions.fit(PLAN, built, {"goal": races["run"], "hours": "4"}, DAY)
    assert little["states"]["method"]["norwegian"] == {
        "text": "Asks for at least {n} hours a week.",
        "n": 8,
    }
    much = functions.fit(PLAN, built, {"goal": races["run"], "hours": "13"}, DAY)
    assert much["states"]["method"]["daniels"]["text"] == "Made for at most {n} hours a week."
    assert "norwegian" not in much["states"]["method"]


def test_a_period_longer_than_the_time_up_to_the_race_is_greyed(rt):
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    found = functions.fit(PLAN, built, {"goal": races["run"]}, DAY)  # the race in 9 weeks
    assert found["states"]["period"] == {
        "12": {"text": "Longer than the time up to your race."},
        "16": {"text": "Longer than the time up to your race."},
        "24": {"text": "Longer than the time up to your race."},
    }


def test_a_later_choice_that_no_longer_fits_is_cleared_with_its_reason(rt):
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    answers = {"goal": races["run"], "period": "8", "hours": "8", "method": "hansons"}
    assert functions.fit(PLAN, built, answers, DAY)["cleared"] == []
    found = functions.fit(PLAN, built, {**answers, "goal": races["triathlon"]}, DAY)
    assert found["cleared"] == [
        {"field": "method", "value": "hansons", "reason": {"text": "Not made for a triathlon."}}
    ]
    assert "method" not in found["answers"]  # cleared, never replaced by another
    assert found["answers"]["period"] == "8" and found["answers"]["hours"] == "8"
    # A later answer never greys an earlier field.
    assert found["states"]["goal"] == {} and found["states"]["hours"] == {}
    # No race: up to the race and the race's methods go; the sports are asked.
    found = functions.fit(PLAN, built, {**answers, "period": "race", "goal": "none"}, DAY)
    assert {c["field"] for c in found["cleared"]} == {"period", "method"}


def test_the_portal_gives_the_state_of_the_whole_form_in_one_call(rt):
    races = _races(rt)
    client = portal(rt)
    form = client.get("/api/chat/functions/plan").json()["data"]
    assert [g["id"] for g in form["groups"]] == ["goal", "sports", "time", "method"]
    fields = {f["id"]: f for f in form["fields"]}
    assert fields["request"]["group"] == ""  # the free text sits below the groups
    assert fields["request"]["label"] == "Anything to add?"
    assert form["fit"]["cleared"] == [] and "method" in form["fit"]["states"]
    found = client.post(
        "/api/chat/functions/plan/fit",
        json={"answers": {"goal": races["triathlon"], "method": "pfitzinger", "request": "x"}},
        headers=WRITE,
    ).json()["data"]
    assert found["cleared"][0]["value"] == "pfitzinger"
    assert found["answers"] == {"goal": races["triathlon"], "request": "x"}
    assert (
        client.post("/api/chat/functions/nope/fit", json={}, headers=WRITE).json()["code"]
        == "no_function"
    )


def test_extras_are_asked_with_or_without_a_race_and_nothing_extra_stands_alone(rt):
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    assert functions.fit(PLAN, built, {"goal": races["run"]}, DAY)["asked"]["extras"] is True
    clean = functions.clean_answers(PLAN, {"extras": ["strength", "none"]}, built, DAY)
    assert clean == {"extras": ["strength"]}
    assert functions.clean_answers(PLAN, {"extras": ["none"]}, built, DAY) == {"extras": ["none"]}
    assert "erbij (nu gekozen): niets extra" in PLAN.describe({"extras": ["none"]}, built)
    from vibesynergy.query import chat_results

    assert chat_results.settings_change({"extras": ["none"]}, {})["strength"] is False
    change = chat_results.settings_change({"extras": ["strength"]}, {})
    assert change["strength"] is True and change["mobility"] == {"on": False}
    # Answers from before #417 had strength among the sports.
    old = chat_results.settings_change({"sports": ["run", "strength"]}, {})
    assert old["sport"] == "run" and old["strength"] is True


def test_the_free_text_goes_to_the_ai_coach_with_the_choices(rt):
    races = _races(rt)
    enable(rt)
    model = FakeModel(said("Prima, ik begin."))
    user, answer = send_form(
        rt,
        model,
        {"goal": races["triathlon"], "hours": "8", "method": "friel", "extras": ["strength"]},
        "Op vrijdag kan ik niet zwemmen",
    )
    assert answer["status"] == "done", answer
    assert user["text"] == "Op vrijdag kan ik niet zwemmen"
    last = json.dumps(model.requests[0]["messages"][-1]["content"], ensure_ascii=False)
    assert "Op vrijdag kan ik niet zwemmen" in last
    assert "Example lake tri" in last and "methode (nu gekozen)" in last and "kracht" in last


def test_a_greyed_choice_sent_anyway_is_refused(rt):
    races = _races(rt)
    enable(rt)
    with pytest.raises(chat.chat_q.ChatError, match="do not fit"):
        send_form(rt, FakeModel(said("x")), {"goal": races["triathlon"], "method": "hansons"})


def test_the_reasons_are_the_builders_own_words(rt):
    """Every reason the options logic can give has its Dutch entry."""
    texts = {*plan_builder.FORM_REASONS.values(), *plan_builder.NOT_FOR_SPORT.values()}
    texts |= {label for _, label in functions.PLAN_GROUPS}
    missing = sorted(t for t in texts if t not in NL)
    assert not missing, missing
