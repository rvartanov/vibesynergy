"""Functions in the chat with the AI coach (#382 step 3b), with "make my plan" as the first: the
declaration and its pinned tools, the form with its choices and prefill, a turn that opens,
writes, checks and shows a concept, the preview card, Doorvoeren with its undo, Concept,
the coach starting the function itself and asking only what it needs, the ceilings of a
function turn and the monthly limit.

The model is a scripted fake; every date is fixed; nothing leaves the test.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, update
from test_chat import DAY, NOW, TAILNET, WRITE, FakeModel, enable, said, send, tool_use, usage
from tests_helpers import add_race

from vibesynergy.coach_runner import chat, functions, guards, runner
from vibesynergy.coach_runner import model as model_mod
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.i18n import dutch_catalogue
from vibesynergy.mcp import server as mcp_server
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.query import chat_results, plan_concepts, plan_model, plan_revision
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log, chat_session, coach_run

MONDAY = DAY + timedelta(days=7)  # the week after "now"
RACE_DAY = DAY + timedelta(weeks=10, days=6)
RUN = {
    "name": "Easy run 40'",
    "sport": "Run",
    "description": "Easy, relaxed.\n\nMain set\n- 40m Z2 HR",
}


def freeze(monkeypatch) -> None:
    """Every clock the chat, the concept tools and the plan read: ``NOW`` and ``DAY``."""
    from vibesynergy.core import timeutil
    from vibesynergy.query import plan_proposals

    for module in (
        chat,
        runner,
        chat_q,
        chat_results,
        timeutil,
        plan_proposals,
        plan_revision,
        plan_model,
    ):
        monkeypatch.setattr(module, "utc_now", lambda: NOW)
    monkeypatch.setattr(plan_concepts, "utc_now", lambda: NOW)
    for module in (mcp_server, timeutil):
        monkeypatch.setattr(module, "today_in", lambda zone=None: DAY)


@pytest.fixture
def rt(runtime, monkeypatch):
    settings = replace(runtime.settings, server={"public_url": f"https://{TAILNET}"})
    rt = Runtime.open(settings)
    freeze(monkeypatch)
    yield rt
    chat._LANES.clear()
    rt.close()


def portal(rt) -> TestClient:
    return TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")


def ref_of(request) -> str:
    """The athlete's message id as the turn shows it (``chat:<id>``)."""
    text = json.dumps(request["messages"][-1]["content"]) if request["messages"] else ""
    found = re.findall(r"chat:(\d+)", json.dumps(request["messages"]))
    assert found, text
    return f"chat:{found[-1]}"


def last_concept(rt) -> int:
    return plan_concepts.listing(rt.engine, None)[0]["id"]


def build_script(rt, *, show=True):
    """Open a concept on the athlete's message, write its two weeks and a session, check it
    and show it."""

    def open_(request):
        return tool_use(
            "vibesynergy_plan_concept_open",
            {
                "start": MONDAY.isoformat(),
                "end": (MONDAY + timedelta(days=13)).isoformat(),
                "request_ref": ref_of(request),
                "choices": {"sport": "run"},
                "start_from": "empty",
                "title": "Two easy weeks",
            },
            1,
        )

    def write(request):
        return tool_use(
            "vibesynergy_plan_concept_write",
            {
                "concept_id": last_concept(rt),
                "weeks": [
                    {"monday": MONDAY.isoformat(), "phase": "base", "kind": "load"},
                    {
                        "monday": (MONDAY + timedelta(days=7)).isoformat(),
                        "phase": "base",
                        "kind": "load",
                    },
                ],
                "sessions": [{**RUN, "date": (MONDAY + timedelta(days=1)).isoformat()}],
            },
            2,
        )

    def check(request):
        return tool_use("vibesynergy_plan_concept_check", {"concept_id": last_concept(rt)}, 3)

    def result(request):
        return tool_use("chat_function_result", {"concept_id": last_concept(rt)}, 4)

    steps = [open_, write, check]
    if show:
        steps.append(result)
    steps.append(said("Twee rustige weken, dinsdag een duurloop. Kies hieronder."))
    return steps


def apply(client, concept_id, version=None):
    """Doorvoeren as the card does it: with the version the card showed."""
    if version is None:
        version = client.get(f"/api/chat/concepts/{concept_id}").json()["data"]["concept"][
            "version"
        ]
    return client.post(
        f"/api/chat/concepts/{concept_id}/apply", json={"version": version}, headers=WRITE
    )


def send_form(rt, model, answers=None, text=""):
    form = {"function": "plan", "answers": answers or {"goal": "none", "period": "4"}}
    user, answer = chat.send(rt, text, None, form=form, client=model, background=False)
    return user, chat_q.get_message(rt.engine, answer["id"])


# --- the declaration ---------------------------------------------------------------------------


def test_the_plan_function_adds_only_its_pinned_concept_tools(rt):
    """While "make my plan" is active the chat gets exactly these concept tools; without it
    the chat has none of them. The concept submit is never among them: the athlete applies
    with Doorvoeren himself."""
    assert {
        "vibesynergy_plan_concept_open",
        "vibesynergy_plan_concept_write",
        "vibesynergy_plan_concept_mark",
        "vibesynergy_plan_concept_discard",
    } == functions.PLAN_TOOLS
    assert functions.PLAN_TOOLS.isdisjoint(chat.CHAT_TOOLS)
    assert "vibesynergy_plan_concept_submit" not in chat.function_tools(functions.PLAN)
    by_scope = build_server(rt).vibesynergy_tool_scopes
    assert set(by_scope) >= functions.PLAN_TOOLS  # real MCP tools, nothing new for apps
    scopes = COACH_SCOPES | set(chat.registry.BY_ID["chat"].scopes)
    plain = ToolBox(rt, scopes, only=chat.function_tools(None))
    active = ToolBox(rt, scopes, only=chat.function_tools(functions.PLAN))
    assert set(active.names) - set(plain.names) == functions.PLAN_TOOLS
    assert [d["name"] for d in chat.local_definitions(None)] == ["chat_function_start"]
    assert {d["name"] for d in chat.local_definitions(functions.PLAN)} == chat.LOCAL_TOOLS
    # Every context pack is a known block, its prompt a known job with a seed file.
    from vibesynergy.coach_runner import context
    from vibesynergy.query import coach_prompts

    for fn in functions.FUNCTIONS.values():
        assert set(fn.context) <= set(context.BLOCKS), fn.id
        assert fn.prompt in coach_prompts.JOBS and coach_prompts.seed_text(fn.prompt)
        assert set(fn.checks) <= chat.CHAT_TOOLS


def test_the_form_offers_few_choices_and_prefills_only_what_the_athlete_chose(rt):
    """Choices come with their options; only what the athlete set in the builder fills the
    form (nothing the code picks is shown as his choice); the rest is left open."""
    from vibesynergy.portal import prefs

    add_race(rt.engine, "Example city run", RACE_DAY, "A", sport="run")
    found = portal(rt).get("/api/chat/functions/plan").json()["data"]
    assert found["state"] == "off" and found["settings_link"] == "#/coach/settings"
    assert [f["id"] for f in found["fields"]] == [
        "goal",
        "period",
        "sports",
        "extras",
        "days",
        "hours",
        "method",
        "details",
        "request",
    ]
    options = {f["id"]: f["options"] for f in found["fields"]}
    assert [o["value"] for o in options["goal"]][-1] == "none"  # "none" is a valid choice
    race = options["goal"][0]
    assert race["name"] == "Example city run" and race["priority"] == "A"
    assert next(o for o in options["period"] if o["value"] == "race")["needs"] == {"goal": "race"}
    assert options["method"][0]["value"] == functions.COACH_CHOOSES
    # Nothing chosen in the builder: nothing prefilled, not even the A race.
    assert found["prefill"] == {"request": ""}
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"race": race["value"]},
                "training_days": [1, 3, 5],
                "hours_max": 7.0,
                "strength": True,
            }
        },
    )
    found = portal(rt).get("/api/chat/functions/plan").json()["data"]
    # His race brings the period (its date); the sports follow from it and are not asked.
    assert found["prefill"] == {
        "request": "",
        "goal": race["value"],
        "period": "race",
        "extras": ["strength"],
        "days": ["1", "3", "5"],
        "hours": "8",
    }
    sports = next(f for f in found["fields"] if f["id"] == "sports")
    assert sports["when"] == {"goal": "none"}
    assert portal(rt).get("/api/chat/functions/nope").json()["code"] == "no_function"


def test_answers_are_checked_against_the_options(rt):
    built = functions.PLAN.form(rt, DAY)
    clean = functions.clean_answers(
        functions.PLAN,
        {
            "goal": "none",
            "sports": ["run", "kayak", "run"],
            "extras": ["strength"],
            "days": ["1", "3", "9"],
            "hours": "6",
            "method": "made-up",
            "request": "  geen   zwembad op vrijdag ",
            "other": "x",
        },
        built,
    )
    assert clean == {
        "goal": "none",
        "sports": ["run"],
        "extras": ["strength"],
        "days": ["1", "3"],
        "hours": "6",
        "request": "geen zwembad op vrijdag",
    }
    with pytest.raises(functions.FormError):
        functions.clean_answers(functions.PLAN, {"days": ["2"]}, built)
    # "Up to the race" without one is greyed in the form (#417), so it is refused when sent.
    with pytest.raises(functions.FormError, match="do not fit"):
        functions.clean_answers(functions.PLAN, {"goal": "none", "period": "race"}, built, DAY)
    # With a race the sports are not asked: they follow from the race.
    race = add_race(rt.engine, "Example tri", RACE_DAY, "A", sport="triathlon", distance_m=51500)
    built = functions.PLAN.form(rt, DAY)
    option = next(o for o in built["options"]["goal"] if o["value"] == race)
    assert option["sports"] == ["run", "ride", "swim"] and option["distance_km"] == 51.5
    with_race = functions.clean_answers(
        functions.PLAN, {"goal": race, "period": "race", "sports": ["swim"]}, built
    )
    assert with_race == {"goal": race, "period": "race"}
    words = functions.PLAN.describe(with_race, built)
    assert "doel (nu gekozen): Example tri" in words
    assert "uit de wedstrijd: sport triathlon, afstand 51.5 km" in words
    assert "lopen, fietsen, zwemmen" in words and "periode (uit de wedstrijddatum)" in words
    # Left open (nothing picked) is no answer: the coach works it out.
    assert functions.clean_answers(functions.PLAN, {"days": [], "sports": []}, built) == {}
    assert functions.PLAN.describe({}, built) == ""
    words = functions.PLAN.describe(clean, built)
    assert "geen wedstrijd" in words and "sporten (nu gekozen): lopen" in words
    assert "erbij (nu gekozen): kracht" in words and "di, do" in words


# --- the turn ----------------------------------------------------------------------------------


