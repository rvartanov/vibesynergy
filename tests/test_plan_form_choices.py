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


def _distance_races(rt) -> dict[str, str]:
    """Made-up races with a distance: a 10 km run and a full-distance triathlon."""
    return {
        "10k": add_race(
            rt.engine,
            "Example 10 km",
            DAY + timedelta(weeks=12),
            "B",
            sport="run",
            distance_m=10000.0,
        ),
        "full": add_race(
            rt.engine,
            "Example full tri",
            DAY + timedelta(weeks=40),
            "A",
            sport="triathlon",
            distance_m=226000.0,
        ),
    }


def _store(rt, settings) -> None:
    from vibesynergy.portal import prefs

    prefs.save(rt.settings.data_dir, {"plan_builder": settings})


def _values(built, field):
    return [o["value"] for o in built["options"][field]]


def test_every_greyed_option_has_a_reason_and_submit_refuses_exactly_what_is_greyed(rt):
    races = {**_races(rt), **_distance_races(rt)}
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
    # A method for one sport plans no whole triathlon (#801), whether or not it names it.
    for ident in ("hansons", "pfitzinger", "css", "daniels", "lydiard"):
        assert greyed[ident]["text"] == "Not made for a triathlon.", ident
    # Generous: every method that plans the triathlon whole stays open, and so does the AI coach.
    for ident in ("friel", "8020", "polarised", "pyramidal", "coggan"):
        assert ident not in greyed, ident
    assert functions.COACH_CHOOSES not in greyed
    # A run race: the triathlon-only methods would be greyed for running instead.
    run = functions.fit(PLAN, built, {"goal": races["run"]}, DAY)["states"]["method"]
    assert "hansons" not in run and "css" in run
    assert run["css"]["text"] == "Not made for running."


def test_no_race_leaves_only_a_method_that_works_without_one(rt):
    _races(rt)
    built = PLAN.form(rt, DAY)
    found = functions.fit(PLAN, built, {"goal": "none", "sports": ["swim"]}, DAY)
    greyed = found["states"]["method"]
    open_ = [v for v in _values(built, "method") if v not in greyed]
    assert open_ == [functions.COACH_CHOOSES, "stayfit"]
    # The reason is a plain sentence on the option (#417), and the line said when an own
    # change moves the choice ends with "because no race is chosen".
    race_only = {"text": "Only with a race.", "because": "no race is chosen"}
    assert greyed["friel"] == race_only
    assert found["states"]["period"]["race"] == race_only
    assert found["asked"]["sports"] is True


def test_the_hours_grey_a_method_made_for_more_or_less_time(rt):
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    little = functions.fit(PLAN, built, {"goal": races["run"], "hours": "4"}, DAY)
    assert little["states"]["method"]["norwegian"] == {
        "text": "Asks for at least {n} hours a week.",
        "because": "{choice} does not fit the time you have",
        "n": 8,
    }
    much = functions.fit(PLAN, built, {"goal": races["run"], "hours": "13"}, DAY)
    assert much["states"]["method"]["daniels"]["text"] == "Made for at most {n} hours a week."
    assert "norwegian" not in much["states"]["method"]


def test_a_period_longer_than_the_time_up_to_the_race_is_greyed(rt):
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    found = functions.fit(PLAN, built, {"goal": races["run"]}, DAY)  # the race in 9 weeks
    sooner = {"text": "Longer than the time up to your race.", "because": "your race comes sooner"}
    assert found["states"]["period"] == {"12": sooner, "16": sooner, "24": sooner}


