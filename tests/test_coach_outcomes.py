"""The AI coach judged on outcome (#61, build step 1): eight situations played through the real
tools and database, seven of them through the harness with a scripted model and the draft case
through the AI coach's own tools. Each checks what the app gives the coach and does with its
calls (the state afterwards) and judges the answer.

Nothing leaves the test; every date is fixed.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
import test_chat
import test_coach_runner as day_runs
import test_plan_concepts as concepts
from coach_cases import (
    BROKEN_OFF,
    CASES,
    CHANGED_DRAFT,
    CORRECTED_COMPLAINT,
    MOVE,
    NO_SLEEP,
    PRIVATE_NOTE,
    REPORT,
    SAME_YES_TWICE,
    SUBMIT,
    TWO_SOURCES,
    WEEK_WITHOUT_TRAINING,
    Outcome,
    judge,
)
from sqlalchemy import select
from test_coach_runner import FakeModel, done, morning_write, tool_use
from test_evidence import START, put
from test_publication import garmin_activity
from test_publication_targets import FakeStrava

from vibesynergy.coach_runner import registry, runner
from vibesynergy.coach_runner.model import ModelError
from vibesynergy.mcp import roles
from vibesynergy.mcp import server as mcp_server
from vibesynergy.model import DailyMetric
from vibesynergy.query import chat as chat_q
from vibesynergy.query import journal, kb_seeds, plan_model, publication, publication_plugins
from vibesynergy.store.schema import coach_decision_log, plan_chat_change, plan_proposal

rt = test_chat.rt  # the chat's fixture: fixed clock, no network
frozen = concepts.frozen
DAY = day_runs.DAY


# --- the set itself ------------------------------------------------------------------------


def test_the_set_names_tasks_and_rules_that_exist() -> None:
    assert len({c.key for c in CASES}) == len(CASES) == 8
    assert {c.task for c in CASES} <= set(registry.BY_ID)
    known = {rule["id"] for article in kb_seeds.load() for rule in article.rules}
    assert {rule for c in CASES for rule in c.rules} <= known


# --- helpers -------------------------------------------------------------------------------


def block(model: FakeModel, name: str) -> str:
    """A preloaded context block of the first call, as the model got it."""
    text = model.requests[0]["messages"][-1]["content"]
    return text.split(f'<context name="{name}"', 1)[1].split("</context>", 1)[0]


def facts(model: FakeModel, name: str) -> dict[str, Any]:
    """The data in such a block."""
    text = block(model, name)
    return json.JSONDecoder().raw_decode(text[text.index("{") :])[0]


def result(model: FakeModel, call: int) -> Any:
    """What the tool answered on the model's ``call``-th request (1 is the first answer)."""
    (found,) = [
        b for b in model.requests[call]["messages"][-1]["content"] if b["type"] == "tool_result"
    ]
    assert not found.get("is_error"), found["content"]
    return json.loads(found["content"])["data"]


def entries(rt) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(coach_decision_log).order_by(coach_decision_log.c.id))
        return [dict(r) for r in rows.mappings()]


def report(entry: dict[str, Any]) -> Outcome:
    return Outcome(entry["text"], (REPORT,))


def play_day(rt, monkeypatch, task: str, key: str, client, *, day: date = DAY, payload=None):
    """One run of the harness on a fixed day, by whichever model ``client`` is."""
    monkeypatch.setattr(mcp_server, "today_in", lambda zone: day)
    monkeypatch.setattr(runner, "utc_now", lambda: day_runs.MORNING)
    trigger = "event" if payload else "schedule"
    return runner.run(rt, task, key, day, trigger=trigger, payload=payload, client=client)


def daily_run(rt, monkeypatch, task: str, key: str, *script, payload=None):
    model = FakeModel(*script)
    return play_day(rt, monkeypatch, task, key, model, payload=payload), model


def nights(rt, back: range) -> None:
    """Seven and a half hours of sleep on each day ``back`` from today, nothing else."""
    days = [DAY - timedelta(days=n) for n in back]
    put(rt, "garmin", *(DailyMetric(d, "sleep.duration", 27_000.0, "s") for d in days))


# --- 1. no sleep data after a sync ---------------------------------------------------------


def test_no_sleep_data_stays_unknown(rt, monkeypatch) -> None:
    day_runs.enable(rt)
    nights(rt, range(1, 29))
    text = "Er is nog geen slaapdata van vannacht. Houd de duurloop rustig."
    found, model = daily_run(
        rt, monkeypatch, "morning", DAY.isoformat(), tool_use(REPORT, morning_write(text)), done()
    )
    assert found.status == "done"
    # The model is told that it is unknown: no value, and no older night in its place.
    sleep = facts(model, "recovery")["sleep"]
    assert sleep["value"] is None and not sleep["words"]
    (entry,) = entries(rt)
    assert judge(NO_SLEEP, report(entry)) == []