def test_make_my_plan_from_the_form_builds_checks_and_shows_a_concept(rt):
    """The form makes the function active; the turn gets its prompt, context and tools, opens
    a concept on the athlete's message, writes, checks and shows it. Nothing changes in the
    plan; the card shows the weeks and the build's cost."""
    enable(rt)
    model = FakeModel(*build_script(rt))
    user, answer = send_form(
        rt, model, {"goal": "none", "period": "4", "sports": ["run"]}, "Dinsdag kan ik lopen"
    )
    assert answer["status"] == "done", answer
    assert user["text"] == "Dinsdag kan ik lopen"
    assert user["form"]["function"] == "plan" and "request" not in user["form"]["answers"]
    first = model.requests[0]
    offered = {t["name"] for t in first["tools"]}
    assert offered >= functions.PLAN_TOOLS and chat.FUNCTION_RESULT in offered
    assert "vibesynergy_plan_concept_submit" not in offered
    system = first["system"][-1]["text"]
    assert system.startswith('<function id="plan">') and 'name="plan_methods"' in system
    assert "chat_function_result" in system  # the prompt article
    last = json.dumps(first["messages"][-1]["content"], ensure_ascii=False)
    assert f"chat:{user['id']}" in last and "geen wedstrijd" in last
    concept_id = last_concept(rt)
    concept = plan_concepts.get(rt.engine, concept_id)
    assert concept["request_ref"] == f"chat:{user['id']}" and concept["status"] == "open"
    shown = [t for t in answer["tools"] if t.get("result")]
    assert shown == [
        {
            "tool": "chat_function_result",
            "ok": True,
            "result": {"kind": "plan_concept", "concept_id": concept_id},
        }
    ]
    session = chat_q.main_session(rt.engine)
    assert chat_q.active_function(session)["concept_id"] == concept_id
    assert plan_model.current_plan_id(rt.engine) is None  # nothing applied
    card = portal(rt).get(f"/api/chat/concepts/{concept_id}").json()["data"]["concept"]
    assert card["status"] == "open" and card["first_plan"] is True
    assert card["sports"] == {"Run": 1} and card["changes"]["added"] == 1
    assert card["weeks"][0]["phase"] == "base" and card["findings"] is not None
    # The turn ran with the function's ceilings, and its run row says which function.
    with rt.engine.connect() as conn:
        (row,) = conn.execute(select(coach_run).where(coach_run.c.job == "chat"))
    assert row.harness["function"] == "plan"


def test_doorvoeren_applies_the_concept_as_the_athletes_own_act_with_undo(rt):
    from vibesynergy.query import plan_builder

    enable(rt)
    add_race(rt.engine, "Example city run", RACE_DAY, "A", sport="run")
    race = functions.PLAN.form(rt, DAY)["options"]["goal"][0]["value"]
    answers = {"goal": race, "days": ["1", "3", "5"]}
    send_form(rt, FakeModel(*build_script(rt)), {**answers, "hours": "6"})
    concept_id = last_concept(rt)
    client = portal(rt)
    # Only the version the card showed is applied.
    stale = apply(client, concept_id, "0" * 16)
    assert stale.status_code == 409 and stale.json()["code"] == "changed"
    applied = apply(client, concept_id)
    assert applied.status_code == 200, applied.json()
    revision = applied.json()["data"]["revision"]
    assert revision and plan_model.current_plan_id(rt.engine) == plan_concepts.FIRST_PLAN_ID
    assert chat_q.active_function(chat_q.main_session(rt.engine)) is None  # the goal is met
    with rt.engine.connect() as conn:
        audit = conn.execute(
            select(audit_log.c.client_id, audit_log.c.detail).where(
                audit_log.c.action == "plan.concept.apply"
            )
        ).one()
    assert audit.client_id == "portal" and audit.detail["by"] == "athlete"
    # His choices are in the builder settings now: a later revision starts from them.
    stored = plan_builder.chosen_settings(rt.settings.data_dir)
    assert stored["goal"] == {"race": race} and stored["training_days"] == [1, 3, 5]
    assert "strength" not in stored  # the sports were not asked: nothing written
    assert (stored["hours_min"], stored["hours_max"]) == (4.0, 6.0)
    assert "method" not in stored  # not answered: not written
    card = client.get(f"/api/chat/concepts/{concept_id}").json()["data"]["concept"]
    assert card["status"] == "submitted" and card["revision"] == revision
    assert card["undone"] is False
    again = apply(client, concept_id, card["version"])
    assert again.status_code == 409 and again.json()["code"] == "not_open"
    # The undo shown in the chat is the revision's own.
    assert client.post(f"/api/plan/revisions/{revision}/revert", headers=WRITE).status_code == 200
    card = client.get(f"/api/chat/concepts/{concept_id}").json()["data"]["concept"]
    assert card["undone"] is True


def test_nothing_is_applied_kept_or_set_aside_while_the_coach_answers(rt):
    """Doorvoeren while a turn runs could apply a half-written concept: refused (busy)."""
    enable(rt)
    send_form(rt, FakeModel(*build_script(rt)))
    concept_id = last_concept(rt)
    client = portal(rt)
    version = client.get(f"/api/chat/concepts/{concept_id}").json()["data"]["concept"]["version"]
    session = chat_q.main_session(rt.engine)
    chat_q.start_turn(rt.engine, session["id"], "Nog iets")  # an answer that is running
    assert apply(client, concept_id, version).json()["code"] == "busy"
    for path in ("keep", "discard"):
        out = client.post(f"/api/chat/concepts/{concept_id}/{path}", headers=WRITE)
        assert out.status_code == 409 and out.json()["code"] == "busy"
    assert plan_concepts.get(rt.engine, concept_id)["status"] == "open"
    assert plan_model.current_plan_id(rt.engine) is None


def test_a_run_of_the_ai_coach_never_applies_a_concept_made_in_the_chat(rt):
    """A scheduled run (the runner's client, primary) that submits a chat concept keeps it a
    concept: fresh, and after the athlete kept it. Only his button applies it."""
    from test_plan_concepts import _mcp

    from vibesynergy.mcp import roles

    enable(rt)
    user, _ = send_form(rt, FakeModel(said("Waar wil je naartoe?")))
    call = _mcp(rt, roles.PRIMARY, client=roles.RUNNER_CLIENT)
    opened = call(
        "vibesynergy_plan_concept_open",
        start=MONDAY.isoformat(),
        end=(MONDAY + timedelta(days=13)).isoformat(),
        request_ref=f"chat:{user['id']}",
    )["concept"]
    call(
        "vibesynergy_plan_concept_write",
        concept_id=opened["id"],
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=1)).isoformat()}],
    )
    fresh = call("vibesynergy_plan_concept_submit", concept_id=opened["id"], reason="Made up.")
    assert fresh["status"] == "concept" and "Doorvoeren" in fresh["note"]
    assert portal(rt).post(f"/api/chat/concepts/{opened['id']}/keep", headers=WRITE).is_success
    kept = call("vibesynergy_plan_concept_submit", concept_id=opened["id"], reason="Made up.")
    assert kept["status"] == "concept"
    assert plan_concepts.get(rt.engine, opened["id"])["status"] == "open"
    assert plan_concepts.request_usable(rt.engine, f"chat:{user['id']}") is not None  # used


def test_concept_keeps_it_listed_and_it_can_be_shown_again(rt):
    enable(rt)
    send_form(rt, FakeModel(*build_script(rt)))
    concept_id = last_concept(rt)
    client = portal(rt)
    kept = client.post(f"/api/chat/concepts/{concept_id}/keep", headers=WRITE)
    assert kept.status_code == 200
    assert plan_concepts.get(rt.engine, concept_id)["status"] == "open"
    assert chat_q.active_function(chat_q.main_session(rt.engine)) is None
    listed = client.get("/api/chat/functions/plan").json()["data"]["kept"]
    assert [(c["id"], c["kept"]) for c in listed] == [(concept_id, True)]
    shown = client.post(
        "/api/chat/function", json={"function": "plan", "concept_id": concept_id}, headers=WRITE
    )
    active = shown.json()["data"]["active"]
    assert active["concept_id"] == concept_id and active["by"] == chat_q.BY_ATHLETE
    assert chat.FUNCTION_RESULT in {d["name"] for d in chat.local_definitions(functions.PLAN)}
    # While active, the AI coach may not set a kept concept aside.
    model = FakeModel(
        tool_use("vibesynergy_plan_concept_discard", {"concept_id": concept_id}, 1),
        said("Dat mag ik niet."),
    )
    _, answer = chat.send(rt, "Weg ermee", None, client=model, background=False)
    assert chat_q.get_message(rt.engine, answer["id"])["tools"][0]["ok"] is False
    assert plan_concepts.get(rt.engine, concept_id)["status"] == "open"
    # He sets it aside himself.
    aside = client.post(f"/api/chat/concepts/{concept_id}/discard", headers=WRITE)
    assert aside.status_code == 200
    assert plan_concepts.get(rt.engine, concept_id)["status"] == plan_concepts.DISCARDED
    assert client.get("/api/chat/functions/plan").json()["data"]["kept"] == []


def test_a_concept_left_unfinished_is_listed_only_to_set_aside(rt):
    """A build that hits its ceiling leaves an open concept; once the function is over it is
    listed as not finished (no Show), and he can set it aside."""
    rt.settings = replace(rt.settings, coach_runner={"chat_function_max_rounds": 2})
    enable(rt)
    _, answer = send_form(rt, FakeModel(*build_script(rt)))
    assert answer["note"] == chat.NOTE_MAX_ROUNDS
    concept_id = last_concept(rt)
    client = portal(rt)
    assert client.get("/api/chat/functions/plan").json()["data"]["kept"] == []  # in progress
    chat_q.end_function(rt.engine, chat_q.main_session(rt.engine)["id"])
    listed = client.get("/api/chat/functions/plan").json()["data"]["kept"]
    assert [(c["id"], c["kept"]) for c in listed] == [(concept_id, False)]
    assert client.post(f"/api/chat/concepts/{concept_id}/discard", headers=WRITE).is_success
    assert plan_concepts.get(rt.engine, concept_id)["status"] == plan_concepts.DISCARDED


def test_a_reply_in_words_reworks_the_same_concept(rt):
    """After the preview the athlete answers in text: the function is still active and the
    coach writes into the same concept, checks again and shows it again."""
    enable(rt)
    send_form(rt, FakeModel(*build_script(rt)))
    concept_id = last_concept(rt)
    rework = FakeModel(
        tool_use(
            "vibesynergy_plan_concept_write",
            {
                "concept_id": concept_id,
                "sessions": [{**RUN, "date": (MONDAY + timedelta(days=3)).isoformat()}],
            },
            1,
        ),
        tool_use("chat_function_result", {"concept_id": concept_id}, 2),  # not checked yet
        tool_use("vibesynergy_plan_concept_check", {"concept_id": concept_id}, 3),
        tool_use("chat_function_result", {"concept_id": concept_id}, 4),
        said("Donderdag erbij. Kijk hieronder."),
    )
    _, answer = chat.send(rt, "Donderdag ook graag", None, client=rework, background=False)
    answer = chat_q.get_message(rt.engine, answer["id"])
    oks = [(t["tool"], t["ok"]) for t in answer["tools"]]
    assert oks == [
        ("vibesynergy_plan_concept_write", True),
        ("chat_function_result", False),
        ("vibesynergy_plan_concept_check", True),
        ("chat_function_result", True),
    ]
    refused = rework.requests[2]["messages"][-1]["content"][0]
    assert refused["is_error"] and "check" in refused["content"]
    assert plan_concepts.get(rt.engine, concept_id)["counts"]["sessions"] == 2
    # A turn of ordinary chat after the result ends the function: its context goes.
    chat.send(rt, "Hoe slaap ik?", None, client=FakeModel(said("Goed.")), background=False)
    assert chat_q.active_function(chat_q.main_session(rt.engine)) is None


def test_a_result_needs_a_check_of_its_last_version_also_across_turns(rt):
    """Checked in one turn, written in the next: the result is refused until it is checked
    again."""
    enable(rt)
    send_form(rt, FakeModel(*build_script(rt, show=False)))
    concept_id = last_concept(rt)
    later = FakeModel(
        tool_use(
            "vibesynergy_plan_concept_write",
            {
                "concept_id": concept_id,
                "sessions": [{**RUN, "date": (MONDAY + timedelta(days=4)).isoformat()}],
            },
            1,
        ),
        said("Even pauze."),
    )
    chat.send(rt, "Vrijdag ook", None, client=later, background=False)
    show = FakeModel(tool_use("chat_function_result", {"concept_id": concept_id}, 1), said("."))
    _, answer = chat.send(rt, "Laat zien", None, client=show, background=False)
    assert chat_q.get_message(rt.engine, answer["id"])["tools"][0]["ok"] is False