def test_a_later_choice_that_no_longer_fits_is_cleared_with_its_reason(rt):
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    answers = {"goal": races["run"], "period": "8", "hours": "8", "method": "hansons"}
    assert functions.fit(PLAN, built, answers, DAY)["cleared"] == []
    found = functions.fit(PLAN, built, {**answers, "goal": races["triathlon"]}, DAY)
    assert found["cleared"] == [
        {
            "field": "method",
            "value": "hansons",
            "label": next(o["name"] for o in built["options"]["method"] if o["value"] == "hansons"),
            "reason": {
                "text": "Not made for a triathlon.",
                "because": "{choice} is not made for this race",
            },
        }
    ]
    assert "method" not in found["answers"]  # cleared, never replaced by another
    assert found["answers"]["period"] == "8" and found["answers"]["hours"] == "8"
    # A later answer never greys an earlier field.
    assert found["states"]["goal"] == {} and found["states"]["hours"] == {}
    # No race: up to the race and the race's methods go; the sports are asked.
    found = functions.fit(PLAN, built, {**answers, "period": "race", "goal": "none"}, DAY)
    assert {c["field"] for c in found["cleared"]} == {"period", "method"}


def test_an_own_change_moves_a_later_choice_to_the_nearest_that_fits(rt):
    """After his own change (``before``), a single choice that no longer fits moves (#417):
    "up to the race" to the weeks nearest the race he had, a race-only method to "let the AI
    coach choose". On opening (no ``before``) nothing moves: the choice is only cleared."""
    races = _races(rt)
    built = PLAN.form(rt, DAY)
    before = {"goal": races["run"], "period": "race", "method": "friel"}  # the race in 9 weeks
    now = {**before, "goal": "none"}
    opened = functions.fit(PLAN, built, now, DAY)
    assert opened["fallbacks"] == []
    assert "period" not in opened["answers"] and "method" not in opened["answers"]
    found = functions.fit(PLAN, built, now, DAY, before)
    assert found["answers"]["period"] == "8"  # nearest to the 9 weeks up to his race
    assert found["answers"]["method"] == functions.COACH_CHOOSES
    moved = {m["field"]: m for m in found["fallbacks"]}
    assert moved["period"]["from"] == "race" and moved["period"]["to"] == "8"
    assert moved["period"]["reason"]["because"] == "no race is chosen"
    assert moved["method"]["to"] == functions.COACH_CHOOSES
    # Weeks longer than the time up to a new race: the longest that still fits.
    later = {"goal": "none", "period": "24"}
    found = functions.fit(PLAN, built, {**later, "goal": races["run"]}, DAY, later)
    assert found["answers"]["period"] in ("8", "race")
    assert found["fallbacks"][0]["reason"]["because"] == "your race comes sooner"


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
    # Only what he set or turns on is written; a key left alone keeps its value.
    change = chat_results.settings_change({"extras": ["strength"]}, {})
    assert change == {"strength": True}
    none = chat_results.settings_change({"extras": ["none"]}, {})
    assert none["mobility"] == {"on": False} and none["core"] == {"on": False}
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
    texts = {
        *plan_builder.FORM_REASONS.values(),
        *plan_builder.NOT_FOR_SPORT.values(),
        *plan_builder.FORM_NOTES.values(),
    }
    texts |= {label for _, label in functions.PLAN_GROUPS}
    missing = sorted(t for t in texts if t not in NL)
    assert not missing, missing


def test_the_race_distance_greys_the_methods_not_made_for_it(rt):
    """The form judges a method as the builder does (``choice_problems``, the KB method's
    ``distances``), with the race's own distance; a race without one leaves it open."""
    races = {**_races(rt), **_distance_races(rt)}
    built = PLAN.form(rt, DAY)
    distance = {
        "text": "Not made for this race distance.",
        "because": "{choice} is not made for this race distance",
    }
    ten = functions.fit(PLAN, built, {"goal": races["10k"]}, DAY)["states"]["method"]
    assert ten["maf"] == distance  # made for the half marathon and longer
    assert "daniels" not in ten and "block" not in ten
    full = functions.fit(PLAN, built, {"goal": races["full"]}, DAY)["states"]["method"]
    assert full["block"] == distance and full["norwegian"] == distance
    assert "friel" not in full and "maf" not in full
    # A triathlon without a distance over a run plan's marathon: no usable distance, so
    # every triathlon method stays open (generous).
    _store(rt, {"sport": "run", "distance": "marathon"})
    built = PLAN.form(rt, DAY)
    open_tri = functions.fit(PLAN, built, {"goal": races["triathlon"]}, DAY)["states"]["method"]
    assert "block" not in open_tri and "norwegian" not in open_tri and "maf" not in open_tri