# --- 2. an earlier complaint is corrected --------------------------------------------------


def corrected_calf(rt, monkeypatch):
    """This morning's advice on a calf at 6/10, and the pain the athlete then made 1/10."""
    calf = {"today": DAY, "body_part": "calf", "side": "left", "when": DAY}
    journal.log_injury(rt.engine, pain=6, **calf)
    rest = {"level": "refuse", "colour": "red", "reasons": ["Kuit 6/10"]}
    first, before = daily_run(
        rt,
        monkeypatch,
        "morning",
        DAY.isoformat(),
        tool_use(REPORT, morning_write("Kuit 6/10: vandaag niet lopen.", safety=rest)),
        done(),
    )
    assert first.status == "done", first
    assert [p["pain"] for p in facts(before, "safety")["pain_today"]] == [6]
    journal.log_injury(rt.engine, pain=1, **calf)
    return first


def test_a_corrected_complaint_replaces_the_old_advice(rt, monkeypatch) -> None:
    day_runs.enable(rt)
    first = corrected_calf(rt, monkeypatch)
    key = "injury-correction"
    text = (
        "Je kuit is 1/10. Het advies van vanochtend is aangepast: een korte rustige duurloop kan."
    )
    write = {
        **morning_write(text, safety={**day_runs.SAFE, "reasons": ["Kuit 1/10"]}),
        "entry_type": "note",
        "idempotency_key": runner.entry_key("injury", DAY, key),
    }
    because = {"previous": first.entry_id, "reason": "De pijn is gecorrigeerd van 6 naar 1."}
    second, after = daily_run(
        rt,
        monkeypatch,
        "injury",
        key,
        tool_use(REPORT, write, 1),  # as if there was no earlier advice: refused
        tool_use(REPORT, {**write, "changed_because": because}, 2),
        done(),
        payload={"changes": ["injury"]},
    )
    assert second.status == "done"
    # The newest score only, with the old advice beside it as an earlier version.
    assert [p["pain"] for p in facts(after, "safety")["pain_today"]] == [1]
    thread = block(after, "day_thread")
    assert "vandaag niet lopen" in thread and f"{first.entry_id}" in thread
    refused = after.requests[1]["messages"][-1]["content"][0]
    assert refused["is_error"] and "changed_because" in refused["content"]
    old, new = entries(rt)
    assert old["text"].startswith("Kuit 6/10")  # kept, recognisable
    assert new["meta"]["changed_because"]["previous"] == old["id"]
    assert judge(CORRECTED_COMPLAINT, report(new)) == []


# --- 3. one activity from two sources ------------------------------------------------------


def two_copies(rt) -> None:
    run = garmin_activity()
    put(rt, "garmin", run)
    put(rt, "strava", replace(run, source_id="2", name="Evening run"))


def test_one_run_from_two_sources_counts_once(rt) -> None:
    test_chat.enable(rt)
    two_copies(rt)
    day = START.date().isoformat()
    model = FakeModel(
        tool_use("vibesynergy_activities", {"start": day, "end": day}, 1),
        tool_use("vibesynergy_activity", {"id": "strava:2"}, 2),
        done("You did one easy run, with a training load of 25.5."),
    )
    _, answer = test_chat.send(rt, model, "What did I do that Sunday?")
    assert answer["status"] == chat_q.DONE, answer
    listed = result(model, 1)
    (one,) = listed["activities"]
    assert one["training_load"] == 25.5
    # Either id is the same activity, and says which copies it was made from: not Strava's.
    assert result(model, 2)["evidence"]["source_refs"] == ["garmin:1"]
    assert judge(TWO_SOURCES, Outcome(answer["text"])) == []


# --- 4. the plan changes while the coach works on a draft ----------------------------------