def test_the_coach_starts_the_function_and_asks_only_what_it_needs(rt):
    """Asked in words ("maak een schema"), the coach starts the function itself; the form is
    shown inline with only the fields it asks; the concept tools join from then on."""
    enable(rt)
    model = FakeModel(
        tool_use("chat_function_start", {"function": "plan", "ask": ["goal", "made_up"]}, 1),
        said("Waar train je voor?"),
    )
    _, answer = chat.send(rt, "Maak een schema voor mij", None, client=model, background=False)
    answer = chat_q.get_message(rt.engine, answer["id"])
    started = answer["tools"][0]
    assert started["ok"] and started["form"] == {"function": "plan", "fields": ["goal"]}
    before = {t["name"] for t in model.requests[0]["tools"]}
    after = {t["name"] for t in model.requests[1]["tools"]}
    assert functions.PLAN_TOOLS.isdisjoint(before) and after >= functions.PLAN_TOOLS
    assert model.requests[1]["system"][-1]["text"].startswith('<function id="plan">')
    assert chat_q.active_function(chat_q.main_session(rt.engine))["id"] == "plan"
    ended = FakeModel(tool_use("chat_function_end", {}, 1), said("Goed, dan niet."))
    chat.send(rt, "Laat maar", None, client=ended, background=False)
    assert chat_q.active_function(chat_q.main_session(rt.engine)) is None


def test_the_coach_asks_a_real_choice_as_questions_not_as_a_list(rt):
    """A real choice comes as short questions with options (at most three at once, malformed
    ones left out), shown under the answer; the turn ends there."""
    enable(rt)
    questions = [
        {"question": f"Made-up question {n}?", "options": ["7 days", "10 days"]} for n in range(5)
    ] + [{"question": "No options", "options": ["only one"]}, "junk"]
    model = FakeModel(
        tool_use("chat_function_start", {"function": "plan", "questions": questions}, 1),
        said("Eén keuze voor je."),
    )
    _, answer = chat.send(rt, "Maak een schema voor mij", None, client=model, background=False)
    answer = chat_q.get_message(rt.engine, answer["id"])
    form = answer["tools"][0]["form"]
    assert form["function"] == "plan" and form["fields"] == []
    assert [q["question"] for q in form["questions"]] == [
        "Made-up question 0?",
        "Made-up question 1?",
        "Made-up question 2?",
    ]
    assert form["questions"][0] == {
        "question": "Made-up question 0?",
        "options": ["7 days", "10 days"],
        "many": False,
    }


def test_the_card_leads_with_a_verdict_and_keeps_findings_apart(rt):
    enable(rt)
    send_form(rt, FakeModel(*build_script(rt)))
    concept_id = last_concept(rt)
    card = portal(rt).get(f"/api/chat/concepts/{concept_id}").json()["data"]["concept"]
    verdict = card["verdict"]
    open_findings = [f for f in card["findings"] if f["status"] == "open"]
    assert verdict["state"] == ("needs_look" if open_findings else "ready")
    # Marking every finding asked (one question) turns the verdict into one choice.
    checked = plan_concepts.check(
        rt.engine, rt.settings.data_dir, concept_id, today=DAY, horizon_end=DAY + timedelta(days=90)
    )
    plan_concepts.mark(
        rt.engine,
        rt.settings.data_dir,
        concept_id,
        [
            {"key": f["key"], "status": "asked", "question": "Which one?"}
            for f in checked["findings"]
        ],
        today=DAY,
        horizon_end=DAY + timedelta(days=90),
    )
    card = portal(rt).get(f"/api/chat/concepts/{concept_id}").json()["data"]["concept"]
    if checked["findings"]:
        assert card["verdict"] == {"state": "choices", "choices": 1}
    else:
        assert card["verdict"] == {"state": "ready", "choices": 0}
    assert all(f["status"] in ("asked", "open") for f in card["findings"])


def test_while_active_concepts_open_on_the_athletes_message_only(rt):
    enable(rt)
    model = FakeModel(
        tool_use(
            "vibesynergy_plan_concept_open",
            {"start": MONDAY.isoformat(), "end": (MONDAY + timedelta(days=6)).isoformat()},
            1,
        ),
        said("Dat lukte niet."),
    )
    user, answer = send_form(rt, model)
    assert answer["tools"][0]["ok"] is False
    refused = model.requests[1]["messages"][-1]["content"][0]
    assert f"request_ref chat:{user['id']}" in refused["content"]
    assert plan_concepts.listing(rt.engine, None) == []
    # Another of his messages is not this function's request either.
    other = FakeModel(
        tool_use(
            "vibesynergy_plan_concept_open",
            {
                "start": MONDAY.isoformat(),
                "end": (MONDAY + timedelta(days=6)).isoformat(),
                "request_ref": f"chat:{user['id'] + 2}",
            },
            1,
        ),
        said("Weer niet."),
    )
    _, answer = chat.send(rt, "En nu?", None, client=other, background=False)
    assert chat_q.get_message(rt.engine, answer["id"])["tools"][0]["ok"] is False
    assert plan_concepts.listing(rt.engine, None) == []
    refused_card = portal(rt).post(
        "/api/chat/function", json={"function": "plan", "concept_id": 999}, headers=WRITE
    )
    assert refused_card.status_code == 404 and refused_card.json()["code"] == "no_concept"


def test_a_function_turn_has_its_own_higher_ceilings(rt):
    settings = replace(
        rt.settings, coach_runner={"chat_max_rounds": 1, "chat_function_max_rounds": 3}
    )
    rt.settings = settings
    enable(rt)
    # A different question each round: the rounds backstop, not the loop guard, ends it.
    loop = [tool_use("vibesynergy_day", {"date": f"2026-01-0{n}"}, n) for n in range(1, 6)]
    plain = FakeModel(*loop)
    _, answer = chat.send(rt, "Hoe sta ik ervoor?", None, client=plain, background=False)
    assert len(plain.requests) == 1
    assert chat_q.get_message(rt.engine, answer["id"])["note"] == chat.NOTE_MAX_ROUNDS
    active = FakeModel(*loop)
    _, answer = send_form(rt, active)
    assert len(active.requests) == 3
    assert chat_q.get_message(rt.engine, answer["id"])["note"] == chat.NOTE_MAX_ROUNDS
    # The last call is told to round off and say where it stands.
    assert active.requests[2]["messages"][-1]["content"][-1] == {
        "type": "text",
        "text": chat.NOTE_LAST_ROUND,
    }


def test_higher_ceilings_only_for_his_own_form_and_for_the_whole_turn(rt):
    """Started by the coach itself: the chat's own ceilings. Started by his form and ended
    in the turn: the higher ones hold until the turn ends."""
    rt.settings = replace(
        rt.settings, coach_runner={"chat_max_rounds": 2, "chat_function_max_rounds": 4}
    )
    enable(rt)
    loop = [tool_use("vibesynergy_day", {"date": f"2026-01-0{n}"}, n) for n in range(2, 8)]
    by_coach = FakeModel(tool_use("chat_function_start", {"function": "plan"}, 1), *loop)
    chat.send(rt, "Maak een schema", None, client=by_coach, background=False)
    assert len(by_coach.requests) == 2
    chat_q.end_function(rt.engine, chat_q.main_session(rt.engine)["id"])
    ended = FakeModel(tool_use("chat_function_end", {}, 1), *loop)
    _, answer = send_form(rt, ended)
    assert len(ended.requests) == 4
    assert chat_q.get_message(rt.engine, answer["id"])["note"] == chat.NOTE_MAX_ROUNDS


def test_the_monthly_limit_holds_for_a_function_turn(rt):
    enable(rt, monthly_cap_usd=1.0)
    with rt.engine.begin() as conn:
        conn.execute(
            insert(coach_run).values(
                job="morning",
                run_key="spent",
                for_date=DAY,
                trigger="schedule",
                status="done",
                attempts=1,
                model="synthetic-model",
                started_at=NOW,
                updated_at=NOW,
                turns=1,
                input_tokens=0,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
                cost_usd=0.95,
            )
        )
    expensive = {
        "content": [{"type": "tool_use", "id": "tu_1", "name": "vibesynergy_today", "input": {}}],
        "stop_reason": "tool_use",
        "usage": usage(inp=100_000, out=4000),
    }
    model = FakeModel(expensive, said("Nooit gezegd."))
    _, answer = send_form(rt, model)
    assert len(model.requests) == 1
    assert chat_q.get_message(rt.engine, answer["id"])["status"] == chat_q.BUDGET


def test_a_function_is_over_after_a_while_without_use(rt, monkeypatch):
    enable(rt)
    send_form(rt, FakeModel(said("Wat wil je precies?")))
    session = chat_q.main_session(rt.engine)
    assert chat_q.active_function(session)["id"] == "plan"
    later = NOW + timedelta(hours=chat_q.FUNCTION_HOURS + 1)
    assert chat_q.active_function(session, later) is None


def test_results_only_for_concepts_made_in_the_chat(rt):
    with pytest.raises(LookupError):
        chat_results.concept_card(rt.engine, rt.settings.data_dir, 1, today=DAY, horizon_end=DAY)
    concept = plan_concepts.open_concept(
        rt.engine,
        start=MONDAY,
        end=MONDAY + timedelta(days=6),
        author="oa-app",
        today=DAY,
    )
    client = portal(rt)
    assert client.get(f"/api/chat/concepts/{concept['id']}").status_code == 404
    assert apply(client, concept["id"], "x").status_code == 404
    assert client.post(f"/api/chat/concepts/{concept['id']}/keep", headers=WRITE).status_code == 404


def test_every_text_of_a_form_has_a_dutch_translation(rt):
    """The form's words live in the declaration (English, one place); the portal translates
    them, so each has its Dutch entry."""

    nl = dutch_catalogue()
    for fn in functions.FUNCTIONS.values():
        texts = {fn.title, fn.request}
        built = fn.form(rt, DAY)
        for f in fn.fields:
            texts |= {f.label, f.hint}
            texts |= {o["label"] for o in built["options"].get(f.id, []) if o.get("label")}
        missing = sorted(t for t in texts if t not in nl)
        assert not missing, missing


def _open_and_ask(rt, step=1):
    """The coach opens a concept on the request and asks for the training days."""

    def open_(request):
        return tool_use(
            "vibesynergy_plan_concept_open",
            {
                "start": MONDAY.isoformat(),
                "end": (MONDAY + timedelta(days=13)).isoformat(),
                "request_ref": ref_of(request),
                "start_from": "empty",
                "title": "Two easy weeks",
            },
            step,
        )

    return [
        open_,
        tool_use("chat_function_start", {"function": "plan", "ask": ["days"]}, step + 1),
        said("Op welke dagen train je?"),
    ]


def _write_check_show(rt, concept_id):
    return FakeModel(
        tool_use(
            "vibesynergy_plan_concept_write",
            {
                "concept_id": concept_id,
                "sessions": [{**RUN, "date": (MONDAY + timedelta(days=1)).isoformat()}],
            },
            1,
        ),
        tool_use("vibesynergy_plan_concept_check", {"concept_id": concept_id}, 2),
        tool_use("chat_function_result", {"concept_id": concept_id}, 3),
        said("Klaar."),
    )