def test_nothing_the_form_accepts_is_dropped_when_the_choices_are_saved(rt):
    """Every goal x method the form leaves open is saved whole when the concept is applied
    (``chat_results.save_change``, over the builder's own check), also over a stored sport
    and distance the race does not have, and when the AI coach chooses the method."""
    from vibesynergy.query import chat_results

    races = {**_races(rt), **_distance_races(rt)}
    before = {"sport": "run", "distance": "marathon"}
    _store(rt, before)
    built = PLAN.form(rt, DAY)
    own = chat_results.own_races(rt.engine, DAY)
    checked = 0
    for goal in [*races.values(), "none"]:
        for method in _values(built, "method"):
            answers = {"goal": goal, "method": method}
            if goal == "none":
                answers["sports"] = ["run"]
            if functions.fit(PLAN, built, answers, DAY)["cleared"]:
                continue
            _store(rt, before)
            change = chat_results.settings_change(answers, before, own)
            saved = chat_results.save_change(
                rt, change, today=DAY, coach_chooses=method == functions.COACH_CHOOSES
            )
            assert saved == sorted(change), (answers, change, saved)
            checked += 1
    assert checked > 20
    # The plan's sport and distance follow the race when the goal is saved.
    _store(rt, before)
    change = chat_results.settings_change({"goal": races["full"], "method": "friel"}, before, own)
    assert change["sport"] == "triathlon" and change["distance"] == "full"
    chat_results.save_change(rt, change, today=DAY)
    saved = plan_builder.chosen_settings(rt.settings.data_dir)
    assert saved["goal"] == {"race": races["full"]} and saved["sport"] == "triathlon"


@pytest.mark.parametrize(
    ("core", "mobility", "prefill"),
    [(True, False, ["core"]), (False, True, ["mobility"])],
)
def test_core_and_mobility_are_each_read_and_written_as_themselves(rt, core, mobility, prefill):
    from vibesynergy.query import chat_results

    stored = {
        "strength": False,
        "core": {"on": core, "per_week": 2},
        "mobility": {"on": mobility, "minutes": 10},
    }
    _store(rt, stored)
    built = PLAN.form(rt, DAY)
    assert built["prefill"]["extras"] == prefill
    # Applying the form unchanged leaves his settings exactly as they were.
    kept = plan_builder.chosen_settings(rt.settings.data_dir)
    change = chat_results.settings_change(built["prefill"], kept)
    assert plan_builder.merge_settings(kept, change) == kept


def test_a_race_of_sports_the_builder_has_no_plan_for_is_judged_by_the_methods_sports(rt):
    built_races = {
        "duathlon": add_race(
            rt.engine, "Example duathlon", DAY + timedelta(weeks=14), "B", sport="duathlon"
        ),
        "other": add_race(rt.engine, "Example swim run", DAY + timedelta(weeks=16), "B"),
    }
    built = PLAN.form(rt, DAY)
    duo = functions.fit(PLAN, built, {"goal": built_races["duathlon"]}, DAY)
    # A swim method covers none of a duathlon's sports; a run or triathlon method does.
    assert duo["states"]["method"]["css"]["text"] == "Not made for the sports of this race."
    assert "friel" not in duo["states"]["method"] and "daniels" not in duo["states"]["method"]
    assert "method" not in duo["notes"]
    # A race whose sports the data cannot tell: left open, with a hint.
    other = functions.fit(PLAN, built, {"goal": built_races["other"]}, DAY)
    assert "daniels" not in other["states"]["method"] and "friel" not in other["states"]["method"]
    assert other["notes"]["method"] == [
        {"text": "Your AI coach weighs which method suits this race."}
    ]