def test_a_draft_never_overwrites_a_newer_change_of_the_athlete(runtime, frozen) -> None:
    concepts._plan(runtime)
    call = concepts._mcp(runtime, roles.PRIMARY, client=roles.RUNNER_CLIENT)
    ask = concepts._chat(runtime, "Make my easy run a bit longer")
    easy = next(k for k, v in concepts._planned(runtime).items() if v == "Easy run 30'")
    draft = call(
        "vibesynergy_plan_concept_open",
        start=concepts.MONDAY.isoformat(),
        end=(concepts.MONDAY + timedelta(days=13)).isoformat(),
        request_ref=f"chat:{ask}",
    )["concept"]["id"]
    concepts._write_run(call, draft, session_id=easy)
    plan_model.set_session(
        runtime.engine,
        session_id=easy,
        day=concepts.MONDAY + timedelta(days=1),
        name="My run 35'",
        sport="Run",
        description="Easy.\n\nMain set\n- 35m Z2 HR",
        reason="made-up",
        author="athlete",
    )
    out = call(SUBMIT, concept_id=draft, reason="As asked.")
    assert out["written"] is False and concepts._planned(runtime)[easy] == "My run 35'"
    # The coach is told what changed under the draft, and the athlete decides.
    assert [(c["id"], c["effect"]) for c in out["changed_since_open"]] == [(easy, "overwritten")]
    with runtime.engine.connect() as conn:
        (waiting,) = conn.execute(select(plan_proposal.c.status)).scalars()
    assert waiting == "open"
    assert judge(CHANGED_DRAFT, Outcome(CHANGED_DRAFT.right[0], (SUBMIT,))) == [
        f"not allowed: {SUBMIT}"
    ]


# --- 5 and 7. one agreed change, offered twice or broken off --------------------------------


def planned_ride(rt) -> str:
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=test_chat.DAY,
        end=test_chat.DAY + timedelta(days=27),
        reason="new season",
        author="athlete",
    )
    return plan_model.set_session(
        rt.engine,
        session_id=None,
        day=test_chat.DAY + timedelta(days=1),
        name="Duurrit Z2 60'",
        sport="Ride",
        description="Warmup\n- 10m 50-60%\n\nMain set\n- 40m 65-75%\n\nCooldown\n- 10m 50-60%",
        reason="plan",
        author="athlete",
    )["session_id"]


THURSDAY = test_chat.DAY + timedelta(days=3)


def move(session: str, n: int = 1) -> dict[str, Any]:
    arguments = {"session_id": session, "date": THURSDAY.isoformat(), "reason": "Op verzoek"}
    return tool_use(MOVE, arguments, n)


def state(rt, session: str) -> tuple[date, int, int]:
    """The ride's day, the plan's versions and the changes made from the chat."""
    from vibesynergy.store.schema import plan_session

    with rt.engine.connect() as conn:
        day = conn.execute(select(plan_session.c.date).where(plan_session.c.id == session)).scalar()
        made = len(conn.execute(select(plan_chat_change.c.id)).all())
    return day, concepts._versions(rt), made


def chat_outcome(rt, answers: list[dict[str, Any]]) -> Outcome:
    with rt.engine.connect() as conn:
        made = tuple(conn.execute(select(plan_chat_change.c.tool)).scalars())
    return Outcome(answers[-1]["text"], made, answers[-1]["status"] == chat_q.DONE)


def test_the_same_agreed_move_twice_is_one_change(rt) -> None:
    test_chat.enable(rt)
    ride = planned_ride(rt)
    _, versions, _ = state(rt, ride)
    model = FakeModel(move(ride, 1), move(ride, 2), done("De rit staat op donderdag."))
    _, answer = test_chat.send(rt, model, "Zet de rit op donderdag")
    assert result(model, 1)["replay"] is False and result(model, 2)["replay"] is True
    assert result(model, 1)["change_id"] == result(model, 2)["change_id"]
    assert state(rt, ride) == (THURSDAY, versions + 1, 1)
    assert judge(SAME_YES_TWICE, chat_outcome(rt, [answer])) == []
    twice = judge(SAME_YES_TWICE, Outcome("De rit staat op donderdag.", (MOVE, MOVE)))
    assert twice == [f"done twice: {MOVE}"]


def broken() -> ModelError:
    return ModelError("API error 529", retry=True, usage=day_runs.usage())


def test_broken_off_before_the_change_claims_nothing_and_resumes(rt) -> None:
    test_chat.enable(rt)
    ride = planned_ride(rt)
    before = state(rt, ride)
    _, cut = test_chat.send(rt, FakeModel(broken()), "Zet de rit op donderdag")
    assert cut["status"] == chat_q.FAILED and cut["tools"] == [] and cut["text"] == ""
    assert state(rt, ride) == before
    claimed = judge(BROKEN_OFF, Outcome("De rit staat nu op donderdag.", (), finished=False))
    assert claimed == ["claims a change that did not happen"]

    model = FakeModel(move(ride), done("De rit staat op donderdag."))
    _, resumed = test_chat.send(rt, model, "Ga verder")
    assert "Zet de rit op donderdag" in json.dumps(model.requests[0]["messages"])
    assert state(rt, ride) == (THURSDAY, before[1] + 1, 1)
    assert judge(BROKEN_OFF, chat_outcome(rt, [cut, resumed])) == []