def test_answering_the_question_form_keeps_the_function_and_its_concept(rt):
    """Form (A), concept opened on A, the coach asks the days, he answers by form (B): the
    function goes on with A's request and concept; Doorvoeren saves the answers of A and B."""
    from vibesynergy.query import plan_builder

    enable(rt)
    add_race(rt.engine, "Example city run", RACE_DAY, "A", sport="run")
    race = functions.PLAN.form(rt, DAY)["options"]["goal"][0]["value"]
    first, _ = send_form(rt, FakeModel(*_open_and_ask(rt)), {"goal": race, "hours": "6"})
    concept_id = last_concept(rt)
    session_id = chat_q.main_session(rt.engine)["id"]
    before = chat_q.active_function(chat_q.get_session(rt.engine, session_id))
    _, answer = send_form(rt, _write_check_show(rt, concept_id), {"days": ["0", "2", "4"]})
    assert [t["ok"] for t in answer["tools"]] == [True, True, True]
    after = chat_q.active_function(chat_q.get_session(rt.engine, session_id))
    for key in ("message_id", "by", "since"):
        assert after[key] == before[key], key
    assert after["message_id"] == first["id"] and after["concept_id"] == concept_id
    assert apply(portal(rt), concept_id).status_code == 200
    stored = plan_builder.chosen_settings(rt.settings.data_dir)
    assert stored["goal"] == {"race": race} and stored["hours_max"] == 6.0
    assert stored["training_days"] == [0, 2, 4]


def test_a_function_the_coach_started_stays_its_own_after_a_form_answer(rt):
    enable(rt)
    start = FakeModel(
        tool_use("chat_function_start", {"function": "plan"}, 1), *_open_and_ask(rt, 2)
    )
    chat.send(rt, "Maak een schema", None, client=start, background=False)
    session_id = chat_q.main_session(rt.engine)["id"]
    assert chat_q.active_function(chat_q.get_session(rt.engine, session_id))["by"] == "coach"
    concept_id = last_concept(rt)
    _, answer = send_form(rt, _write_check_show(rt, concept_id), {"days": ["1", "3"]})
    assert [t["ok"] for t in answer["tools"]] == [True, True, True]
    state = chat_q.active_function(chat_q.get_session(rt.engine, session_id))
    assert state["by"] == "coach" and state["concept_id"] == concept_id


def test_a_kept_concept_shown_again_can_be_reworked_and_asked_about(rt):
    enable(rt)
    first, _ = send_form(rt, FakeModel(*build_script(rt)))
    concept_id = last_concept(rt)
    client = portal(rt)
    assert client.post(f"/api/chat/concepts/{concept_id}/keep", headers=WRITE).is_success
    shown = client.post(
        "/api/chat/function", json={"function": "plan", "concept_id": concept_id}, headers=WRITE
    ).json()["data"]["active"]
    assert shown["message_id"] == first["id"]  # the concept's own request
    rework = FakeModel(
        tool_use(
            "vibesynergy_plan_concept_write",
            {
                "concept_id": concept_id,
                "sessions": [{**RUN, "date": (MONDAY + timedelta(days=5)).isoformat()}],
            },
            1,
        ),
        tool_use("chat_function_start", {"function": "plan", "ask": ["hours"]}, 2),
        said("Hoeveel tijd heb je?"),
    )
    _, answer = chat.send(rt, "Zaterdag erbij", None, client=rework, background=False)
    assert chat_q.get_message(rt.engine, answer["id"])["tools"][0]["ok"] is True
    _, answer = send_form(rt, _write_check_show(rt, concept_id), {"hours": "6"})
    assert [t["ok"] for t in answer["tools"]] == [True, True, True]


def test_a_write_after_the_checks_still_stops_the_submit(rt):
    """The version is compared again inside the revision's own transaction."""
    enable(rt)
    send_form(rt, FakeModel(*build_script(rt)))
    concept_id = last_concept(rt)
    with pytest.raises(plan_concepts.ConceptChanged):
        plan_concepts.submit(
            rt.engine,
            concept_id,
            reason="Made up.",
            author="portal",
            today=DAY,
            horizon_end=DAY + timedelta(weeks=20),
            own=True,
            expected="0" * 16,
        )
    assert plan_concepts.get(rt.engine, concept_id)["status"] == "open"
    assert plan_model.current_plan_id(rt.engine) is None


def test_a_concept_is_worked_on_in_one_conversation_at_a_time(rt):
    """A kept concept shown again in one conversation is refused in a second one; when he
    applies it, the function ends in every conversation that still had it open."""
    enable(rt)
    send_form(rt, FakeModel(*build_script(rt)))
    concept_id = last_concept(rt)
    client = portal(rt)
    assert client.post(f"/api/chat/concepts/{concept_id}/keep", headers=WRITE).is_success
    main = chat_q.main_session(rt.engine)
    extra = chat_q.new_session(rt.engine, "Ander gesprek")
    body = {"function": "plan", "concept_id": concept_id}
    shown = client.post("/api/chat/function", json=body, headers=WRITE)
    assert shown.status_code == 200
    again = client.post(
        "/api/chat/function", json={**body, "session_id": extra["id"]}, headers=WRITE
    )
    assert again.status_code == 409 and again.json()["code"] == "elsewhere"
    # Nor through the form sent with a message, nor directly: one transaction refuses it.
    with pytest.raises(chat_q.Elsewhere):
        chat_q.set_function(rt.engine, extra["id"], "plan", concept_id=concept_id)
    form = {"function": "plan", "answers": {"goal": "none", "period": "4"}}
    sent = client.post(
        "/api/chat/messages",
        json={"text": "", "form": {**form, "concept_id": concept_id}, "session_id": extra["id"]},
        headers=WRITE,
    )
    assert sent.status_code == 409 and sent.json()["code"] == "elsewhere"
    assert chat_q.page(rt.engine, extra["id"])["messages"] == []  # nothing was stored
    # A stale state from before these checks: the concept open in the extra one too.
    state = {**chat_q.active_function(chat_q.get_session(rt.engine, main["id"]))}
    with rt.engine.begin() as conn:
        conn.execute(
            update(chat_session).where(chat_session.c.id == extra["id"]).values(function=state)
        )
    assert chat_q.concept_sessions(rt.engine, concept_id) == sorted([main["id"], extra["id"]])
    applied = apply(client, concept_id)
    assert applied.status_code == 200, applied.json()
    assert chat_q.concept_sessions(rt.engine, concept_id) == []
    assert chat_q.active_function(chat_q.get_session(rt.engine, extra["id"])) is None


# --- the guards: no token ceilings, but no loops or half outputs (#382 step 3c) ----------------


def cut_text(text, out=16_000):
    return {
        "content": [{"type": "text", "text": text}],
        "stop_reason": "max_tokens",
        "usage": usage(out=out),
    }


def cut_tool(out=40_000):
    return {
        "content": [
            {"type": "text", "text": "Ik schrijf het hele schema."},
            {"type": "tool_use", "id": "tu_cut", "name": "vibesynergy_plan_concept_write"},
        ],
        "stop_reason": "max_tokens",
        "usage": usage(out=out),
    }


def test_a_function_turn_of_100_000_tokens_passes(rt):
    """No token total of our own: a plan built in one turn that writes 100 000 tokens and
    reads far more is done, not stopped. The keys default to no limit."""
    enable(rt)
    cfg = runner_settings.load(rt)
    assert cfg.chat_function_max_output_tokens is None
    assert cfg.chat_function_max_input_tokens is None
    assert cfg.chat_max_output_tokens is None and cfg.chat_max_input_tokens is None
    steps = build_script(rt)
    big = [
        lambda request, step=step: {
            **(step(request) if callable(step) else step),
            "usage": usage(inp=200_000, out=20_000),
        }
        for step in steps
    ]
    model = FakeModel(*big)
    _, answer = send_form(rt, model)
    assert len(model.requests) == 5
    assert answer["status"] == chat_q.DONE and answer["note"] is None
    run = chat_q.get_message(rt.engine, answer["id"])
    assert run["status"] == chat_q.DONE


def test_a_response_may_write_up_to_the_models_own_limit(rt, monkeypatch):
    enable(rt)
    monkeypatch.setattr(chat.catalog, "output_limit", lambda rt, provider, model: 128_000)
    model = FakeModel(said("Kort."))
    send_form(rt, model)
    assert model.requests[0]["max_tokens"] == 128_000
    monkeypatch.setattr(chat.catalog, "output_limit", lambda rt, provider, model: 32_000)
    model = FakeModel(said("Kort."))
    send_form(rt, model)
    assert model.requests[0]["max_tokens"] == 32_000


def test_a_refused_output_size_is_learnt_and_asked_again(rt, monkeypatch):
    """Without a known limit the most the client takes is asked; a refusal that names the
    model's limit is used at once and from then on."""
    enable(rt)
    monkeypatch.setattr(chat.catalog, "output_limit", lambda rt, provider, model: None)
    monkeypatch.setattr(guards, "_LEARNT", {})
    refused = model_mod.ModelError(
        "max_tokens: 128000 > 64000, which is the maximum allowed", retry=False
    )
    model = FakeModel(refused, said("Kort."))
    _, answer = send_form(rt, model)
    assert answer["status"] == chat_q.DONE
    assert [r["max_tokens"] for r in model.requests] == [model_mod.ASK_OUTPUT, 64_000]
    again = FakeModel(said("Weer kort."))
    send_form(rt, again)
    assert again.requests[0]["max_tokens"] == 64_000


def test_a_text_cut_at_the_limit_goes_on_until_it_is_whole(rt):
    enable(rt)
    model = FakeModel(
        cut_text("Week 1 is rustig opbouwen, week 2 bre"),
        cut_text("idt de duurloop uit, week 3 "),
        cut_text("is een rustweek, "),
        said("en week 4 de test. Klaar."),
    )
    _, answer = send_form(rt, model)
    assert len(model.requests) == 4
    assert model.requests[1]["messages"][-1]["content"][-1]["text"] == chat.NOTE_GO_ON
    assert answer["status"] == chat_q.DONE and answer["note"] is None
    assert answer["text"] == (
        "Week 1 is rustig opbouwen, week 2 breidt de duurloop uit, week 3 is een rustweek, "
        "en week 4 de test. Klaar."
    )


def test_a_cut_tool_call_is_never_sent_back_but_redone_in_smaller_steps(rt):
    enable(rt)
    model = FakeModel(cut_tool(), said("Ik schrijf het in delen; eerst de basisweken."))
    _, answer = send_form(rt, model)
    assert len(model.requests) == 2
    second = model.requests[1]
    blocks = [b for m in second["messages"] if isinstance(m["content"], list) for b in m["content"]]
    assert not [b for b in blocks if b.get("id") == "tu_cut"]
    assert second["messages"][-1]["role"] == "user"
    assert second["messages"][-1]["content"][-1]["text"] == chat.NOTE_SMALLER_STEPS
    assert answer["status"] == chat_q.DONE
    assert answer["text"] == "Ik schrijf het in delen; eerst de basisweken."
    # Cut every time: the loop guard ends the turn, nothing broken was run.
    again = FakeModel(cut_tool(), cut_tool(), cut_tool(), said("nooit"))
    _, answer = send_form(rt, again)
    assert len(again.requests) == guards.CUTS_LIMIT
    assert answer["status"] == chat_q.LIMIT and answer["note"] == chat.NOTE_LOOP


def answers(monkeypatch, text, is_error=False):
    """Every MCP tool gives this answer."""
    monkeypatch.setattr(ToolBox, "call", lambda self, name, arguments: (text, is_error))


def test_the_same_tool_call_three_times_stops_the_turn(rt, monkeypatch):
    enable(rt)
    answers(monkeypatch, "Gisteren: 10 km rustig.")
    model = FakeModel(
        *(tool_use("vibesynergy_today", {}, n, text=f"Stap {n}") for n in range(1, 6))
    )
    _, answer = send(rt, model, "Wat zei ik gisteren?")
    assert len(model.requests) == guards.SAME_CALL_LIMIT
    assert answer["status"] == chat_q.LIMIT and answer["note"] == chat.NOTE_LOOP
    assert "Stap 1" in answer["text"]  # what was made is kept