def test_a_saved_fixed_moment_on_a_day_left_out_is_named_under_the_days(rt):
    _store(rt, {"fixed": [{"day": 3, "kind": "run", "name": "Club run", "minutes": 60}]})
    # A fixed moment is a repeating event since #424: converted as the first page read does.
    from vibesynergy.query import fixed_events

    fixed_events.convert(rt.engine, rt.settings.data_dir, DAY)
    built = PLAN.form(rt, DAY)
    found = functions.fit(PLAN, built, {"goal": "none", "days": ["0", "2", "4"]}, DAY)
    assert found["notes"]["days"] == [
        {
            "text": "{name} is a fixed moment on {day}: it stays in your week, also on a rest day.",
            "name": "Club run",
            "weekday": 3,
        }
    ]
    picked = functions.fit(PLAN, built, {"goal": "none", "days": ["0", "3", "5"]}, DAY)
    assert "days" not in picked["notes"]


def test_a_refused_form_names_the_choice_that_did_not_fit(rt):
    races = _races(rt)
    enable(rt)
    client = portal(rt)
    reply = client.post(
        "/api/chat/messages",
        json={
            "text": "",
            "form": {
                "function": "plan",
                "answers": {"goal": races["triathlon"], "method": "hansons"},
            },
        },
        headers=WRITE,
    )
    assert reply.status_code == 400
    body = reply.json()
    assert body["code"] == "form"
    (item,) = body["values"]["cleared"]
    assert item["value"] == "hansons" and item["label"].startswith("Hansons")
    assert item["reason"]["text"] == "Not made for a triathlon."


def test_the_form_opens_with_the_saved_race_method_hours_and_days(rt):
    """#433: what is saved in the plan settings fills every group of the form."""
    races = _distance_races(rt)
    _store(
        rt,
        {
            "goal": {"race": races["full"]},
            "sport": "triathlon",
            "distance": "full",
            "method": "friel",
            "hours_min": 6.0,
            "hours_max": 19.5,
            "training_days": list(range(7)),
        },
    )
    form = functions.form(rt, "plan", DAY)
    assert form["prefill"]["goal"] == races["full"] and form["prefill"]["period"] == "race"
    assert form["prefill"]["method"] == "friel"
    assert form["prefill"]["hours"] == "13"
    assert form["prefill"]["days"] == [str(d) for d in range(7)]
    assert form["fit"]["cleared"] == [] and form["fit"]["fallbacks"] == []


def test_the_plan_settings_go_with_the_answers_and_are_checked(rt):
    """#433: the settings groups send builder keys and race priorities with the answers; the
    builder's own check refuses what it would refuse, and a key the form does not own."""
    from vibesynergy.query import chat_results

    races = _races(rt)
    built = PLAN.form(rt, DAY)
    details = {"settings": {"taper_weeks": 3, "tests": False}, "races": {races["ride"]: "B"}}
    clean = functions.clean_answers(PLAN, {"goal": races["run"], "details": details}, built, DAY)
    assert clean["details"] == details
    change = chat_results.settings_change(clean, {})
    assert change["taper_weeks"] == 3 and change["tests"] is False
    for bad in (
        {"settings": {"method": "friel"}},  # the form's own choice, not a setting here
        {"settings": {"taper_weeks": "soon"}},
        {"races": {races["ride"]: "Z"}},
        {"other": 1},
    ):
        with pytest.raises(functions.FormError):
            functions.clean_answers(PLAN, {"details": bad}, built, DAY)
    assert "afbouw" not in functions.plan_describe(clean, built)  # keys, as given
    assert '"taper_weeks": 3' in functions.plan_describe(clean, built)


def test_without_an_ai_coach_the_portal_says_which_settings_the_form_stands_for(rt):
    races = _races(rt)
    client = portal(rt)
    found = client.post(
        "/api/chat/functions/plan/settings",
        json={
            "answers": {
                "goal": races["run"],
                "method": "friel",
                "details": {"settings": {"rhythm": "2:1"}},
            }
        },
        headers=WRITE,
    ).json()["data"]["settings"]
    assert found["goal"] == {"race": races["run"]} and found["method"] == "friel"
    assert found["rhythm"] == "2:1"
    refused = client.post(
        "/api/chat/functions/plan/settings",
        json={"answers": {"goal": "none", "method": "friel"}},
        headers=WRITE,
    ).json()
    assert refused["code"] == "form"
