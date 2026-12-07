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
from sqlalchemy import insert, select
from test_chat import DAY, NOW, TAILNET, WRITE, FakeModel, enable, said, tool_use, usage
from tests_helpers import add_race

from vibesynergy.coach_runner import chat, functions, runner
from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.mcp import server as mcp_server
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.query import chat_results, plan_concepts, plan_model, plan_revision
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log, coach_run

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
    from vibesynergy.mcp.tools import orientation
    from vibesynergy.query import plan_proposals

    for module in (chat, runner, chat_q, timeutil, plan_proposals, plan_revision, plan_model):
        monkeypatch.setattr(module, "utc_now", lambda: NOW)
    monkeypatch.setattr(plan_concepts, "utc_now", lambda: NOW)
    for module in (mcp_server, timeutil, orientation):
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
    """Open a concept on the athlete's message, write one week and a session, check it and
    show it."""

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
                "weeks": [{"monday": MONDAY.isoformat(), "phase": "base", "kind": "load"}],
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


def test_the_form_offers_few_choices_prefilled_and_greys_what_does_not_fit(rt):
    add_race(rt.engine, "Example city run", RACE_DAY, "A", sport="run")
    found = portal(rt).get("/api/chat/functions/plan").json()["data"]
    assert found["state"] == "off" and found["settings_link"] == "#/coach/settings"
    assert [f["id"] for f in found["fields"]] == [
        "goal",
        "period",
        "sports",
        "days",
        "hours",
        "method",
        "request",
    ]
    options = {f["id"]: f["options"] for f in found["fields"]}
    assert [o["value"] for o in options["goal"]][-1] == "none"  # "none" is a valid choice
    race = options["goal"][0]
    assert race["name"] == "Example city run" and race["priority"] == "A"
    assert next(o for o in options["period"] if o["value"] == "race")["needs"] == {"goal": "race"}
    assert options["method"][0]["value"] == functions.COACH_CHOOSES
    assert found["prefill"]["goal"] == race["value"] and found["prefill"]["period"] == "race"
    assert found["prefill"]["method"] == functions.COACH_CHOOSES
    assert len(found["prefill"]["days"]) >= 2
    assert portal(rt).get("/api/chat/functions/nope").status_code == 404


def test_answers_are_checked_against_the_options(rt):
    built = functions.PLAN.form(rt, DAY)
    clean = functions.clean_answers(
        functions.PLAN,
        {
            "goal": "none",
            "period": "race",  # no race: dropped, the coach works it out
            "sports": ["run", "kayak", "run", "strength"],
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
        "sports": ["run", "strength"],
        "days": ["1", "3"],
        "hours": "6",
        "request": "geen zwembad op vrijdag",
    }
    with pytest.raises(functions.FormError):
        functions.clean_answers(functions.PLAN, {"days": ["2"]}, built)
    words = functions.PLAN.describe(clean, built)
    assert "geen wedstrijd" in words and "lopen, kracht" in words and "di, do" in words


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
    assert card["cost_usd"] == answer["cost_usd"]
    # The turn ran with the function's ceilings, and its run row says which function.
    with rt.engine.connect() as conn:
        (row,) = conn.execute(select(coach_run).where(coach_run.c.job == "chat"))
    assert row.harness["function"] == "plan"


def test_doorvoeren_applies_the_concept_as_the_athletes_own_act_with_undo(rt):
    enable(rt)
    send_form(rt, FakeModel(*build_script(rt)))
    concept_id = last_concept(rt)
    client = portal(rt)
    applied = client.post(f"/api/chat/concepts/{concept_id}/apply", headers=WRITE)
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
    card = client.get(f"/api/chat/concepts/{concept_id}").json()["data"]["concept"]
    assert card["status"] == "submitted" and card["revision"] == revision
    assert card["undone"] is False
    again = client.post(f"/api/chat/concepts/{concept_id}/apply", headers=WRITE)
    assert again.status_code == 409 and again.json()["code"] == "not_open"
    # The undo shown in the chat is the revision's own.
    assert client.post(f"/api/plan/revisions/{revision}/revert", headers=WRITE).status_code == 200
    card = client.get(f"/api/chat/concepts/{concept_id}").json()["data"]["concept"]
    assert card["undone"] is True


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
    assert [c["id"] for c in listed] == [concept_id]
    shown = client.post(
        "/api/chat/function", json={"function": "plan", "concept_id": concept_id}, headers=WRITE
    )
    assert shown.json()["data"]["active"]["concept_id"] == concept_id
    assert chat.FUNCTION_RESULT in {d["name"] for d in chat.local_definitions(functions.PLAN)}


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
    _, answer = send_form(rt, model)
    assert answer["tools"][0]["ok"] is False
    refused = model.requests[1]["messages"][-1]["content"][0]
    assert "request_ref chat:<id>" in refused["content"]
    assert plan_concepts.listing(rt.engine, None) == []


def test_a_function_turn_has_its_own_higher_ceilings(rt):
    settings = replace(
        rt.settings, coach_runner={"chat_max_rounds": 1, "chat_function_max_rounds": 3}
    )
    rt.settings = settings
    enable(rt)
    loop = [tool_use("vibesynergy_today", {}, n) for n in range(1, 6)]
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


def test_a_function_is_over_after_two_days_without_use(rt, monkeypatch):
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
    assert (
        client.post(f"/api/chat/concepts/{concept['id']}/apply", headers=WRITE).status_code == 404
    )


def test_every_text_of_a_form_has_a_dutch_translation(rt):
    """The form's words live in the declaration (English, one place); the portal translates
    them, so each has its Dutch entry."""
    from pathlib import Path

    nl = json.loads(
        (Path(__file__).parents[1] / "src/vibesynergy/portal/static/i18n/nl.json").read_text()
    )
    for fn in functions.FUNCTIONS.values():
        texts = {fn.title, fn.request}
        built = fn.form(rt, DAY)
        for f in fn.fields:
            texts |= {f.label, f.hint}
            texts |= {o["label"] for o in built["options"].get(f.id, []) if o.get("label")}
        missing = sorted(t for t in texts if t not in nl)
        assert not missing, missing