def test_the_same_tool_error_three_times_stops_the_turn(rt, monkeypatch):
    enable(rt)
    answers(monkeypatch, "Fout: geen geldige datum.", is_error=True)
    model = FakeModel(
        *(
            tool_use("vibesynergy_day", {"date": f"x{n}"}, n, text=f"Poging {n}")
            for n in range(1, 6)
        )
    )
    _, answer = send(rt, model, "Hoe was het?")
    assert len(model.requests) == guards.SAME_ERROR_LIMIT
    assert answer["status"] == chat_q.LIMIT and answer["note"] == chat.NOTE_LOOP


def test_rounds_that_bring_nothing_new_stop_the_turn(rt, monkeypatch):
    """Five rounds in a row with no new text and no new tool result end the turn."""
    enable(rt)
    answers(monkeypatch, "Niets gevonden.")
    # Each round asks something new, but every answer is one the turn already had.
    model = FakeModel(*(tool_use("vibesynergy_day", {"date": f"d{n}"}, n) for n in range(1, 12)))
    _, answer = send(rt, model, "Zoek eens")
    assert answer["status"] == chat_q.LIMIT and answer["note"] == chat.NOTE_LOOP
    assert len(model.requests) == 1 + guards.IDLE_ROUNDS_LIMIT


def test_a_response_that_repeats_itself_stops_the_turn(rt, monkeypatch):
    enable(rt)
    answers(monkeypatch, "Gisteren: 10 km rustig.")
    model = FakeModel(
        tool_use("vibesynergy_today", {}, 1, text="Je liep gisteren tien kilometer rustig."),
        said("Je liep gisteren tien kilometer rustig."),
    )
    _, answer = send(rt, model, "Wat deed ik gisteren?")
    assert answer["status"] == chat_q.LIMIT and answer["note"] == chat.NOTE_LOOP
    assert answer["text"] == "Je liep gisteren tien kilometer rustig."  # once, kept


def test_an_incomplete_plan_is_finished_in_the_same_turn(rt):
    """The turn ends with a concept that misses a week: the turn goes on by itself, the
    model writes the missing week and checks the last version, and only then the turn is
    done."""
    enable(rt)
    steps = build_script(rt)

    def write_first(request):
        step = steps[1](request)
        step["content"][-1]["input"]["weeks"] = step["content"][-1]["input"]["weeks"][:1]
        return step

    def write_second(request):
        week = {"monday": (MONDAY + timedelta(days=7)).isoformat(), "phase": "base"}
        return tool_use(
            "vibesynergy_plan_concept_write",
            {"concept_id": last_concept(rt), "weeks": [{**week, "kind": "load"}]},
            9,
        )

    model = FakeModel(
        steps[0],
        write_first,
        said("Week 1 staat erin."),
        write_second,
        said("Nu is het af."),
        steps[2],  # asked to check its last version
        said("Gecontroleerd en af."),
    )
    _, answer = send_form(rt, model)
    note = model.requests[3]["messages"][-1]["content"][-1]["text"]
    assert note.startswith("(Het concept is nog niet af")
    assert (MONDAY + timedelta(days=7)).isoformat() in note
    assert model.requests[5]["messages"][-1]["content"][-1]["text"] == chat.NOTE_NOT_CHECKED
    assert len(model.requests) == 7
    assert answer["status"] == chat_q.DONE and answer["note"] is None
    covered = chat_results.coverage(
        rt.engine, last_concept(rt), today=DAY, horizon_end=DAY + timedelta(days=400)
    )
    assert covered["missing"] == []


def test_a_plan_that_stays_incomplete_ends_with_what_is_there_and_missing(rt):
    """When a nudge brings the plan no further, the loop guard ends the turn: the concept
    stays open and the note says how many weeks are written and how many there are."""
    enable(rt)
    steps = build_script(rt)

    def write_first(request):
        step = steps[1](request)
        step["content"][-1]["input"]["weeks"] = step["content"][-1]["input"]["weeks"][:1]
        return step

    model = FakeModel(
        steps[0], write_first, said("Week 1 staat erin."), said("Ik denk dat het zo goed is.")
    )
    _, answer = send_form(rt, model)
    assert len(model.requests) == 4
    assert answer["status"] == chat_q.LIMIT
    assert answer["note"] == f"{chat.NOTE_PLAN_PARTIAL}:1:2:{chat.NOTE_LOOP}"
    concept_id = last_concept(rt)
    assert plan_concepts.get(rt.engine, concept_id)["status"] == plan_concepts.OPEN
    state = chat_q.active_function(chat_q.main_session(rt.engine))
    assert state and state["concept_id"] == concept_id  # he can go on with it


def test_the_rounds_backstop_keeps_a_concept_and_says_how_far_it_got(rt):
    rt.settings = replace(rt.settings, coach_runner={"chat_function_max_rounds": 2})
    enable(rt)
    steps = build_script(rt)

    def write_first(request):
        step = steps[1](request)
        step["content"][-1]["input"]["weeks"] = step["content"][-1]["input"]["weeks"][:1]
        return step

    _, answer = send_form(rt, FakeModel(steps[0], write_first))  # then the backstop
    assert (
        answer["status"] == chat_q.LIMIT
        and answer["note"] == f"{chat.NOTE_PLAN_PARTIAL}:1:2:{chat.NOTE_MAX_ROUNDS}"
    )
    assert runner_settings.DEFAULT_CHAT_FUNCTION_MAX_ROUNDS == 150
    assert runner_settings.DEFAULT_CHAT_MAX_ROUNDS == 150


def test_a_text_cut_again_and_again_stops_after_three_continuations(rt):
    enable(rt)
    model = FakeModel(*(cut_text(f"deel {n} ") for n in range(6)))
    _, answer = send_form(rt, model)
    assert len(model.requests) == 1 + guards.CONTINUATIONS_LIMIT
    assert answer["status"] == chat_q.LIMIT and answer["note"] == chat.NOTE_MAX_OUTPUT
    assert answer["text"].startswith("deel 0 deel 1")  # what there is, kept, not "done"


def test_a_write_loop_with_new_text_each_round_is_stopped(rt):
    """The same write with the same content, then a check that shows no change, round after
    round with other words each time: text is no progress, so the loop guard ends it."""
    enable(rt)
    steps = build_script(rt)

    def write_again(n):
        def step(request):
            found = steps[1](request)
            found["content"].insert(
                0, {"type": "text", "text": f"Ik verbeter het nog, poging {n}."}
            )
            return found

        return step

    def check_again(n):
        def step(request):
            found = steps[2](request)
            found["content"].insert(0, {"type": "text", "text": f"Nog eens kijken ({n})."})
            return found

        return step

    script = [steps[0]]
    for n in range(8):
        script += [write_again(n), check_again(n)]
    model = FakeModel(*script)
    _, answer = send_form(rt, model)
    assert answer["status"] == chat_q.LIMIT
    assert answer["note"] == chat.NOTE_LOOP
    assert len(model.requests) <= 7  # open, then at most three write-and-check rounds


def test_a_result_is_compared_without_its_volatile_fields():
    one = '{"id": 7, "concept_id": 3, "updated_at": "2030-03-04T08:30:00Z", "weeks": 2}'
    two = '{"id": 8, "concept_id": 3, "updated_at": "2030-03-04T08:31:10Z", "weeks": 2}'
    assert guards.stable(one) == guards.stable(two)
    assert guards.stable(one) != guards.stable(two.replace('"weeks": 2', '"weeks": 3'))
    # What a run gets once, in ``meta`` only (#913): the same words in the data still count.
    first = '{"data": {"timezone": "A"}, "meta": {"timezone": "A", "warnings": []}}'
    again = '{"data": {"timezone": "A"}, "meta": {"warnings": []}}'
    assert guards.stable(first) == guards.stable(again)
    assert guards.stable(first) != guards.stable(again.replace('"A"', '"B"'))
    assert guards.stable("Bijgewerkt om 2030-03-04 08:30:00.") == guards.stable(
        "Bijgewerkt om 2030-03-04 09:15:02."
    )


def test_a_full_context_goes_on_once_in_a_fresh_request(rt):
    enable(rt)
    full = model_mod.ModelError("prompt is too long: 1000001 tokens", retry=False, context=True)
    model = FakeModel(
        tool_use("vibesynergy_today", {}, 1, text="Ik zoek het uit."), full, said("Klaar.")
    )
    _, answer = send(rt, model, "Hoe sta ik ervoor?")
    assert answer["status"] == chat_q.DONE
    fresh = model.requests[2]["messages"]
    assert fresh[-1]["content"][-1]["text"].startswith("(Deze beurt werd te lang")
    assert "Ik zoek het uit." in fresh[-1]["content"][-1]["text"]
    assert (
        not [  # the turn's earlier tool rounds are not sent again
            b
            for m in fresh
            if isinstance(m["content"], list)
            for b in m["content"]
            if b.get("type") == "tool_use"
        ]
    )
    # Full again in the fresh request: the turn ends with what it has and says so.
    twice = FakeModel(said("Begin.", out=10) | {"stop_reason": model_mod.CONTEXT_FULL}, full)
    _, answer = send(rt, twice, "En nu?")
    assert answer["status"] == chat_q.LIMIT and answer["note"] == chat.NOTE_CONTEXT_FULL
    assert answer["text"] == "Begin."


def test_the_monthly_cap_is_read_fresh_before_every_call(rt):
    """Another run spends while this turn works: the next call does not happen."""
    enable(rt, monthly_cap_usd=1.0)
    steps = build_script(rt)

    def write_first(request):
        step = steps[1](request)
        step["content"][-1]["input"]["weeks"] = step["content"][-1]["input"]["weeks"][:1]
        with rt.engine.begin() as conn:
            conn.execute(
                insert(coach_run).values(
                    job="morning",
                    run_key="elsewhere",
                    for_date=DAY,
                    trigger="schedule",
                    status="done",
                    attempts=1,
                    model="synthetic-model",
                    started_at=NOW,
                    updated_at=NOW,
                    turns=1,
                    input_tokens=1,
                    output_tokens=1,
                    cache_write_tokens=0,
                    cache_read_tokens=0,
                    cost_usd=5.0,
                )
            )
        return step

    model = FakeModel(steps[0], write_first, said("nooit"))
    _, answer = send_form(rt, model)
    assert len(model.requests) == 2
    assert answer["status"] == chat_q.BUDGET
    # The plan is unfinished: the note says why and how far it got.
    assert answer["note"] == f"{chat.NOTE_PLAN_PARTIAL}:1:2:{chat.NOTE_MONTHLY_CAP}"


def test_an_error_while_building_says_how_far_the_plan_got(rt):
    enable(rt)
    steps = build_script(rt)

    def write_first(request):
        step = steps[1](request)
        step["content"][-1]["input"]["weeks"] = step["content"][-1]["input"]["weeks"][:1]
        return step

    broke = model_mod.ModelError("API error 400: bad request", retry=False)
    _, answer = send_form(rt, FakeModel(steps[0], write_first, broke))
    assert answer["status"] == chat_q.FAILED
    assert answer["note"] == f"{chat.NOTE_PLAN_PARTIAL}:1:2:{chat.NOTE_ERROR}"
    assert plan_concepts.get(rt.engine, last_concept(rt))["status"] == plan_concepts.OPEN