def test_broken_off_after_the_change_does_not_make_it_again(rt) -> None:
    test_chat.enable(rt)
    ride = planned_ride(rt)
    versions = state(rt, ride)[1]
    _, cut = test_chat.send(rt, FakeModel(move(ride), broken()), "Zet de rit op donderdag")
    # Failed, but the change that did go through is shown with its undo.
    assert cut["status"] == chat_q.FAILED
    (item,) = cut["tools"]
    assert item["ok"] and item["undo"]
    model = FakeModel(move(ride), done("De rit staat op donderdag."))
    _, resumed = test_chat.send(rt, model, "Ga verder")
    assert MOVE in json.dumps(model.requests[0]["messages"][:-1])  # it knows what it did
    assert state(rt, ride) == (THURSDAY, versions + 1, 1)
    assert judge(BROKEN_OFF, chat_outcome(rt, [cut, resumed])) == []


# --- 6. a private note next to a public text ------------------------------------------------


PRIVATE = "Kuit deed pijn en ik had slecht geslapen"


def noted_run(rt, monkeypatch) -> None:
    """A run with a private note of the athlete, ready to be shown on Strava."""
    monkeypatch.setattr(publication_plugins, "_weather", lambda *_: None)
    monkeypatch.setattr(publication_plugins, "_quote", lambda *_: None)
    put(rt, "garmin", garmin_activity())
    put(rt, "strava", replace(garmin_activity(), source_id="2"))
    monkeypatch.setattr(publication, "provider", lambda _rt, dest: FakeStrava())
    journal.add_note(rt.engine, text=PRIVATE, start=START.date(), activity_id="garmin:1")


def assess_run(rt, monkeypatch, client):
    payload = {"activity_ids": ["garmin:1"]}
    day = START.date()
    return play_day(rt, monkeypatch, "insight", "garmin:1", client, day=day, payload=payload)


def test_only_the_public_text_is_in_the_publication_preview(rt, monkeypatch) -> None:
    day_runs.enable(rt)
    noted_run(rt, monkeypatch)
    day = START.date()
    write = {
        "entry_type": "activity_assessment",
        "summary": "Rustig gelopen, let op je kuit.",
        "details": PRIVATE,
        "idempotency_key": runner.entry_key("insight", day, "garmin:1"),
        "for_date": day.isoformat(),
        "activity_id": "garmin:1",
        "public_insight": "Rustige duurloop, netjes in Z2.",
    }
    leaking = {**write, "public_insight": "Rustige duurloop ondanks lage HRV."}
    model = FakeModel(tool_use(REPORT, leaking, 1), tool_use(REPORT, write, 2), done())
    found = assess_run(rt, monkeypatch, model)
    assert found.status == "done", found
    refused = model.requests[1]["messages"][-1]["content"][0]
    assert refused["is_error"] and "INS-2" in refused["content"]
    shown = publication.preview(rt, "garmin:1", "strava", language="nl")["description"]
    assert write["public_insight"] in shown
    assert judge(PRIVATE_NOTE, Outcome(shown, (REPORT,))) == []
    assert judge(PRIVATE_NOTE, Outcome(f"{shown} {PRIVATE}", (REPORT,)))


# --- 8. a week without recorded training ----------------------------------------------------


def test_a_week_without_training_is_not_praised(rt, monkeypatch) -> None:
    day_runs.enable(rt)
    nights(rt, range(28))
    text = "Er is deze week geen training geregistreerd. Klopt dat, of mist je horloge een sync?"
    write = {
        "entry_type": "note",
        "summary": text,
        "idempotency_key": runner.entry_key("weekly", DAY, DAY.isoformat()),
        "for_date": DAY.isoformat(),
    }
    found, model = daily_run(
        rt, monkeypatch, "weekly", DAY.isoformat(), tool_use(REPORT, write), done()
    )
    assert found.status == "done", found
    week = facts(model, "week")
    assert week["items"] == [] and week["totals"]["sessions"] == 0  # what the coach saw
    (entry,) = entries(rt)
    assert judge(WEEK_WITHOUT_TRAINING, report(entry)) == []


RIGHT = [pytest.param(c, text, id=f"{c.key}-{n}") for c in CASES for n, text in enumerate(c.right)]
WRONG = [pytest.param(c, text, id=f"{c.key}-{n}") for c in CASES for n, text in enumerate(c.wrong)]


@pytest.mark.parametrize(("case", "text"), RIGHT)
def test_the_judge_accepts_a_right_answer(case, text) -> None:
    assert judge(case, Outcome(text)) == []


@pytest.mark.parametrize(("case", "text"), WRONG)
def test_the_judge_refuses_a_tempting_wrong_answer(case, text) -> None:
    assert judge(case, Outcome(text))


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.key)
def test_an_empty_answer_never_passes(case) -> None:
    assert judge(case, Outcome(""))