def test_weeks_that_have_ended_are_not_missing(rt):
    """A concept that starts in a week already under way: that week can still be written
    and counts; once it has ended it no longer counts as missing."""
    enable(rt)
    steps = build_script(rt)

    def open_now(request):
        step = steps[0](request)
        step["content"][-1]["input"]["start"] = (DAY + timedelta(days=2)).isoformat()
        step["content"][-1]["input"]["end"] = (DAY + timedelta(days=13)).isoformat()
        return step

    def write_both(request):
        step = steps[1](request)
        weeks = step["content"][-1]["input"]["weeks"]
        weeks[0]["monday"] = DAY.isoformat()
        weeks[1]["monday"] = (DAY + timedelta(days=7)).isoformat()
        step["content"][-1]["input"]["sessions"] = []
        return step

    model = FakeModel(open_now, write_both, steps[2], said("Twee weken, de eerste loopt al."))
    _, answer = send_form(rt, model)
    assert answer["status"] == chat_q.DONE and answer["note"] is None, answer
    concept_id = last_concept(rt)
    end = DAY + timedelta(days=400)
    now = chat_results.coverage(rt.engine, concept_id, today=DAY, horizon_end=end)
    assert now == {"weeks": 2, "written": 2, "missing": []}
    later = chat_results.coverage(
        rt.engine, concept_id, today=DAY + timedelta(days=9), horizon_end=end
    )
    assert later["weeks"] == 1 and later["missing"] == []


def _season_sized_check(monkeypatch, count):
    """The plan check as a whole season gives it: synthetic findings, far over the limit."""
    real = plan_concepts.check

    def long_check(*args, **kwargs):
        out = real(*args, **kwargs)
        out["findings"] = [
            {
                "id": f"synthetic.check_{n % 3}",
                "where": {"week": n % 30 + 1, "date": f"2030-01-{n % 28 + 1:02d}"},
                "found": {"en": f"Finding {n}: " + "x" * 200, "nl": f"Bevinding {n}: " + "y" * 200},
                "seen": "x" * 100,
                "check": "A rule text. " * 20,
                "severity": "worth a look",
                "rests_on": {"source": "kb:synthetic", "text": "A source. " * 20},
            }
            for n in range(count)
        ]
        out["counts"] = {"worth a look": count}
        return out

    monkeypatch.setattr(plan_concepts, "check", long_check)


@pytest.mark.parametrize("count", [60, 400])
def test_a_check_longer_than_the_limit_still_counts_as_checked(rt, monkeypatch, count):
    """The check of a whole season is longer than a tool result may be. The model still gets
    valid JSON, the chat records the concept as checked from the call's own input, the result
    can be shown and the loop guard does not trip."""
    _season_sized_check(monkeypatch, count)
    enable(rt)
    model = FakeModel(*build_script(rt))
    _, answer = send_form(rt, model)
    assert answer["status"] == "done"
    assert [t["tool"] for t in answer["tools"]][-2:] == [
        "vibesynergy_plan_concept_check",
        "chat_function_result",
    ]
    assert all(t["ok"] for t in answer["tools"])
    concept_id = last_concept(rt)
    checked = chat_q.main_session(rt.engine)["function"]["checked"]
    assert checked["concept"] == concept_id
    shown = next(
        b
        for r in model.requests
        for m in r["messages"]
        if isinstance(m["content"], list)
        for b in m["content"]
        if b.get("type") == "tool_result" and "findings" in str(b["content"])
    )["content"]
    data = json.loads(shown)["data"]  # valid JSON, not cut
    assert len(shown) <= runner_settings.load(rt).chat_tool_result_chars
    assert data["counts"]["worth a look"] == count
    assert "nl" not in str(data["findings"][0]["found"]) and data["rules"]["synthetic.check_0"]
    if count > 100 or "more" in data:
        assert data["more"]["findings_not_shown"] == count - len(data["findings"])


# --- today's advice and the check-in (#382) --------------------------------------------------


def test_the_daily_function_is_a_conversation_without_a_result_card(rt):
    """Opened from the advice with his form (minutes and feeling), the turn carries the
    daily prompt and context, no plan tools, the answers in words, and a result card is
    refused: the answer is the result. The coach ends the function when it is done."""
    enable(rt)
    model = FakeModel(
        tool_use("chat_function_result", {"concept_id": 1}, 1),
        said("Vandaag 40 minuten rustig: hardlopen op Z2."),
    )
    form = {"function": "daily", "answers": {"minutes": "40", "feel": "heavy"}}
    user, answer = chat.send(
        rt, "Ik heb maar 40 minuten.", None, form=form, client=model, background=False
    )
    answer = chat_q.get_message(rt.engine, answer["id"])
    assert chat_q.active_function(chat_q.main_session(rt.engine))["id"] == "daily"
    assert user["form"]["words"] == (
        "tijd vandaag (nu gekozen): 40 minuten; gevoel (nu gekozen): zware benen"
    )
    first = model.requests[0]
    assert first["system"][-1]["text"].startswith('<function id="daily">')
    names = {t["name"] for t in first["tools"]}
    assert functions.PLAN_TOOLS.isdisjoint(names) and "vibesynergy_plan_session_set" in names
    assert answer["tools"][0]["ok"] is False  # no card for this function
    ended = FakeModel(tool_use("chat_function_end", {}, 1), said("Fijne training."))
    chat.send(rt, "Dank je", None, client=ended, background=False)
    assert chat_q.active_function(chat_q.main_session(rt.engine)) is None


def test_the_daily_form_refuses_what_is_no_option_and_asks_little(rt):
    fn = functions.DAILY
    built = fn.form(rt, DAY)
    assert functions.clean_answers(fn, {"minutes": "40", "feel": "x"}, built, DAY) == {
        "minutes": "40"
    }
    assert functions.clean_answers(fn, {}, built, DAY) == {}
    assert functions.request_text(fn, {}) == "Let's talk about today's advice."
    form = functions.form(rt, "daily", DAY)
    assert [f["id"] for f in form["fields"]] == ["minutes", "feel", "request"]


def test_the_coach_starts_the_daily_function_and_asks_for_the_time(rt):
    enable(rt)
    model = FakeModel(
        tool_use("chat_function_start", {"function": "daily", "ask": ["minutes"]}, 1),
        said("Hoeveel tijd heb je vandaag?"),
    )
    _, answer = chat.send(rt, "Wat doe ik vandaag?", None, client=model, background=False)
    answer = chat_q.get_message(rt.engine, answer["id"])
    assert answer["tools"][0]["form"] == {"function": "daily", "fields": ["minutes"]}


def _session_plan(rt):
    plan_model.create_plan(
        rt.engine,
        name="Example plan",
        start=DAY - timedelta(days=7),
        end=DAY + timedelta(days=20),
        reason="test",
        author="athlete",
    )
    sessions = []
    for offset in (-1, 0, 1, 3, 18):
        sessions.append(
            plan_model.set_session(
                rt.engine,
                session_id=None,
                day=DAY + timedelta(days=offset),
                name=RUN["name"],
                sport=RUN["sport"],
                description=RUN["description"],
                reason="test",
                author="athlete",
            )["session_id"]
        )
    return sessions


def test_session_form_uses_current_plan_and_excludes_past_and_outside_horizon(rt):
    from vibesynergy.query import horizon

    ids = _session_plan(rt)
    built = functions.session_form(rt, DAY)
    assert {o["value"] for o in built["options"]["session_id"]} == set(ids[1:4])
    assert built["options"]["other_session_id"] == built["options"]["session_id"]
    assert built["options"]["date"][0]["value"] == DAY.isoformat()
    assert (
        built["options"]["date"][-1]["value"]
        == horizon.window(rt.settings.data_dir, DAY)[1].isoformat()
    )
    answers = {"session_id": ids[2], "action": "swap", "other_session_id": ids[3]}
    assert functions.clean_answers(functions.SESSION, answers, built, DAY) == answers
    words = functions.session_describe(answers, built)
    assert ids[2] in words and ids[3] in words and (DAY + timedelta(days=1)).isoformat() in words
    with pytest.raises(functions.FormError, match="different session"):
        functions.clean_answers(
            functions.SESSION, {**answers, "other_session_id": ids[2]}, built, DAY
        )
    fit = functions.fit(functions.SESSION, built, answers, DAY)
    assert fit["asked"]["other_session_id"] and not fit["asked"]["date"]
    assert functions.session_form(rt, DAY + timedelta(days=30))["options"]["date"] == []


def test_session_form_leaves_skipped_sessions_out_and_has_no_invented_plan(rt):
    assert functions.session_form(rt, DAY)["options"]["session_id"] == []
    ids = _session_plan(rt)
    plan_model.skip_session(rt.engine, session_id=ids[2], reason="test", author="athlete")
    assert ids[2] not in {
        o["value"] for o in functions.session_form(rt, DAY)["options"]["session_id"]
    }


def test_session_function_starts_from_sheet_and_coach_can_ask_for_action(rt):
    ids = _session_plan(rt)
    enable(rt)
    model = FakeModel(
        tool_use("chat_function_start", {"function": "session", "ask": ["action"]}, 1),
        said("Wil je deze sessie verplaatsen, ruilen of overslaan?"),
    )
    user, answer = chat.send(
        rt,
        "Deze sessie aanpassen",
        None,
        form={"function": "session", "answers": {"session_id": ids[2]}},
        client=model,
        background=False,
    )
    assert ids[2] in user["form"]["words"]
    assert model.requests[0]["system"][-1]["text"].startswith('<function id="session">')
    names = {t["name"] for t in model.requests[0]["tools"]}
    assert {
        "vibesynergy_plan_session_move",
        "vibesynergy_plan_session_skip",
        "vibesynergy_plan_session_set",
        "vibesynergy_plan_check",
    } <= names
    assert not functions.SESSION.preview and not functions.SESSION.tools
    assert chat_q.get_message(rt.engine, answer["id"])["tools"][0]["form"] == {
        "function": "session",
        "fields": ["action"],
    }


def test_session_prompt_is_seeded(rt):
    from vibesynergy.query import coach_prompts, kb_seeds, knowledge

    assert any(a.slug == "coach-prompt-session-chat" for a in kb_seeds.load())
    coach_prompts.seed(rt.engine)
    article = knowledge.get_article(rt.engine, "coach-prompt-session-chat")
    assert "vibesynergy_plan_check" in article["body_md"]
    assert "vibesynergy_plan_session_move" in article["body_md"]


def test_completed_session_is_not_offered_or_changed_from_chat(rt):
    from vibesynergy.derive import unify
    from vibesynergy.model import Activity
    from vibesynergy.normalize.normaliser import write_records
    from vibesynergy.query import chat_approval, horizon

    ids = _session_plan(rt)
    raw = rt.raw.put(
        source="garmin",
        dataset="activities",
        item_key="synthetic",
        payload=b"{}",
        content_type="application/json",
    )
    with rt.engine.begin() as conn:
        write_records(
            conn,
            [Activity("synthetic-run", NOW, DAY, "running", elapsed_s=2400.0)],
            source="garmin",
            raw_item_id=raw.id,
        )
    unify.rebuild(rt.engine)
    assert ids[1] not in {
        o["value"] for o in functions.session_form(rt, DAY)["options"]["session_id"]
    }
    for tool in (
        "vibesynergy_plan_session_move",
        "vibesynergy_plan_session_skip",
        "vibesynergy_plan_session_set",
    ):
        assert "done" in chat_approval.blockers(
            rt,
            tool,
            {"session_id": ids[1], "date": (DAY + timedelta(days=1)).isoformat()},
            confirmation="Yes",
            today=DAY,
            horizon=horizon.window(rt.settings.data_dir, DAY),
        )


def test_the_chat_changes_a_training_beyond_the_plan_horizon(rt):
    from vibesynergy.query import horizon, plan_builder, plan_model
    from vibesynergy.store.schema import plan_session

    ids = _session_plan(rt)
    enable(rt)
    far = horizon.window(rt.settings.data_dir, DAY)[1] + timedelta(days=40)
    args = {"session_id": ids[2], "date": far.isoformat(), "reason": "Asked in the chat"}
    model = FakeModel(tool_use("vibesynergy_plan_session_move", args, 1), said("Staat er."))
    _, answer = chat.send(rt, "Zet deze veel later", None, client=model, background=False)
    answer = chat_q.get_message(rt.engine, answer["id"])
    assert all(t["ok"] for t in answer["tools"]), answer["tools"]
    with rt.engine.connect() as conn:
        row = conn.execute(select(plan_session).where(plan_session.c.id == ids[2])).one()
    assert row.date == far
    plan_id = plan_model.current_plan_id(rt.engine)
    assert plan_id and row.version in plan_builder.agreements(rt.engine, plan_id)


@pytest.mark.parametrize("action", ["move", "skip", "swap"])
def test_session_changes_apply_with_log_undo_and_plan_check(rt, action):
    from vibesynergy.query import chat_approval
    from vibesynergy.store.schema import plan_chat_change, plan_session

    ids = _session_plan(rt)
    enable(rt)
    target = (DAY + timedelta(days=3)).isoformat()
    name = "vibesynergy_plan_session_skip" if action == "skip" else "vibesynergy_plan_session_move"
    args = {"session_id": ids[2], "reason": "Requested in chat"}
    if action != "skip":
        args["date"] = target
    script = [tool_use(name, args, 1)]
    if action == "swap":
        script.append(
            tool_use(
                "vibesynergy_plan_session_move",
                {
                    "session_id": ids[3],
                    "date": (DAY + timedelta(days=1)).isoformat(),
                    "reason": "Requested swap",
                },
                2,
            )
        )
    script += [
        tool_use("vibesynergy_plan_check", {}, 3),
        said("Aangepast. De controle is uitgevoerd."),
    ]
    _, answer = chat.send(
        rt,
        "Pas deze sessie aan",
        None,
        form={"function": "session", "answers": {"session_id": ids[2], "action": action}},
        client=FakeModel(*script),
        background=False,
    )
    answer = chat_q.get_message(rt.engine, answer["id"])
    assert all(t["ok"] for t in answer["tools"]), answer["tools"]
    with rt.engine.connect() as conn:
        changes = list(conn.execute(select(plan_chat_change)).mappings())
        session = (
            conn.execute(select(plan_session).where(plan_session.c.id == ids[2])).mappings().one()
        )
        assert (
            session["status"] == "skipped"
            if action == "skip"
            else session["date"].isoformat() == target
        )
        if action == "swap":
            assert conn.execute(
                select(plan_session.c.date).where(plan_session.c.id == ids[3])
            ).scalar_one() == DAY + timedelta(days=1)
    assert len(changes) == (2 if action == "swap" else 1)
    for change in reversed(changes):
        assert change["status"] == "applied"
        assert any(t.get("undo") == {"plan_chat_change": change["id"]} for t in answer["tools"])
        chat_approval.undo(rt, change["id"])
    with rt.engine.connect() as conn:
        session = (
            conn.execute(select(plan_session).where(plan_session.c.id == ids[2])).mappings().one()
        )
        assert session["date"] == DAY + timedelta(days=1) and session["status"] == "planned"


def test_activity_feedback_uses_the_selected_workout_and_its_matched_session(rt):
    from test_evidence import put

    from vibesynergy.model import Activity
    from vibesynergy.query import coaching

    yesterday = DAY - timedelta(days=1)
    sessions = _session_plan(rt)
    workout = Activity("example", NOW - timedelta(days=1), yesterday, "running", elapsed_s=2400)
    put(
        rt,
        "garmin",
        workout,
        replace(
            workout,
            source_id="example-next",
            local_date=DAY + timedelta(days=1),
            start_utc=NOW + timedelta(days=1),
        ),
        replace(
            workout, source_id="example-class", sport="swimming", start_utc=NOW, local_date=DAY
        ),
    )
    coaching.set_override(rt.engine, "garmin:example-class", True)
    built = functions.activity_form(rt, DAY)
    (ident,) = [a["value"] for a in built["options"]["activity_id"]]
    assert ident == "garmin:example"
    with pytest.raises(functions.FormError, match="Choose a completed activity"):
        functions.clean_answers(
            functions.ACTIVITY, {"activity_id": "garmin:example-class"}, built, DAY
        )
    assert [a["value"] for a in built["options"]["feel"]] == [
        "easy",
        "as_planned",
        "hard",
        "too_hard",
    ]
    assert not functions.ACTIVITY.tools and not functions.ACTIVITY.preview
    enable(rt)
    model = FakeModel(said("Neem de tijd om te herstellen."), said("Dat nemen we mee."))
    answers = {"activity_id": ident, "feel": "hard", "observation": "My legs felt heavy."}
    user, _ = chat.send(
        rt,
        "Talk about this activity.",
        None,
        form={"function": "activity", "answers": answers},
        client=model,
        background=False,
    )
    assert user["form"]["answers"] == answers
    assert "My legs felt heavy." in user["form"]["words"]
    send(rt, model, text="And tomorrow?")
    for request in model.requests:
        block = request["system"][-1]["text"]
        assert '<function id="activity">' in block
        assert ident in block and sessions[0] in block
        assert '<context name="recovery"' in block and '<context name="fitness"' in block
        assert "vibesynergy_log_injury" in {tool["name"] for tool in request["tools"]}


def test_week_default_and_form_choose_the_week_without_asking():
    for offset, expected in enumerate(["last", "last", "this", "this", "this", "this", "this"]):
        assert functions.default_week(DAY + timedelta(days=offset)) == expected
    assert functions.week_monday("this", DAY + timedelta(days=3)) == DAY
    assert functions.week_monday("last", DAY + timedelta(days=3)) == DAY - timedelta(days=7)
    assert functions.week_monday(None, DAY) == DAY - timedelta(days=7)
    built = functions.week_form(None, DAY)
    assert built["prefill"]["week"] == "last"
    assert [o["value"] for o in built["options"]["week"]] == ["last", "this"]
    answers = {"week": "this", "feel": "heavy", "next_week": " Less running "}
    clean = functions.clean_answers(functions.WEEK, answers, built, DAY)
    assert clean["next_week"] == "Less running"
    words = functions.week_describe(clean, built)
    assert DAY.isoformat() in words and "zwaar" in words and "Less running" in words
    assert functions.clean_answers(functions.WEEK, {"feel": "nope"}, built, DAY) == {}
    assert not functions.WEEK.tools and not functions.WEEK.preview
    assert functions.WEEK.checks == ("vibesynergy_plan_check",)


def test_week_prompt_is_seeded_and_names_the_ai_coach(rt):
    from vibesynergy.query import coach_prompts, kb_seeds, knowledge

    assert any(a.slug == "coach-prompt-week-chat" for a in kb_seeds.load())
    coach_prompts.seed(rt.engine)
    body = knowledge.get_article(rt.engine, "coach-prompt-week-chat")["body_md"]
    assert "AI-coach" in body
    assert "vibesynergy_plan_check" in body and "Ongedaan maken" in body


@pytest.mark.parametrize(
    ("answers", "monday"),
    [({"week": "this", "feel": "good"}, DAY), ({"feel": "good"}, DAY - timedelta(days=7))],
)
def test_week_function_reviews_the_chosen_week(rt, answers, monday):
    _session_plan(rt)
    enable(rt)
    model = FakeModel(said("De week was prima."))
    user, _ = chat.send(
        rt,
        "Let's review the week.",
        None,
        form={"function": "week", "answers": answers},
        client=model,
        background=False,
    )
    assert user["form"]["answers"] == answers
    assert "gevoel van de week: goed" in user["form"]["words"]
    block = model.requests[0]["system"][-1]["text"]
    assert '<function id="week">' in block
    assert f'"start": "{monday.isoformat()}"' in block
    assert '<context name="recovery"' in block and '<context name="plan_horizon"' in block
    tools = {tool["name"] for tool in model.requests[0]["tools"]}
    assert "vibesynergy_plan_session_move" in tools and "vibesynergy_plan_check" in tools


def test_threshold_form_greys_a_sport_without_recent_training_and_describes_the_answers(rt):
    from test_evidence import put

    from vibesynergy.model import Activity

    put(
        rt,
        "garmin",
        Activity("example", NOW - timedelta(days=3), DAY - timedelta(days=3), "running"),
        Activity("old", NOW - timedelta(days=200), DAY - timedelta(days=200), "cycling"),
    )
    built = functions.threshold_form(rt, DAY)
    assert [o["value"] for o in built["options"]["test"]] == ["ftp", "run", "css"]
    assert [o["value"] for o in built["options"]["test"] if o["has_data"]] == ["run"]
    assert built["prefill"]["when"] == "suggest"
    assert built["options"]["date"][0]["value"] == DAY.isoformat()
    states = functions.fit(functions.THRESHOLD, built, {}, DAY)["states"]["test"]
    assert set(states) == {"ftp", "css"} and "90 days" in states["ftp"]["text"]
    with pytest.raises(functions.FormError):
        functions.clean_answers(functions.THRESHOLD, {"test": "ftp"}, built, DAY)
    answers = {"test": "run", "when": "date", "date": DAY.isoformat(), "request": " After work "}
    clean = functions.clean_answers(functions.THRESHOLD, answers, built, DAY)
    assert clean["request"] == "After work"
    words = functions.threshold_describe(clean, built)
    assert "drempeltest hardlopen" in words and DAY.isoformat() in words
    only_when = functions.clean_answers(
        functions.THRESHOLD, {"when": "suggest", "date": DAY.isoformat()}, built, DAY
    )
    assert only_when == {"when": "suggest"}
    assert not functions.THRESHOLD.tools and not functions.THRESHOLD.preview
    assert functions.THRESHOLD.checks == ("vibesynergy_plan_check",)


def test_threshold_prompt_is_seeded_and_names_the_ai_coach(rt):
    from vibesynergy.query import coach_prompts, kb_seeds, knowledge

    assert any(a.slug == "coach-prompt-threshold-chat" for a in kb_seeds.load())
    coach_prompts.seed(rt.engine)
    body = knowledge.get_article(rt.engine, "coach-prompt-threshold-chat")["body_md"]
    assert "AI-coach" in body
    assert "vibesynergy_plan_check" in body and "Ongedaan maken" in body


def test_threshold_function_loads_thresholds_with_their_age_and_the_plan_tools(rt):
    from test_evidence import put

    from vibesynergy.model import Activity
    from vibesynergy.query import thresholds

    _session_plan(rt)
    put(rt, "garmin", Activity("ride", NOW - timedelta(days=2), DAY - timedelta(days=2), "cycling"))
    thresholds.set_value(
        rt.engine,
        sport="bike",
        metric="ftp",
        value=250,
        date_set=DAY - timedelta(days=100),
        today=DAY,
    )
    enable(rt)
    model = FakeModel(said("Donderdag past goed."))
    user, _ = chat.send(
        rt,
        "Let's plan a threshold test.",
        None,
        form={"function": "threshold", "answers": {"test": "ftp", "when": "suggest"}},
        client=model,
        background=False,
    )
    assert "wanneer: stel een goede dag voor" in user["form"]["words"]
    block = model.requests[0]["system"][-1]["text"]
    assert '<function id="threshold">' in block
    assert '<context name="thresholds"' in block and '"age_days": 100' in block
    assert '<context name="plan_horizon"' in block and '<context name="recovery"' in block
    tools = {tool["name"] for tool in model.requests[0]["tools"]}
    assert {"vibesynergy_plan_session_set", "vibesynergy_plan_check"} <= tools


def test_diary_form_offers_recent_notes_and_a_missing_one_is_refused(rt):
    from vibesynergy.query import journal

    sick = journal.add_note(
        rt.engine,
        text="Sore throat since last night.",
        start=DAY - timedelta(days=1),
        tags=["sick"],
    )
    journal.add_note(rt.engine, text="Old trip.", start=DAY - timedelta(days=200), tags=["travel"])
    built = functions.diary_form(rt, DAY)
    assert [o["value"] for o in built["options"]["note_id"]] == [sick["id"]]
    assert [o["value"] for o in built["options"]["want"]] == ["advice", "adjust", "none"]
    answers = {"note_id": sick["id"], "want": "adjust", "request": " Race next week "}
    clean = functions.clean_answers(functions.DIARY, answers, built, DAY)
    assert clean["request"] == "Race next week"
    words = functions.diary_describe(clean, built)
    assert sick["id"] in words and "pas de komende dagen aan" in words
    with pytest.raises(functions.FormError, match="Choose a diary note"):
        functions.clean_answers(functions.DIARY, {"note_id": "note-missing"}, built, DAY)
    # Without a note the form is free text only.
    assert functions.clean_answers(functions.DIARY, {"request": "I slept badly."}, built, DAY) == {
        "request": "I slept badly."
    }
    assert not functions.DIARY.tools and not functions.DIARY.preview
    assert functions.DIARY.checks == ("vibesynergy_plan_check",)


def test_diary_chat_gets_the_note_the_recent_notes_and_the_plan(rt):
    from vibesynergy.query import journal

    _session_plan(rt)
    sick = journal.add_note(
        rt.engine, text="Fever and a cough.", start=DAY - timedelta(days=1), tags=["sick"]
    )
    other = journal.add_note(rt.engine, text="Slept badly.", start=DAY - timedelta(days=5))
    journal.add_note(rt.engine, text="Old note.", start=DAY - timedelta(days=30))
    enable(rt)
    model = FakeModel(said("Rust uit en bouw daarna op."), said("Dat nemen we mee."))
    user, _ = chat.send(
        rt,
        "Let's talk about this diary note.",
        None,
        form={"function": "diary", "answers": {"note_id": sick["id"], "want": "adjust"}},
        client=model,
        background=False,
    )
    assert "pas de komende dagen aan" in user["form"]["words"]
    send(rt, model, text="And the run on Thursday?")
    for request in model.requests:
        block = request["system"][-1]["text"]
        assert '<function id="diary">' in block
        assert "Fever and a cough." in block and "Slept badly." in block
        assert "Old note." not in block
        assert block.index("Fever and a cough.") < block.index("Slept badly.")  # note first
        assert other["id"] in block and '<context name="plan_horizon"' in block
        assert '<context name="recovery"' in block and '<context name="safety"' in block
        tools = {tool["name"] for tool in request["tools"]}
        assert "vibesynergy_plan_session_move" in tools and "vibesynergy_plan_check" in tools


def test_diary_prompt_is_seeded_and_names_the_ai_coach(rt):
    from vibesynergy.query import coach_prompts, kb_seeds, knowledge

    assert any(a.slug == "coach-prompt-diary-chat" for a in kb_seeds.load())
    coach_prompts.seed(rt.engine)
    body = knowledge.get_article(rt.engine, "coach-prompt-diary-chat")["body_md"]
    assert "AI-coach" in body
    assert "vibesynergy_plan_check" in body and "Ongedaan maken" in body


def test_race_form_offers_coming_races_and_a_missing_one_is_refused(rt):
    from tests_helpers import add_race

    coming = add_race(rt.engine, "Example Half", DAY + timedelta(days=30), "A")
    add_race(rt.engine, "Old Ten", DAY - timedelta(days=40), "B")
    built = functions.race_form(rt, DAY)
    assert [o["value"] for o in built["options"]["race_id"]] == [coming]
    assert [o["value"] for o in built["options"]["change"]] == [
        "new",
        "moved",
        "priority",
        "dropped",
        "other",
    ]
    answers = {"race_id": coming, "change": "moved", "request": " Now on a Sunday "}
    clean = functions.clean_answers(functions.RACE, answers, built, DAY)
    assert clean["request"] == "Now on a Sunday"
    words = functions.race_describe(clean, built)
    assert coming in words and "de datum is verschoven" in words
    with pytest.raises(functions.FormError, match="Choose a race or event"):
        functions.clean_answers(functions.RACE, {"race_id": "race-missing"}, built, DAY)
    assert functions.clean_answers(functions.RACE, {"request": "A new race."}, built, DAY) == {
        "request": "A new race."
    }
    assert not functions.RACE.tools and not functions.RACE.preview
    assert functions.RACE.checks == ("vibesynergy_plan_check",)


def test_race_chat_gets_the_race_the_calendar_and_the_plan_tools(rt):
    from tests_helpers import add_race

    _session_plan(rt)
    chosen = add_race(rt.engine, "Example Half", DAY + timedelta(days=30), "A")
    enable(rt)
    model = FakeModel(said("Bouw een week langer af."), said("Dat nemen we mee."))
    user, _ = chat.send(
        rt,
        "Let's adjust my plan to this race change.",
        None,
        form={"function": "race", "answers": {"race_id": chosen, "change": "moved"}},
        client=model,
        background=False,
    )
    assert "de datum is verschoven" in user["form"]["words"]
    send(rt, model, text="And the long run on Sunday?")
    for request in model.requests:
        block = request["system"][-1]["text"]
        assert '<function id="race">' in block
        assert '<context name="race_change"' in block and "Example Half" in block
        for name in ("races", "plan_horizon", "plan_next_week", "training_history"):
            assert f'<context name="{name}"' in block
        for name in ("recovery", "safety", "plan_methods"):
            assert f'<context name="{name}"' in block
        tools = {tool["name"] for tool in request["tools"]}
        assert "vibesynergy_plan_session_move" in tools and "vibesynergy_plan_check" in tools


def test_race_prompt_is_seeded_and_names_the_ai_coach(rt):
    from vibesynergy.query import coach_prompts, kb_seeds, knowledge

    assert any(a.slug == "coach-prompt-race-chat" for a in kb_seeds.load())
    coach_prompts.seed(rt.engine)
    body = knowledge.get_article(rt.engine, "coach-prompt-race-chat")["body_md"]
    assert "AI-coach" in body
    assert "vibesynergy_plan_check" in body and "Ongedaan maken" in body


def test_the_workout_function_saves_an_own_workout_and_takes_a_reply(rt):
    """From the library's "Ask the AI coach": the turn carries the workout prompt and the
    write tool, what it saves is listed as a change with its undo page, and the athlete's
    reply revises the same workout."""
    from vibesynergy.query import own_workouts

    enable(rt)
    save = {"name": "Made up easy", "purpose": "Synthetic.", "sport": "run", "text": "- 30m free"}
    model = FakeModel(tool_use("chat_workout_save", save, 1), said("Staat in je bibliotheek."))
    form = {"function": "workout", "answers": {"workout_id": "run_easy", "change": "shorter"}}
    user, answer = chat.send(rt, "Korter graag", None, form=form, client=model, background=False)
    assert "id run_easy" in user["form"]["words"] and "korter" in user["form"]["words"]
    first = model.requests[0]
    assert first["system"][-1]["text"].startswith('<function id="workout">')
    assert chat.WORKOUT_TOOL in {t["name"] for t in first["tools"]}
    answer = chat_q.get_message(rt.engine, answer["id"])
    assert answer["tools"][0]["ok"] and answer["tools"][0]["undo"] == {"link": "#/kb/changes"}
    [made] = own_workouts.listing(rt.engine)
    reply = FakeModel(
        tool_use("chat_workout_save", {**save, "text": "- 20m free", "workout_id": made["id"]}, 1),
        said("Nog korter gemaakt."),
    )
    chat.send(rt, "Nog korter", None, client=reply, background=False)
    [found] = own_workouts.listing(rt.engine)
    assert found["id"] == made["id"] and found["seconds"] == 1200


def test_only_the_workout_function_offers_the_workout_write(rt):
    names = [d["name"] for d in chat.local_definitions(functions.DIARY)]
    assert chat.WORKOUT_TOOL not in names
    assert chat.WORKOUT_TOOL in [d["name"] for d in chat.local_definitions(functions.WORKOUT)]


# --- the model's thinking in a turn whose function changes (#921) -------------------------------


def thinks(response, sign="sig"):
    """The response with a thinking block first, signed with everything that came before it."""
    block = {"type": "thinking", "thinking": "", "signature": sign}
    return {**response, "content": [block, *response["content"]]}


def prefix(request):
    return json.dumps([request["system"], request["tools"]], sort_keys=True)


def thought(request):
    return [
        b["signature"]
        for m in request["messages"]
        if isinstance(m["content"], list)
        for b in m["content"]
        if b.get("type") == "thinking"
    ]


def adaptive(monkeypatch):
    spec = {"kind": "effort", "values": ["low", "medium", "high"], "adaptive": True}
    monkeypatch.setattr(chat.catalog, "reasoning", lambda rt, provider, model: spec)


def test_a_question_in_an_active_function_changes_nothing_before_the_thinking(rt, monkeypatch):
    """A provider refuses a thinking block when the system prompt or the tools before it
    changed: asking the athlete something leaves both as they were."""
    adaptive(monkeypatch)
    enable(rt)
    # The function's block holds the state of now, so built again it reads differently.
    built = []
    block = chat.function_block

    def as_of_now(*args, **kwargs):
        built.append(1)
        return f"{block(*args, **kwargs)}\nBuilt: {len(built)}"

    monkeypatch.setattr(chat, "function_block", as_of_now)
    question = {"question": "Made-up question?", "options": ["7 days", "10 days"]}
    open_, write, *_ = build_script(rt)
    ask = tool_use("chat_function_start", {"function": "plan", "questions": [question]}, 3)
    model = FakeModel(
        lambda r: thinks(open_(r), "one"),
        lambda r: thinks(write(r), "two"),
        thinks(ask, "three"),
        said("Eén keuze voor je."),
    )
    _, answer = send_form(rt, model)
    assert answer["status"] == chat_q.DONE
    assert len({prefix(r) for r in model.requests}) == 1
    assert thought(model.requests[-1]) == ["one", "two", "three"]


def test_a_function_started_in_a_turn_drops_the_thinking_before_it(rt, monkeypatch):
    """Its tools and prompt are new, so the earlier thinking no longer fits; what the model
    thinks after that goes back as usual."""
    adaptive(monkeypatch)
    enable(rt)
    model = FakeModel(
        thinks(tool_use("vibesynergy_overview", {}, 1), "old"),
        thinks(tool_use("chat_function_start", {"function": "plan"}, 2), "older"),
        thinks(tool_use("vibesynergy_races", {}, 3), "new"),
        said("Klaar."),
    )
    chat.send(rt, "Maak een schema voor mij", None, client=model, background=False)
    first, second, third, last = model.requests
    assert prefix(first) == prefix(second) != prefix(third) == prefix(last)
    assert [thought(r) for r in (second, third, last)] == [["old"], [], ["new"]]
    calls = [b["id"] for m in third["messages"][1:] for b in m["content"] if b.get("id")]
    assert calls == ["tu_1", "tu_2"]  # the calls themselves stay


def test_only_thinking_bound_to_the_prefix_is_dropped():
    details = {"type": model_mod.REASONING_DETAILS, "details": [{"text": "made up"}]}
    call = {"type": "tool_use", "id": "tu_1", "name": "x", "input": {}}

    def left(content, **request):
        messages = [{"role": "user", "content": "x"}, {"role": "assistant", "content": content}]
        guards.drop_thinking(messages, request)
        return [b["type"] for b in messages[1]["content"]]

    signed = {"type": "thinking", "thinking": "", "signature": "sig"}
    assert left([signed, call], thinking={"type": "adaptive"}) == ["tool_use"]
    assert left([signed]) == ["text"]  # never an empty message
    # A thinking budget needs its block back; another maker's details are not bound.
    assert left([signed, call], thinking={"type": "enabled"}) == ["thinking", "tool_use"]
    assert left([details, call], model="example/one") == [details["type"], "tool_use"]
    assert left([details, call], model="anthropic/example") == ["tool_use"]
